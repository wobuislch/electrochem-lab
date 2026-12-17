"""Check one explicitly selected SVG against formal receipts, without parsing the file."""
import os
from pathlib import Path

from .comparison_csv_check5121 import _Cancelled, _FileChanged, _measure_sizes
from .lab_trace import _absolute
from .publication_trace514 import (
    MAX_REVIEW_BYTES as _MAX_SVG_BYTES,
    prepare_publication_review,
    resolve_publication_review,
)
_MISSING = "所选文件已不存在或不可定位，请重新选择。"
_LOCAL = "请选择一份本机普通 SVG，不使用链接、网络路径或映射盘符。"


def _result(status, reason):
    return dict(status=status, reason=reason, actual_size=None, actual_sha256=None,
                receipt=None, draft=None, entry=None, comparison=None, companion_csv=[],
                companion_csv_state=None, corrections=[], corrections_state=None)


def _explicit_svg(target):
    value = os.fspath(target)
    if not isinstance(value, str) or not value.strip():
        raise ValueError()
    path = Path(value)
    if not path.is_absolute() or path.suffix.lower() != ".svg" or ".." in path.parts:
        raise ValueError()
    return os.fspath(_absolute(path))


def review_saved_svg(service, target, *, cancelled=None):
    """Bind physical bytes to exactly one saved receipt; source authority is separate."""
    def check_cancel():
        if cancelled is not None and cancelled():
            raise _Cancelled()

    try:
        check_cancel()
        try:
            path = _explicit_svg(target)
        except (TypeError, ValueError, OSError):
            return _result("unavailable", _LOCAL)
        try:
            pin = prepare_publication_review(service)
            sizes = pin["sizes"]
            if (type(sizes) is not tuple or any(type(n) is not int or not 0 < n <= _MAX_SVG_BYTES
                                               for n in sizes)):
                raise ValueError()
        except (TypeError, KeyError, ValueError, OSError):
            return _result("unavailable", "无法确认此工程正式保存的 SVG 回执。")
        check_cancel()
        if sizes:
            permitted = frozenset(sizes)
            try:
                size, digest = _measure_sizes(path, permitted.__contains__, check_cancel,
                                              payload_limit=_MAX_SVG_BYTES)
            except _FileChanged:
                return _result("unavailable", "核验期间文件或所选卷发生变化，请重新选择。")
            except FileNotFoundError:
                return _result("unavailable", _MISSING)
            except (OSError, ValueError):
                return _result("unavailable", "无法读取所选 SVG，可能正在编辑。请关闭编辑后重试，或重新选择本机文件。")
            check_cancel()
            if size > _MAX_SVG_BYTES:
                return _result("unavailable", "所选 SVG 超过 64 MiB；未读取文件内容。")
        else:
            # No formal receipts to match: don't stat or open the selected file.
            size, digest = None, None
        try:
            result = resolve_publication_review(service, pin, size, digest, cancelled=cancelled)
        except (TypeError, KeyError, ValueError, OSError):
            return _result("unavailable", "工程或已保存回执在核验期间变化或无法核对，请重新选择。")
        check_cancel()
        return result
    except _Cancelled:
        return _result("cancelled", "已取消核对；未保存文件路径或核对结果。")

