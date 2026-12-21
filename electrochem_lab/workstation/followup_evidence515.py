"""Frozen evidence for one explicit follow-up comparison; no task or publication changes."""
from copy import deepcopy
import re
from types import SimpleNamespace

from ..desktop.project import _dump
from .compare53 import _PROVENANCE_SCHEMA, _source_matches
from .compare_adapter53 import CompareSource
from .comparison_lineage511 import AUDIT_EVENT as _LINKED_SAVE
from .continuation56 import validate_continuations
from .continuation_source56 import _lineage
from .publication_trace514 import _check_scientific_state
from .source_anchor55 import _selected_entry


_ID = re.compile(r"[0-9a-f]{32}")
_SHA = re.compile(r"[0-9a-f]{64}")
_SAVED_COMPARE = {"追加实验比较", _LINKED_SAVE}
_CONTINUED = "登记后续计划首次执行（实际待核）"
# Reuse the Compare adapter's exact documented exception for the fit-slot badge.
# There is no service or live project here, and no relaxed scientific fields.
_FROZEN_EQUIVALENCE = CompareSource(SimpleNamespace(comparison_display_independent=True))


def _match(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _frozen(entry):
    snap = entry["snapshot"]
    if (snap["schema"] != _PROVENANCE_SCHEMA or snap["compatible"] is not True
            or snap["eligibility"] != "publishable" or snap["publishable"] is not True
            or any(series["current"] is not True for series in snap["series"])):
        raise ValueError("只采用保存时合格、具有冻结来源的正式 V2 比较。")
    paired = list(zip(snap["series"], snap["native_records"], strict=True))
    if len(paired) != 2 or sum(s["id"] == snap["reference_id"] for s, _ in paired) != 1:
        raise ValueError("不能确认这份比较确切的 A 参照和另侧。")
    return tuple(sorted(paired, key=lambda pair: pair[0]["id"] != snap["reference_id"]))


def _experiment(side):
    ids = {source["experiment_id"] for source in side["sources"]}
    if len(ids) != 1 or not all(_match(i, _ID) for i in ids):
        raise ValueError("只有确切单次实验的冻结输入可以作此复核的比较侧。")
    return next(iter(ids))


def _selected_execution(project, origin, experiment_id, plan_id):
    validate_continuations(project)
    lineage = _lineage(project, plan_id)
    selected = [row for row in project["extra56"]["continuations"]
                if row["plan_id"] == plan_id and row["experiment_id"] == experiment_id
                and row["draft_id"] == lineage["id"]]
    anchor = lineage["source_anchor"]
    if (len(selected) != 1 or anchor["entry_id"] != origin["entry_id"]
            or anchor["entry_digest"] != origin["digest"]
            or anchor["snapshot_id"] != origin["snapshot"]["id"]
            or anchor["snapshot_digest"] != origin["snapshot"]["digest"]):
        raise ValueError("确切 C 执行、原问题和原 A/B 比较未构成同一条冻结来路。")
    return selected[0]


def _appeared_after_execution(project, origin, execution, result):
    """Use independent journal order, not names, clocks or the current fit slot."""
    history = project["history"]

    def position(key, value, event_names, is_event):
        matches = [(i, row) for i, row in enumerate(history)
                   if row.get(key) == value and row.get("event") in event_names]
        if len(matches) != 1 or not is_event(matches[0][1]):
            raise ValueError("不能唯一核对原比较、后续执行或证据比较的保存顺序。")
        return matches[0][0]

    def compare_at(entry):
        return position("comparison_entry_id", entry["entry_id"], _SAVED_COMPARE,
                        lambda row: row.get("comparison_id") == entry["snapshot"]["id"])

    start = position("continuation_id", execution["id"], {_CONTINUED}, lambda row: (
        row.get("kind") == "record"
        and row.get("object_id") == execution["experiment_id"]
        and row.get("plan_id") == execution["plan_id"]))
    if not compare_at(origin) < start < compare_at(result):
        raise ValueError("证据比较必须晚于所选 C 首次执行，且原问题来源应先于该执行。")


def _confirmed_c(side, experiment_id, plan_id):
    if _experiment(side) != experiment_id:
        raise ValueError("另侧必须只使用这次确切 C 执行，不可交换方向或混用数据。")
    for source in side["sources"]:
        if (source.get("plan_id") != plan_id or source.get("acquisition_confirmed") is not True
                or source.get("run_evidence_frozen") is not True
                or any(not _match(source.get(k), _ID) for k in
                       ("dataset_id", "sample_id", "electrode_id", "acquisition_id", "batch_id"))
                or any(not _match(source.get(k), _SHA) for k in
                       ("sha256", "trace_sha256", "run_evidence_sha256"))):
            raise ValueError("C 的确切计划、采集、样品或分析时冻结证据不足。")
        facts = source.get("condition_evidence") or {}
        if (facts.get("record_id") != experiment_id or facts.get("plan_id") != plan_id
                or facts.get("mode") not in {"as_planned", "actual"}):
            raise ValueError("C 的实际条件证据不属于所选计划和执行，或尚未确认。")


class _BindingIndex:
    """Single locked read only. Never persist/reuse after releasing the project lock.

    Prepare the shared origin and exact C start once. Every row still undergoes the
    same unique-entry, digest, schema, direction, scientific equivalence and
    journal-order checks. Only structural binding, never publication authority.
    """
    def __init__(self, project, origin_entry_id, experiment_id, plan_id):
        if not all(_match(v, _ID) for v in (origin_entry_id, experiment_id, plan_id)):
            raise ValueError("需要确切的工程来路、计划和后续执行。")
        self.project = project
        self.origin = _selected_entry(project, origin_entry_id)
        self.before = _frozen(self.origin)
        self.execution = _selected_execution(project, self.origin, experiment_id, plan_id)
        self.experiment_id, self.plan_id = experiment_id, plan_id

    def row(self, entry_id):
        if not _match(entry_id, _ID) or entry_id == self.origin["entry_id"]:
            raise ValueError("需要确切且不同于原比较的条目。")
        project, origin, before_pair = self.project, self.origin, self.before
        experiment_id, plan_id, execution = self.experiment_id, self.plan_id, self.execution
        origin_entry_id = origin["entry_id"]
        result = _selected_entry(project, entry_id)
        after_pair = _frozen(result)
        original_a, original_a_raw = before_pair[0]
        new_a, new_a_raw = after_pair[0]
        c, _ = after_pair[1]
        if (experiment_id in {_experiment(side) for side, _ in before_pair}
                or _experiment(original_a) != _experiment(new_a)
                or any(original_a[k] != new_a[k] for k in ("id", "run_id", "fit_id"))
                or not _source_matches(_FROZEN_EQUIVALENCE, original_a, new_a_raw, original_a_raw)):
            raise ValueError("证据比较须保留原 A 的确切实验、运行、拟合与科学来源，不能按数值或标签替代。")
        _confirmed_c(c, experiment_id, plan_id)
        _appeared_after_execution(project, origin, execution, result)
        old, now = origin["snapshot"], result["snapshot"]
        binding = dict(project_id=project["id"], origin_entry_id=origin_entry_id,
                       origin_entry_digest=origin["digest"], origin_snapshot_id=old["id"],
                       origin_snapshot_digest=old["digest"], experiment_id=experiment_id, plan_id=plan_id,
                       entry_id=entry_id, entry_digest=result["digest"], snapshot_id=now["id"],
                       snapshot_digest=now["digest"], a_run_id=new_a["run_id"], a_fit_id=new_a["fit_id"],
                       c_run_id=c["run_id"], c_fit_id=c["fit_id"])
        return result, binding


def bind_followup_result(project, origin_entry_id, experiment_id, plan_id, entry_id):
    """Return detached exact frozen evidence; freshness/authority checked separately."""
    try:
        index = _BindingIndex(project, origin_entry_id, experiment_id, plan_id)
        result, binding = index.row(entry_id)
        return deepcopy(index.origin), deepcopy(result), binding
    except (KeyError, IndexError, TypeError, AttributeError, OSError, OverflowError) as exc:
        raise ValueError("原问题、后续执行或已保存的证据比较缺少可靠的冻结来源。") from exc


def target_scope(origin, result):
    """Frozen descriptive range vs the explicitly selected point, without interpolating.

    The caller has already verified exact A across the two comparisons; result
    points are in its units after the ordinary physical-unit conversion.
    """
    before, now = origin["snapshot"], result["snapshot"]
    planned, selected = before["target_x"], now["target_x"]
    if before["x_unit"] != now["x_unit"]:
        raise ValueError("确切参照的浓度单位发生变化，不能核对原目标。")
    a, b = now["series"]
    levels = sorted({p["x"] for p in a["points"]} & {p["x"] for p in b["points"]})
    common = selected is not None and selected in levels and all(
        s["observed"] is not None for s in (a, b))
    return dict(planned=planned, selected=selected, unit=now["x_unit"],
                levels=levels, common_observed=common, planned_target_met=(
                    None if planned is None else bool(common and selected == planned)))


def followup_evidence_status(service, entry):
    """Check only the two chosen fits against the current project and its internal archives."""
    unavailable = dict(state="unknown", current=False, publishable=False,
                       reason="所选比较或其内部归档无法核验，不作为当前依据。", warnings=[])
    try:
        with service._lock:
            saved = _selected_entry(service.project, entry["entry_id"])
            if _dump(saved) != _dump(entry):
                return unavailable
            _frozen(saved)
            status = _check_scientific_state(CompareSource(service), saved)
    except (KeyError, IndexError, ValueError, TypeError, AttributeError, OSError, OverflowError):
        return unavailable
    mode = status["state"]
    current = mode == "current"
    text = {
        "current": "确切比较和当前工程的内部科学依据仍可核；不代表科研问题已有结论。",
        "historical": "冻结比较仍可按当时依据回看，现在仅作历史，不作为当前依据。",
        "unknown": "所选比较的内部归档、映射或当时分析来源无法核验，不作为当前依据。",
    }
    return dict(state=mode, current=current, publishable=current, reason=text[mode],
                warnings=list(status["warnings"]))

