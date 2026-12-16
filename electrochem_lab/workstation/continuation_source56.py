"""Read the continuation of one explicit 5.5 follow-up plan, without starting it."""
from __future__ import annotations

from copy import deepcopy

from .actual_conditions531 import planned_conflicts, validate_evidence
from .plan_draft55 import _digest as _plan_digest, source_for_plan
from .research_notes55 import resolve_research_task
from .source_anchor55 import source_link_status

_PLAN_FIELDS = (
    "id","name","code","status","purpose","conditions","method","parameters","updated_utc",
)


def _lineage(project, plan_id):
    rows = [line for line in project["extra55"]["plan_drafts"] if line["plan_id"] == plan_id]
    if len(rows) != 1:
        raise ValueError("请选择一条本工程明确由研究待办生成的后续计划，不能按名称猜配。")
    raw = rows[0]
    if (raw["project_id"] != project["id"] or
            raw["digest"] != _plan_digest({k: v for k,v in raw.items() if k != "digest"})):
        raise ValueError("后续计划的回链不完整或无法核验。")
    lineage = source_for_plan(project,plan_id)
    if not lineage:
        raise ValueError("后续计划的原研究问题或待办缺失；不会自动建立替代链接。")
    return lineage


def _actual(record, facts):
    """Expose an attestation, not values merely present in the old ELN fields."""
    if facts is None:
        return "unconfirmed", None
    try:
        facts = validate_evidence(facts, record)
    except ValueError:
        return "review", None
    if facts["mode"] == "as_planned" and planned_conflicts(record,record.get("planned_snapshot") or {}):
        return "review", None
    return facts["mode"], facts


def _executions(project, plan_id):
    records = project["lab52"]["records"]
    facts = project["extra531"]["facts"]
    linked = []
    for row in project["experiments"]:
        rid = row["id"]
        record = {**row, **records.get(rid,{})}
        if record.get("plan_id") != plan_id:
            continue
        state, evidence = _actual(record, facts.get(rid))
        method_confirmed = bool(evidence and evidence["values"].get("protocol"))
        linked.append(dict(
            id=rid, record_id=rid, code=record.get("code",""),name=record.get("name",""),
            status=record.get("status",""),condition_status=state,actual_evidence=evidence,
            has_confirmed_actual=state in {"actual","as_planned"},
            needs_actual_confirmation=state not in {"actual","as_planned"} or not method_confirmed,
            actual_method_confirmed=method_confirmed,
        ))
    # Exact enumeration, not "the latest"; the caller must ask which to continue.
    return linked


def inspect_continuation(service, plan_id, *, verify=False):
    """View an exact plan with current source status and all linked executions.

    Neither this call nor a lightweight eligibility indication creates an
    execution. A deliberate start must check the same plan again with
    verify=True under the mutation lock, and must require the resulting
    verified flag. Internal archive checks never open external originals.
    """
    if not isinstance(plan_id,str) or not plan_id.strip():
        raise ValueError("请选择一条已经保存的后续计划。")
    with service._lock:
        project = service.project
        lineage = _lineage(project,plan_id)
        live = project["lab52"]["plans"][plan_id]
        source = source_link_status(service,lineage["source_anchor"],verify=verify)
        task = resolve_research_task(project,lineage["task_id"])["task"]
        current = {k: live[k] for k in _PLAN_FIELDS if k in live}
        same_method_intent = all(
            live.get(k) == lineage["initial"].get(k) for k in ("method","conditions","parameters")
        )
        # A method name alone cannot attest to the version of changed parameters.
        current["method_version"] = (lineage["method_version"] or None) if same_method_intent else None
        executions = _executions(project,plan_id)
        blockers = []
        reasons = []
        if not source["can_draft"] or verify and not source.get("verified"):
            blockers.append("原 A / B 对照需复核；保留计划与记录，不允许从失效依据启动新执行。")
            reasons.extend(source["reasons"])
        if live.get("status") != "已计划":
            blockers.append("计划当前不处于已计划状态，不能登记首次执行。")
        if executions:
            blockers.append("已有执行记录。请选择准确的已有记录，不再登记首次执行。")
        return deepcopy(dict(
            project_id=project["id"],plan_id=plan_id,generation=service.generation,
            lineage=lineage,source_task={k:task[k] for k in ("id","text")},
            current_plan=current,executions=executions,source_status=source,
            can_start=not blockers,verified=source["verified"],
            blockers=blockers,reasons=list(dict.fromkeys([*blockers,*reasons])),
        ))


def plan_source_health(service, plan_id, *, verify=False):
    """Lightweight readout for a selected Home row; no execution or plan update."""
    if not isinstance(plan_id,str) or not plan_id.strip():
        raise ValueError("请选择一条已经保存的后续计划。")
    with service._lock:
        p = service.project
        lineage = _lineage(p,plan_id)
        report = source_link_status(service,lineage["source_anchor"],verify=verify)
        return dict(project_id=p["id"],plan_id=plan_id,note_id=lineage["note_id"],
                    task_id=lineage["task_id"],comparison_entry_id=lineage["source_anchor"]["entry_id"],
                    status=report["status"],current=report["current"],
                    can_use_source=report["can_draft"],verified=report["verified"],
                    reasons=list(report["reasons"]))

