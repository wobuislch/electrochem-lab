"""Read-only reverse lookup of a formally registered Studio SVG and its frozen evidence."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import re
from threading import RLock
from types import SimpleNamespace

from ..desktop import project as core, state
from .compare53 import comparison_status
from .compare_adapter53 import CompareSource
from .comparison_export_receipt512 import validate_receipts
from .comparison_figure_output513 import validate_figure_exports
from .identity_impact58 import identity_binding_impact
from .identity_rebind58 import validate_identity_rebinds
from .source_anchor55 import _selected_entry

MAX_REVIEW_BYTES = 64 * (1 << 20)
_SHA = re.compile(r"[0-9a-f]{64}")
_ID = re.compile(r"[0-9a-f]{32}")
_BIND = ("entry_id", "entry_digest", "snapshot_id", "snapshot_digest")
_IDENTITY_EVENT = "确认曲线采集身份关联更正"
_SVG_EVENT = "登记比较图稿 SVG 导出回执"
_IMPACT_KEYS = ("id", "draft_id", "draft_digest", *_BIND, "sha256", "size_bytes", "exported_at")
_IDENTITY_FIELDS = ("acquisition_id", "sample_id", "electrode_id", "batch_id")
_DURABLE_KEYS = ("_durable_comparison_ids", "_durable_figure_draft_ids",
                 "_durable_figure_export_ids", "_durable_receipt_ids")


def _matches(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _binding(row):
    return tuple(row[k] for k in _BIND)


def _durability(service):
    return tuple(getattr(service, name) for name in _DURABLE_KEYS)


def _catalog(project, durability):
    """Existing SHA / audited schema are authoritative, not names or XML."""
    validate_figure_exports(project)
    entries, drafts, exports, _ = durability
    rows = [r for r in project["extra513"]["figure_exports"] if (r["id"], r["digest"]) in exports]
    if {(r["id"], r["digest"]) for r in rows} != exports:
        raise ValueError("不能核对工程中正式保存的 SVG 回执。")
    for r in rows:
        if ((r["entry_id"], r["entry_digest"]) not in entries
                or (r["draft_id"], r["draft_digest"]) not in drafts):
            raise ValueError("正式 SVG 回执缺少正式保存的图稿或比较来源。")
    return rows


def _basis(service):
    return (id(service.project), id(service), service.project["id"], service.draft_path.name,
            service.generation, _durability(service))


def _pin(basis, catalog):
    document, window_object, project_id, window, generation, durable = basis
    serialized = [sorted(group) for group in durable]
    return dict(document=document, window_object=window_object, project_id=project_id, window=window,
                generation=generation, formal_sha256=sha256(core._dump(serialized)).hexdigest(),
                sizes=tuple(sorted({r["size_bytes"] for r in catalog if r["size_bytes"] <= MAX_REVIEW_BYTES})))


def prepare_publication_review(service):
    """Pin the formal catalog of one open window before touching a selected file."""
    with service._lock:
        basis = _basis(service)
        return _pin(basis, _catalog(service.project, basis[-1]))


def _marker(project, key, ident, event_type):
    rows = [(i, item) for i, item in enumerate(project["history"]) if item.get(key) == ident]
    if len(rows) != 1 or rows[0][1].get("event") != event_type:
        raise ValueError("无法核对唯一登记顺序；不会用日期代替。")
    return rows[0]


def _identity_marker(project, event):
    index, row = _marker(project, "identity_rebind_id", event["id"], _IDENTITY_EVENT)
    if (row.get("kind") != "dataset" or row.get("object_id") != event["dataset_id"]
            or row.get("experiment_id") != event["experiment_id"]):
        raise ValueError("更正登记与确切的曲线和实验不一致。")
    return index


def _svg_marker(project, row):
    index, log = _marker(project, "figure_export_id", row["id"], _SVG_EVENT)
    if log.get("figure_export_digest") != row["digest"]:
        raise ValueError("SVG 回执登记摘要不一致。")
    return index


def _impact_pairs(impact):
    rows = impact["comparisons"]
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("本次更正的确切比较范围不完整。")
    pairs = [(row.get("id"), row.get("snapshot_id")) for row in rows]
    if (any(not _matches(entry, _ID) or not _matches(snapshot, _ID) for entry, snapshot in pairs)
            or len({entry for entry, _ in pairs}) != len(pairs)):
        raise ValueError("本次更正的比较编号或快照缺失、重复。")
    return set(pairs)


def _selected_identity_event(project, event_id):
    if not _matches(event_id, _ID):
        raise ValueError("请选择一条确切的曲线关联更正。")
    validate_identity_rebinds(project)
    rows = [row for row in project["extra58"]["identity_rebinds"] if row["id"] == event_id]
    if len(rows) != 1:
        raise ValueError("没有找到本工程的确切曲线关联更正。")
    return rows[0]


def _verify_impact_pairs(project, pairs):
    for entry_id, snapshot_id in pairs:
        if _selected_entry(project, entry_id)["snapshot"]["id"] != snapshot_id:
            raise ValueError("更正范围中的条目和快照不一致；不能视为没有影响。")


def figure_publication_impact(service, impact, *, event_id=None):
    """Read durable SVG receipts for exact correction entries, using ordinal history."""
    with service._lock:
        p = service.project
        try:
            if event_id is not None:
                event = _selected_identity_event(p, event_id)
                if impact != event["impact"]:
                    raise ValueError("传入的比较范围不是此条已登记更正的原范围。")
                cutoff = _identity_marker(p, event)
            else:
                live = identity_binding_impact(p, impact["dataset_id"])
                if (live["experiment_id"] != impact["experiment_id"]
                        or live["comparisons"] != impact["comparisons"]):
                    raise ValueError("曲线关联或比较范围已改变，请重新核对。")
                cutoff = None
            pairs = _impact_pairs(impact)
            _verify_impact_pairs(p, pairs)
            found = []
            for row in _catalog(p, _durability(service)):
                if (row["entry_id"], row["snapshot_id"]) not in pairs:
                    continue
                ordinal = _svg_marker(p, row)
                if cutoff is None or ordinal < cutoff:
                    found.append((ordinal, {key: row[key] for key in _IMPACT_KEYS}))
            return [row for _, row in sorted(found, key=lambda pair: pair[0])]
        except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
            raise ValueError("无法核对已保存 SVG 的确切受影响范围；不能视为没有。") from exc


def _related_corrections(p, receipt):
    """Only the recorded changes strictly after this SVG's registration."""
    validate_identity_rebinds(p)
    start = _svg_marker(p, receipt)
    key = receipt["entry_id"], receipt["snapshot_id"]
    found = []
    for event in p["extra58"]["identity_rebinds"]:
        if key not in _impact_pairs(event["impact"]):
            continue
        index = _identity_marker(p, event)
        if index <= start:
            continue
        row = {k: event[k] for k in ("id", "confirmed_at", "dataset_id", "experiment_id", "reason")}
        for side in ("before", "after"):
            row[side] = {k: event[side][k] for k in _IDENTITY_FIELDS}
        found.append((index, row))
    return [row for _, row in sorted(found, key=lambda pair: pair[0])]


def _csv_companions(p, receipt, durable_ids):
    validate_receipts(p)
    return [deepcopy(r) for r in p["extra512"]["comparison_csv_receipts"]
            if r["id"] in durable_ids and _binding(r) == _binding(receipt)]


def _unknown(reason):
    return dict(state="unknown", reason=reason, warnings=[])


def _check_scientific_state(stream, entry):
    """Run the same existing authoritative checks on the selected fit subsets.

    The adapter reads verified internal archive/trace/window evidence only.
    This is a status report, never a new permit to save or publish a figure.
    """
    snap = entry["snapshot"]
    try:
        wanted = {(side["run_id"], side["fit_id"]) for side in snap["series"]}
        if len(wanted) != 2:
            return _unknown("无法确认原比较的两份冻结拟合。")
        data = stream.service.project
        expected_ids = {s["dataset_id"] for side in snap["series"] for s in side["sources"]}
        seen = set()
        for dataset in data["datasets"]:
            did = dataset["id"]
            if did not in expected_ids:
                continue
            if did in seen or core.trace_digest(dataset) != dataset.get("trace_sha256"):
                return _unknown("原比较的映射证据缺失或摘要不符。")
            seen.add(did)
        if seen != expected_ids:
            return _unknown("找不到全部冻结的原始曲线。")
        checked = stream._read(wanted)
        if {(row["run_id"], row["fit_id"]) for row in checked} != wanted or len(checked) != 2:
            return _unknown("找不到完整的原拟合来源。")

        class _CheckedScope(CompareSource):
            def comparison_records(self):
                return checked

        status = comparison_status(_CheckedScope(stream.service), snap)
    except (KeyError, IndexError, ValueError, TypeError, AttributeError, OSError, OverflowError):
        return _unknown("缺少或无法核验内档、冻结窗口或当前科研证据。")
    if status["current"] and status["publishable"]:
        return dict(state="current", reason="原比较的冻结来源和当前工程依据仍可核。",
                    warnings=list(status["warnings"]))
    return dict(state="historical", reason="文件仍是当时登记的版本，但原比较现在仅供历史回看。",
                warnings=list(status["warnings"]))


def _result(status, reason, *, actual_size=None, actual_sha256=None, **fields):
    result = dict(status=status, reason=reason, actual_size=actual_size, actual_sha256=actual_sha256,
                  receipt=None, draft=None, entry=None, comparison=None, companion_csv=[],
                  companion_csv_state=None, corrections=[], corrections_state=None)
    result.update(fields)
    return result


def resolve_publication_review(service, pin, size, sha, *, cancelled=None):
    """Resolve one verified byte fingerprint, not text embedded in an SVG."""
    stopped = lambda: cancelled is not None and cancelled()
    cancelled_result = lambda: _result("cancelled", "已取消，不记录本次核对。")
    changed_result = lambda: _result("unavailable", "工程、窗口或正式登记在核验期间变化，请重选。")
    if stopped():
        return cancelled_result()
    with service._lock:
        try:
            basis = _basis(service)
            p = service.project
            catalog = _catalog(p, basis[-1])
            if pin != _pin(basis, catalog):
                return changed_result()
            if stopped():
                return cancelled_result()
            if size is None and sha is None and not pin["sizes"]:
                return _result("unmatched", "本工程没有可用于本次核验的正式 SVG 回执。")
            if type(size) is not int or not 0 <= size <= MAX_REVIEW_BYTES:
                return _result("unavailable", "文件长度不可核验，或超过本次上限。")
            if size not in pin["sizes"]:
                return _result("unmatched", "文件长度没有匹配本工程的正式 SVG 回执。", actual_size=size)
            if not _matches(sha, _SHA):
                return _result("unavailable", "没有得到选中文件的完整 SHA-256。")
            candidates = [row for row in catalog if (row["size_bytes"], row["sha256"]) == (size, sha)]
            if not candidates:
                return _result("unmatched", "文件字节与本工程的正式 SVG 回执不匹配。",
                               actual_size=size, actual_sha256=sha)
            if len(candidates) != 1:
                return _result("ambiguous", "多个正式回执拥有相同字节摘要和长度，不能猜测来源。",
                               actual_size=size, actual_sha256=sha)
            receipt = deepcopy(candidates[0])
            draft = deepcopy(next(row for row in p["extra513"]["figure_drafts"] if row["id"] == receipt["draft_id"]))
            entry = deepcopy(_selected_entry(p, receipt["entry_id"]))
            # Copy editable state under the live lock; large arrays are immutable
            # shared buffers. Verification then uses a private lock and no files.
            detached = SimpleNamespace(project=state.snapshot(p), _lock=RLock(),
                           comparison_policy=service.comparison_policy,
                           comparison_display_independent=service.comparison_display_independent)
            csv_ids = basis[-1][-1]
        except (KeyError, TypeError, AttributeError, IndexError, ValueError, StopIteration, OverflowError):
            return _result("unavailable", "不能核对本工程正式留存的 SVG 或冻结关联。")

    if stopped():
        return cancelled_result()
    proof = _check_scientific_state(CompareSource(detached), entry)
    csv_state = corrections_state = "known"
    try:
        companions = _csv_companions(detached.project, receipt, csv_ids)
    except (KeyError, ValueError, TypeError, AttributeError):
        companions, csv_state = [], "unavailable"
    try:
        corrections = _related_corrections(detached.project, receipt)
        if corrections and proof["state"] == "current":
            proof = _unknown("当前资格与本回执之后的确切更正记录不一致。")
    except (KeyError, ValueError, TypeError, AttributeError):
        corrections, corrections_state = [], "unavailable"
        proof = _unknown("SVG 字节可辨认，但不能核对确切更正的历史依据。")

    if stopped():
        return cancelled_result()
    with service._lock:
        if _basis(service) != basis:
            return changed_result()
        return _result("matched", "仅确认是本工程这条回执的原导出字节，不代表目前可发布。",
                       actual_size=size, actual_sha256=sha, receipt=receipt, draft=draft,
                       entry=entry, comparison=proof, companion_csv=companions,
                       companion_csv_state=csv_state, corrections=corrections,
                       corrections_state=corrections_state)
