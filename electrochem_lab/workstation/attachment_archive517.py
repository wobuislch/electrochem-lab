"""Explicit, bounded archives of selected record attachments; no external path storage."""
from __future__ import annotations

from base64 import b64decode, b64encode
from datetime import datetime
from hashlib import sha256
from hmac import compare_digest, digest as hmac_digest
from secrets import token_bytes
import re
from uuid import uuid4

from ..desktop import project as core
from ..desktop import state as desktop_state
from . import persistence


MAX_ATTACHMENT_BYTES = 4 << 20
MAX_ARCHIVE_BYTES = 16 << 20
MAX_ARCHIVE_COUNT = 16
ADDED_EVENT = "明确保存实验记录附件的工程内副本"
REMOVED_EVENT = "明确移除实验记录附件的工程内副本"
_SUFFIXES = frozenset((".txt", ".pdf"))
_HEX32 = re.compile(r"[0-9a-f]{32}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_PROOF = ("id", "project_id", "attachment_id", "record_id", "sha256", "size", "suffix", "archived_at")
_ROW = frozenset((*_PROOF, "archive_b64", "digest"))
_MARKER = {k: "attachment_archive_" + k for k in (*_PROOF, "digest")}
_TOKEN_KEYS = frozenset(("intent", "project_id", "window", "document", "generation",
                         "attachment_id", "record_id", "name", "size", "sha256", "suffix",
                         "archive_id", "archive_digest", "seal"))
_INVALID = "实验记录附件内档或其历史核验未通过。"
_STALE = "工程、附件选择或内档状态已变化，请重新选择并核对。"


def _valid(value, *, n=32):
    return isinstance(value, str) and (_HEX32 if n == 32 else _HEX64).fullmatch(value) is not None


def _require(condition, message=_INVALID):
    if not condition:
        raise ValueError(message)


def _archive_map(project):
    ext = project.get("extra517")
    _require(isinstance(ext, dict) and set(ext) == {"attachment_archives"})
    rows = ext["attachment_archives"]
    _require(isinstance(rows, dict) and len(rows) <= MAX_ARCHIVE_COUNT)
    return rows


def _suffix(item):
    return "." + str(item.get("type") or "").lower()


def _archive_digest(row):
    return sha256(core._dump({key: row[key] for key in _PROOF})).hexdigest()


def _marker_fields(row):
    return {name: row[key] for key, name in _MARKER.items()}


def _compact(row):
    return None if row is None else {key: row[key] for key in (*_PROOF, "digest")}


def _utc_stamp(value):
    if not isinstance(value, str) or len(value) > 40 or not value.endswith("+00:00"):
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return False
    return value == parsed.isoformat(timespec="microseconds")


def _metadata(row, project_id):
    _require(_valid(row["id"]) and _valid(row["attachment_id"]) and _valid(row["record_id"])
             and isinstance(project_id, str) and bool(project_id) and row["project_id"] == project_id
             and _valid(row["sha256"], n=64) and _valid(row["digest"], n=64)
             and type(row["size"]) is int and 0 < row["size"] <= MAX_ATTACHMENT_BYTES
             and isinstance(row["suffix"], str) and row["suffix"] in _SUFFIXES
             and _utc_stamp(row["archived_at"]) and _archive_digest(row) == row["digest"])


def _matches_anchor(item, row, records):
    return (isinstance(item, dict) and item.get("id") == row["attachment_id"]
            and item.get("kind") == "record" and item.get("target_id") == row["record_id"]
            and row["record_id"] in records and item.get("size") == row["size"]
            and item.get("sha256") == row["sha256"] and _suffix(item) == row["suffix"])


def _verified_bytes(row):
    from .attachment_copy517 import validate_attachment_bytes

    encoded = row["archive_b64"]
    _require(isinstance(encoded, str) and len(encoded) == 4 * ((row["size"] + 2) // 3))
    try:
        raw = b64decode(encoded, validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError(_INVALID) from exc
    _require(b64encode(raw).decode("ascii") == encoded)
    try:
        return validate_attachment_bytes(raw, suffix=row["suffix"], size=row["size"], sha256=row["sha256"])
    except ValueError as exc:
        raise ValueError(_INVALID) from exc


def validate_attachment_archives(project):
    """Check the exact attachment/record, payload and independent event order, without any IO."""
    try:
        rows = _archive_map(project)
        metadata = project["lab52"]["attachments"]
        records = {e["id"] for e in project["experiments"]}
        total = 0
        for aid, row in rows.items():
            _require(isinstance(row, dict) and set(row) == _ROW and aid == row["attachment_id"])
            _metadata(row, project["id"])
            _require(_matches_anchor(metadata.get(aid), row, records))
            total += row["size"]
            _require(total <= MAX_ARCHIVE_BYTES)
        seen, active = set(), {}
        for event in project["history"]:
            kind = event.get("event")
            if kind not in (ADDED_EVENT, REMOVED_EVENT):
                _require(not any(name in event for name in _MARKER.values()))
                continue
            _require(set(event) == {"event", "at", *_MARKER.values()} and _utc_stamp(event["at"]))
            seal = {key: event[name] for key, name in _MARKER.items()}
            _metadata(seal, project["id"])
            aid, archive_id = seal["attachment_id"], seal["id"]
            if kind == ADDED_EVENT:
                _require(aid not in active and archive_id not in seen)
                seen.add(archive_id)
                active[aid] = seal
            else:
                _require(active.get(aid) == seal)
                del active[aid]
        _require(set(active) == set(rows))
        for aid, row in rows.items():
            _require(active[aid] == _compact(row))
            _verified_bytes(row)
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError(_INVALID) from exc


def _attachment(service, aid):
    row = service.project["lab52"]["attachments"].get(aid) if _valid(aid) else None
    _require(isinstance(row, dict) and row.get("id") == aid, "请选择一条确切、已登记的附件。")
    return row


def _fields(item):
    return dict(attachment_id=item["id"], record_id=item["target_id"], name=item["name"],
                sha256=item["sha256"], size=item["size"], suffix=_suffix(item))


def _eligibility(item):
    if item.get("kind") != "record":
        return "本版本只为实验记录附件建立工程内副本。"
    if not _valid(item.get("target_id")) or not _valid(item.get("sha256"), n=64):
        return "此附件的来源身份或登记摘要不完整。"
    if _suffix(item) not in _SUFFIXES:
        return "本版本只携带小型 UTF-8 TXT 或 PDF 附件。"
    if type(item.get("size")) is not int or not 0 < item["size"] <= MAX_ATTACHMENT_BYTES:
        return "附件必须为非空文件，且不能超过 4 MiB。"
    return ""


def _formally_saved(service, row):
    return row is not None and (row["id"], row["digest"]) in service._durable_attachment_archives


def _pending_removal(service, aid):
    durable = service._durable_attachment_archives
    if not durable:
        return False
    for event in reversed(service.project["history"]):
        if event.get("event") == REMOVED_EVENT and event.get(_MARKER["attachment_id"]) == aid:
            return (event[_MARKER["id"]], event[_MARKER["digest"]]) in durable
    return False


def attachment_archive_state(service, aid):
    """Detached, path-free state; never verifies or opens the external file."""
    with service._lock:
        item = _attachment(service, aid)
        row = _archive_map(service.project).get(aid)
        saved = _formally_saved(service, row)
        pending_removal = row is None and _pending_removal(service, aid)
        reason = _eligibility(item)
        if pending_removal:
            reason = "已移除本次打开的工程内副本；Ctrl+S 后才更新正式文件。"
        return {**_fields(item), "state": "saved" if saved else ("pending" if row else "external_only"),
                "eligible": not reason, "reason": reason, "archive": _compact(row),
                "project_saved": saved, "removal_pending": pending_removal}


def _room(rows, size):
    _require(len(rows) < MAX_ARCHIVE_COUNT and sum(r["size"] for r in rows.values()) + size <= MAX_ARCHIVE_BYTES,
             "工程内附件已达到本版上限（16 份且总计不超过 16 MiB）；不会自动移除旧副本。")


def _pre_add(service, aid):
    item = _attachment(service, aid)
    reason = _eligibility(item)
    _require(not reason, reason)
    rows = _archive_map(service.project)
    _require(aid not in rows, "该附件已有工程内副本，不会重复登记。")
    _require(not _pending_removal(service, aid), "请先保存本次移除；当前正式文件仍含旧副本。")
    _room(rows, item["size"])
    return item


def _scope(service):
    return dict(project_id=service.project["id"], window=service.draft_path.name,
                document=id(service.project), generation=service.generation)


def _sign(service, body):
    secret = getattr(service, "_attachment_archive_token_key", None)
    if secret is None:
        secret = service._attachment_archive_token_key = token_bytes(32)
    return hmac_digest(secret, core._dump(body), "sha256").hex()


def _token(service, intent, item, row=None):
    body = dict(intent=intent, **_scope(service), **_fields(item),
                archive_id=row["id"] if row else None, archive_digest=row["digest"] if row else None)
    return dict(body, seal=_sign(service, body))


def _check_token(service, token, intent):
    expected = _TOKEN_KEYS | {"payload"} if intent == "add" else _TOKEN_KEYS
    _require(isinstance(token, dict) and set(token) == expected and token.get("intent") == intent
             and _valid(token.get("seal"), n=64), _STALE)
    scope = _scope(service)
    _require(all(token[key] == value for key, value in scope.items()), _STALE)
    item = _attachment(service, token["attachment_id"])
    _require(all(token[key] == value for key, value in _fields(item).items()), _STALE)
    row = _archive_map(service.project).get(item["id"])
    _require((token["archive_id"], token["archive_digest"]) ==
             ((row["id"], row["digest"]) if row else (None, None)), _STALE)
    body = {key: token[key] for key in _TOKEN_KEYS if key != "seal"}
    _require(compare_digest(token["seal"], _sign(service, body)), _STALE)
    return item, row


def prepare_attachment_archive(service, aid, source_path):
    """Read the exact manually selected file, not the stored external reference path."""
    from .attachment_copy517 import read_attachment_candidate

    with service._lock:
        token = _token(service, "add", _pre_add(service, aid))
    raw = read_attachment_candidate(source_path, suffix=token["suffix"], size=token["size"], sha256=token["sha256"])
    with service._lock:
        token["payload"] = raw
        _check_token(service, token, "add")
        _pre_add(service, aid)
        return token


def _stage_size(project):
    # Lower bound for the native format (whose saved revision, relative paths
    # and checksum envelope may add bytes). Native save remains authoritative.
    count = 0
    for block in persistence._buffered(project):
        count += len(block)
        _require(count <= core.MAX_PROJECT_BYTES,
                 "加入附件后工程超过 256 MiB 上限，未登记。")


def _change(service, active, event, row):
    project = service.project
    old_ext, old_history = project["extra517"], project["history"]
    old_generation, old_dirty = service.generation, service.dirty
    try:
        project["extra517"], project["history"] = {"attachment_archives": active}, list(old_history)
        service._change(event, **_marker_fields(row))
        validate_attachment_archives(project)
    except BaseException:
        project["extra517"], project["history"] = old_ext, old_history
        service.generation, service.dirty = old_generation, old_dirty
        raise


def confirm_attachment_archive(service, token):
    """Commit only the frozen bytes from the exact preview; do not reread the selected file."""
    from .attachment_copy517 import validate_attachment_bytes

    _require(isinstance(token, dict), _STALE)
    token = dict(token)
    with service._lock:
        item, _ = _check_token(service, token, "add")
        aid = item["id"]
        _pre_add(service, aid)
        shadow = desktop_state.snapshot(service.project)

    raw = validate_attachment_bytes(token["payload"], suffix=token["suffix"],
                                    size=token["size"], sha256=token["sha256"])
    row = dict(id=uuid4().hex, project_id=token["project_id"],
               attachment_id=aid, record_id=token["record_id"], sha256=token["sha256"],
               size=token["size"], suffix=token["suffix"], archived_at=core._now(),
               archive_b64=b64encode(raw).decode("ascii"))
    row["digest"] = _archive_digest(row)
    _archive_map(shadow)[aid] = row
    shadow["history"].append(dict(event=ADDED_EVENT, at=core._now(), **_marker_fields(row)))
    _stage_size(shadow)
    with service._lock:
        _check_token(service, token, "add")
        _pre_add(service, aid)
        updated = dict(_archive_map(service.project), **{aid: row})
        _change(service, updated, ADDED_EVENT, row)
        return attachment_archive_state(service, aid)


def prepare_attachment_recovery(service, aid):
    """Select a single formally saved archive; no destination or external source is read."""
    with service._lock:
        item = _attachment(service, aid)
        row = _archive_map(service.project).get(aid)
        _require(_formally_saved(service, row), "只有已随工程正式保存的此附件副本才能取回。")
        return _token(service, "recover", item, row)


def resolve_attachment_recovery(service, token):
    """Check the same selection is still current and return detached, verified archived bytes."""
    with service._lock:
        item, row = _check_token(service, token, "recover")
        _require(_formally_saved(service, row), "只有已随工程正式保存的此附件副本才能取回。")
        validate_attachment_archives(service.project)
        _require(row["attachment_id"] == item["id"])
        return _compact(row), _verified_bytes(row)


def preview_attachment_archive_removal(service, aid):
    with service._lock:
        item = _attachment(service, aid)
        row = _archive_map(service.project).get(aid)
        _require(row is not None, "选中的附件没有工程内副本。")
        return _token(service, "remove", item, row)


def confirm_attachment_archive_removal(service, token):
    """Drop only this project's active bytes; preserve the external reference and digest history."""
    with service._lock:
        item, row = _check_token(service, token, "remove")
        _require(row is not None, _STALE)
        validate_attachment_archives(service.project)
        updated = dict(_archive_map(service.project))
        del updated[item["id"]]
        _change(service, updated, REMOVED_EVENT, row)
        return attachment_archive_state(service, item["id"])

