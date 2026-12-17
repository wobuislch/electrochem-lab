"""Closed-style exports of exact, formally saved comparison figures."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import hashlib
import os
import re
from tempfile import NamedTemporaryFile
from pathlib import Path
from uuid import uuid4

from ..desktop import project as core
from .compare53 import comparison_status, require_publishable
from .compare_adapter53 import CompareSource
from .compare_output53 import EVIDENCE_SCHEMA, render_chart
from .comparison_figure_drafts513 import (
    normalize_figure_style, validate_figure_drafts, validated_figure_draft,
)
from .journal53 import validate_history
from .lab_trace import _ordinary, guard_output
from .raw_export import _publish_new
from .source_copy5_11_3 import _protect_source_locations


_ID = re.compile(r"[0-9a-f]{32}")
_SHA = re.compile(r"[0-9a-f]{64}")
_DRAW_BIND = ("entry_id", "entry_digest", "snapshot_id", "snapshot_digest")
_BIND = ("id", "project_id", "draft_id", "draft_digest", *_DRAW_BIND)
_FIELDS = frozenset((*_BIND, "format", "sha256", "size_bytes", "exported_at", "digest"))
_EVENT = "登记比较图稿 SVG 导出回执"


def _matches(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _digest(row):
    return sha256(core._dump(row)).hexdigest()


def _ledger(project):
    extra = project.get("extra513")
    if (not isinstance(extra, dict) or set(extra) != {"figure_drafts", "figure_exports"}
            or not isinstance(extra["figure_exports"], list)):
        raise ValueError("比较图稿导出回执结构不完整。")
    return extra["figure_exports"]


def _marker(entry, draft=None, *, export_id=None):
    snapshot = entry["snapshot"]
    marker = dict(project_id=entry["project_id"], entry_id=entry["entry_id"],
                  entry_digest=entry["digest"], snapshot_id=snapshot["id"],
                  snapshot_digest=snapshot["digest"])
    if draft is not None:
        if any(marker[k] != draft.get(k) for k in _DRAW_BIND):
            raise ValueError("图稿与确切比较冻结记录不一致。")
        if not _matches(draft.get("id"), _ID) or not _matches(draft.get("digest"), _SHA):
            raise ValueError("缺少确切图稿标识或摘要。")
        marker.update(draft_id=draft["id"], draft_digest=draft["digest"])
    if export_id is not None:
        marker["id"] = export_id
    return marker


def _render(entry, style, status, *, draft=None, history=False, exported_at=None,
            export_id=None, preview=False):
    snapshot = entry["snapshot"]
    if snapshot["schema"] != EVIDENCE_SCHEMA or not snapshot["compatible"]:
        raise ValueError("此对照没有可供 Studio 使用的冻结图稿来源。")
    skin = normalize_figure_style(style)
    if draft is not None and draft["style"] != skin:
        # A draft ID describes one immutable style. Other styles are previews
        # without that draft ID until a new draft is explicitly saved.
        raise ValueError("所选图稿的版式已冻结；请预览为新稿或恢复原版式。")
    current = status.get("current") is True and status.get("publishable") is True
    if exported_at and (not current or history or draft is None or not _matches(export_id, _ID)):
        raise ValueError("过时或未正式确认的比较图稿不能出图。")
    marker = _marker(entry, draft, export_id=export_id)
    figure, _ = render_chart(snapshot, status=status, history=history or not current,
                             file_type="svg" if exported_at else "png", timestamp=exported_at,
                             figure_style=skin, figure_mark=marker, figure_preview=preview)
    return figure


def render_figure_draft(entry, style, *, status, history, draft=None):
    """Only frozen observations, existing model estimates and their residuals."""
    validate_history(entry["project_id"], [entry])
    return _render(entry, style, status, draft=draft, history=history, preview=True)


def _binding(project, draft, export_id):
    return dict(id=export_id, project_id=project["id"], draft_id=draft["id"],
                draft_digest=draft["digest"], **{k: draft[k] for k in _DRAW_BIND})


def _token(service, draft, export_id):
    body = dict(**_binding(service.project, draft, export_id),
                window=service.draft_path.name, generation=service.generation)
    return {**body, "seal": _digest(body)}


def _assert_current(service, entry, *, authority=False):
    snapshot = entry["snapshot"]
    if authority:
        return require_publishable(CompareSource(service), snapshot)
    status = comparison_status(CompareSource(service), snapshot)
    if not (status["current"] and status["publishable"]):
        raise ValueError("原比较已过时或不能导出：" + "；".join(status["warnings"]))
    return status


def prepare_figure_svg(service, draft_id):
    """Prepare an exact, volatile intent; nothing is written or published."""
    with service._lock:
        validate_figure_exports(service.project)
        draft, entry = validated_figure_draft(service, draft_id, durable=True)
        _assert_current(service, entry)
        return _token(service, draft, uuid4().hex)


def _confirm(service, token):
    if not isinstance(token, dict) or not _matches(token.get("id"), _ID):
        raise ValueError("需要本窗口明确选择的图稿出图预览。")
    draft, entry = validated_figure_draft(service, token.get("draft_id"), durable=True)
    if (token != _token(service, draft, token["id"])
            or token["id"] in getattr(service, "_published_figure_export_ids", ())
            or any(item["id"] == token["id"] for item in _ledger(service.project))):
        raise ValueError("图稿出图预览过期、内容已改变、已用过或来自另一窗口。")
    return draft, entry


def _target(service, selected):
    if (not isinstance(selected, (str, os.PathLike)) or not isinstance(os.fspath(selected), str)
            or not os.fspath(selected).strip()):
        raise ValueError("请选择一个新的本机 SVG 文件。")
    file = _ordinary(selected, output=True)
    if file.suffix.lower() != ".svg":
        raise ValueError("已保存比较图稿只出 SVG，请使用 .svg。")
    guard_output(service.project, file)
    _protect_source_locations(service, file)
    return file


def _utc(value):
    return isinstance(value, str) and datetime.fromisoformat(value).utcoffset() == timezone.utc.utcoffset(None)


def _audit_fields(receipt):
    return {"figure_export_id": receipt["id"], "figure_export_digest": receipt["digest"]}


def validate_figure_exports(project):
    """Check the exact historical anchors and the separate event, never disk outputs."""
    try:
        ledger = _ledger(project)
        if ledger:
            validate_figure_drafts(project)
        drafts = {row["id"]: row for row in project["extra513"]["figure_drafts"]}
        seen = {}
        for receipt in ledger:
            if (not isinstance(receipt, dict) or set(receipt) != _FIELDS
                    or not _matches(receipt["id"], _ID) or receipt["id"] in seen
                    or receipt["format"] != "svg" or not _matches(receipt["sha256"], _SHA)
                    or type(receipt["size_bytes"]) is not int or receipt["size_bytes"] <= 0
                    or not _utc(receipt["exported_at"])
                    or receipt["digest"] != _digest({k: v for k, v in receipt.items() if k != "digest"})
                    or any(receipt[k] != v for k, v in
                           _binding(project, drafts[receipt["draft_id"]], receipt["id"]).items())):
                raise ValueError("比较图稿导出回执身份、字节摘要或时间不符。")
            seen[receipt["id"]] = _audit_fields(receipt)
        matched = set()
        for event in project["history"]:
            if event.get("event") != _EVENT:
                continue
            eid = event.get("figure_export_id")
            fields = {k: v for k, v in event.items() if k not in ("event", "at")}
            if eid not in seen or eid in matched or not _utc(event.get("at")) or fields != seen[eid]:
                raise ValueError("比较图稿导出回执的独立登记不一致。")
            matched.add(eid)
        if matched != seen.keys():
            raise ValueError("比较图稿导出回执缺少独立登记。")
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        raise ValueError("比较图稿导出回执或冻结关系损坏。") from exc


def figure_exports_for(service, draft_id):
    """Report exactly recorded receipts; an old SVG's current location is unknown."""
    with service._lock:
        draft, _ = validated_figure_draft(service, draft_id)
        validate_figure_exports(service.project)
        durable = service._durable_figure_export_ids
        return [{**deepcopy(row), "project_saved": (row["id"], row["digest"]) in durable}
                for row in _ledger(service.project) if row["draft_id"] == draft["id"]]


def write_figure_svg(service, token, target, *, render_on_ui=None):
    """Atomic new SVG publication followed by a separate, initially in-memory receipt."""
    token = deepcopy(token)
    with service._lock:
        draft, entry = _confirm(service, token)
        path = _target(service, target)
        status = _assert_current(service, entry, authority=True)
        draft, entry = deepcopy(draft), deepcopy(entry)
    stamp = datetime.now(timezone.utc).isoformat()
    # Qt may dispatch only this detached Agg render to its owning GUI thread.
    # No project lock, file IO or mutable live service crosses that boundary.
    def paint():
        return _render(entry, draft["style"], status, draft=draft, exported_at=stamp, export_id=token["id"])
    blob = paint() if render_on_ui is None else render_on_ui(paint)
    body = {k: token[k] for k in _BIND}
    body.update(format="svg", sha256=sha256(blob).hexdigest(), size_bytes=len(blob), exported_at=stamp)
    receipt = {**body, "digest": _digest(body)}
    temp = None
    try:
        with NamedTemporaryFile(mode="wb", dir=path.parent, prefix=".ecl-figure-", suffix=".part",
                                delete=False) as stream:
            temp = Path(stream.name)
            if stream.write(blob) != len(blob):
                raise OSError("SVG 未完整写入暂存文件。")
            stream.flush()
            os.fsync(stream.fileno())
        with temp.open("rb") as stream:
            if (os.fstat(stream.fileno()).st_size != receipt["size_bytes"]
                    or hashlib.file_digest(stream, "sha256").hexdigest() != receipt["sha256"]):
                raise OSError("SVG 暂存字节摘要未通过核验，未生成目标。")
        with service._lock:
            _confirm(service, token)
            _target(service, path)
            _assert_current(service, entry, authority=True)
            p = service.project
            last, history = p["extra513"], p["history"]
            next_extra = dict(last, figure_exports=[*_ledger(p), receipt])
            fields = _audit_fields(receipt)
            draft_log = dict(event=_EVENT, at=stamp, **fields)
            validate_figure_exports(dict(p, extra513=next_extra, history=[*history, draft_log]))
            used = getattr(service, "_published_figure_export_ids", None)
            if used is None:
                used = service._published_figure_export_ids = set()
            _publish_new(temp, path)
            used.add(token["id"])
            previous = service.generation, service.dirty
            try:
                p["extra513"], p["history"] = next_extra, list(history)
                service._change(_EVENT, **fields)
                validate_figure_exports(p)
            except BaseException as exc:
                p["extra513"], p["history"] = last, history
                service.generation, service.dirty = previous
                if not isinstance(exc, Exception):
                    raise
                return dict(status="exported_unregistered", receipt=None, filename=path.name,
                            project_saved=False, sha256=receipt["sha256"], size_bytes=receipt["size_bytes"],
                            error="SVG 已写入，但工程回执未登记。文件未删除，保存工程不会补登记。")
        return dict(status="registered", receipt=deepcopy(receipt), filename=path.name,
                    project_saved=False, error="")
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)

