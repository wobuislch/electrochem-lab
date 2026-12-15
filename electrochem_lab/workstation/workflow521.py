"""Batch registration for frozen experiment plans. No Qt / no file I/O.

Use UI or preview(ctx, decisions), then commit(live_ctx, proposal) *inside* the
project's local transaction, before publishing additions to the original store.
Pass sample_ids if the store allocates permanent IDs in the transaction. The
caller supplies the prior, unmodified inventory. Nothing guesses identities
from display labels, row positions, acquisition order or filenames.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import hashlib
import json
from typing import Mapping, Sequence
from uuid import uuid4
from unicodedata import normalize


@dataclass(frozen=True)
class MatrixContext:
    project_id: str
    plan_id: str
    plan_version: str
    experiment_id: str
    batch_id: str
    rows: Sequence[dict]        # row_id, planned_code, group, detail, status
    samples: Sequence[dict]     # sample_id, code, batch_id
    history: Sequence[dict] = ()  # entire project's append-only ledger
    batch_label: str = ""
    experiment_label: str = ""
    plan_label: str = ""
    edit_token: str = ""


@dataclass(frozen=True)
class Proposal:
    events: list[dict]
    created: list[dict]
    source_hash: str
    seal: str


def _hash(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                     separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _text(value, field, *, required=True):
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValueError(f"{field}不能为空或缺失。")
    if any(ord(c) < 32 for c in value) or value != value.strip():
        raise ValueError(f"{field}含控制字符或两端空格，请核对。")
    return value


def _scope(c):
    return {k: _text(getattr(c, k), label) for k, label in (
        ("project_id", "项目 ID"), ("plan_id", "计划 ID"),
        ("plan_version", "计划版本"), ("experiment_id", "实验 ID"))}


def is_cancelled(row):
    """The frozen plan is the authority; editing the live plan has no effect."""
    return normalize("NFKC", row.get("status", "")).strip() in {"已取消", "取消"}


def _identity(event):
    return event["plan_id"], event["plan_version"], event["experiment_id"], event["row_id"]


def _index(items, key):
    by_id = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError(f"{key} 对应记录格式不正确。")
        identity = _text(item.get(key), key)
        if identity in by_id:
            raise ValueError(f"{key} 重复，不能确定身份：{identity}")
        by_id[identity] = item
    return by_id


def _view(c):
    """Hash order-independent row/sample views, never payloads or raw data."""
    scope = _scope(c)
    _text(c.batch_id, "实际制备批次")
    rows = _index(c.rows, "row_id")
    samples = _index(c.samples, "sample_id")
    if not rows:
        raise ValueError("未找到可执行的计划行。")
    for item in rows.values():
        if not all(isinstance(item.get(k, ""), str) for k in ("planned_code", "group", "detail", "status")):
            raise ValueError("计划编号、组别、条件摘要和状态需为文字。")
    for item in samples.values():
        if not all(isinstance(item.get(k), str) for k in ("code", "batch_id")):
            raise ValueError("样品编号和所属批次需为文字，待核项请标空。")
    used = set()
    last = {}
    local = {}
    _index(c.history, "event_id")
    for event in c.history:
        for key in (*scope, "row_id", "batch_id"):
            _text(event.get(key), key)
        _text(event.get("reason"), "执行备注", required=False)
        if not isinstance(event.get("planned_code"), str):
            raise ValueError("缺少执行时的计划编号记录。")
        previewed = datetime.fromisoformat(_text(event.get("at"), "登记预览时间"))
        if previewed.utcoffset() is None:
            raise ValueError("登记预览时间缺少时区。")
        if "confirmed_at" in event:
            confirmed = datetime.fromisoformat(_text(event["confirmed_at"], "登记确认时间"))
            if confirmed.utcoffset() is None or confirmed < previewed:
                raise ValueError("登记确认时间缺少时区或早于预览。")
        if event["project_id"] != c.project_id:
            raise ValueError("不允许跨项目复用执行记录。")
        key = _identity(event)
        previous = last.get(key)
        if previous and previous["action"] != "defer":
            raise ValueError("已关联行不能重复执行。")
        if event.get("previous_id") != (previous["event_id"] if previous else ""):
            raise ValueError("暂缓与补做的执行链不连续。")
        if event.get("makeup") is not (previous is not None):
            raise ValueError("补做标记与历史不符。")
        action, sid = event.get("action"), event.get("sample_id")
        if action == "defer":
            if sid != "" or event.get("code") != "" or previous:
                raise ValueError("暂缓不得关联样品或重复登记。")
        elif action in ("new", "link", "replace"):
            _text(event.get("code"), "当时的样品编号", required=action == "new")
            if action == "replace":
                _text(event.get("reason"), "替换原因")
            _text(sid, "已关联样品 ID")
            if sid not in samples or samples[sid].get("batch_id") != event["batch_id"]:
                raise ValueError("已关联样品缺失或制备批次发生变化，请核对。")
            usage = event["experiment_id"], sid
            if usage in used:
                raise ValueError("同一次实验的多个计划行不能登记同一样品。")
            used.add(usage)
        else:
            raise ValueError("无法识别执行状态。")
        last[key] = event
        if all(event[k] == v for k, v in scope.items()):
            local[event["row_id"]] = event
    sample_view = {key: [x.get("code"), x.get("batch_id")] for key, x in samples.items()}
    digest = _hash((scope, c.batch_id, c.batch_label, rows, sample_view, c.history, c.edit_token))
    return rows, samples, used, local, digest


def current(c: MatrixContext) -> dict[str, dict]:
    """Latest outcome per stable row, limited to this experiment and frozen version."""
    return deepcopy(_view(c)[3])


def _proposal(events, created, digest):
    return Proposal(events, created, digest, _hash((events, created, digest)))


def preview(c: MatrixContext, decisions: Sequence[dict]) -> Proposal:
    """Validate the full set. 'replace': give a new code OR an existing sample_id."""
    rows, samples, used, states, digest = _view(c)
    # LabRecords numbers are unique project-wide, not merely within one batch.
    inventory = {normalize("NFKC", s["code"]).strip().casefold() for s in samples.values()}
    by_row = _index(decisions, "row_id")
    events, created = [], []
    now = datetime.now(timezone.utc).isoformat()
    for rid, change in by_row.items():
        if rid not in rows:
            raise ValueError("计划行已变化，需刷新后再登记。")
        row = rows[rid]
        action = change.get("action")
        if action == "skip":
            continue
        planned = row.get("planned_code", "")
        if is_cancelled(row):
            raise ValueError(f"{planned}：冻结的计划行已取消，不能登记。")
        before = states.get(rid)
        if before and (before["action"] != "defer" or action == "defer"):
            raise ValueError(f"{planned}：已经登记，不能重复确认。")
        if action not in ("new", "link", "defer", "replace"):
            raise ValueError("请选择新建、关联、暂缓或替换。")
        reason = _text(change.get("reason", ""), f"{planned} 的替换原因",
                       required=(action == "replace"))
        sid = _text(change.get("sample_id", ""), "已有样品 ID", required=False)
        code = _text(change.get("code", ""), "实际样品编号", required=False)
        if action == "defer":
            if code or sid:
                raise ValueError("暂缓行不能有实际样品。")
        elif action == "link" or (action == "replace" and sid):
            sample = samples.get(sid)
            if not sample or sample.get("batch_id") != c.batch_id:
                raise ValueError(f"{planned}：请选择本制备批次下的已有样品。")
            if code or (c.experiment_id, sid) in used:
                raise ValueError(f"{planned}：已有样品冲突或被重复选中。")
            code = _text(sample.get("code"), "已有样品编号", required=False)
        else:
            if sid or not code:
                raise ValueError(f"{planned}：请核实新建样品编号。")
            normalized = normalize("NFKC", code).strip().casefold()
            if not normalized or normalized in inventory:
                raise ValueError(f"工程内样品编号重复或无效：{code}，请核对批次和编号。")
            inventory.add(normalized)
            sid = uuid4().hex
            created.append(dict(sample_id=sid, code=code, batch_id=c.batch_id,
                                group=row.get("group", "")))
        if sid:
            used.add((c.experiment_id, sid))
        events.append(dict(**_scope(c), row_id=rid, planned_code=planned,
                           event_id=uuid4().hex, at=now, action=action, reason=reason,
                           sample_id=sid, code=code, batch_id=c.batch_id,
                           previous_id=before["event_id"] if before else "",
                           makeup=bool(before)))
    if not events:
        raise ValueError("请选择本次要登记的行和动作。")
    return _proposal(events, created, digest)


def _check(proposal):
    if _hash((proposal.events, proposal.created, proposal.source_hash)) != proposal.seal:
        raise ValueError("预览内容已变动，请重新核对。")


def remap_ids(proposal: Proposal, sample_ids: Mapping[str, str]) -> Proposal:
    """Replace all preallocated sample IDs with the store's confirmed IDs."""
    _check(proposal)
    if set(sample_ids) != set(_index(proposal.created, "sample_id")):
        raise ValueError("新建样品 ID 映射不完整。")
    for sid in sample_ids.values():
        _text(sid, "样品 ID")
    if len(set(sample_ids.values())) != len(sample_ids):
        raise ValueError("新建样品 ID 冲突。")
    def mapped(seq):
        return [dict(s, sample_id=sample_ids.get(s["sample_id"], s["sample_id"])) for s in seq]
    return _proposal(mapped(proposal.events), mapped(proposal.created), proposal.source_hash)


def commit(c: MatrixContext, proposal: Proposal, *,
           sample_ids: Mapping[str, str] | None = None) -> MatrixContext:
    """Return an atomic successor. Reject stale, duplicated or edited previews."""
    _check(proposal)
    rows, _, _, _, digest = _view(c)
    if digest != proposal.source_hash:
        raise ValueError("项目或执行状态已变化，请重新打开核对，未重复登记。")
    if any(e.get("row_id") not in rows or is_cancelled(rows[e["row_id"]])
           for e in proposal.events):
        raise ValueError("冻结的计划行已取消或不在本次登记范围。")
    if sample_ids is not None:
        proposal = remap_ids(proposal, sample_ids)
    result = replace(c, samples=deepcopy([*c.samples, *proposal.created]),
                     history=deepcopy([*c.history, *proposal.events]))
    _view(result)
    return result

