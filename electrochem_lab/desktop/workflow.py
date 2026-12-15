"""Declarative, portable analysis recipes. No data, paths or sample IDs."""
from copy import deepcopy
from itertools import pairwise
from math import isfinite

from ..science import signal
from .units import normalize
from .analysis import LIMIT_KEYS, LIMIT_VALUES, bind_limits, effective_limits
from .analysis import _finite as _axis_value

_SCHEMA = 1
_DEFAULTS = {"closed": "both", "smooth": "none", "width": 11, "degree": 2, "baseline": "none"}
_KEYS = set(_DEFAULTS) | {"start", "end", "read_time", "mean_floor"} | set(LIMIT_KEYS)


def _finite(v, name):
    if type(v) not in (int, float) or not isfinite(v):
        raise ValueError(f"{name}: 必须是有限数值")
    return v


def _params(options, *, archive_only=False):
    if not isinstance(options, dict) or set(options) - _KEYS:
        raise ValueError("工作流有未知字段；不允许原路径、实验或身份标签")
    p = {**_DEFAULTS, **options}
    lo, hi = _finite(p.get("start"), "区间起点"), _finite(p.get("end"), "区间终点")
    if not lo < hi:
        raise ValueError("工作流必须提供递增区间")
    if p["closed"] not in ("both", "right") or p["smooth"] not in ("none", "mean", "median", "savgol"):
        raise ValueError("不支持的区间边界或平滑方法")
    if p["baseline"] not in ("none", "initial"):
        raise ValueError("不支持的基线方法")
    w, d = p["width"], p["degree"]
    if type(w) is not int or w < 3 or w > 1001 or w % 2 == 0 or type(d) is not int or not 0 <= d < w:
        raise ValueError("平滑宽度须为 3–1001 的奇数，阶数须小于宽度")
    if not archive_only and p["smooth"] == "savgol" and d > signal.SAVGOL_MAX_DEGREE:
        raise ValueError(f"Savitzky–Golay 最高支持 {signal.SAVGOL_MAX_DEGREE} 阶。请降低阶数并另存工作流。")
    if p.get("read_time") is not None:
        _finite(p["read_time"], "读点时刻")
    else:
        p.pop("read_time", None)
    if "mean_floor" in p and _finite(p["mean_floor"], "RSD 均值下限") < 0:
        raise ValueError("RSD 均值下限不得为负")
    stable = [p.get(k) for k in LIMIT_VALUES]
    if any(v is not None for v in stable):
        if any(_finite(v, "稳定性门槛") < 0 for v in stable) or stable[2] <= 0:
            raise ValueError("稳定性门槛必须同时给出，最短时长应为正")
    else:
        if p.get("limit_unit") or p.get("limit_time_unit"):
            raise ValueError("稳定性判据缺少数值。")
        for k in LIMIT_KEYS:
            p.pop(k,None)
    return p


def _recipe_options(options, fields, *, archive_only=False):
    p=_params(options, archive_only=archive_only)
    limits={k:p[k] for k in LIMIT_KEYS if k in p}
    if not limits:
        return p
    if all(k not in limits for k in ("limit_unit","limit_time_unit")):
        # Legacy fixed-axis recipes still prove the original response scale.
        limits=bind_limits(limits,fields["y_unit"],fields["x_unit"])
    effective_limits(limits,fields["y_unit"],fields["x_unit"])
    return {**p,**limits}


def _mapping(dataset):
    m = dataset.get("mapping") or {}
    mapping = {}
    for key in ("x", "y", "header_row"):
        v = m.get(key)
        if type(v) is int and v >= 0:
            mapping[key] = v
    return mapping


def _identity(dataset):
    if not isinstance(dataset, dict):
        raise ValueError("没有可用数据集")
    result = {k: dataset.get(k) for k in ("x_unit", "y_unit", "method")}
    if any(not isinstance(result[k], str) for k in ("x_unit", "y_unit")):
        raise ValueError("工作流需要明确的时间和响应单位")
    result["x_unit"] = normalize(result["x_unit"])
    result["y_unit"] = normalize(result["y_unit"])
    if result["x_unit"] not in ("s", "ms", "min", "h") or not result["y_unit"]:
        raise ValueError("工作流需要明确的时间和响应单位")
    if not isinstance(result["method"], str):
        raise ValueError("工作流方法标签无效")
    return result


def make_template(name, dataset, analysis_options):
    """Save reusable parameters separately from all identity/metadata."""
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise ValueError("模板名不能为空或过长")
    template = {"schema": _SCHEMA, "name": name.strip(), "fields": _identity(dataset),
                "columns": _mapping(dataset), "analysis": _recipe_options(analysis_options, _identity(dataset))}
    apply_template(template, dataset)
    return template


def apply_template(template, dataset):
    """Validate the new dataset and return a fresh options dict only."""
    if (not isinstance(template, dict) or set(template) != {"schema", "name", "fields", "columns", "analysis"}
            or type(template["schema"]) is not int or template["schema"] != _SCHEMA):
        raise ValueError("工作流版本或结构不支持")
    if not isinstance(template["name"], str) or not template["name"].strip():
        raise ValueError("工作流名称无效")
    if (not isinstance(template["fields"], dict)
            or set(template["fields"]) != {"x_unit", "y_unit", "method"}
            or _identity(template["fields"]) != _identity(dataset)):
        raise ValueError("单位或方法不相同；请先核对数据，不能自动沿用")
    cols = template["columns"]
    if not isinstance(cols, dict) or set(cols) - {"x", "y", "header_row"} or any(type(v) is not int or v < 0 for v in cols.values()):
        raise ValueError("工作流列映射无效")
    newmap = _mapping(dataset)
    if any(newmap.get(k) != cols.get(k) for k in ("x", "y")):
        raise ValueError("新数据列映射不同；先检查 X/Y 含义")
    p = _recipe_options(template["analysis"],_identity(template["fields"]))
    # Same axis conversion, exact boundary membership and one-interval
    # right-closed exception as desktop.analysis.analyze. Never drop bad times.
    values = tuple(_axis_value(x, "X") for x in dataset.get("x", ()))
    if len(values) < 2 or any(b <= a for a, b in pairwise(values)):
        raise ValueError("工作流要求至少两个严格递增的横轴坐标")
    try:
        lo, hi = signal._bounds(values, p["start"], p["end"], p["closed"])
    except ValueError as exc:
        raise ValueError("模板区间超出新数据实际范围或没有实测点；请核对边界。") from exc
    if hi - lo < 2:
        raise ValueError("模板区间内不足两个实测点。")
    if p["smooth"] != "none":
        if p["width"] > hi - lo:
            raise ValueError("平滑宽度不得超过区间实测点数。")
        if not signal.time_axis(values[lo:hi])["regular"]:
            raise ValueError("平滑要求区间内等间隔采样；未自动插值。")
    # Direct analysis keeps the window statistics with a missing-read
    # warning. A reusable workflow rejects an incompatible target extent.
    if p.get("read_time") is not None and not values[0] <= p["read_time"] <= values[-1]:
        raise ValueError("模板读点超出新数据实际范围")
    return deepcopy(p)

def _validated_recipe(template, *, archive_only=False):
    """Only embedded legacy methods may be retained without being executable."""
    if (not isinstance(template, dict)
            or set(template) != {"schema", "name", "fields", "columns", "analysis"}
            or type(template["schema"]) is not int or template["schema"] != _SCHEMA):
        raise ValueError("工作流版本或结构不支持")
    name = template["name"]
    fields, cols = template["fields"], template["columns"]
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise ValueError("工作流名称无效")
    if not isinstance(fields, dict) or set(fields) != {"x_unit", "y_unit", "method"}:
        raise ValueError("工作流量纲或方法无效")
    if not isinstance(cols, dict) or set(cols) - {"x", "y", "header_row"} or any(type(v) is not int or v < 0 for v in cols.values()):
        raise ValueError("工作流列映射无效")
    return {**deepcopy(template), "fields": _identity(fields), "analysis": _recipe_options(
        template["analysis"], _identity(fields), archive_only=archive_only)}


def save_template(template, path):
    """Persist an identity-free recipe as a new file, never overwrite."""
    import json
    from pathlib import Path

    p = Path(path)
    body = json.dumps(_validated_recipe(template), ensure_ascii=False, indent=2, allow_nan=False)
    with p.open("x", encoding="utf-8") as f:
        f.write(body + "\n")
    return p


def load_template(path):
    """Load data, not runnable code. Reject hidden fields and oversized files."""
    import json
    from pathlib import Path

    with Path(path).open("rb") as fp:
        data = fp.read(32769)
    if len(data) > 32768:
        raise ValueError("工作流文件超过 32 KiB")
    return _validated_recipe(json.loads(data.decode("utf-8-sig")))


def run_batch(template, datasets, *, should_cancel=None, on_progress=None):
    """Apply one frozen window method; report per-import errors without mutation.

    The caller can run this on a worker and marshal callback updates to its GUI.
    No sample metadata is moved between records or used to coerce units.
    """
    from .analysis import analyze

    recipe = _validated_recipe(template)
    ds = tuple(datasets)
    out = {"results": [], "errors": [], "cancelled": False}
    for i, dataset in enumerate(ds, 1):
        if should_cancel is not None and should_cancel():
            out["cancelled"] = True
            break
        try:
            result = analyze(dataset, apply_template(recipe, dataset))
            out["results"].append(result)
        except (ValueError, TypeError, ArithmeticError) as exc:
            out["errors"].append({"dataset_id": dataset.get("id"), "message": str(exc)})
        if on_progress is not None:
            on_progress(i, len(ds))
    return out
