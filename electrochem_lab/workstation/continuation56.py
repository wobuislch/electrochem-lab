"""The first deliberate execution of a research-task-derived 5.5 plan."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
import re
from types import SimpleNamespace
from uuid import uuid4

from ..desktop import project as core
from .lab_records import LabRecords

_ID = re.compile(r"[0-9a-f]{32}")
_PROPOSAL = frozenset({"project_id", "plan_id", "draft_id", "task_id", "entry_id",
                      "source_digest", "plan_sha256", "plan", "generation", "window_key",
                      "intent", "token"})
_RECORD = frozenset({"id", "project_id", "plan_id", "experiment_id", "draft_id", "source_digest",
                     "plan_sha256", "created_at", "digest"})


def _sha(value):
    return sha256(core._dump(value)).hexdigest()


def _is_id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _lineage(project, plan_id):
    rows = [r for r in project["extra55"]["plan_drafts"] if r["plan_id"] == plan_id]
    if len(rows) != 1:
        raise ValueError("只支持明确来自研究待验证项的后续计划；不按名称认定来路。")
    return rows[0]


def _context(service, plan_id, *, verify):
    from .continuation_source56 import inspect_continuation

    project = service.project
    if "extra56" not in project or not _is_id(plan_id):
        raise ValueError("请明确选择当前 5.6 工程的后续计划。")
    # Stable record edges, not acquisition groups or display names. An older
    # C may have been started without a 5.6 event; it still counts.
    notebook = project["lab52"]
    if any(row.get("plan_id") == plan_id for row in notebook["records"].values()):
        raise ValueError("该确切计划已有执行记录。请查看现有记录，不再登记首次执行。")
    d = _lineage(project, plan_id)
    plan = notebook["plans"].get(plan_id)
    if not plan or plan.get("status") != "已计划":
        raise ValueError("只有状态为「已计划」的后续计划可以登记首次执行。")

    check = inspect_continuation(service, plan_id, verify=verify)
    if (not check.get("can_start") or verify and check.get("verified") is not True):
        reasons = "；".join(str(x) for x in check.get("blockers", ()) if x)
        raise ValueError("当前不能登记此后续执行。" + (" " + reasons if reasons else ""))
    if (check.get("project_id") != project["id"] or check.get("plan_id") != plan_id
            or check.get("generation") != service.generation
            or not check.get("lineage") or check["lineage"].get("id") != d["id"]
            or check["lineage"].get("source_anchor") != d["source_anchor"]):
        raise ValueError("计划、来源或工程版本已经变化。请重新预览。")
    clean = dict(name=plan["name"], purpose=plan.get("purpose", ""), status="进行中", plan_id=plan_id)
    fields = dict(project_id=project["id"], plan_id=plan_id, draft_id=d["id"], task_id=d["task_id"],
                  entry_id=d["source_anchor"]["entry_id"], source_digest=_sha(d["source_anchor"]),
                  plan_sha256=_sha(plan), plan=deepcopy(plan), generation=service.generation,
                  window_key=service.draft_path.name, intent=clean)
    return {**fields, "token": _sha(fields)}


def preview_continuation(service, plan_id):
    """Return exact planned snapshot and whitelist for this window. No writes."""
    with service._lock:
        return _context(service, plan_id, verify=False)


def start_continuation(service, proposal):
    """Commit one new execution and one audit edge, or publish nothing."""
    with service._lock:
        project = service.project
        if (not isinstance(proposal, dict) or proposal.keys() != _PROPOSAL
                or proposal.get("project_id") != project["id"]):
            raise ValueError("开始预览不完整或属于其他工程，未登记执行。")
        proposal = deepcopy(proposal)
        if (proposal["window_key"] != service.draft_path.name
                or type(proposal["generation"]) is not int
                or proposal["generation"] != service.generation):
            raise ValueError("预览窗口或工程版本已变化。请重新预览，未登记执行。")
        body = {k: v for k, v in proposal.items() if k != "token"}
        if proposal["token"] != _sha(body):
            raise ValueError("开始预览内容已改变，未登记执行。")

        # A current result is necessary but lightweight UI eligibility is not
        # enough. Re-evaluate and verify the intact archived comparison inputs
        # while holding the same lock as the write. No new plans or raw data.
        expected = _context(service, proposal["plan_id"], verify=True)
        if expected != proposal:
            raise ValueError("提交时的计划与来源不同，未登记执行。请重新预览。")

        notebook = {**project["lab52"], "records": dict(project["lab52"]["records"])}
        staged = {**project, "lab52": notebook}
        proxy = SimpleNamespace(project=staged, _lock=service._lock, _change=lambda *a, **kw: None)
        record_id = LabRecords(proxy).save("record", expected["intent"])
        stored = notebook["records"][record_id]
        actual = next(row for row in staged["experiments"] if row["id"] == record_id)
        # The established record writer freezes the full current *plan*. The
        # new execution only has native identity/status, name/purpose.
        if _sha(stored["planned_snapshot"]) != expected["plan_sha256"]:
            raise ValueError("执行快照不是确认时的计划，未登记。")
        row = dict(id=uuid4().hex, project_id=project["id"], plan_id=expected["plan_id"],
                   experiment_id=record_id, draft_id=expected["draft_id"],
                   source_digest=expected["source_digest"], plan_sha256=expected["plan_sha256"],
                   created_at=actual["created_utc"])
        row["digest"] = _sha(row)
        ext = project["extra56"]
        plus = {**ext, "continuations": [*ext["continuations"], row]}
        staged["extra56"] = plus
        validate_continuations(staged)

        publish = dict(lab52=notebook, experiments=staged["experiments"], extra56=plus,
                       history=list(project["history"]))
        original = {key: project[key] for key in publish}
        generation, dirty = service.generation, service.dirty
        try:
            project.update(publish)
            service._change("登记后续计划首次执行（实际待核）", kind="record", object_id=record_id,
                            plan_id=expected["plan_id"], continuation_id=row["id"])
        except BaseException:
            # No partially written record or history if final publication fails.
            project.update(original)
            service.generation, service.dirty = generation, dirty
            raise
        return record_id


def validate_continuations(project):
    """Preserve old lineage, even when past science or the live plan changes."""
    extra = project.get("extra56")
    if not isinstance(extra, dict) or not isinstance(extra.get("continuations"), list):
        raise ValueError("后续执行审计记录结构无效。")
    starts = extra["continuations"]
    if not starts:
        return

    plans = project["lab52"]["plans"]
    records = project["lab52"]["records"]
    bases = {r["id"]: r for r in project["experiments"]}
    drafts = {r["plan_id"]: r for r in project["extra55"]["plan_drafts"]}
    by_plan = {}
    for eid, record in records.items():
        if record.get("plan_id"):
            by_plan.setdefault(record["plan_id"], []).append(eid)

    events, used_plans, used_records = set(), set(), set()
    for event in starts:
        if not isinstance(event, dict) or event.keys() != _RECORD:
            raise ValueError("后续执行审计字段不完整。")
        if (event["project_id"] != project["id"] or any(not _is_id(event[key])
              for key in ("id", "plan_id", "experiment_id", "draft_id"))):
            raise ValueError("后续执行审计没有绑定本工程的稳定标识。")
        pid, eid = event["plan_id"], event["experiment_id"]
        if event["id"] in events or pid in used_plans or eid in used_records:
            raise ValueError("后续计划首次执行的审计关系重复。")
        events.add(event["id"])
        used_plans.add(pid)
        used_records.add(eid)
        if event["digest"] != _sha({key: val for key, val in event.items() if key != "digest"}):
            raise ValueError("后续执行审计摘要无效。")
        if pid not in plans or by_plan.get(pid) != [eid] or eid not in bases:
            raise ValueError("首次后续执行必须指向确切的原计划与唯一执行记录。")
        orig = drafts.get(pid)
        if (not orig or orig["id"] != event["draft_id"]
                or _sha(orig["source_anchor"]) != event["source_digest"]):
            raise ValueError("首次执行的计划来路或原比较摘要不一致。")
        snapshot = records[eid].get("planned_snapshot")
        if (not isinstance(snapshot, dict) or snapshot.get("id") != pid
                or _sha(snapshot) != event["plan_sha256"]):
            raise ValueError("首次执行的冻结计划摘要不一致。")
        try:
            dt = datetime.fromisoformat(event["created_at"])
        except (ValueError, TypeError) as exc:
            raise ValueError("首次执行的登记时间无法解析。") from exc
        if dt.utcoffset() != timedelta(0) or event["created_at"] != bases[eid].get("created_utc"):
            raise ValueError("首次执行的登记时间与实验记录不一致。")
