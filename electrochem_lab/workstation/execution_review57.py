"""Join the evidence for an explicitly selected C execution, never start or edit it."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256

from ..desktop import project as core

from .continuation_source56 import _lineage
from .lab_records import record_view
from .research_notes55 import resolve_research_task
from .source_anchor55 import source_link_status

_ACTIONS = frozenset({"actual", "acquisition", "dataset", "verify", "orig"})
_ACTIVE_OR_RECORDED = frozenset({"进行中", "已完成", "已归档"})
_ACTUAL_FIELDS = {
    "conditions": "实际条件", "parameters": "实际参数", "protocol": "实际方法",
}


def _id(value):
    return isinstance(value, str) and bool(value) and value == value.strip()


def _scope(report, project_id, experiment_id):
    if (not isinstance(report, dict) or report.get("project_id") != project_id
            or report.get("experiment_id") != experiment_id):
        raise ValueError("当前证据与选中的本工程执行记录不一致。")


def _original(service, anchor):
    """A provenance address, not a source of any measured fact of C."""
    try:
        proof = source_link_status(service, anchor, verify=False)
    except (TypeError, KeyError, OSError, ValueError):
        # _lineage has already validated the selected anchor. A failed live
        # health query cannot replace that address or hide the C's own records.
        proof = {"status": "unavailable", "reasons": ["原比较当前状态无法复核。"]}
    status = proof.get("status") or "unavailable"
    return dict(
        entry_id=anchor["entry_id"], snapshot_id=anchor["snapshot_id"], status=status,
        label="原 A/B 比较 · 仅供来路回查",
        readonly=True,
        reason=" ".join(["这是 C 计划的来路，不是本次 C 的实际条件、采集或结果。", *proof.get("reasons", ())]),
    )


def _text_issues(values):
    return [v for v in values or () if isinstance(v, str) and v.strip()]


def _status(record, actual, acquisition):
    blockers = []
    missing = [str(v) for v in actual.get("missing_fields", ())]
    if record.get("status") not in _ACTIVE_OR_RECORDED:
        blockers.append("本执行状态未核、失败或作废；只能回查登记，不标为资料齐备。")
    if (actual.get("state") not in {"actual", "as_planned"}
            or actual.get("needs_confirmation") is not False
            or not isinstance(actual.get("confirmed"), dict)
            or not actual["confirmed"].get("protocol")
            or missing or actual.get("conflicts")):
        labels = "、".join(_ACTUAL_FIELDS.get(v, v) for v in missing)
        blockers.append("本次实际条件或方法未完整确认。" + (" 待核：" + labels if labels else ""))
        for conflict in actual.get("conflicts", ()):
            if isinstance(conflict, dict):
                reason = conflict.get("reason")
                if isinstance(reason, str) and reason:
                    blockers.append(reason)
    acquisition_reasons = _text_issues(acquisition.get("blockers"))
    blockers.extend(acquisition_reasons)
    if not acquisition_reasons and acquisition.get("minimum_ready") is not True:
        blockers.append("本次采集、身份、重复或曲线来路的最低登记资料仍需核对。")
    open_items = sum(
        item.get("minimum_ready") is not True or any(
            row.get("archive_state") != "unverified" or not row.get("trace_sha256")
            for row in item.get("datasets", ())
        ) for item in acquisition.get("items", ())
    )
    if open_items:
        blockers.append(f"还有 {open_items} 条已登记采集的最低资料待核；已齐备的项目仍可单独回查。")
    return list(dict.fromkeys(blockers))


def _actions(service, project, record, actual, acquisition, orig):
    project_id, experiment_id = project["id"], record["id"]
    linked = project["lab52"]["dataset_links"]
    protected = set(acquisition.get("conflicted_dataset_ids", ()))
    actions = {}
    def add(kind, object_id, label, *, stamp=None, **detail):
        if not _id(object_id):
            return
        # Even a C curve with an unchanged stable ID can have its acquisition
        # changed. Old panels must not navigate under that prior implication.
        # The window/generation scope expires after reload or any edit; the
        # local edge seal also fails if it has changed without a generation.
        revision = sha256(core._dump([service.draft_path.name, service.generation,
                                      kind, object_id, stamp])).hexdigest()
        key = (project_id, experiment_id, kind, object_id, revision)
        actions.setdefault(key, dict(kind=kind, object_id=object_id, label=label,
                                     experiment_id=experiment_id, key=list(key), **detail))

    received = actual.get("action")
    if received in {"first_confirmation", "correction"}:
        add("actual", experiment_id, "定位这次实际条件与方法",
            action=received, focus_field=actual.get("focus_field") or "",
            stamp=[received, (actual.get("evidence") or {}).get("evidence_id"), actual.get("missing_fields")])
    add("orig", orig["entry_id"], "只读回查准确的原 A/B 比较",
        stamp=[orig["snapshot_id"], orig["status"]])

    acquisitions = project["lab52"]["acquisitions"]
    for item in acquisition.get("items", ()):
        key = item["acquisition_id"]
        if key not in acquisitions or acquisitions[key].get("experiment_id") != experiment_id:
            # A foreign acq from a dataset-link conflict is a warning, not a
            # usable navigation target for the currently selected C.
            continue
        name = item.get("code") or item.get("name") or key[-8:]
        add("acquisition", key, "查看确切采集 · " + name,
            stamp=[acquisitions[key], item.get("dataset_ids")])

    datasets = {row["id"]: row for row in project["datasets"]}
    supplied = [row for item in acquisition.get("items", ()) for row in item.get("datasets", ())]
    supplied.extend(acquisition.get("unbound_datasets", ()))
    for item in supplied:
        did = item["dataset_id"]
        if did in protected or did not in datasets or datasets[did].get("experiment_id") != experiment_id:
            continue
        link = linked.get(did, {})
        if link and link.get("experiment_id") != experiment_id:
            continue
        aid = link.get("acquisition_id") or ""
        if aid and (aid not in acquisitions or acquisitions[aid].get("experiment_id") != experiment_id):
            continue
        name = item.get("filename") or item.get("name") or did[-8:]
        stamp = [link, item.get("archive_state"), item.get("sha256"), item.get("trace_sha256")]
        add("dataset", did, "查看确切曲线 · " + name, acquisition_id=aid, stamp=stamp)
        if item.get("archive_state") == "unverified" and item.get("sha256"):
            add("verify", did, "仅内部核验所选曲线 · " + name, acquisition_id=aid, stamp=stamp)

    return list(actions.values())


def inspect_execution_review(service, experiment_id):
    """Read existing record, actual evidence and acquisition metadata only.

    This never calls verification, file I/O, analysis, registration or save.
    Its strongest status is minimum recorded information, not approval.
    """
    from .acquisition_evidence57 import inspect_acquisitions
    from .actual_evidence57 import inspect_actual_evidence

    if not _id(experiment_id):
        raise ValueError("请选择本工程已经存在的一次确切后续执行。")
    with service._lock:
        project = service.project
        record = record_view(project, experiment_id)
        plan_id = record.get("plan_id")
        if not _id(plan_id):
            raise ValueError("所选记录没有带研究待办来路的后续计划。")
        draft = _lineage(project, plan_id)
        actual = inspect_actual_evidence(service, experiment_id)
        acquisition = inspect_acquisitions(service, experiment_id)
        _scope(actual, project["id"], experiment_id)
        _scope(acquisition, project["id"], experiment_id)
        if (actual.get("plan_id") != plan_id or actual.get("source_anchor") != draft["source_anchor"]
                or actual.get("entry_id") != draft["source_anchor"]["entry_id"]):
            raise ValueError("本次实际证据与执行的确切后续计划、原比较来路不一致。")

        task = resolve_research_task(project, draft["task_id"])["task"]
        frozen = record.get("planned_snapshot")
        question = (frozen.get("purpose", "") if isinstance(frozen, dict)
                    and frozen.get("id") == plan_id else "")
        orig = _original(service, draft["source_anchor"])
        blockers = _status(record, actual, acquisition)
        minimal = not blockers
        caption = ("最低登记资料齐备 · 仍待单独核验。不是可比较、可发布或统计判断。"
                   if minimal else "本次执行仍有待核资料；不从计划和旧 A/B 补事实。")
        return deepcopy(dict(
            project_id=project["id"], experiment_id=experiment_id, plan_id=plan_id,
            orig_id=orig["entry_id"], orig=orig, record_status=record.get("status", ""),
            source_task={k: task[k] for k in ("id", "text")},
            research_question=question if isinstance(question, str) else "",
            research_question_source="执行起始冻结计划" if question else "未登记冻结研究问题",
            execution={k: record.get(k, "") for k in ("id", "name", "code", "status")},
            status="minimum_ready" if minimal else "needs_registration",
            minimum_ready=minimal, status_message=caption, actual=actual, acquisition=acquisition,
            actions=_actions(service, project, record, actual, acquisition, orig), blockers=blockers,
            warnings=_text_issues(actual.get("warnings")) + _text_issues(acquisition.get("warnings")),
        ))


def resolve_review_action(service, key):
    """Resolve the current exact action, or None. Never fall back to a neighbour."""
    if (not isinstance(key, (tuple, list)) or len(key) != 5
            or not all(_id(v) for v in key) or key[2] not in _ACTIONS):
        return None
    project_id, experiment_id, _, _, _ = key
    with service._lock:
        if project_id != service.project["id"]:
            return None
        try:
            report = inspect_execution_review(service, experiment_id)
        except (TypeError, KeyError, OSError, ValueError):
            return None
        return next((item for item in report["actions"] if tuple(item["key"]) == tuple(key)), None)
