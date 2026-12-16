"""Read-only Home projection from task-derived plans, never from names."""
from __future__ import annotations

from dataclasses import dataclass

from .continuation_source56 import plan_source_health


_TERMINAL_PLAN = {"已取消", "已完成", "已归档"}
_TERMINAL_EXECUTION = {"已完成", "已归档"}
_REVIEW_PLAN = {"已暂停", "待复核"}
_ORDER = {"needs_source_review": 0, "review_execution": 1, "ready": 2, "started": 3}


@dataclass(frozen=True, slots=True)
class Continuation:
    project_id: str
    plan_id: str
    task_id: str
    note_id: str
    entry_id: str
    title: str
    detail: str
    state: str
    source_state: str
    target_kind: str = "plan"
    experiment_id: str = ""
    related_experiment_ids: tuple[str, ...] = ()

    @property
    def semantic_key(self) -> tuple[str, str, str]:
        return self.project_id, "next_plan56", self.plan_id


def _label(row, fallback):
    return " · ".join(dict.fromkeys(str(x) for x in (row.get("code"), row.get("name")) if x)) or fallback


def _row(service, draft, active, cache):
    project = service.project
    pid = draft["plan_id"]
    anchor = draft["source_anchor"]
    plan = project["lab52"]["plans"].get(pid)
    if not plan or plan.get("status") in _TERMINAL_PLAN:
        return None
    if draft["project_id"] != project["id"] or anchor["project_id"] != project["id"]:
        raise ValueError("续做项的原工程与当前工程不一致。")
    eid = anchor["entry_id"]
    if eid not in cache:
        try:
            cache[eid] = plan_source_health(service, pid, verify=False)
        except (KeyError, TypeError, ValueError) as exc:
            cache[eid] = dict(status="unavailable", can_use_source=False, reasons=[str(exc)])
    health = cache[eid]
    usable = health.get("can_use_source") is True
    all_ids = tuple(row["id"] for row in active)
    ongoing = [row for row in active if row.get("status") == "进行中"]
    current = None

    if active and all(row.get("status") in _TERMINAL_EXECUTION for row in active) and usable:
        # A completed or archived execution is not a missing/unused plan.
        return None
    if not active and plan.get("status") == "已计划":
        label = "尚未启动"
        detail = "已有可回查来源的计划，尚无对应的执行记录。只打开核对不会创建执行、样品或数据。"
        state = "ready"
    elif len(ongoing) == 1 and plan.get("status") not in _REVIEW_PLAN:
        current = ongoing[0]
        label = "查看已有执行"
        state = "started"
        detail = "已有准确的执行记录：" + _label(current, current["id"][-8:]) + "。不会再登记首次执行。"
        facts = project["extra531"]["facts"].get(current["id"]) or {}
        if facts.get("mode") not in {"as_planned", "actual"} or not (facts.get("values") or {}).get("protocol"):
            detail += "实际条件或方法仍需确认；不会采用原计划或旧文本。"
    else:
        label = "先核对计划与执行"
        state = "review_execution"
        detail = (f"有 {len(active)} 条关联执行；请选择准确的记录，不按创建时间或名称猜测。"
                  if active else "计划目前不是「已计划」状态；先核对计划再决定。")
    if not usable:
        label = "原比较待复核"
        state = "needs_source_review"
        reasons = "；".join(str(x) for x in (health.get("reasons") or ()) if x)
        detail += " 原 A/B 比较只保留为来路，不能按旧依据启动新执行。"
        if reasons:
            detail += " " + reasons
    elif state == "ready":
        detail += " 进入核对仅打开计划，须研究者明确确认后才首次登记。"
    kind = "record" if current else "plan"
    return Continuation(project["id"], pid, draft["task_id"], draft["note_id"], eid,
                        label + " · " + _label(plan, pid[-8:]), detail, state,
                        str(health.get("status") or "unavailable"), kind,
                        current["id"] if current else "", all_ids)


def _collect(service, plan_id):
    project = service.project
    notebook = project["lab52"]
    drafts = [r for r in project.get("extra55", {}).get("plan_drafts", ())
              if plan_id is None or r["plan_id"] == plan_id]
    wanted = {r["plan_id"] for r in drafts}
    if len(wanted) != len(drafts):
        raise ValueError("同一后续计划有重复来源，不能猜测待办对象。")
    linked = {pid: [] for pid in wanted}
    for record in project["experiments"]:
        rid = record["id"]
        view = {**record, **notebook["records"].get(rid, {})}
        pid = view.get("plan_id")
        if pid in linked:
            linked[pid].append(view)
    cache = {}
    tasks = [item for d in reversed(drafts)
             if (item := _row(service, d, linked[d["plan_id"]], cache)) is not None]
    # Stable sort retains creation order inside a motivated state group.
    return tuple(sorted(tasks, key=lambda r: _ORDER[r.state]))


def list_continuations(service):
    """Return project-local read-only tasks; metadata only, no raw/archive reads."""
    with service._lock:
        return _collect(service, None)


def resolve_continuation(service, semantic_key):
    """Re-resolve the displayed ID against the current project and dependencies."""
    if not isinstance(semantic_key, (tuple, list)) or len(semantic_key) != 3:
        raise ValueError("续做标识不完整，请刷新。")
    pid, kind, plan_id = semantic_key
    with service._lock:
        if (pid != service.project["id"] or kind != "next_plan56"
                or not isinstance(plan_id, str) or not plan_id):
            raise ValueError("续做项不属于这个工程或不再有效。")
        rows = _collect(service, plan_id)
        if len(rows) != 1 or rows[0].semantic_key != tuple(semantic_key):
            raise ValueError("这条续做项已结束、取消或不再存在，请刷新。")
        return rows[0]
