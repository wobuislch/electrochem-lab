"""Durable 5.11 comparison ancestry, checked only against frozen project records.

This ledger is not an eligibility flag, never follows the latest fit or correction,
and never reads archives or external files. The explicit save path still owns the
ordinary live authorization and both archive checks before appending a child.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from types import SimpleNamespace

from .compare53 import _PROVENANCE_SCHEMA, _digest, _source_matches
from .compare_adapter53 import CompareSource
from .compare_revision_policy510 import _archived_pair, _confirm_fit_pair, _scope
from .identity_reanalysis59 import _event, _logs, _validate_entries
from .journal53 import validate_history

AUDIT_EVENT = "追加带来路的实验比较"
_FIELDS = frozenset({
    "schema", "project_id", "parent_entry_id", "parent_entry_digest", "parent_snapshot_id",
    "parent_snapshot_digest", "child_entry_id", "child_entry_digest", "child_snapshot_id",
    "child_snapshot_digest", "reanalysis_id", "reanalysis_digest", "correction_id",
    "correction_digest", "replaced_role", "target_x", "x_unit", "y_unit", "at", "digest",
})


def _catalog(data):
    history = data["extra53"]["comparisons"]
    if not isinstance(history, list):
        raise ValueError("无法核对已存比较历史。")
    indexed = {}
    for position, entry in enumerate(history):
        key = entry["entry_id"]
        if key in indexed:
            raise ValueError("已存比较的稳定编号重复。")
        indexed[key] = position, entry
    return indexed


def _receipt(data, receipt_id, cached):
    if receipt_id not in cached:
        matches = [r for r in _logs(data) if r["id"] == receipt_id]
        if len(matches) != 1 or matches[0]["project_id"] != data["id"]:
            raise ValueError("比较来路须链接唯一的同工程已登记重算。")
        item = matches[0]
        # 5.9 validator is historical: verifies actual frozen windows and fits,
        # correction identity and archived configuration, not live conditions.
        _validate_entries(data, [item])
        correction = _event(data, item["correction_id"])
        cached[receipt_id] = item, correction
    return cached[receipt_id]


def _pair(data, entries, parent_id, child_id, reanalysis_id, receipts):
    parent_pos, parent = entries[parent_id]
    child_pos, child = entries[child_id]
    if not parent_pos < child_pos:
        raise ValueError("只允许已有原比较指向一次后续保存；不接受自指、反向时间序或循环谱系。")
    receipt, event = _receipt(data, reanalysis_id, receipts)
    parent, index = _archived_pair(data, parent, receipt, event)
    validate_history(data["id"], [child])
    old, new = parent["snapshot"], child["snapshot"]
    if (new["schema"] != _PROVENANCE_SCHEMA or new["eligibility"] != "publishable"
            or new["publishable"] is not True or not all(r["current"] is True for r in new["series"])
            or new["id"] == old["id"]):
        raise ValueError("新谱系必须指向当时独立确认且可发布的新比较快照，不借旧结果补链。")
    if (any(_digest(old[k]) != _digest(new[k]) for k in ("target_x","x_unit","y_unit"))
            or new["reference_id"] != new["series"][0]["id"]
            or old["reference_id"] != old["series"][0]["id"]):
        raise ValueError("保存的来路必须保留原 A/B 参照方向、目标浓度和两轴单位。")

    other = 1 - index
    before, after = old["series"][other], new["series"][other]
    # Reuse the same single exception as 5.8, but compare two archived rows.
    # This object allows exactly the current-slot badge + its fixed notice;
    # it cannot inspect a current project or authorize anything.
    display_only = CompareSource(SimpleNamespace(comparison_display_independent=True))
    if (before["id"] != after["id"] or _scope(before) != _scope(after)
            or not _source_matches(display_only, before, new["native_records"][other],
                                   old["native_records"][other])):
        raise ValueError("原比较未更正的一侧必须保留原运行、拟合及冻结的完整科学依据。")
    old_raw = old["native_records"][index]
    new_raw = new["native_records"][index]
    if (_scope(new["series"][index]) != (receipt["run_id"],receipt["fit_id"])
            or _scope(new_raw) != (receipt["run_id"],receipt["fit_id"])):
        raise ValueError("替换侧不是这条重算回执的确切新拟合。")
    _confirm_fit_pair(data, receipt, old_raw, new_raw)
    return parent, child, receipt, event, "AB"[index]


def _make(data, pair):
    p, c, receipt, event, role = pair
    old, new = p["snapshot"], c["snapshot"]
    edge = dict(
        schema=1, project_id=data["id"],
        parent_entry_id=p["entry_id"], parent_entry_digest=p["digest"],
        parent_snapshot_id=old["id"], parent_snapshot_digest=old["digest"],
        child_entry_id=c["entry_id"], child_entry_digest=c["digest"],
        child_snapshot_id=new["id"], child_snapshot_digest=new["digest"],
        reanalysis_id=receipt["id"], reanalysis_digest=receipt["digest"],
        correction_id=event["id"], correction_digest=event["digest"],
        replaced_role=role, target_x=old["target_x"], x_unit=old["x_unit"], y_unit=old["y_unit"],
        at=c["recorded_at"],
    )
    return {**edge,"digest":_digest(edge)}


def _ledger(data):
    ext = data.get("extra511")
    if not isinstance(ext,dict) or set(ext) != {"comparison_revisions"} or (
            not isinstance(ext["comparison_revisions"],list)):
        raise ValueError("比较来路登记版本未知或字段缺失。")
    return ext["comparison_revisions"]


def seal_comparison_lineage(project, old_entry_id, child_entry, receipt_id):
    """Describe a freshly staged child. This does not add history or authorize save."""
    try:
        indexed = _catalog(project)
        child_id = child_entry["entry_id"]
        if _digest(indexed[child_id][1]) != _digest(child_entry):
            raise ValueError("新比较不是同一追加事务中准备的确切条目。")
        if any(row["child_entry_id"] == child_id or
               (row["parent_entry_id"],row["reanalysis_id"]) == (old_entry_id,receipt_id)
               for row in _ledger(project)):
            raise ValueError("同一原比较和重算的来路已登记，不能重复保存。")
        pair = _pair(project,indexed,old_entry_id,child_id,receipt_id,{})
        return deepcopy(_make(project,pair))
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        raise ValueError("冻结的原比较、新比较或重算回执不完整，不能登记来路。") from exc



def lineage_audit_fields(edge):
    return dict(comparison_entry_id=edge["child_entry_id"], comparison_id=edge["child_snapshot_id"],
                source_entry_id=edge["parent_entry_id"], lineage_reanalysis_id=edge["reanalysis_id"],
                lineage_digest=edge["digest"])


def _audit_index(data):
    """An independently stored save marker fixes which legitimate parent was chosen."""
    history = data["history"]
    if not isinstance(history, list):
        raise ValueError("比较来路的保存日志结构无效。")
    index = {}
    for row in history:
        if row.get("event") != AUDIT_EVENT:
            continue
        key = row["comparison_entry_id"]
        if not isinstance(key,str) or not key or key in index:
            raise ValueError("同一比较的来路保存日志重复或缺少确切编号。")
        if datetime.fromisoformat(row["at"]).utcoffset() is None:
            raise ValueError("比较来路保存日志缺少确认时区。")
        index[key] = row
    return index

def validate_comparison_lineages(project):
    """Check the evidence as saved, independent of subsequent scientific status."""
    try:
        edges = _ledger(project)
        audit = _audit_index(project)
        if not edges:
            if audit:
                raise ValueError("比较来路的独立保存日志有记录，但对应谱系缺失。")
            return
        entries, receipts = _catalog(project), {}
        children, parent_receipts = set(), set()
        for r in edges:
            if not isinstance(r,dict) or set(r) != _FIELDS:
                raise ValueError("比较来路登记字段不完整或版本不支持。")
            child = r["child_entry_id"]
            pair = r["parent_entry_id"],r["reanalysis_id"]
            if child in children or pair in parent_receipts:
                raise ValueError("重复的新比较来路，或同一原比较与重算被重复登记。")
            children.add(child)
            parent_receipts.add(pair)
            expected = _make(project,_pair(project,entries,pair[0],child,pair[1],receipts))
            if _digest(r) != _digest(expected):
                raise ValueError("比较来路的摘要、参照顺序、目标或冻结对象不一致。")
            marker = audit.get(child)
            fields = lineage_audit_fields(r)
            if not marker or any(_digest(marker.get(k)) != _digest(v) for k,v in fields.items()):
                raise ValueError("比较来路与独立保存日志中的确切旧比较、重算或摘要不一致。")
        if set(audit) != children:
            raise ValueError("比较来路的独立保存日志与登记未一一对应。")
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        raise ValueError("比较来路的冻结对象不完整或无法读取。") from exc
