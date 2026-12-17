"""Explicit, registered CSV of an exact saved V2 comparison. Local output only."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4

from ..desktop import project as core
from .compare53 import comparison_status, require_publishable
from .compare_adapter53 import CompareSource
from .compare_output53 import _csv, report_tables
from .lab_trace import _ordinary, guard_output
from .raw_export import _publish_new
from .source_anchor55 import _selected_entry
from .source_copy5_11_3 import _protect_source_locations


_ID = re.compile(r"[0-9a-f]{32}")
_SHA = re.compile(r"[0-9a-f]{64}")
_FIELDS = frozenset({
    "id", "project_id", "entry_id", "entry_digest", "snapshot_id", "snapshot_digest",
    "format", "sha256", "size_bytes", "exported_at", "digest"
})
_BINDING = ("id", "project_id", "entry_id", "entry_digest", "snapshot_id", "snapshot_digest")
_EVENT = "登记比较 CSV 导出回执"


def _matches(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _digest(value):
    return sha256(core._dump(value)).hexdigest()


def _ledger(p):
    extra = p.get("extra512")
    if (not isinstance(extra, dict) or set(extra) != {"comparison_csv_receipts"}
            or not isinstance(extra["comparison_csv_receipts"], list)):
        raise ValueError("比较 CSV 回执登记版本未知或结构损坏。")
    return extra["comparison_csv_receipts"]


def _entry(p, entry_id, snapshot_digest):
    if not _matches(entry_id, _ID) or not _matches(snapshot_digest, _SHA):
        raise ValueError("请选择一份确切的已保存比较记录。")
    row = _selected_entry(p, entry_id)
    snap = row["snapshot"]
    if (snap["schema"] != "ecl.compare.2" or snap["digest"] != snapshot_digest
            or snap["publishable"] is not True or snap["eligibility"] != "publishable"):
        raise ValueError("需要与所选已保存条目完全一致且原先合规的 V2 比较。")
    return row


def _binding(p, row, receipt_id):
    return dict(id=receipt_id, project_id=p["id"], entry_id=row["entry_id"],
                entry_digest=row["digest"], snapshot_id=row["snapshot"]["id"],
                snapshot_digest=row["snapshot"]["digest"])


def _token(service, row, receipt_id):
    fields = dict(**_binding(service.project, row, receipt_id),
                  window=service.draft_path.name, generation=service.generation)
    return {**fields, "seal": _digest(fields)}


def prepare_csv_receipt(service, entry_id, snapshot_digest):
    """Create a volatile preview; no target file, archive verification or project write."""
    with service._lock:
        _ledger(service.project)
        row = _entry(service.project, entry_id, snapshot_digest)
        state = comparison_status(CompareSource(service), row["snapshot"])
        if state.get("publishable") is not True:
            raise ValueError("该已存比较当前不能导出： " + "；".join(state["warnings"]))
        return _token(service, row, uuid4().hex)


def _confirm(service, proposal):
    if (not isinstance(proposal, dict) or not _matches(proposal.get("id"), _ID)
            or "entry_id" not in proposal or "snapshot_digest" not in proposal):
        raise ValueError("需要本窗口的确切比较导出预览。")
    row = _entry(service.project, proposal["entry_id"], proposal["snapshot_digest"])
    if (proposal != _token(service, row, proposal["id"])
            or proposal["id"] in getattr(service, "_published_csv_receipt_ids", ())
            or any(r["id"] == proposal["id"] for r in _ledger(service.project))):
        raise ValueError("导出预览已过期、内容改变、已用过或来自其它工程窗口。")
    return row


def _target(service, name):
    if (not isinstance(name, (str, os.PathLike)) or not isinstance(os.fspath(name), str)
            or not os.fspath(name).strip()):
        raise ValueError("请选择一个新的本机 CSV 文件。")
    p = _ordinary(name, output=True)
    if p.suffix.lower() != ".csv":
        raise ValueError("此回执入口只支持 CSV；普通导出可另选其它格式。")
    guard_output(service.project, p)
    _protect_source_locations(service, p)
    return p


def _audit_fields(receipt):
    return dict(csv_receipt_id=receipt["id"], csv_receipt_digest=receipt["digest"])


def _make_receipt(proposal, sha, size, stamp):
    body = {key: proposal[key] for key in _BINDING}
    body.update(format="csv", sha256=sha, size_bytes=size, exported_at=stamp)
    return {**body, "digest": _digest(body)}


def _utc(value):
    return (isinstance(value, str)
            and datetime.fromisoformat(value).utcoffset() == timedelta(0))


def validate_receipts(p):
    """Validate only stored evidence. Never inspect historical external CSV files."""
    try:
        seen = {}
        cache = {}
        for receipt in _ledger(p):
            if (not isinstance(receipt, dict) or set(receipt) != _FIELDS
                    or not _matches(receipt["id"], _ID) or receipt["id"] in seen
                    or receipt["project_id"] != p["id"] or receipt["format"] != "csv"
                    or not _matches(receipt["sha256"], _SHA) or type(receipt["size_bytes"]) is not int
                    or receipt["size_bytes"] <= 0 or not _utc(receipt["exported_at"])
                    or receipt["digest"] != _digest({k: v for k, v in receipt.items() if k != "digest"})):
                raise ValueError("比较 CSV 回执身份、字节摘要或时间无效。")
            key = (receipt["entry_id"], receipt["snapshot_digest"])
            if key not in cache:
                cache[key] = _entry(p, *key)
            if {k:receipt[k] for k in _BINDING} != _binding(p, cache[key], receipt["id"]):
                raise ValueError("CSV 回执与所选保存比较条目或冻结快照不一致。")
            seen[receipt["id"]] = _audit_fields(receipt)
        matched = set()
        for log in p["history"]:
            if log.get("event") != _EVENT:
                continue
            rid = log.get("csv_receipt_id")
            if (rid in matched or rid not in seen or not _utc(log.get("at"))
                    or {k:v for k,v in log.items() if k not in ("event","at")} != seen[rid]):
                raise ValueError("CSV 回执的独立登记记录缺失或不一致。")
            matched.add(rid)
        if matched != seen.keys():
            raise ValueError("CSV 回执缺少对应的独立登记记录。")
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        raise ValueError("比较 CSV 回执或关联记录损坏。") from exc


def receipts_for(p, entry_id):
    """Read detached frozen receipts of an exact saved entry; no live eligibility requirement."""
    _selected_entry(p, entry_id)
    validate_receipts(p)
    return deepcopy([r for r in _ledger(p) if r["entry_id"] == entry_id])


def write_csv_receipt(service, proposal, target):
    """Write an exclusive local CSV, then separately append its in-memory receipt."""
    proposal = deepcopy(proposal)
    with service._lock:
        row = _confirm(service, proposal)
        path = _target(service, target)
        snapshot, notes = deepcopy(row["snapshot"]), deepcopy(row["notes"])
        status = require_publishable(CompareSource(service), snapshot)
    stamp = datetime.now(timezone.utc).isoformat()
    tables = report_tables(snapshot, notes, status, stamp)
    # The CSV cannot contain its own digest. It carries the identifiers and
    # frozen saved-entry/snapshot digests; the ledger carries the bytes' digest.
    encoded = json.dumps({k:proposal[k] for k in _BINDING},ensure_ascii=False,
                         sort_keys=True,separators=(",",":"))
    tables["比较导出回执"] = [("字段","内容"),("export_receipt_v1",encoded)]
    data = _csv(tables)
    receipt = _make_receipt(proposal, sha256(data).hexdigest(), len(data), stamp)
    temp = None
    try:
        with NamedTemporaryFile(mode="wb", dir=path.parent, prefix=".ecl-compare-receipt-",
                                suffix=".part", delete=False) as f:
            temp = Path(f.name)
            if f.write(data) != len(data):
                raise OSError("CSV 暂存未完整写入。")
            f.flush()
            os.fsync(f.fileno())
        with temp.open("rb") as f:
            if (os.fstat(f.fileno()).st_size != receipt["size_bytes"]
                    or hashlib.file_digest(f, "sha256").hexdigest() != receipt["sha256"]):
                raise OSError("CSV 暂存字节摘要未通过核验，未写入目标。")
        with service._lock:
            _confirm(service, proposal)
            _target(service, path)
            require_publishable(CompareSource(service), snapshot)
            p = service.project
            old, old_history = p["extra512"], p["history"]
            next_ledger = {"comparison_csv_receipts": [*_ledger(p), receipt]}
            fields = _audit_fields(receipt)
            staged = dict(p, extra512=next_ledger, history=[*old_history,dict(
                event=_EVENT, at=stamp, **fields)])
            validate_receipts(staged)

            # Publication remains distinct from receipt append and formal Save.
            # A competition for the same name cannot be mistaken for our file.
            used = getattr(service, "_published_csv_receipt_ids", None)
            if used is None:
                used = service._published_csv_receipt_ids = set()
            _publish_new(temp, path)
            # Consume the intent even if the ledger append fails. A user can
            # explicitly prepare again, but its new physical file needs a new ID.
            used.add(proposal["id"])
            counters = service.generation, service.dirty
            try:
                p["extra512"] = next_ledger
                p["history"] = list(old_history)
                service._change(_EVENT, **fields)
                validate_receipts(p)
            except BaseException as exc:
                p["extra512"], p["history"] = old, old_history
                service.generation, service.dirty = counters
                if not isinstance(exc, Exception):
                    raise
                return dict(status="exported_unregistered", receipt=None, filename=path.name,
                            project_saved=False, sha256=receipt["sha256"], size_bytes=receipt["size_bytes"],
                            error="CSV 已写入新文件，但工程回执未登记。" + str(exc))
        return dict(status="registered", receipt=deepcopy(receipt), filename=path.name,
                    project_saved=False, error="")
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
