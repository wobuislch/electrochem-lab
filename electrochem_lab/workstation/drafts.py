"""Crash-released draft leases. Never derive file authority from a project document.

Slots have random names independent of project IDs, filenames, and process IDs.
The small .info file is a hint for humans, never a trusted input to deletion.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import os
import re
from uuid import uuid4

from ..desktop import project

_NAME = re.compile(r"preview511-[0-9a-f]{32}\.recovery")


def fresh(root):
    return root / ("preview511-" + uuid4().hex + ".recovery")


def regular(path):
    return _NAME.fullmatch(path.name) and not path.is_symlink() and path.is_file()


def stamp(path):
    info = path.stat()
    return (info.st_size, info.st_mtime_ns, info.st_ino)


def slots(root, errors=None):
    if not root.is_dir():
        return []
    paths = []
    for path in root.iterdir():
        try:
            if regular(path):
                paths.append(path)
        except OSError:
            if errors is not None:
                errors.append(path.name)
    return paths


class InUse(ValueError):
    pass


def _lock(path):
    """Return a release callback. No PID timeout; process death frees the lock."""
    if os.name == "nt":
        # A named kernel object lives exactly as long as its last handle. We use
        # existence, not thread-affine ownership (Qt tasks can change threads).
        import ctypes as ct
        from ctypes import wintypes as wt
        dll = ct.WinDLL("kernel32", use_last_error=True)
        create = dll.CreateMutexW
        create.argtypes, create.restype = [ct.c_void_p, wt.BOOL, wt.LPCWSTR], wt.HANDLE
        close = dll.CloseHandle
        close.argtypes, close.restype = [wt.HANDLE], wt.BOOL
        ct.set_last_error(0)
        handle = create(None, False, "Global\\ElectroChemLab." + path.name)
        error = ct.get_last_error()
        if not handle:
            raise ct.WinError(error)
        if error == 183:  # ERROR_ALREADY_EXISTS
            close(handle)
            raise InUse("该草稿正在其他窗口使用。")
        return lambda: close(handle)

    import fcntl
    # Do not unlink: replacing the lock inode could allow a second owner.
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path.with_suffix(".lease"), os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        os.close(fd)
        raise InUse("该草稿正在其他窗口使用。") from exc
    except BaseException:
        os.close(fd)
        raise
    return lambda: os.close(fd)


class Lease:
    """An active writer or one approved recovery reader; never two at once."""
    _release = None

    def __init__(self, path):
        if not _NAME.fullmatch(path.name):
            raise ValueError("仅允许认领本版会话草稿。")
        self.path = path
        self.observed, self.hint = None, {}
        self._release = _lock(path)

    def close(self):
        release, self._release = self._release, None
        if release:
            release()

    __del__ = close

    def bind(self, observed, data):
        """Remember the exact approved version, not the name of a project."""
        self.observed = observed
        self.hint = _read_hint(self.path, observed)
        key = _key(data)
        if self.hint.get("project") != key:
            self.hint = dict(title=_label(data["name"]), source="未核实", project=key)

    def describe(self, data, source, parent):
        """Only a claimed recovery creates a parent; opening an unrelated project never does."""
        self.observed = stamp(self.path)
        self.hint = dict(title=_label(data["name"]), project=_key(data),
                         source=_label(source or "未另存的新工程", 300))
        if parent:
            self.hint.update(source=parent.hint["source"], parent=parent.path.name,
                             parent_stamp=parent.observed)
        return self._publish_hint()

    def _publish_hint(self):
        info = self.path.with_suffix(".info")
        tmp = info.with_name("." + uuid4().hex + ".part")
        staged = False
        try:
            with tmp.open("x", encoding="utf8") as f:
                staged = True
                json.dump(dict(self.hint, stamp=self.observed), f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, info)
        except (OSError, UnicodeError):
            # A metadata failure never invalidates a successfully committed draft.
            if staged:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
            return False
        return True

    def note_save(self, target):
        # A receipt proves a local publication, NOT that the external file is
        # still there. Never access a formal path taken from untrusted hints.
        if self._release is None or stamp(self.path) != self.observed:
            return False
        self.hint.update(saved_as=_label(target, 300), saved_at=datetime.now().isoformat(" ", timespec="seconds"))
        return self._publish_hint()

    def preserve(self, token, target):
        """Keep the approved recovery original byte-for-byte, outside the startup queue."""
        if self._release is None or not token or token[0] != self.path:
            return False
        with project._publication(self.path):
            if not project._matches(self.path, token) or not self.note_save(target):
                return False
            # If interrupted after publishing the receipt, the file remains
            # recoverable but explicitly marked old. Never overwrite an archive.
            kept = self.path.with_suffix(".kept.recovery")
            if os.name == "nt":
                self.path.rename(kept)  # Win32: fails if destination already exists
            else:
                os.link(self.path, kept, follow_symlinks=False)
                self.path.unlink()
            return True

    def clear(self, token):
        """Neither acquiring a lock nor seeing a file grants deletion rights."""
        if self._release is None or not token or token[0] != self.path:
            return False
        proxy = project._Project()
        proxy._draft = token
        cleared = project.clear_recovery(proxy, self.path)
        if cleared or not self.path.exists():
            try:
                self.path.with_suffix(".info").unlink(missing_ok=True)
            except OSError:
                pass
        return cleared


OLDER = "较早的恢复副本"


def _key(data):
    return hashlib.sha256(data["id"].encode("utf8")).hexdigest()


def _label(value, limit=100):
    text = " ".join(str(value).split())
    text = text.replace("\x00", "�").encode("utf8", "replace").decode("utf8")
    return text if len(text) <= limit else "…" + text[-limit:]


def _read_hint(path, observed):
    """Bounded, stamp-checked, display-only metadata. It cannot authorize any file operation."""
    info = path.with_suffix(".info")
    try:
        if info.is_symlink() or not info.is_file():
            return {}
        with info.open("rb") as f:
            raw = f.read(8193)
        if len(raw) > 8192:
            return {}
        data = json.loads(raw.decode("utf8"))
        if not isinstance(data, dict) or data.get("stamp") != list(observed):
            return {}
        if not all(isinstance(data.get(k, ""), str) for k in
                   ("title", "source", "project", "parent", "saved_as", "saved_at")):
            return {}
        if data.get("project") and not re.fullmatch("[a-f0-9]{64}", data["project"]):
            return {}
        if not data.get("title") or not data.get("source"):
            return {}
        parent = data.get("parent")
        if parent:
            version = data.get("parent_stamp")
            if (not _NAME.fullmatch(parent) or not isinstance(version, list) or
                    len(version) != 3 or not all(type(n) is int for n in version)):
                return {}
        else:
            data.pop("parent_stamp", None)
        # Only preserve known display fields if the user later saves this copy.
        return {k: data[k] for k in ("title", "source", "project", "parent", "parent_stamp",
                                     "saved_as", "saved_at") if k in data}
    except (OSError, ValueError, RecursionError):
        return {}


def _summaries(records):
    """Propagate save receipts up the exact branch, never to a same-name sibling.

    Reverse topological order lets a recovered child outrank its parent even if
    the system clock moved backwards. Invalid links or cycles grant no rights.
    """
    parent_of, children = {}, {}
    receipts = {}
    for name, (_, data) in records.items():
        if data.get("saved_as"):
            receipts[name] = (_label(data.get("saved_at", ""), 30), _label(data["saved_as"], 300))
        parent = data.get("parent")
        if parent not in records or not data.get("project") or parent == name:
            continue
        previous, hint = records[parent]
        if data["parent_stamp"] == list(previous) and data["project"] == hint.get("project"):
            parent_of[name] = parent
            children.setdefault(parent, []).append(name)
    pending = {name: len(children.get(name, ())) for name in records}
    queue = [name for name in records if not pending[name]]
    depth = {name: 0 for name in records}
    while queue:
        child = queue.pop()
        if child in parent_of:
            parent = parent_of[child]
            if child in receipts and receipts[child] > receipts.get(parent, ("", "")):
                receipts[parent] = receipts[child]
            depth[parent] = max(depth[parent], depth[child] + 1)
            pending[parent] -= 1
            if not pending[parent]:
                queue.append(parent)
    return receipts, children, depth


def _details(name, observed, data, receipt, children):
    date = datetime.fromtimestamp(observed[1] / 1e9).strftime("%Y-%m-%d %H:%M:%S")
    title = _label(data.get("title", "未核实"))
    source = _label(data.get("source", "未核实"), 300)
    parent = data.get("parent") or ("非恢复副本" if data.get("project") else "未核实")
    lines = []
    if children or receipt:
        lines.append(OLDER + "：此稿更旧，请先核对后续记录。")
    if receipt:
        when, target = receipt
        lines.append(f"已有更新的正式版本另存记录：{target}\n{when}（未复查文件现状）")
    else:
        lines.append("更新的正式版本：未发现本恢复链的另存记录，现状未核实。")
    if children:
        example = children[0]
        extra = f" 等 {len(children)} 份" if len(children) > 1 else ""
        lines.append(f"后续草稿编号：{example}{extra}")
    lines.extend((f"项目：{title}", f"草稿本地时间：{date}", f"来源工程：{source}",
                  f"恢复自：{parent}", f"草稿：{name}"))
    return "\n".join(lines)


def candidates(root, errors=None):
    """Selectable slots only. Reacquire the lease and verify after the answer."""
    items, records = [], {}
    for path in slots(root, errors):
        try:
            lease = Lease(path)
            try:
                with path.open("rb") as stream:
                    stream.read(1)
                observed = stamp(path)
                datetime.fromtimestamp(observed[1] / 1e9)  # check display range independently
                records[path.name] = (observed, _read_hint(path, observed))
                items.append((path, observed))
            finally:
                lease.close()
        except InUse:
            # Never offer an active file. A locked descendant can still keep
            # its own older ancestor from being presented as the latest draft.
            try:
                observed = stamp(path)
                records[path.name] = (observed, _read_hint(path, observed))
            except OSError:
                pass
        except FileNotFoundError:
            continue
        except (OSError, OverflowError, ValueError):
            if errors is not None:
                errors.append(path.name)
    if not items:
        return []
    # Kept originals are evidence only, never default startup choices. No
    # formal project, research data, or off-directory path is opened here.
    for kept in root.glob("preview511-*.kept.recovery"):
        path = kept.with_name(kept.name.replace(".kept.recovery", ".recovery"))
        if not _NAME.fullmatch(path.name) or path.name in records:
            continue
        try:
            if kept.is_symlink() or not kept.is_file():
                continue
            observed = stamp(kept)
            records[path.name] = (observed, _read_hint(path, observed))
        except OSError:
            continue
    receipts, children, depth = _summaries(records)
    items.sort(key=lambda x: (x[0].name in receipts, depth[x[0].name], -x[1][1], x[0].name))
    return [(path, seen, _details(path.name, seen, records[path.name][1],
                                  receipts.get(path.name), children.get(path.name)))
            for path, seen in items]
