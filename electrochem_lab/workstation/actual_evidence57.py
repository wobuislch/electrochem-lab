"""Read-only, evidence-aware view of one exact C execution's actual conditions."""
from __future__ import annotations

from copy import deepcopy
from unicodedata import normalize

from .actual_conditions531 import planned_conflicts, validate_evidence
from .compare_policy531 import known
from .continuation_source56 import _lineage
from .lab_records import record_view

_LEGACY = ("conditions", "parameters", "protocol", "temperature", "potential", "location", "instrument")
_PARTS = {"原执行条件": "conditions", "原执行参数": "parameters", "原执行方法": "protocol"}


def _plain(value):
    return normalize("NFKC", " ".join(str(value if value is not None else "").split()))


def _param_names(rows):
    if not isinstance(rows, list):
        return set()
    return {_plain(row.get("name")) for row in rows
            if isinstance(row, dict) and isinstance(row.get("name"), str) and row["name"].strip()}


def _legacy_warnings(legacy, confirmed, plan):
    """A legitimate correction need not erase old ELN text to remain valid."""
    warn = []
    old = legacy.get("conditions")
    if (known(old) and confirmed.get("conditions")
            and _plain(old) not in {_plain(confirmed["conditions"]), _plain(plan.get("conditions"))}):
        warn.append("旧条件文字和结构化凭证不同。旧文字按历史备注保留，不替代确认值。")
    a, b = legacy.get("parameters"), confirmed.get("parameters")
    if a and b and a != b and a != (plan.get("parameters") or []):
        # Historical parameters may encode numbers as strings. Compare known
        # name/value/unit only; do not treat legacy additional prose as facts.
        def fact_key(rows):
            return sorted((_plain(r.get("name")), _plain(r.get("value")), _plain(r.get("unit")))
                          for r in rows if isinstance(r, dict))
        if fact_key(a) != fact_key(b):
            warn.append("旧参数与结构化凭证不一致。旧参数保留供核对，不作为实际。")
    return warn


def _confirmed_fields(mode, values, frozen, before):
    missing = []
    wanted = _param_names(frozen.get("parameters"))
    have = _param_names(values.get("parameters"))
    if ((frozen.get("conditions") or not (wanted or have)) and not values.get("conditions")):
        missing.append("conditions")
    if wanted - have or "原执行参数" in before:
        missing.append("parameters")
    if not values.get("protocol"):
        missing.append("protocol")
    if mode == "partial" and not missing:
        # Knowing several listed fields does not close the user's explicitly
        # bounded confirmation. Point to the conditions form to review scope.
        missing.append("conditions")
    return missing


def inspect_actual_evidence(service, experiment_id):
    """Show planned, historical and confirmed values without mixing them.

    Scope is a C record with an explicit project-local link to its research
    note/task and comparison. This view neither verifies external/raw archives,
    changes conditions, nor turns an A/B source into current C evidence.
    """
    if not isinstance(experiment_id, str) or not experiment_id.strip():
        raise ValueError("请选择确切的 C 执行，不从计划名称或最近活动猜测。")
    with service._lock:
        p = service.project
        record = record_view(p, experiment_id)
        if record.get("id") != experiment_id:
            raise ValueError("执行记录的内部 ID 不一致。")
        plan_id = record.get("plan_id")
        if not plan_id:
            raise ValueError("此执行没有关联的后续计划，不能猜配 C。")
        lineage = _lineage(p, plan_id)
        anchor = lineage["source_anchor"]
        if anchor.get("project_id") != p["id"]:
            raise ValueError("原 A/B 来源不属于当前 C 执行项目。")

        legacy = {k: record[k] for k in _LEGACY if record.get(k) not in ("", None, [], {})}
        frozen = record.get("planned_snapshot")
        before = p["extra531"]["facts"].get(experiment_id)
        state = "legacy_text" if legacy else "unrecorded"
        action = "first_confirmation"
        confirmed, evidence, warnings, conflicts = {}, None, [], []
        plan_info = None
        if not isinstance(frozen, dict) or frozen.get("id") != plan_id:
            frozen = {}
            conflicts.append(dict(field="conditions", reason="开始执行时的冻结计划缺失或不一致，先核对记录，不能用当前计划补写。"))
            action = "none"
        else:
            plan_info = dict(id=plan_id, updated_utc=frozen.get("updated_utc", ""),
                             conditions=frozen.get("conditions", ""), parameters=frozen.get("parameters", []),
                             protocol=frozen.get("method", ""))

        planned_text_conflicts = ()
        if before is not None and plan_info is not None:
            try:
                evidence = validate_evidence(before, record)
            except (KeyError, TypeError, ValueError) as exc:
                conflicts.append(dict(field="conditions", reason="条件凭证结构或关联无法核对：" + str(exc)))
                action = "none"
            else:
                state = evidence["mode"]
                action = "correction"
                confirmed = evidence["values"]
                if state == "as_planned":
                    planned_text_conflicts = planned_conflicts(record, frozen)
                    for label in planned_text_conflicts:
                        conflicts.append(dict(field=_PARTS[label], reason=label+"与已确认按计划执行不协调。"))
                else:
                    # Match existing comparison policy: a known written ELN
                    # method may agree with the attested method or still be
                    # unchanged planned prose. A third version needs review.
                    value = confirmed.get("protocol")
                    noted = legacy.get("protocol")
                    if value and known(noted) and _plain(noted) not in {
                            _plain(value), _plain(frozen.get("method"))}:
                        conflicts.append(dict(field="protocol", reason="旧登记方法既不是冻结计划，也不是已签记的实际方法；请核对。"))
                    warnings = _legacy_warnings(legacy, confirmed, frozen)

        missing = _confirmed_fields(state, confirmed, frozen, planned_text_conflicts)
        if conflicts:
            state = "conflict"
            confirmed = {}
            missing = list(dict.fromkeys([*(x["field"] for x in conflicts), *missing]))
        need = bool(missing or state not in {"actual", "as_planned"})
        return deepcopy(dict(
            project_id=p["id"], experiment_id=experiment_id, plan_id=plan_id,
            note_id=lineage["note_id"], task_id=lineage["task_id"], entry_id=anchor["entry_id"],
            source_anchor=anchor, state=state, planned=plan_info, legacy=legacy, evidence=evidence,
            confirmed=confirmed, missing_fields=missing, focus_field=missing[0] if missing else "",
            conflicts=conflicts, warnings=warnings, needs_confirmation=need, action=action,
            no_old_values_as_facts=True,
        ))
