"""Phase 5.5 research observations and explicit next steps.

This local journal carries a human question and its frozen comparison address.
It never promotes a hypothesis, absence of evidence or manually typed task to
a scientific fact. Only the service transaction may publish returned rows.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
import re
from unicodedata import category
from uuid import uuid4

from ..desktop import project as core

_NOTE_FIELDS = frozenset({
    "id", "project_id", "source_anchor", "observation", "hypotheses", "evidence_gaps",
    "tasks", "author", "created_at", "digest",
})
_EVENT_FIELDS = frozenset({
    "id", "project_id", "note_id", "task_id", "from_revision_id", "state",
    "author", "reason", "created_at", "digest",
})
_TEXT_FIELDS = ("observation", "hypotheses", "evidence_gaps")
_TERMINALS = frozenset({"done", "withdrawn"})
STATES = {"open": "待处理", "done": "已完成", "withdrawn": "不继续", "converted": "已转 C 批草稿"}
_MAX_TASKS = 24
_MAX_TASK_TEXT = 800


def _json_digest(item):
    return sha256(core._dump({k: v for k, v in item.items() if k != "digest"})).hexdigest()


def _safe_text(value, label, length, *, needed=False, multiline=True):
    if not isinstance(value, str) or len(value.strip()) > length:
        raise ValueError(f"{label}须为不超过 {length} 字符的文本。")
    allowed = "\r\n\t" if multiline else ""
    if any(category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} and c not in allowed for c in value):
        raise ValueError(f"{label}包含不可见控制字符。")
    clean = value.strip()
    if needed and not any(c.isalnum() for c in clean):
        raise ValueError(f"请明确填写{label}。")
    return clean


def _id(value, label):
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{32}", value) is None:
        raise ValueError(f"{label}没有使用本机稳定标识。")
    return value


def _utc(v):
    if not isinstance(v, str) or len(v) > 40:
        raise ValueError("科研记录的时间格式无效。")
    try:
        dt = datetime.fromisoformat(v)
    except ValueError as exc:
        raise ValueError("科研记录无法解析创建时间。") from exc
    if dt.utcoffset() != timedelta(0) or dt.isoformat(timespec="microseconds") != v:
        raise ValueError("科研记录没有使用带 UTC 时区的本机时间。")


def _source_valid(project, anchor):
    from .source_anchor55 import validate_source_anchor
    validate_source_anchor(project, anchor)


def _contents(observation, hypotheses, evidence_gaps, tasks):
    labels = ("观察", "备选解释", "证据不足")
    text = {k: _safe_text(v, label, 6000)
            for k, v, label in zip(_TEXT_FIELDS, (observation, hypotheses, evidence_gaps), labels, strict=True)}
    if not isinstance(tasks, (tuple, list)) or len(tasks) > _MAX_TASKS:
        raise ValueError(f"待办必须逐条登记，单条研究记录最多 {_MAX_TASKS} 项。")
    steps = [_safe_text(t, "下一步", _MAX_TASK_TEXT, needed=True, multiline=False) for t in tasks]
    if len(set(steps)) != len(steps):
        raise ValueError("同条记录的待办文字重复，请核实是否为同一项。")
    if not steps and not any(c.isalnum() for v in text.values() for c in v):
        raise ValueError("请至少填写一项观察、备选解释、证据缺口或待办。")
    return text, steps


def build_research_note(project, source_anchor, *, observation="", hypotheses="",
                        evidence_gaps="", tasks=(), author):
    """Prepare a detached record; call only for an actual researcher action."""
    anchor = deepcopy(source_anchor)
    _source_valid(project, anchor)
    body, steps = _contents(observation, hypotheses, evidence_gaps, tasks)
    item = dict(id=uuid4().hex, project_id=project["id"], source_anchor=anchor, **body,
                tasks=[dict(id=uuid4().hex, text=t) for t in steps],
                author=_safe_text(author, "记录人", 80, needed=True, multiline=False),
                created_at=core._now())
    return {**item, "digest": _json_digest(item)}


def _lists(project):
    ext = project.get("extra55")
    names = ("research_notes", "research_task_events", "plan_drafts")
    if not isinstance(ext, dict) or any(not isinstance(ext.get(k), list) for k in names):
        raise ValueError("研究记录、待办历史或 C 批计划转换缺少本机登记。")
    return tuple(ext[k] for k in names)


def _graph(project, *, include_transfers):
    notes, events, drafts = _lists(project)
    by_id = {}
    for row in notes:
        for task in row["tasks"]:
            key = task["id"]
            if key in by_id:
                raise ValueError("待办的内部标识重复。")
            by_id[key] = dict(note=row, task=task, state="open", revision_id=key, plan_id=None)
    for change in events:
        found = by_id.get(change["task_id"])
        if (not found or found["state"] != "open" or change["state"] not in _TERMINALS
                or change["note_id"] != found["note"]["id"]
                or change["from_revision_id"] != found["revision_id"]):
            raise ValueError("待办历史的来源或状态次序不一致。")
        found.update(state=change["state"], revision_id=change["id"])
    if include_transfers:
        for draft in drafts:
            found = by_id.get(draft["task_id"])
            if (not found or found["state"] != "open" or draft["note_id"] != found["note"]["id"]
                    or draft.get("project_id") != project["id"]
                    or draft.get("source_anchor") != found["note"]["source_anchor"]):
                raise ValueError("已关闭任务、重复任务或不同来源不能转成 C 批草稿。")
            found.update(state="converted", revision_id=draft["id"], plan_id=draft["plan_id"])
    return by_id


def resolve_research_task(project, task_id, *, include_transfers=True):
    """Find exact membership/revision. Detached copies are safe for UI use."""
    _id(task_id, "待办")
    value = _graph(project, include_transfers=include_transfers).get(task_id)
    if value is None:
        raise ValueError("这条待办不属于当前工程或不再存在。")
    return deepcopy(value)


def list_research_tasks(project, *, state=None):
    """Newest research entry first; within it retain the author's task order."""
    if state is not None and (not isinstance(state, str) or state not in STATES):
        raise ValueError("待办状态不支持。")
    graph = _graph(project, include_transfers=True)
    notes, _, _ = _lists(project)
    return deepcopy([graph[t["id"]] for n in reversed(notes) for t in n["tasks"]
                     if state is None or graph[t["id"]]["state"] == state])


def build_task_event(project, task_id, state, expected_revision_id, *, author, reason):
    """Close a pending task. Transfer is written only by the C plan transaction."""
    found = resolve_research_task(project, task_id)
    if found["state"] != "open" or expected_revision_id != found["revision_id"]:
        raise ValueError("待办已经改变或不再待处理，请刷新后核对。")
    if not isinstance(state, str) or state not in _TERMINALS:
        raise ValueError("请明确选择「已完成」或「不继续」。不能在这里转 C 或重开旧任务。")
    event = dict(id=uuid4().hex, project_id=project["id"], note_id=found["note"]["id"],
                 task_id=task_id, from_revision_id=expected_revision_id, state=state,
                 author=_safe_text(author, "操作人", 80, needed=True, multiline=False),
                 reason=_safe_text(reason, "关闭说明", 1600, needed=True), created_at=core._now())
    return {**event, "digest": _json_digest(event)}


def validate_research_notes(project):
    """Validate the immutable journal and terminal task/transfer exclusivity."""
    try:
        notes, events, drafts = _lists(project)
        seen, anchors = set(), set()
        for row in notes:
            if not isinstance(row, dict) or row.keys() != _NOTE_FIELDS:
                raise ValueError("研究记录结构不完整。")
            ident = _id(row["id"], "研究记录")
            if ident in seen or row["project_id"] != project["id"] or row["digest"] != _json_digest(row):
                raise ValueError("研究记录的工程、内部标识或摘要不一致。")
            seen.add(ident)
            _utc(row["created_at"])
            person = _safe_text(row["author"], "记录人", 80, needed=True, multiline=False)
            rows = row["tasks"]
            if not isinstance(rows, list) or any(not isinstance(t, dict) or set(t) != {"id", "text"} for t in rows):
                raise ValueError("待办没有明确独立的内容和标识。")
            body, steps = _contents(*(row[name] for name in _TEXT_FIELDS), [t["text"] for t in rows])
            if person != row["author"] or any(row[k] != v for k, v in body.items()):
                raise ValueError("研究记录的文字不是规范形式。")
            for task, text in zip(rows, steps, strict=True):
                tid = _id(task["id"], "待办")
                if tid in seen or task["text"] != text:
                    raise ValueError("待办的内部标识或文字无效。")
                seen.add(tid)
            anchor_key = sha256(core._dump(row["source_anchor"])).hexdigest()
            if anchor_key not in anchors:
                _source_valid(project, row["source_anchor"])
                anchors.add(anchor_key)
        for event in events:
            if not isinstance(event, dict) or event.keys() != _EVENT_FIELDS:
                raise ValueError("待办历史格式不完整。")
            eid = _id(event["id"], "待办历史事件")
            if (eid in seen or event["project_id"] != project["id"]
                    or event["digest"] != _json_digest(event)):
                raise ValueError("待办历史的工程、内部标识或摘要不一致。")
            seen.add(eid)
            _utc(event["created_at"])
            actor = _safe_text(event["author"], "操作人", 80, needed=True, multiline=False)
            reason = _safe_text(event["reason"], "关闭说明", 1600, needed=True)
            if actor != event["author"] or reason != event["reason"]:
                raise ValueError("待办历史的说明字段不是规范形式。")
        for draft in drafts:
            if not isinstance(draft, dict):
                raise ValueError("C 批草稿的转换记录格式不完整。")
            key = _id(draft["id"], "转换记录")
            if key in seen:
                raise ValueError("C 批转换记录的内部标识重复。")
            seen.add(key)
        _graph(project, include_transfers=True)
    except (AttributeError, KeyError, OverflowError, RecursionError, TypeError) as exc:
        raise ValueError("研究记录或待办历史格式无效。") from exc
