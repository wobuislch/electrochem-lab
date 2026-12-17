"""Read-only byte verification of one manually selected local CSV against one saved receipt."""
from hashlib import sha256
import os
from pathlib import Path
import re
import stat

from .lab_trace import _absolute, _ordinary

_BLOCK = 1 << 20
_ID = re.compile(r"[0-9a-f]{32}")
_NT_VOLUME = re.compile(r"\\Device\\HarddiskVolume[0-9]+", re.IGNORECASE)


class _FileChanged(ValueError):
    """The selection was not stable across its one open handle."""


class _Cancelled(Exception):
    pass


def _selection(service, entry_id, receipt_id):
    rows = service.comparison_csv_receipts(entry_id)
    row = next((r for r in rows if r["id"] == receipt_id and r["project_saved"] is True), None)
    if row is None:
        raise ValueError("请选择随本工程正式保存的这条比较回执。")
    return (service.project["id"], service.draft_path.name, service.generation, row)


def _windows_device(file):
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    query = kernel.QueryDosDeviceW
    query.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
    query.restype = wintypes.DWORD
    targets = ctypes.create_unicode_buffer(32768)
    if not query(file.drive, targets, len(targets)):
        raise ctypes.WinError(ctypes.get_last_error())
    return targets.value  # first entry is the current mapping, not older aliases


def _windows_drive_type(file):
    import ctypes
    from ctypes import wintypes

    kind = ctypes.WinDLL("kernel32").GetDriveTypeW
    kind.argtypes = (wintypes.LPCWSTR,)
    kind.restype = wintypes.UINT
    return kind(file.anchor)


def _volume(file):
    if os.name != "nt":
        return None
    if not re.fullmatch(r"[A-Za-z]:", file.drive):
        raise ValueError("请选择真实本机卷上的普通文件。")
    device = _windows_device(file)
    # SUBST/subdirectory aliases and redirected drives are not volume roots.
    if not _NT_VOLUME.fullmatch(device) or _windows_drive_type(file) not in (2, 3):
        raise ValueError("请选择真实本机卷上的普通文件，不使用映射或虚拟盘符。")
    return device.casefold()


def _read_fd(path):
    if os.name != "nt":
        return os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))

    # A final Windows symlink/junction swapped in after lstat must not be followed.
    # Check the handle identity before reading even if a parent changed meanwhile.
    import ctypes
    from ctypes import wintypes
    import msvcrt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                       wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    # Read sharing only: a concurrent writer or rename is not evidence.
    handle = create(str(path), 0x80000000, 1, None, 3, 0x00200000, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.CloseHandle.restype = wintypes.BOOL
        kernel.CloseHandle(handle)
        raise


def _stat_stamp(s):
    if (not stat.S_ISREG(s.st_mode)
            or getattr(s, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise _FileChanged("选中的文件位置不是稳定的本机普通文件。")
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def _measure_sizes(path, accepts_size, check_cancel, *, payload_limit=None):
    """Hash one ordinary handle only if its stable size passes the caller's gate."""
    # Refuse redirected drives before walking path components. The stamp/handle
    # checks detect ordinary changes; this is not a filesystem security sandbox.
    file = _absolute(path)
    volume = _volume(file)

    def current_path_stamp():
        if _volume(file) != volume:
            raise _FileChanged("核验期间所选卷发生了变化，请重新选择。")
        return _stat_stamp(_ordinary(file).lstat())

    before = current_path_stamp()
    check_cancel()
    size = before[2]
    if (payload_limit is not None and size > payload_limit) or not accepts_size(size):
        if current_path_stamp() != before:
            raise _FileChanged("核验期间文件已变化，请重新选择。")
        return before[2], None

    if _volume(file) != volume:
        raise _FileChanged("核验期间所选卷发生了变化，请重新选择。")
    fd = _read_fd(file)
    try:
        # Windows lstat/fstat can report different ctime for a file published
        # by rename. Compare each clock only to itself across the read.
        handle_before = _stat_stamp(os.fstat(fd))
        if handle_before[:4] != before[:4] or current_path_stamp() != before:
            raise _FileChanged("核验之前文件位置或内容有变化，请重新选择。")
        remaining = size
        digest = sha256()
        while remaining:
            check_cancel()
            block = os.read(fd, min(_BLOCK, remaining))
            if not block:
                raise _FileChanged("核验期间文件提前到达末尾，请重新选择。")
            digest.update(block)
            remaining -= len(block)
        check_cancel()
        # At a caller's exact hard limit, confirm the ending file stamp without
        # asking the handle for even one more byte. The CSV path is unchanged.
        extra = (payload_limit is None or size < payload_limit) and os.read(fd, 1)
        if extra or _stat_stamp(os.fstat(fd)) != handle_before or current_path_stamp() != before:
            raise _FileChanged("核验期间文件已变化，请重新选择。")
        return size, digest.hexdigest()
    finally:
        os.close(fd)


def _measure(path, size, check_cancel):
    return _measure_sizes(path, lambda observed: observed == size, check_cancel)


def verify_saved_csv_file(service, entry_id, receipt_id, target, *, cancelled=None):
    """Check raw bytes only; never parse CSV, write a file, or change project state.

    The caller provides the explicit current selection. This checks that the
    same durable entry/receipt still belongs to this window and generation at
    return, while leaving the edit lock free during disk IO.
    """
    receipt_id = receipt_id if isinstance(receipt_id, str) and _ID.fullmatch(receipt_id) else None

    def result(status, reason, actual_size=None, actual_sha256=None):
        return dict(status=status, reason=reason, receipt_id=receipt_id,
                    actual_size=actual_size, actual_sha256=actual_sha256)

    def check_cancel():
        if cancelled is not None and cancelled():
            raise _Cancelled()

    try:
        check_cancel()
        if (receipt_id is None or not isinstance(entry_id, str) or not _ID.fullmatch(entry_id)):
            return result("unavailable", "请选择一条确切、随工程正式保存的比较回执。")
        with service._lock:
            try:
                pinned = _selection(service, entry_id, receipt_id)
            except (KeyError, ValueError):
                return result("unavailable", "未能确认此比较有这条已正式保存的回执。")
        check_cancel()
        try:
            path = os.fspath(target)
            if (not isinstance(path, str) or not path.strip()
                    or not Path(path).is_absolute() or Path(path).suffix.lower() != ".csv"):
                raise ValueError()
        except (TypeError, ValueError, OSError):
            return result("unavailable", "请选择一份本机普通 CSV 文件。")
        receipt = pinned[3]
        try:
            size, digest = _measure(path, receipt["size_bytes"], check_cancel)
        except _FileChanged as exc:
            return result("unavailable", str(exc))
        except FileNotFoundError:
            return result("unavailable", "选中的文件已不存在或不可定位，请重新选择。")
        except (ValueError, OSError):
            return result("unavailable", "无法读取所选文件；请选择可读的本机普通 CSV，不使用链接或网络路径。")

        check_cancel()
        with service._lock:
            try:
                same = _selection(service, entry_id, receipt_id) == pinned
            except (KeyError, ValueError):
                same = False
            if not same:
                return result("unavailable", "工程或回执在核验期间已变化，请重新选择。")
            check_cancel()
            if size != receipt["size_bytes"]:
                return result("mismatch", "字节数与本条回执不同；未读取文件内容。", size)
            if digest != receipt["sha256"]:
                return result("mismatch", "字节数相同，但 SHA-256 与本条回执不同。", size, digest)
            return result("match", "与本条回执记录的导出字节一致；不说明科研结果当前有效或可导出。",
                          size, digest)
    except _Cancelled:
        return result("cancelled", "已取消核验，未记录文件或结果。")
