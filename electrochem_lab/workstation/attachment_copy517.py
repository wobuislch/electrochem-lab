"""Bounded exact-byte intake and no-clobber recovery for one ELN attachment."""
from hashlib import sha256 as _sha256
from hmac import compare_digest
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile

from .comparison_csv_check5121 import _read_fd, _stat_stamp, _volume
from .lab_trace import _absolute, _ordinary, guard_output
from .raw_export import _publish_new
from .source_copy5_11_3 import _protect_source_locations

MAX_ATTACHMENT_BYTES = 4 * 1024 * 1024
_SUFFIXES = frozenset((".txt", ".pdf"))
_SHA = re.compile(r"[0-9a-f]{64}")
_PDF = re.compile(rb"%PDF-(?:1\.[0-7]|2\.0)(?:\r\n|\r|\n)")
_BLOCK_BYTES = 1 << 20
_LOCAL = "请选择已有本机普通文件夹中的文件，不使用网络路径、链接或重定向盘符。"
_UNSTABLE = "文件或所在位置在操作期间发生变化，请重新选择。"


def _registration(suffix, size, sha256):
    if type(suffix) is not str or suffix not in _SUFFIXES:
        raise ValueError("工程内副本只支持已登记的 TXT 或 PDF。")
    if type(size) is not int or not 0 < size <= MAX_ATTACHMENT_BYTES:
        raise ValueError("附件须非空且不超过 4 MiB；未读取内容。")
    if type(sha256) is not str or not _SHA.fullmatch(sha256):
        raise ValueError("该附件未登记有效 SHA-256，不能核对原字节。")


def validate_attachment_bytes(raw, *, suffix, size, sha256):
    """Compare immutable bytes and recognize the allowed type, never parse or render."""
    _registration(suffix, size, sha256)
    if type(raw) is not bytes or len(raw) != size:
        raise ValueError("附件字节数与原登记不一致。")
    if not compare_digest(_sha256(raw).hexdigest(), sha256):
        raise ValueError("附件 SHA-256 与原登记不一致；同名或等长不能替代。")
    if suffix == ".txt":
        if b"\0" in raw:
            raise ValueError("TXT 附件含 NUL；不是受支持的文本附件。")
        try:
            raw.decode("utf-8-sig")
        except UnicodeError as exc:
            raise ValueError("TXT 附件须为 UTF-8（可有 BOM）。") from exc
    elif not _PDF.match(raw):
        raise ValueError("没有可识别的 PDF 文件头；不会把其他文件冒充 PDF。")
    return raw


def _explicit_path(target, suffix):
    try:
        value = os.fspath(target)
        if type(value) is not str or not value.strip():
            raise ValueError()
        p = Path(value)
        if (not p.is_absolute() or ".." in p.parts
                or (os.name == "nt" and any(
                    any(ord(c) < 32 or c in ':<>"|?*' for c in part)
                    for part in p.parts[1:]))):
            raise ValueError()
        p = _absolute(p)
    except (TypeError, ValueError, OSError) as exc:
        raise ValueError(_LOCAL) from exc
    if p.suffix.lower() != suffix:
        raise ValueError("文件必须保留原附件登记的 .txt 或 .pdf 后缀。")
    return p


def _ordinary_stamp(file, volume):
    if _volume(file) != volume:
        raise ValueError(_UNSTABLE)
    return _stat_stamp(_ordinary(file).lstat())


def _read_exact(file, size, *, size_error):
    """Read the expected bounded payload through one protected handle, no extra byte."""
    volume = _volume(file)  # reject redirection before walking any components
    before = _ordinary_stamp(file, volume)
    if before[2] != size:
        raise ValueError(size_error)
    if _volume(file) != volume:
        raise ValueError(_UNSTABLE)
    fd = _read_fd(file)
    try:
        handle = _stat_stamp(os.fstat(fd))
        # Windows can report different ctime by handle vs path; each clock must
        # remain unchanged, but don't compare those unlike clocks to each other.
        if handle[:4] != before[:4] or _ordinary_stamp(file, volume) != before:
            raise ValueError(_UNSTABLE)
        blob = bytearray()
        while len(blob) < size:
            block = os.read(fd, min(_BLOCK_BYTES, size - len(blob)))
            if not block:
                raise ValueError(_UNSTABLE)
            blob += block
        if _stat_stamp(os.fstat(fd)) != handle or _ordinary_stamp(file, volume) != before:
            raise ValueError(_UNSTABLE)
        return bytes(blob), before
    finally:
        os.close(fd)


def read_attachment_candidate(path, *, suffix, size, sha256):
    """Check exactly one manually selected candidate; never dereference an old path."""
    _registration(suffix, size, sha256)
    file = _explicit_path(path, suffix)
    try:
        raw, _ = _read_exact(file, size, size_error="所选附件字节数不同；未读取内容。")
    except OSError as exc:
        raise ValueError("无法读取所选附件，可能不存在或正在编辑；请重新选择。") from exc
    return validate_attachment_bytes(raw, suffix=suffix, size=size, sha256=sha256)


def _destination(service, target, suffix):
    file = _explicit_path(target, suffix)
    try:
        volume = _volume(file)
        _ordinary(file, output=True)
        parent = file.parent.lstat()
        if (not stat.S_ISDIR(parent.st_mode)
                or getattr(parent, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or _volume(file) != volume):
            raise ValueError(_LOCAL)
        # This checks active/relinked/detached attachment paths and historical
        # figure paths lexically, including a missing file at an old location.
        guard_output(service.project, file)
        _protect_source_locations(service, file)
        prior_lease = getattr(service, "_recovered", None)
        protected = (getattr(service,"path",None), getattr(service,"draft_path",None),
                     getattr(prior_lease[0], "path", None) if prior_lease else None)
        if file in protected:
            raise ValueError("不能写入正式工程或恢复草稿，请选择新文件。")
        try:
            file.lstat()  # includes existing reparse leaves and directories
        except FileNotFoundError:
            return file, (volume, parent.st_dev, parent.st_ino)
        raise ValueError("目标已存在；请选择另一个新名称，不覆盖。")
    except OSError as exc:
        raise ValueError("无法定位所选本机输出位置；没有写入目标。") from exc


def _checked_bytes(record, raw):
    return validate_attachment_bytes(raw, suffix=record["suffix"], size=record["size"],
                                     sha256=record["sha256"])


def write_attachment_copy(service, token, path):
    """Recover only exact formal bytes as a new file, without updating the project."""
    from .attachment_archive517 import resolve_attachment_recovery

    with service._lock:
        checked, raw = resolve_attachment_recovery(service, token)
        _checked_bytes(checked, raw)
        target, directory = _destination(service, path, checked["suffix"])

    temp = None
    try:
        with NamedTemporaryFile(mode="wb", dir=target.parent, prefix=".ecl-attachment-copy-",
                                suffix=".part", delete=False) as stream:
            temp = Path(stream.name)
            if stream.write(raw) != len(raw):
                raise OSError("附件暂存没有完整写入。")
            stream.flush()
            os.fsync(stream.fileno())
        staged, stamp = _read_exact(temp, checked["size"], size_error="附件暂存字节数异常。")
        if staged != raw:
            raise ValueError("附件暂存字节与工程内档不一致，未写入目标。")
        del staged
        with service._lock:
            again, current_raw = resolve_attachment_recovery(service, token)
            final, current_directory = _destination(service, path, checked["suffix"])
            if (again != checked or current_raw != raw or final != target
                    or current_directory != directory or _ordinary_stamp(temp, directory[0]) != stamp):
                raise ValueError(_UNSTABLE)
            _publish_new(temp, target)  # the final collision check is atomic
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return dict(bytes=checked["size"], sha256=checked["sha256"])

