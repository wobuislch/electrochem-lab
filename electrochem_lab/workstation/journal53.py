"""Append-only comparison notes. No GUI or file IO. Hashes detect mistakes, not tampering."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
from uuid import uuid4


NOTE_FIELDS = ("observation", "interpretation", "next_step")


def _encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def _digest(item):
    return sha256(_encode({k:v for k,v in item.items() if k != "digest"})).hexdigest()


def _verify_notes(notes):
    if not isinstance(notes, dict) or set(notes) != set(NOTE_FIELDS):
        raise ValueError("比较记录需要分开保存观察、解释和下一步。")
    for value in notes.values():
        if not isinstance(value, str) or len(value) > 16000 or "\x00" in value:
            raise ValueError("单项备注限制为 16,000 个字符，且不能含 NUL。")


def validate_history(project_id, history):
    """Validate identities and content, not whether these past results remain exportable."""
    from .compare53 import validate_snapshot

    if not isinstance(project_id, str) or not project_id.strip() or not isinstance(history, list):
        raise ValueError("工程或实验比较历史记录格式无效。")
    seen = set()
    for item in history:
        if not isinstance(item, dict) or set(item) != {
            "entry_id", "project_id", "recorded_at", "snapshot", "notes", "digest"
        }:
            raise ValueError("实验比较记录格式不完整。")
        entry_id = item["entry_id"]
        if not isinstance(entry_id, str) or not entry_id or entry_id in seen:
            raise ValueError("实验比较记录 ID 缺失或重复。")
        seen.add(entry_id)
        if (not isinstance(item["recorded_at"], str)
                or datetime.fromisoformat(item["recorded_at"]).tzinfo is None):
            raise ValueError("实验比较记录没有有效的时间或时区。")
        if item["project_id"] != project_id or not isinstance(item["snapshot"], dict) or (
                item["snapshot"].get("project_id") != project_id):
            raise ValueError("不能借用另一个工程的实验比较记录。")
        if _digest(item) != item["digest"]:
            raise ValueError("比较记录摘要不符。")
        _verify_notes(item["notes"])
        validate_snapshot(item["snapshot"])


def append_entry(service, history, snapshot, notes):
    """Return a new validated sequence. The caller publishes only on transaction success."""
    from .compare53 import require_publishable

    _verify_notes(notes)
    require_publishable(service, snapshot)
    # Force a portable JSON value and detach any mutable links to dialog or live service state.
    item = json.loads(_encode({
        "project_id": service.project_id, "entry_id": uuid4().hex,
        "recorded_at": datetime.now(timezone.utc).isoformat(), "snapshot": snapshot, "notes": notes,
    }))
    item["digest"] = _digest(item)
    updated = [*deepcopy(history), item]
    validate_history(service.project_id, updated)
    return updated

