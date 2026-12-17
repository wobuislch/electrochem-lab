"""Read-only correction impact of locally recorded comparison CSV receipts.

The receipt locates a saved comparison, not a physical file. No path lookup,
live scientific recheck, export, recalculation, or historical mutation occurs.
"""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
import re

from ..desktop.project import _dump
from .source_anchor55 import _selected_entry

_RECEIPT_KEYS = frozenset((
    "id", "project_id", "entry_id", "entry_digest", "snapshot_id", "snapshot_digest",
    "format", "sha256", "size_bytes", "exported_at", "digest",
))
_PUBLIC = ("id", "entry_id", "snapshot_id", "sha256", "size_bytes", "exported_at")
_SHA = re.compile(r"[0-9a-f]{64}")
_ID = re.compile(r"[0-9a-f]{32}")


def _datetime(value):
    if not isinstance(value, str):
        raise ValueError("CSV 回执或身份更正缺少有效时间。")
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("CSV 回执或身份更正未登记时区，不能核对顺序。")
    return stamp


def _match_key(item):
    return item.get("id"), item.get("snapshot_id")


def _receipt(row, project_id):
    if (set(row) != _RECEIPT_KEYS or row["project_id"] != project_id
            or row["format"] != "csv" or not _ID.fullmatch(row["id"])
            or not _SHA.fullmatch(row["sha256"]) or type(row["size_bytes"]) is not int
            or row["size_bytes"] <= 0
            or row["digest"] != sha256(_dump({k: v for k, v in row.items() if k != "digest"})).hexdigest()):
        raise ValueError("有关系的 CSV 回执格式、摘要或工程身份不完整。")


def affected_csv_receipts(project, impact, durable_ids, *, event_at=None):
    """Show only durable receipt IDs tied to both exact affected comparison IDs.

    At historical playback, a known export time later than the event is not
    included. This does not attest which records had survived a disk save at
    the instant of the correction, or that an exported file still exists.
    """
    try:
        dates = _datetime(event_at) if event_at is not None else None
        durable = frozenset(durable_ids)
        if any(not isinstance(i, str) or not _ID.fullmatch(i) for i in durable):
            raise ValueError("本工程已保存的 CSV 回执编号不完整。")
        impacts = impact.get("comparisons", ())
        affected = {_match_key(i) for i in impacts}
        if (not durable or not affected):
            return []
        if any(not isinstance(e, str) or not e or not isinstance(s, str) or not s for e, s in affected):
            raise ValueError("影响范围缺少确切的比较及快照编号。")
        ledger = project["extra512"]["comparison_csv_receipts"]
        if not isinstance(ledger, list):
            raise ValueError("无法读取本工程的比较 CSV 回执登记。")

        found, checked, ids = [], {}, set()
        for row in ledger:
            rid = row.get("id")
            if rid not in durable or (row.get("entry_id"), row.get("snapshot_id")) not in affected:
                continue
            _receipt(row, project["id"])
            if rid in ids:
                raise ValueError("本工程存在重复的已保存 CSV 回执编号。")
            ids.add(rid)
            stamp = _datetime(row["exported_at"])
            if dates is not None and stamp > dates:
                continue
            entry_id = row["entry_id"]
            if entry_id not in checked:
                checked[entry_id] = _selected_entry(project, entry_id)
            old = checked[entry_id]
            snap = old["snapshot"]
            if (old["digest"] != row["entry_digest"]
                    or snap["id"] != row["snapshot_id"] or snap["digest"] != row["snapshot_digest"]):
                raise ValueError("相关 CSV 回执与确切的冻结比较记录不一致。")
            found.append((stamp, rid, {k: row[k] for k in _PUBLIC}))
        found.sort(key=lambda item: item[:2])
        return [item[2] for item in found]
    except (AttributeError, KeyError, TypeError, OverflowError) as exc:
        raise ValueError("目前无法核对受影响的已保存 CSV 回执；不能视作没有。") from exc
