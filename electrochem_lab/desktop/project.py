"""Portable, local-only ECL project files. No legacy database or project-name dependency."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import binascii
import hashlib
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

SCHEMA = 1
EXTENSION = ".eclab"
MAX_PROJECT_BYTES = 256 * 1024 * 1024
ELN_FIELDS = (
    "purpose", "hypothesis", "date", "number", "group", "control", "analyte", "concentration",
    "concentration_unit", "sample_id", "electrode_id", "batch_id", "preparation", "method",
    "acquisition_id", "order", "instrument", "replicate_type", "replicate_id", "switch_times", "observations",
    "anomalies", "summary", "next_steps", "notes",
)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _name(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("项目名称不能为空")
    return value


class _Project(dict):
    # Process-local optimistic concurrency tokens. Never serialize an absolute
    # path for project ownership or trust one supplied by the JSON document.
    _origin = None
    _draft = None


def new_project(name):
    return _Project({"schema": SCHEMA, "id": uuid4().hex, "name": _name(name), "created_utc": _now(),
            "experiments": [], "groups": [], "datasets": [], "results": [], "history": [],
            "settings": {}, "templates": {}, "workflows": {}, "revision": 0})


def new_experiment(name="", **fields):
    """No file or completed acquisition required. Additional fields stay editable."""
    if "id" in fields:
        raise ValueError("新实验编号由软件生成；实验室编号请填 number")
    return {"id": uuid4().hex, "name": name, "created_utc": _now(), **fields}


def missing_fields(experiment):
    return [key for key in ("analyte", "concentration", "concentration_unit", "batch_id",
                            "electrode_id", "replicate_type") if experiment.get(key) in (None, "")]


def _dump(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False,
                      ensure_ascii=False).encode("utf-8")


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _reject_nonfinite(value):
    raise ValueError(f"项目不允许非有限数值：{value}")


def _local(path):
    p = Path(path)
    if str(p).startswith(("\\\\", "//")) or ":" in str(p)[len(p.drive):]:
        raise ValueError("只支持本机路径")
    return p.absolute()


def trace_digest(dataset):
    """Protect the immutable mapped observations independently of editable names and styling."""
    return _digest(_dump([dataset.get(k) for k in ("x", "y", "x_unit", "y_unit", "mapping")]))


def archived_bytes(dataset):
    source = dataset["source"]
    try:
        archived = base64.b64decode(source["archive_b64"], validate=True)
    except (TypeError, ValueError, KeyError, binascii.Error) as exc:
        raise ValueError("项目原始文件副本损坏或缺失") from exc
    if _digest(archived) != source.get("sha256"):
        raise ValueError("原始文件副本的 SHA-256 校验未通过")
    return archived


def _validate(data):
    if not isinstance(data, dict) or type(data.get("schema")) is not int or data["schema"] != SCHEMA:
        raise ValueError("无法识别的工程版本，不能覆盖")
    _name(data.get("name"))
    if not isinstance(data.get("id"), str) or not data["id"]:
        raise ValueError("工程 ID 缺失")
    for k in ("experiments", "datasets", "groups", "history", "results"):
        if not isinstance(data.get(k), list):
            raise ValueError(f"工程结构不正确：{k}")
    for k in ("settings", "templates", "workflows"):
        if not isinstance(data.get(k), dict):
            raise ValueError(f"工程配置不正确：{k}")
    if type(data.get("revision")) is not int or data["revision"] < 0:
        raise ValueError("工程修订号无效")
    for k in ("results", "history"):
        if not all(isinstance(row, dict) for row in data[k]):
            raise ValueError(f"工程记录无效：{k}")
    seen = set()
    for exp in data["experiments"]:
        if not isinstance(exp, dict) or not isinstance(exp.get("id"), str) or not exp["id"] or exp["id"] in seen:
            raise ValueError("实验 ID 重复或缺失")
        seen.add(exp["id"])
    d_ids = set()
    for ds in data["datasets"]:
        if not isinstance(ds, dict) or not isinstance(ds.get("id"), str) or not ds["id"] or ds["id"] in d_ids:
            raise ValueError("数据 ID 重复或缺失")
        d_ids.add(ds["id"])
        if ds.get("experiment_id") not in (None, "") and ds["experiment_id"] not in seen:
            raise ValueError("数据集引用的实验不存在")
        for col in ("x", "y"):
            if not isinstance(ds.get(col), list) or not ds[col] or any(
                    z is not None and (type(z) not in (float, int) or not math.isfinite(z)) for z in ds[col]):
                raise ValueError("原始数据列需为非空数列，缺失位置以 null 标记")
        if len(ds["x"]) != len(ds["y"]):
            raise ValueError("X、Y 数据列长度不一致")
        src = ds.get("source") or {}
        if src.get("archive_b64") is not None or src.get("kind") == "file":
            archived_bytes(ds)
            if ds.get("trace_sha256") != trace_digest(ds):
                raise ValueError("原始映射数据、单位或列选择已改变，请另行导入并保留旧版本")


def load_project(path):
    """Never dereference an untrusted source path or execute workflows just by opening."""
    p = _local(path)
    if p.stat().st_size > MAX_PROJECT_BYTES:
        raise ValueError("工程超过 256 MiB，请拆分文件后再导入")
    try:
        raw = p.read_bytes()
        origin = (p, _digest(raw))
        data = json.loads(raw, parse_constant=_reject_nonfinite)
        del raw
        if not isinstance(data, dict) or not isinstance(data.get("_integrity"), str):
            raise ValueError("不是有效的 ElectroChem Lab 工程")
        digest = data.pop("_integrity")
        if _digest(_dump(data)) != digest:
            raise ValueError("工程内容校验不一致，请检查备份或恢复文件")
        _validate(data)
    except (UnicodeError, json.JSONDecodeError, RecursionError, TypeError, KeyError, OverflowError) as exc:
        raise ValueError("工程已损坏或格式不支持") from exc
    result = _Project(data)
    result._origin = origin
    return result


@contextmanager
def _publication(target):
    """Serialize cooperating writers only during final verification and publication."""
    lock = target.with_name("." + target.name + ".ecl-lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_WRONLY | os.O_EXCL | getattr(os, "O_TEMPORARY", 0))
    except FileExistsError as exc:
        raise ValueError("另一个窗口正在保存这个文件，请稍后重试或另存为。") from exc
    try:
        yield
    finally:
        os.close(fd)
        if not hasattr(os, "O_TEMPORARY"):
            lock.unlink(missing_ok=True)


def _matches(target, token):
    if not token or target != token[0] or target.is_symlink() or not target.is_file():
        return False
    with target.open("rb") as f:
        current = hashlib.sha256()
        for block in iter(lambda: f.read(1024 * 1024), b""):
            current.update(block)
        return current.hexdigest() == token[1]


def _can_write(data, target, draft):
    if not target.exists() and not target.is_symlink():
        return
    active = getattr(data, "_origin", None)
    token = getattr(data, "_draft", None) if draft else active
    if not _matches(target, token):
        if draft:
            raise ValueError("已有其他恢复副本或其内容已变化；请手动另存为。")
        raise ValueError("同名文件未经本窗口打开或已被其他窗口修改，请另存为新文件。")


def save_project(data, path):
    return _save(data, path, draft=False)


def save_recovery(data, path):
    """Publish an isolated draft, not a revision of the current open project."""
    if not isinstance(data, _Project):
        raise ValueError("请先新建或打开本机工程。")
    return _save(data, path, draft=True)


def load_recovery(path):
    """Mark only a user-approved recovery file as an owned draft."""
    data = load_project(path)
    data._draft, data._origin = data._origin, None
    return data


def clear_recovery(data, path):
    """Clear only this session's own, unchanged draft or an explicitly restored one."""
    p = _local(path)
    if not p.exists():
        return False
    with _publication(p):
        token = getattr(data, "_draft", None)
        if not _matches(p, token):
            return False
        p.unlink()
        data._draft = None
        return True


def _save(data, path, *, draft):
    """Atomic full snapshot. Failure before publish leaves the last good project untouched."""
    prepared = _prepare_save(data, path, draft=draft)
    return _publish_save(data, prepared, draft=draft)


def _prepare_save(data, path, *, draft):
    """Create and fsync a private staging file; does not publish or mutate the live object."""
    target = _local(path)
    other = getattr(data, "_origin" if draft else "_draft", None)
    if other and other[0] == target:
        raise ValueError("不能将恢复副本与正式工程写入同一文件。")
    if target.suffix.lower() not in {".eclab", ".ecl", ".json", ".recovery", ".autosave"}:
        raise ValueError("请选择 .eclab 工程路径")
    if target.is_symlink() or target.is_dir():
        raise ValueError("不能将工程保存到链接或文件夹")
    _validate(data)
    snapshot = dict(data)
    snapshot["revision"] = int(data.get("revision", 0)) + 1
    snapshot["saved_utc"] = _now()
    snapshot["datasets"] = []
    for ds in data["datasets"]:
        item = dict(ds)
        if (ds.get("source") or {}).get("kind") == "file":
            src = dict(ds["source"])
            original = _local(src["path"])
            if original == target:
                raise ValueError("禁止覆盖原始文件")
            try:
                src["relative_path"] = os.path.relpath(original, target.parent)
            except ValueError:  # different Windows drives; embedded copy remains usable
                src["relative_path"] = None
            item["source"] = src
        snapshot["datasets"].append(item)
    if "_integrity" in snapshot:
        raise ValueError("工程不允许自带内部校验字段")
    # Canonical JSON is encoded once, without making a second giant byte string.
    body = _dump(snapshot)
    head = b'{"_integrity":"' + _digest(body).encode("ascii") + b'",'
    tail = memoryview(body)[1:]
    if len(head) + len(tail) > MAX_PROJECT_BYTES:
        raise ValueError("工程超过 256 MiB，请拆分后保存")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name("." + uuid4().hex + ".ecl-part")
    try:
        with temp.open("xb") as stream:
            sha = hashlib.sha256()
            for chunk in (head, tail):
                stream.write(chunk)
                sha.update(chunk)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return target,temp,sha.hexdigest(),snapshot


def _discard_save(prepared):
    if prepared is not None:
        prepared[1].unlink(missing_ok=True)


def _publish_save(data, prepared, *, draft):
    target,temp,digest,snapshot=prepared
    try:
        with _publication(target):
            _can_write(data,target,draft)
            os.replace(temp,target)
    finally:
        _discard_save(prepared)
    if draft:
        data._draft = (target, digest)
        return target
    if isinstance(data, _Project):
        data._origin = (target, digest)
    data["revision"] = snapshot["revision"]
    data["saved_utc"] = snapshot["saved_utc"]
    for current, saved in zip(data["datasets"], snapshot["datasets"]):
        if "source" in saved:
            current["source"] = saved["source"]
    return target


def relocate_source(dataset, path):
    """Explicit user-selected relocation, identical bytes only; no scanning or automatic merge."""
    f = _local(path)
    src = dataset["source"]
    if not f.is_file() or f.stat().st_size != src.get("size_bytes") or _digest(f.read_bytes()) != src.get("sha256"):
        raise ValueError("新位置的内容未通过 SHA-256 校验，请单独导入不同版本")
    dataset["source"] = {**src, "path": str(f), "relative_path": None}
    dataset.setdefault("history", []).append({"action": "relocate", "utc": _now(),
                                              "previous": src["path"], "path": str(f)})
    return dataset
