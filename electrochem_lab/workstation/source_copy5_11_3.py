"""Recover an exact archived source selected from a saved comparison observation."""

from hashlib import sha256
import hashlib
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
from tempfile import NamedTemporaryFile

from ..desktop import project as core
from .compare_output53 import ordered_pair
from .lab_trace import _ordinary, guard_output
from .raw_export import _publish_new
from .source_anchor55 import _selected_entry

_DIGEST = re.compile(r"[0-9a-f]{64}")
_ID = re.compile(r"[0-9a-f]{32}")
_SUFFIX = frozenset((".csv", ".txt"))


def _matches(value, expression):
    return isinstance(value, str) and expression.fullmatch(value) is not None


def _seal(value):
    return {**value, "seal": sha256(core._dump(value)).hexdigest()}


def _basename(value):
    if not isinstance(value, str) or not value.strip() or value.endswith((" ", ".")):
        return "", None
    path = PureWindowsPath(value)
    reserved = getattr(ntpath, "isreserved", lambda _: path.is_reserved())
    if path.name != value or path.drive or path.root or reserved(value) or ":" in value or "\x00" in value:
        return "", None
    suffix = path.suffix.lower()
    return value, suffix if suffix in _SUFFIX else None


def _frozen_selected(p, entry_id, snapshot_digest, side, point_index):
    if (side not in ("A", "B") or type(point_index) is not int or point_index < 0
            or not _matches(entry_id, _ID) or not _matches(snapshot_digest, _DIGEST)):
        raise ValueError("请选择已保存比较的一条确切 A 或 B 观测行。")
    entry = _selected_entry(p, entry_id)
    snap = entry["snapshot"]
    if snap["schema"] != "ecl.compare.2" or snap["digest"] != snapshot_digest:
        raise ValueError("仅从当前工程中这条确切的 V2 保存快照取回原档，不能沿用已改变的比较。")
    a, b = ordered_pair(snap)
    group = a if side == "A" else b
    if point_index >= len(group["points"]):
        raise ValueError("所选观测不在原来保存的 A/B 点中。")
    ids = group["points"][point_index]["dataset_ids"]
    if not ids or len(set(ids)) != len(ids) or not all(_matches(did, _ID) for did in ids):
        raise ValueError("所选观测没有不重复的确切曲线编号。")
    sources = []
    for did in ids:
        rows = [s for s in group["sources"] if s["dataset_id"] == did]
        if len(rows) != 1:
            raise ValueError("该观测的某条曲线没有唯一冻结来源，不按名称猜测。")
        sources.append(rows[0])
    return entry, sources


def _live_dataset(p, did):
    found = [row for row in p["datasets"] if row["id"] == did]
    return found[0] if len(found) == 1 else None


def _token(service, entry, side, point_index, source):
    frozen_sha, trace = source.get("sha256"), source.get("trace_sha256")
    basename, suffix = _basename(source.get("filename"))
    did = source["dataset_id"]
    row = _live_dataset(service.project, did)
    current = (row or {}).get("source") or {}
    size = current.get("size_bytes")
    size = size if type(size) is int and size > 0 else None
    if not suffix:
        reason = "此冻结来源的本机文件名无效，或不是目前支持的 CSV/TXT。"
    elif not _matches(frozen_sha, _DIGEST) or not _matches(trace, _DIGEST):
        reason = "原比较的曲线内档或映射摘要未登记，不能确认同一份原文件。"
    elif row is None or current.get("kind") != "file" or not current.get("archive_b64") or not size:
        reason = "没有这条曲线的一份可核工程内原档；不按同名文件替代。"
    elif current.get("sha256") != frozen_sha or row.get("trace_sha256") != trace:
        reason = "当前工程内原档或映射的登记摘要与所选冻结来源不一致。"
    else:
        reason = ""
    return _seal(dict(project_id=service.project["id"], window_key=service.draft_path.name,
                      generation=service.generation, entry_id=entry["entry_id"], entry_digest=entry["digest"],
                      snapshot_id=entry["snapshot"]["id"], snapshot_digest=entry["snapshot"]["digest"],
                      side=side, point_index=point_index, dataset_id=did, sha256=frozen_sha,
                      trace_sha256=trace, basename=basename, size_bytes=size, allowed_suffix=suffix,
                      sample=source.get("sample") or "", sample_id=source.get("sample_id") or "",
                      acquisition=source.get("acquisition") or "",
                      acquisition_id=source.get("acquisition_id") or "", available=not reason,
                      reason=reason))


def prepare_sources(service, entry_id, snapshot_digest, side, point_index):
    """Metadata only. Enumerate every exact source of the selected saved observation."""
    with service._lock:
        entry, sources = _frozen_selected(service.project, entry_id, snapshot_digest, side, point_index)
        return [_token(service, entry, side, point_index, src) for src in sources]


def _confirmed_token(service, token):
    if not isinstance(token, dict) or not all(k in token for k in
            ("entry_id", "snapshot_digest", "side", "point_index", "dataset_id")):
        raise ValueError("请明确选择已保存观测的一条原文件来源。")
    choices = prepare_sources(service, token["entry_id"], token["snapshot_digest"],
                              token["side"], token["point_index"])
    chosen = next((r for r in choices if r["dataset_id"] == token["dataset_id"]), None)
    if token != chosen:
        raise ValueError("所选来源预览已过期、内容不一致或来自其它工程窗口，请重新核对。")
    if not chosen["available"]:
        raise ValueError(chosen["reason"])
    return chosen


def _check_bytes(data, checked):
    selected = _live_dataset(data, checked["dataset_id"])
    if selected is None:
        raise ValueError("找不到冻结点的确切曲线；不在其它项目猜配。")
    if core.trace_digest(selected) != checked["trace_sha256"]:
        raise ValueError("工程内当前映射曲线未通过原冻结摘要核验。")
    blob = core.archived_bytes(selected)
    if len(blob) != checked["size_bytes"] or sha256(blob).hexdigest() != checked["sha256"]:
        raise ValueError("工程内原文件的字节长度或 SHA-256 未通过冻结证据核验。")
    return blob


def _normalized(path):
    # Lexical only: resolving symlinks in an old source can dereference a
    # removable disk or mapped network share. Do not stat or open that source.
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def _protect_source_locations(service, target):
    path = service.path
    base = path.parent if path is not None else None
    protected = set()
    def remember(value):
        if not isinstance(value, str) or not value.strip() or "\x00" in value:
            return
        q = Path(value)
        protected.add(_normalized(q))
        if base is not None and not q.is_absolute():
            protected.add(_normalized(base/q))

    for d in service.project["datasets"]:
        for key in ("path", "relative_path"):
            remember((d.get("source") or {}).get(key))
        for record in d.get("history", ()):
            if record.get("action") == "relocate":
                for key in ("previous", "path"):
                    remember(record.get(key))
    for run in service.project["lab52"]["run_links"].values():
        for item in run["inputs"]:
            remember((item.get("source") or {}).get("path"))
    if _normalized(target) in protected:
        raise ValueError("目标是已登记过的原件地址（即使文件已失），请选择另一个新的本机名称。")


def _safe_destination(service, target, checked):
    if (not isinstance(target, (str, os.PathLike)) or not isinstance(os.fspath(target), str)
            or not os.fspath(target).strip()):
        raise ValueError("请选择要写入的新本机文件。")
    path = core._local(target)
    if checked["allowed_suffix"] != path.suffix.lower():
        raise ValueError("另存的文件须保持原 CSV/TXT 扩展名；不会重编码或伪装格式。")
    path = _ordinary(path, output=True)
    guard_output(service.project, path)
    _protect_source_locations(service, path)
    return path


def write_source_copy(service, token, target):
    """Verify/copy exact original bytes, then publish a new local name only."""
    with service._lock:
        checked = _confirmed_token(service, token)
        path = _safe_destination(service, target, checked)
        blob = _check_bytes(service.project, checked)

    temp = None
    try:
        with NamedTemporaryFile(mode="wb", dir=path.parent, prefix=".ecl-source-copy-",
                                suffix=".part", delete=False) as f:
            temp = Path(f.name)
            if f.write(blob) != len(blob):
                raise OSError("没有完整写入原文件的暂存副本。")
            f.flush()
            os.fsync(f.fileno())
        with temp.open("rb") as f:
            if (os.fstat(f.fileno()).st_size != checked["size_bytes"]
                    or hashlib.file_digest(f, "sha256").hexdigest() != checked["sha256"]):
                raise OSError("暂存副本摘要校验失败，未写入目标文件。")
        with service._lock:
            _confirmed_token(service, checked)
            _safe_destination(service, path, checked)
            # Recheck internal data as well as the seals and edit generation
            # before exposing the file. No ordinary external source is opened.
            _check_bytes(service.project, checked)
            _publish_new(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return dict(filename=path.name, bytes=len(blob), sha256=checked["sha256"],
                dataset_id=checked["dataset_id"])
