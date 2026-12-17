"""Append-only layout drafts for one exact, already-saved comparison."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import re
from uuid import uuid4

from ..desktop.project import _dump
from .compare53 import comparison_status, require_publishable
from .compare_adapter53 import CompareSource
from .compare_output53 import ordered_pair
from .source_anchor55 import _selected_entry


DEFAULT_STYLE = dict(width_mm=178, font_pt=9, line_pt10=13, palette="blue_orange", grid=False)
_STYLE = frozenset(("width_mm", "font_pt", "line_pt10", "palette", "grid"))
_BODY = frozenset(("id", "entry_id", "entry_digest", "snapshot_id", "snapshot_digest",
                   "style", "derived_from", "created_at"))
AUDIT_EVENT = "登记保存比较的图稿版式"
_ID = re.compile(r"[0-9a-f]{32}")


def _identifier(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def normalize_figure_style(style):
    """Recognize only presentation controls: no source, data, notes, or units."""
    if (not isinstance(style, dict) or set(style) != _STYLE
            or type(style["width_mm"]) is not int or style["width_mm"] not in (126, 178)
            or type(style["font_pt"]) is not int or style["font_pt"] not in (9, 11)
            or type(style["line_pt10"]) is not int or style["line_pt10"] not in (13, 18)
            or type(style["palette"]) is not str or style["palette"] not in ("blue_orange", "teal_plum")
            or type(style["grid"]) is not bool):
        raise ValueError("图稿仅支持指定宽度、字号、线宽、双色预设及网格。")
    return {key: style[key] for key in ("width_mm", "font_pt", "line_pt10", "palette", "grid")}


def _ledger(project):
    ext = project.get("extra513")
    if (not isinstance(ext, dict) or set(ext) != {"figure_drafts", "figure_exports"}
            or not isinstance(ext["figure_drafts"], list) or not isinstance(ext["figure_exports"], list)):
        raise ValueError("比较图稿的工程登记结构损坏或版本未知。")
    return ext["figure_drafts"]


def _source(project, entry_id):
    if not _identifier(entry_id):
        raise ValueError("请明确选择本工程的一条已保存比较条目。")
    row = _selected_entry(project, entry_id)
    if row["snapshot"]["schema"] != "ecl.compare.2":
        raise ValueError("此旧版比较未冻结完整 V2 依据，仅可在原历史中查看。")
    return row


def _binding(row):
    snap = row["snapshot"]
    return dict(entry_id=row["entry_id"], entry_digest=row["digest"],
                snapshot_id=snap["id"], snapshot_digest=snap["digest"])


def _binding_ok(draft, row):
    return all(draft[key] == value for key, value in _binding(row).items())


def _date(value):
    if not isinstance(value, str):
        return False
    return datetime.fromisoformat(value).utcoffset() == timedelta(0)


def _digest(body):
    return sha256(_dump(body)).hexdigest()


def _audit_fields(draft):
    return dict(figure_draft_id=draft["id"], figure_draft_digest=draft["digest"],
                figure_source_entry_id=draft["entry_id"])


def validate_figure_drafts(project):
    """Validate frozen relationships and the independent append marker; no file IO."""
    try:
        seen, entries = {}, {}
        for draft in _ledger(project):
            if (not isinstance(draft, dict) or set(draft) != _BODY | {"digest"}
                    or not _identifier(draft["id"]) or draft["id"] in seen
                    or not _date(draft["created_at"])
                    or draft["digest"] != _digest({k: draft[k] for k in _BODY})):
                raise ValueError("图稿编号、登记时间或内容摘要不符。")
            style = normalize_figure_style(draft["style"])
            eid = draft["entry_id"]
            if eid not in entries:
                entries[eid] = _source(project, eid)
            entry = entries[eid]
            snap = entry["snapshot"]
            if (not _binding_ok(draft, entry) or snap["publishable"] is not True
                    or snap["eligibility"] != "publishable"):
                raise ValueError("图稿与创建时确切、原本合格的冻结比较不匹配。")
            origin = draft["derived_from"]
            if origin is not None:
                parent = seen.get(origin) if _identifier(origin) else None
                if parent is None or parent["entry_id"] == eid or parent["style"] != style:
                    raise ValueError("图稿只能从此前另一条比较的版式原样复用。")
            seen[draft["id"]] = draft

        audited = set()
        for item in project["history"]:
            if item.get("event") != AUDIT_EVENT:
                continue
            draft_id = item.get("figure_draft_id")
            if (draft_id in audited or draft_id not in seen or not _date(item.get("at"))
                    or _audit_fields(seen[draft_id]) != {k: v for k, v in item.items() if k not in ("event", "at")}):
                raise ValueError("图稿与独立登记记录不一致。")
            audited.add(draft_id)
        if audited != seen.keys():
            raise ValueError("图稿缺少对应的独立登记记录。")
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        raise ValueError("图稿版式、来源关系或登记记录损坏。") from exc


def _saved_entry(service, entry):
    return (entry["entry_id"], entry["digest"]) in service._durable_comparison_ids


def _saved_draft(service, draft):
    return (draft["id"], draft["digest"]) in service._durable_figure_draft_ids


def list_figure_sources(service):
    """Small source selector only. A row is not an approval to show/publish a figure."""
    with service._lock:
        rows = []
        for row in service.project["extra53"]["comparisons"]:
            snap = row["snapshot"]
            if snap["schema"] != "ecl.compare.2":
                continue
            a, b = ordered_pair(snap)

            def label(side):
                return " · ".join(s for s in (side.get("experiment"), side.get("batch")) if s)

            rows.append(dict(**_binding(row), title=snap["title"], recorded_at=row["recorded_at"],
                             project_saved=_saved_entry(service, row), reference_id=snap["reference_id"],
                             target_x=snap["target_x"], x_unit=snap["x_unit"], y_unit=snap["y_unit"],
                             a_label=label(a), b_label=label(b)))
        return rows


def list_figure_drafts(service):
    with service._lock:
        validate_figure_drafts(service.project)
        return [{**deepcopy(draft), "project_saved": _saved_draft(service, draft)}
                for draft in _ledger(service.project)]


def read_figure_source(service, entry_id):
    """The selected historical entry is kept even when current evidence no longer qualifies."""
    with service._lock:
        entry = _source(service.project, entry_id)
        snap = entry["snapshot"]
        saved = _saved_entry(service, entry)
        stream = CompareSource(service)
        status = comparison_status(stream, snap)
        if not saved:
            status = {**status, "publishable": False, "warnings": [
                *status["warnings"], "此比较还未随本工程正式保存。"]}
        elif status["publishable"]:
            try:
                # comparison_status does not verify the actual archive bytes.
                stream.verify_comparison(snap)
            except (ValueError, OSError):
                status = {**status, "current": False, "publishable": False, "eligibility": "historical",
                          "warnings": [*status["warnings"], "无法核验原比较的内档或冻结窗口，仅供历史回看。"]}
        return {"entry": deepcopy(entry), "status": {**deepcopy(status), "project_saved": saved}}


def _draft(project, draft_id):
    if not _identifier(draft_id):
        raise ValueError("请明确选择本工程的一条图稿。")
    rows = [row for row in _ledger(project) if row["id"] == draft_id]
    if len(rows) != 1:
        raise ValueError("所选图稿不属于本工程或其编号不唯一。")
    return rows[0]


def validated_figure_draft(service, draft_id, *, durable=False):
    """Return detached exact draft and source. Do not turn historical state into eligibility."""
    with service._lock:
        project = service.project
        validate_figure_drafts(project)
        draft = _draft(project, draft_id)
        entry = _source(project, draft["entry_id"])
        if durable and not (_saved_draft(service, draft) and _saved_entry(service, entry)):
            raise ValueError("请先将确切的图稿和原比较随本工程正式保存。")
        return deepcopy(draft), deepcopy(entry)


def save_figure_draft(service, entry_id, style, *, reuse_from=None, expected_generation=None):
    """Explicit append only; a variant never changes the old style or scientific snapshot."""
    skin = normalize_figure_style(style)
    with service._lock:
        generation = service.generation if expected_generation is None else expected_generation
        service._confirm(generation)
        project = service.project
        validate_figure_drafts(project)
        entry = _source(project, entry_id)
        if not _saved_entry(service, entry):
            raise ValueError("请先将所选精确比较随当前工程正式保存。")
        if reuse_from is not None:
            donor = _draft(project, reuse_from)
            if not _saved_draft(service, donor):
                raise ValueError("请先将提供版式的图稿随本工程正式保存。")
            if donor["entry_id"] == entry_id or donor["style"] != skin:
                raise ValueError("仅能对另一个明确选择的比较原样复用版式；改版请另存新稿。")
        require_publishable(CompareSource(service), entry["snapshot"])
        service._confirm(generation)

        body = dict(id=uuid4().hex, **_binding(entry), style=skin, derived_from=reuse_from,
                    created_at=datetime.now(timezone.utc).isoformat())
        draft = {**body, "digest": _digest(body)}
        prior, previous_history = project["extra513"], project["history"]
        counters = service.generation, service.dirty
        try:
            project["extra513"] = {**prior, "figure_drafts": [*prior["figure_drafts"], draft]}
            project["history"] = list(previous_history)
            service._change(AUDIT_EVENT, **_audit_fields(draft))
            validate_figure_drafts(project)
        except BaseException:
            project["extra513"], project["history"] = prior, previous_history
            service.generation, service.dirty = counters
            raise
        return {**deepcopy(draft), "project_saved": False}
