"""Local-only resume marker compare-and-swap. Never lock, write or reopen a scientific source path.

The legacy .json remains readable. Its independent .rev nonce is rotated *before*
publishing/unlinking a marker. A process crash between them can cause a harmless
extra reload, never a blind overwrite. Even absent -> pinned -> absent and two
identical pins have different versions. Both files live in this candidate's prefs.
"""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile
from uuid import uuid4

from ..desktop import project
from . import drafts


UNSPECIFIED = object()
RELOAD = "本机续做位置已由其他窗口更新，未清除或覆盖。请刷新主页或重新打开工程后再指定。"
REOPEN = "同路径的正式工程已改变，未清除或覆盖本机位置。请重新打开该工程。"


def slot(service):
    if service.path is None or not service.project._origin:
        raise ValueError("未保存的工程或恢复草稿没有正式路径；请先另存工程。")
    path = Path(service.path).resolve()
    if path != Path(service.project._origin[0]).resolve():
        raise ValueError("当前工程没有一致的正式文件来路。")
    key = sha256(os.path.normcase(str(path)).encode("utf-8")).hexdigest()
    return key, service.state_dir / "resume-520" / (key + ".json")


def _check_links(*paths):
    for path in paths:
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("本机标记目录或文件不可为链接。")


@contextmanager
def _guard(path):
    rev = path.with_suffix(".rev")
    _check_links(path.parent.parent, path.parent, path, rev)
    # drafts._lock uses a crash-released Windows named kernel object, or flock.
    # Scope it to the whole preferences path, not just the original document path.
    key = sha256(os.path.normcase(str(path.resolve())).encode("utf-8")).hexdigest()
    try:
        release = drafts._lock(path.parent / ("bookmark-" + key))
    except drafts.InUse as exc:
        raise ValueError(RELOAD) from exc
    try:
        _check_links(path.parent.parent, path.parent, path, rev)
        yield
    finally:
        release()


def _read(path, limit):
    try:
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
    except FileNotFoundError:
        return None
    if len(data) > limit:
        raise ValueError("本机位置记录超过大小限制，未覆盖。")
    return data


def _snapshot(path):
    rev = _read(path.with_suffix(".rev"), 32)
    if rev is not None and (len(rev) != 32 or any(c not in b"0123456789abcdef" for c in rev)):
        raise ValueError("本机位置版本不可核实，未覆盖。")
    raw = _read(path, 2048)
    # Include raw content for older writers or manually edited prefs.
    # The outward-facing revision is opaque: no preference path or project records.
    payload = b"\0".join((os.fsencode(os.path.normcase(str(path.resolve()))), rev or b"legacy",
                            b"absent" if raw is None else sha256(raw).digest()))
    return sha256(payload).hexdigest(), raw


def _atomic(path, data):
    temp = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".position-", delete=False) as stream:
            temp = stream.name
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None:
            Path(temp).unlink(missing_ok=True)


def observe_on_open(service):
    """Capture the window's version (including absence) on formal open / first save.

    Opening a scientific project must still succeed with inaccessible preferences.
    No write recovers authority unless this observation or an explicit refresh succeeds.
    """
    service._resume_observed = service._resume_opened_slot = None
    if service.path is None or not service.project._origin:
        return
    try:
        _, path = slot(service)
        service._resume_opened_slot = path
        with _guard(path):
            service._resume_observed, _ = _snapshot(path)
    except (OSError, ValueError):
        return


def _formal_bytes(service):
    # Use the actual bytes, not a timestamp, cached plan ID, or file name.
    target = service.project._origin[0]
    if (target.is_symlink() or not target.is_file()
            or target.stat().st_size > project.MAX_PROJECT_BYTES
            or not project._matches(target, service.project._origin)):
        raise ValueError(REOPEN)


def read_current(service, path):
    """Explicit refresh is allowed to adopt a newer local version, not a different formal file."""
    with _guard(path):
        _formal_bytes(service)
        token, raw = _snapshot(path)
        service._resume_observed = token
        return token, raw


def change(service, path, body, expected=UNSPECIFIED):
    with _guard(path):
        _formal_bytes(service)
        token, raw = _snapshot(path)
        if token != service._resume_observed or (expected is not UNSPECIFIED and expected != token):
            raise ValueError(RELOAD)
        if body is None and raw is None:
            return
        data = None if body is None else json.dumps(body, sort_keys=True, ensure_ascii=True).encode("ascii")
        path.parent.mkdir(parents=True, exist_ok=True)
        _atomic(path.with_suffix(".rev"), uuid4().hex.encode("ascii"))
        if data is None:
            path.unlink()
        else:
            _atomic(path, data)
        service._resume_observed, _ = _snapshot(path)
