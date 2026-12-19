"""Read-only view of registered attachments. No filesystem or payload access here."""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from . import attachment_archive517 as a


@dataclass(frozen=True)
class Proof:
    aid: str
    kind: str
    owner: str
    archive_id: str
    digest: str


def proof_from_seal(row):
    return Proof(row["attachment_id"], "record", row["record_id"], row["id"], row["digest"])


def freeze_active(data):
    # Only consumed after full 5.17 validation / actual durable publication.
    return MappingProxyType({aid: proof_from_seal(row) for aid, row in
                             data["extra517"]["attachment_archives"].items()})


@dataclass(frozen=True)
class Row:
    id: str
    short_id: str
    kind: str
    target_id: str
    name: str
    type: str
    added_at: str
    path: str
    original_path: str
    relocation_count: int
    size: int | None
    sha256: str
    status: str
    reason: str
    formal: bool | None
    expected: bool | None
    eligible: bool


@dataclass(frozen=True)
class Handoff:
    token: tuple
    baseline: str
    scope_kind: str
    target_id: str
    rows: tuple
    registered: int
    formal: int | None
    expected: int | None
    added: int | None
    removed: int | None


def _prefixes(keys):
    # Adjacent sorted strings determine the minimal unambiguous prefix.
    keys = sorted(keys)
    result = {}
    for i, key in enumerate(keys):
        n = 8
        for neighbor in keys[max(0, i-1):i] + keys[i+1:i+2]:
            count = 0
            for c, d in zip(key, neighbor):
                if c != d:
                    break
                count += 1
            n = max(n, count + 1)
        result[key] = key[:n]
    return result


def _in_scope(kind, owner, which, target):
    return which == "project" or (kind, owner) == (which, target)


def project(service, kind, target_id):
    """Caller holds the service edit lock. Metadata only, never access history or bytes."""
    p = service.project
    if kind == "project":
        if target_id not in (None, "", p["id"]):
            raise ValueError("当前工程身份已变化，请重新打开附件列表。")
        target_id = p["id"]
    elif kind not in ("record", "batch", "sample") or not isinstance(target_id, str) or not target_id:
        raise ValueError("请选择明确的工程或附件归属。")
    state = service._handoff_origin
    if state == "new" and service._draft_source:
        state = "legacy"
    formal = service._handoff_formal
    working = service._effective_handoff_work()
    metadata = p["lab52"]["attachments"]
    try:
        active = a._archive_map(p)
        invalid_active = False
    except (ValueError, KeyError, TypeError):
        active, invalid_active = {}, True
    # Protect corrupted object maps as well as normal registered rows. Active
    # and formal maps are bounded (<=16). No per-row experiment tree traversal.
    conflicts = set()
    if kind == "record" or active:
        records = {r["id"] for r in p["experiments"]}
    else:
        records = set()
    if ((kind == "record" and target_id not in records) or
            (kind in ("sample", "batch") and target_id not in
             p["lab52"]["samples" if kind == "sample" else "batches"])):
        raise ValueError("当前附件归属不存在，请重新选择。")
    before_bad = set()
    if state == "known":
        expected_pairs = {(v.archive_id, v.digest) for v in formal.values()}
        if (set(formal) != set(service._durable_attachment_targets) or
                expected_pairs != set(service._durable_attachment_archives)):
            # Identity store and 5.17 durable evidence disagree. Fail closed.
            before_bad.update(set(formal) | set(service._durable_attachment_targets))
            if not before_bad or expected_pairs != set(service._durable_attachment_archives):
                before_bad.update(metadata)
    for aid in set(active) | set(working):
        try:
            row, item = active[aid], metadata[aid]
            if not isinstance(row, dict) or set(row) != a._ROW:
                raise ValueError
            a._metadata(row, p["id"])  # hashes ONLY the tiny identity fields, never payload
            if (row["attachment_id"] != aid or not a._matches_anchor(item, row, records)
                    or proof_from_seal(row) != working.get(aid)):
                raise ValueError
        except (KeyError, ValueError, TypeError, AttributeError):
            conflicts.add(aid)
    # A moved/corrupted owner cannot silently disappear from its earlier
    # scope. There may be no current list row there to carry a warning.
    # Mark the affected totals indeterminate instead of falsely reporting 0.
    missing = False
    for source in (working, formal or {}):
        for aid, seal in source.items():
            item = metadata.get(aid)
            if (not isinstance(item, dict) or (item.get("id"), item.get("kind"), item.get("target_id"))
                    != (aid, seal.kind, seal.owner)):
                if _in_scope(seal.kind, seal.owner, kind, target_id):
                    missing = True
    if any(k not in metadata and k not in working and k not in (formal or {}) for k in active):
        missing = True
    ids = [k for k, m in metadata.items()
           if _in_scope(m.get("kind"), m.get("target_id"), kind, target_id)]
    short = _prefixes(ids)
    result = []
    for aid in ids:
        item = metadata[aid]
        before = (aid in formal) if state == "known" else None
        after = (aid in active)
        reason = a._eligibility(item)
        record_kind, owner = item["kind"], item["target_id"]
        if aid in before_bad:
            before = None
        anchor = (formal or {}).get(aid)
        if (anchor is not None and (anchor.aid, anchor.kind, anchor.owner) !=
                (item.get("id"), record_kind, owner)):
            before = None
        if item.get("id") != aid or not a._valid(aid):
            before = after = None
        elif invalid_active or aid in conflicts:
            after = None
        elif anchor is not None and after and working.get(aid) != anchor:
            # The same registration is NOT the same archive identity.
            after = None
        if after is None or (state == "known" and before is None):
            status, reason = "verify", "附件身份或内档元数据不一致，请重新核实。"
        elif state != "known":
            status = ("draft" if state == "recovered" else "save_as") if after else "external"
        elif before and after:
            status = "saved"
        elif before:
            status, reason = "remove", "正式文件仍含旧副本；当前副本已移除，请正式保存。"
        elif after:
            status = "add"
        else:
            status = "external"
        result.append(Row(aid, short[aid], record_kind, owner, item["name"], item["type"], item["added_at"],
                          item["path"], item["original_path"], len(item["relocations"]), item["size"],
                          item["sha256"], status, reason, before, after, not reason))
    prev = (None if state != "known" or missing or any(r.formal is None for r in result) else
            sum(r.formal for r in result))
    now = (None if missing or invalid_active or any(r.expected is None for r in result) else
           sum(r.expected for r in result))
    change_known = prev is not None and now is not None
    return Handoff(service.attachment_handoff_token(), state, kind, target_id, tuple(result), len(result),
                   prev, now, sum(r.status == "add" for r in result) if change_known else None,
                   sum(r.status == "remove" for r in result) if change_known else None)
