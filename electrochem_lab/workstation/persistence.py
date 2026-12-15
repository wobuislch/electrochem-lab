"""Format-preserving, bounded encoder for the preview project's full snapshot.

This is not a new file format. It writes the same canonical JSON used by the
0.4.7 integrity validator, with the same size limit and staged publication.
Every save verifies the original bytes and mapped observations again. The
result does not trust previously cached arrays, or reopen any source path.
"""
from __future__ import annotations

import hashlib
import json
import os
from uuid import uuid4

from ..desktop import project


_BLOCK_ITEMS = 4096
_BLOCK_BYTES = 1 << 20
_INTEGRITY_PREFIX = b'{"_integrity":"'
_INTEGRITY_SLOT = 64
_INTEGRITY_SUFFIX = b'",'


def _parts(value):
    """Byte-for-byte project._dump, with bounded work per large flat array."""
    typ = type(value)
    if typ is dict and all(type(k) is str for k in value):
        yield b'{'
        for i, key in enumerate(sorted(value)):
            if i:
                yield b','
            yield project._dump(key)
            yield b':'
            yield from _parts(value[key])
        yield b'}'
    elif typ in (tuple, list):
        yield b'['
        for off in range(0, len(value), _BLOCK_ITEMS):
            part = value[off:off + _BLOCK_ITEMS]
            if off:
                yield b','
            if all(type(v) not in (dict, list, tuple) for v in part):
                yield project._dump(part)[1:-1]
            else:
                for i, child in enumerate(part):
                    if i:
                        yield b','
                    yield from _parts(child)
        yield b']'
    else:
        yield project._dump(value)


def _buffered(value):
    pending = bytearray()
    for chunk in _parts(value):
        if len(pending) + len(chunk) > _BLOCK_BYTES and pending:
            yield pending
            pending = bytearray()
        if len(chunk) >= _BLOCK_BYTES:
            yield chunk
        else:
            pending += chunk
    if pending:
        yield pending


def _snapshot(data, target, *, draft):
    other = getattr(data, "_origin" if draft else "_draft", None)
    if other and other[0] == target:
        raise ValueError("不能将恢复副本与正式工程写入同一文件。")
    if "_integrity" in data:
        raise ValueError("工程不允许自带内部校验字段")
    # Reuse the full validation contract; no checksum or numeric check omitted.
    project._validate(data)
    snap = dict(data)
    snap["revision"] = data["revision"] + 1
    snap["saved_utc"] = project._now()
    snap["datasets"] = []
    for ds in data["datasets"]:
        item = dict(ds)
        source = dict(ds["source"])
        original = project._local(source["path"])
        if original == target:
            raise ValueError("禁止覆盖原始文件")
        try:
            source["relative_path"] = os.path.relpath(original, target.parent)
        except ValueError:  # different drive; the embedded copy is still authoritative
            source["relative_path"] = None
        item["source"] = source
        snap["datasets"].append(item)
    return snap


def prepare(data, target, *, draft):
    """Fsync a private sibling staging file. Never publish or mutate live state."""
    snap = _snapshot(data, target, draft=draft)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name("." + uuid4().hex + ".ecl-part")
    # Failure to create our staging path must not touch anyone else's file.
    stream = temp.open("x+b")
    try:
        with stream:
            head = _INTEGRITY_PREFIX + b"0" * _INTEGRITY_SLOT + _INTEGRITY_SUFFIX
            stream.write(head)
            raw_size = len(head)
            first = True
            canonical = hashlib.sha256()
            for chunk in _buffered(snap):
                canonical.update(chunk)
                if first:
                    # The envelope replaces the leading canonical open brace.
                    chunk = memoryview(chunk)[1:]
                    first = False
                raw_size += len(chunk)
                if raw_size > project.MAX_PROJECT_BYTES:
                    raise ValueError("工程超过 256 MiB，请拆分后保存")
                stream.write(chunk)
            stream.seek(len(_INTEGRITY_PREFIX))
            stream.write(canonical.hexdigest().encode("ascii"))
            stream.flush()
            os.fsync(stream.fileno())
            stream.seek(0)
            checksum = hashlib.sha256()
            for block in iter(lambda: stream.read(_BLOCK_BYTES), b""):
                checksum.update(block)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return target, temp, checksum.hexdigest(), snap

def _canonical_body(raw):
    """Recognize only the exact legacy-writer checksum envelope; imported
    files with alternate whitespace or encoding still use the legacy loader.
    """
    start = len(_INTEGRITY_PREFIX)
    end = start + _INTEGRITY_SLOT
    prefix_end = end + len(_INTEGRITY_SUFFIX)
    if not (raw.startswith(_INTEGRITY_PREFIX) and raw[end:prefix_end] == _INTEGRITY_SUFFIX):
        return None
    tail_hash = hashlib.sha256(b'{')
    tail_hash.update(memoryview(raw)[prefix_end:])
    if raw[start:end] != tail_hash.hexdigest().encode("ascii"):
        return None
    return raw[start:end].decode("ascii")


def _decode_chunks(text):
    """Parse the top-level envelope and one complete item at a time.

    JSON syntax and value parsing still use the standard strict C decoder,
    never a text search for brackets. The outer canonical writer convention
    has no whitespace between fields. Disk validation still re-encodes and
    checks the document; this reader alone does not authorize recovery.
    """
    decoder = json.JSONDecoder(parse_constant=project._reject_nonfinite)
    result, idx = {}, 1
    while text[idx] != '}':
        key, idx = decoder.raw_decode(text, idx)
        if type(key) is not str or key in result or text[idx] != ':':
            raise ValueError("项目字段无效或重复")
        idx += 1
        if key in {"datasets", "results", "history"} and text[idx] == '[':
            value = []
            idx += 1
            if text[idx] != ']':
                while True:
                    item, idx = decoder.raw_decode(text, idx)
                    value.append(item)
                    if text[idx] == ']':
                        break
                    if text[idx] != ',':
                        raise ValueError("项目列表分隔符无效")
                    idx += 1
            idx += 1
        else:
            value, idx = decoder.raw_decode(text, idx)
        result[key] = value
        if text[idx] == '}':
            break
        if text[idx] != ',' or text[idx + 1] == '}':
            raise ValueError("项目分隔符无效")
        idx += 1
    if idx + 1 != len(text):
        raise ValueError("项目文件尾存在非法内容")
    return result


def load(path, *, draft=False):
    """Same legacy checksum/validation contract with bounded large reads."""
    path = project._local(path)
    with path.open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        if size > project.MAX_PROJECT_BYTES:
            raise ValueError("工程超过 256 MiB，请拆分文件后再导入")
        raw = stream.read(size + 1)
    if len(raw) != size:
        raise ValueError("工程在打开期间发生变化，请重试")
    full_sha = hashlib.sha256(raw).hexdigest()
    digest = _canonical_body(raw)
    if digest is None:
        del raw
        data = project.load_project(path)
        if data._origin != (path, full_sha):  # never switch to a different version silently
            raise ValueError("工程在打开期间发生变化，请重试")
    else:
        try:
            text = raw.decode("utf-8")
            del raw
            values = _decode_chunks(text)
            del text
            if values.pop("_integrity", None) != digest:
                raise ValueError("工程内容校验不一致，请检查备份或恢复文件")
            canonical = hashlib.sha256()
            for chunk in _buffered(values):
                canonical.update(chunk)
            if canonical.hexdigest() != digest:
                raise ValueError("工程内容校验不一致，请检查备份或恢复文件")
            project._validate(values)
        except (UnicodeError, IndexError, RecursionError, TypeError, KeyError, OverflowError) as exc:
            raise ValueError("工程已损坏或格式不支持") from exc
        data = project._Project(values)
        data._origin = (path, full_sha)
    if draft:
        data._draft, data._origin = data._origin, None
    return data
