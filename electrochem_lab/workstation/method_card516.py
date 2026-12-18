"""One local, declarative analysis recipe, never a project or experiment record."""
from hashlib import sha256
from hmac import compare_digest
import json
import os
from pathlib import Path
import re
import stat

from ..desktop import units, workflow
from .comparison_csv_check5121 import _read_fd, _stat_stamp, _volume
from .lab_trace import _absolute, _ordinary

FORMAT = "electrochem-lab.method-card"
VERSION = 1
MAX_CARD_BYTES = 32768
_RECIPE_KEYS = {"fields", "columns", "analysis"}
_FIELDS = {"method", "x_unit", "y_unit"}
_DIMENSION_BY_METHOD = {"i-t": "current", "OCP": "voltage"}
_DETACHED_NAME = "portable-method"
_SHA = re.compile(r"[0-9a-f]{64}")
_LOCAL = "请选择本机普通 .ecmethod 文件，不使用链接、网络位置或重定向盘符。"
_UNSTABLE = "所选方法卡在读取期间发生变化，请重新选择。"


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                      sort_keys=True, allow_nan=False).encode("utf-8")


def _checked_recipe(recipe):
    if type(recipe) is not dict or set(recipe) != _RECIPE_KEYS:
        raise ValueError("方法卡只接受单位、列映射和分析参数。")
    fields = recipe["fields"]
    if (type(fields) is not dict or set(fields) != _FIELDS
            or any(type(value) is not str for value in fields.values())):
        raise ValueError("方法卡缺少明确的测试方法、时间单位或响应单位。")
    method = units.normalize_method(fields["method"])
    x_unit, y_unit = units.normalize(fields["x_unit"]), units.normalize(fields["y_unit"])
    if (method not in _DIMENSION_BY_METHOD or units.dimension(x_unit) != "time"
            or units.dimension(y_unit) != _DIMENSION_BY_METHOD.get(method)):
        raise ValueError("方法卡只支持已知单位的 i-t（电流）和 OCP（电位）。")
    columns = recipe["columns"]
    if (type(columns) is not dict or not {"x", "y"} <= set(columns)
            or set(columns) - {"x", "y", "header_row"}
            or any(type(v) is not int or v < 0 for v in columns.values())
            or columns["x"] == columns["y"]):
        raise ValueError("方法卡要求明确且不同的 X/Y 列，不能猜测列映射。")
    given = recipe["analysis"]
    if (type(given) is not dict or set(given) - workflow._KEYS
            or any(type(v) not in (str, int, float) for v in given.values())):
        raise ValueError("方法卡包含未知或不支持的分析参数。")
    for key in ("closed", "smooth", "baseline", "limit_unit", "limit_time_unit"):
        if key in given and type(given[key]) is not str:
            raise ValueError("方法卡的预处理选项或判据单位无效。")
    analysis = dict(given)
    for key in ("limit_unit", "limit_time_unit"):
        if key in analysis:
            analysis[key] = units.normalize(analysis[key])
    fields_clean = dict(method=method, x_unit=x_unit, y_unit=y_unit)
    try:
        clean = workflow._validated_recipe(dict(schema=1, name=_DETACHED_NAME,
                                                fields=fields_clean, columns=columns,
                                                analysis=analysis))
    except OverflowError as exc:
        raise ValueError("方法卡的分析参数超过可计算数值范围。") from exc
    # Preserve words, units, discrete indices and filter settings. Canonicalize
    # integral reals only when the integer and float are exactly equal (1 and
    # 1.0 have the same analysis meaning; a large integer is never rounded).
    options = clean["analysis"]
    for key, value in options.items():
        if type(value) is float and value.is_integer():
            options[key] = int(value)
    return {key: clean[key] for key in _RECIPE_KEYS}


def project_recipe(template):
    """Project the portable subset of one existing named, validated method."""
    # Check the source envelope, but do not serialize its project-specific name.
    if (type(template) is not dict or set(template) != _RECIPE_KEYS | {"name", "schema"}
            or type(template["schema"]) is not int or template["schema"] != 1
            or type(template["name"]) is not str or not template["name"].strip()
            or len(template["name"]) > 120):
        raise ValueError("本工程的方法结构无效或不支持交接。")
    return _checked_recipe({key: template[key] for key in _RECIPE_KEYS})


def recipe_sha256(recipe):
    """Digest the canonical scientific settings; not a signature or approval."""
    return sha256(_json_bytes(_checked_recipe(recipe))).hexdigest()


def encode_method_card(recipe):
    clean = _checked_recipe(recipe)
    checksum = sha256(_json_bytes(clean)).hexdigest()
    blob = _json_bytes(dict(format=FORMAT, version=VERSION, recipe=clean,
                            recipe_sha256=checksum)) + b"\n"
    if len(blob) > MAX_CARD_BYTES:
        raise ValueError("方法卡超过 32 KiB。")
    return blob


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("方法卡包含重复 JSON 字段。")
        result[key] = value
    return result


def _nonfinite(_):
    raise ValueError("方法卡不能包含 NaN 或无限数值。")


def decode_method_card(blob):
    """Decode strict bounded UTF-8 JSON and check the normalized recipe digest."""
    if type(blob) is not bytes or not 0 < len(blob) <= MAX_CARD_BYTES:
        raise ValueError("方法卡必须是一份非空且不超过 32 KiB 的 UTF-8 文件。")
    try:
        parsed = json.loads(blob.decode("utf-8"), object_pairs_hook=_unique_object,
                            parse_constant=_nonfinite)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("方法卡不是受支持的 UTF-8 JSON。") from exc
    if (type(parsed) is not dict or set(parsed) != {"format","version","recipe","recipe_sha256"}
            or parsed["format"] != FORMAT or type(parsed["version"]) is not int
            or parsed["version"] != VERSION):
        raise ValueError("方法卡格式或版本不支持。")
    signature = parsed["recipe_sha256"]
    if type(signature) is not str or not _SHA.fullmatch(signature):
        raise ValueError("方法卡缺少有效的 SHA-256 摘要。")
    clean = _checked_recipe(parsed["recipe"])
    if not compare_digest(signature, sha256(_json_bytes(clean)).hexdigest()):
        raise ValueError("方法卡参数与 SHA-256 摘要不一致，请重新选择原卡。")
    return dict(format=FORMAT, version=VERSION, recipe=clean, recipe_sha256=signature)


def _explicit_path(target):
    try:
        value = os.fspath(target)
        if type(value) is not str or not value.strip():
            raise ValueError()
        p = Path(value)
        if (not p.is_absolute() or p.suffix.lower() != ".ecmethod" or ".." in p.parts
                or (os.name == "nt" and any(
                    any(ord(c) < 32 or c in ':<>"|?*' for c in part)
                    for part in p.parts[1:]))):
            raise ValueError()
        return _absolute(p)
    except (TypeError, ValueError, OSError) as exc:
        raise ValueError(_LOCAL) from exc


def _ordinary_stamp(file, volume):
    if _volume(file) != volume:
        raise ValueError(_UNSTABLE)
    return _stat_stamp(_ordinary(file).lstat())


def read_method_card(path):
    """Read one explicitly selected ordinary local file exactly once, no path retained."""
    file = _explicit_path(path)
    try:
        volume = _volume(file)  # reject redirected roots before any path traversal
        before = _ordinary_stamp(file, volume)
        size = before[2]
        if not 0 < size <= MAX_CARD_BYTES:
            raise ValueError("方法卡必须非空且不超过 32 KiB；未读取文件内容。")
        if _volume(file) != volume:
            raise ValueError(_UNSTABLE)
        fd = _read_fd(file)
        try:
            handle_before = _stat_stamp(os.fstat(fd))
            if handle_before[:4] != before[:4] or _ordinary_stamp(file, volume) != before:
                raise ValueError(_UNSTABLE)
            blob = bytearray()
            while len(blob) < size:
                block = os.read(fd, size - len(blob))
                if not block:
                    raise ValueError(_UNSTABLE)
                blob += block
            extra = size < MAX_CARD_BYTES and os.read(fd, 1)
            if (extra or _stat_stamp(os.fstat(fd)) != handle_before
                    or _ordinary_stamp(file, volume) != before):
                raise ValueError(_UNSTABLE)
        finally:
            os.close(fd)
    except OSError as exc:
        raise ValueError("无法读取所选方法卡，可能不存在或正在编辑；请重新选择。") from exc
    return decode_method_card(bytes(blob))


def method_card_output_path(path):
    """Validate a new local destination; caller still owns staging and no-replace publish."""
    file = _explicit_path(path)
    try:
        volume = _volume(file)
        _ordinary(file, output=True)
        parent = file.parent.lstat()
        if (not stat.S_ISDIR(parent.st_mode)
                or getattr(parent,"st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or _volume(file) != volume):
            raise ValueError(_LOCAL)
        try:
            file.lstat()  # a broken link or directory is also already occupied
        except FileNotFoundError:
            return file
        raise ValueError("方法卡目标已存在；请选择新文件，不覆盖。")
    except OSError as exc:
        raise ValueError("方法卡只能另存到已有的本机普通文件夹。") from exc

