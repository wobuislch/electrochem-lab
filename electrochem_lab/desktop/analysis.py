"""JSON data adapters for the desktop UI. No Qt, Tk, file reads or mutable project state."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import sys
from numbers import Real

from ..science import chrono, quant, signal
from .units import convert, dimension, normalize as _unit, normalize_method


def _finite(value, label):
    if isinstance(value, bool) or not isinstance(value, (Real, str)):
        raise ValueError(f"{label} 不是实数，请检查缺失点和列映射。")
    try:
        v = float(value)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"{label} 不是有效数值。") from exc
    if not math.isfinite(v):
        raise ValueError(f"{label} 缺失或非有限，未自动删除或补点。")
    return v


def _summarize(x, y, floor):
    stats = signal.window_stats(x, y, x[0], x[-1])
    desc = quant.describe(y, mean_floor=floor)
    axis = signal.time_axis(x)
    # No implicit interpolation across possible dropped segments.
    integral = None if axis["gap_after"] else math.fsum(
        (b-a)*(v/2+w/2) for a, b, v, w in zip(x, x[1:], y, y[1:]))
    return {k: stats[k] for k in ("n", "first", "last", "median", "mean", "sd",
                                   "slope", "drift", "noise_sd", "regular")} | {
        "min": min(y), "max": max(y), "delta": y[-1]-y[0], "integral": integral,
        "rsd_pct": desc["rsd_percent"], "gap_after": axis["gap_after"]}


def _digest(x, y):
    return hashlib.sha256(json.dumps([x, y], allow_nan=False,
                                     separators=(",", ":")).encode()).hexdigest()


_CARRY = ("analyte", "concentration", "concentration_unit", "group", "sample_id",
          "electrode_id", "batch", "weight", "acquisition_id", "replicate", "replicate_type",
          "project_id", "instrument_record")


def _batch(mapping):
    values = {str(mapping.get(k) or "").strip() for k in ("batch", "batch_id")} - {""}
    if len(values) > 1:
        raise ValueError("batch 与 batch_id 的批次记录不一致，请先核对。")
    return next(iter(values), "")


LIMIT_VALUES = ("max_abs_slope", "max_noise_sd", "min_duration_s")
LIMIT_KEYS = LIMIT_VALUES + ("limit_unit", "limit_time_unit")


def _limit_axis(y_unit, x_unit):
    if _unit(x_unit) != "s":
        raise ValueError("稳定性判据以秒为基准；请明确并映射时间轴为 s。")
    unit = _unit(y_unit)
    if dimension(unit) not in {"current", "voltage"}:
        raise ValueError("稳定性判据需要明确的电流或电位单位。")
    return unit


def bind_limits(limits, y_unit, x_unit="s"):
    """Bind fresh numeric user input to an explicit response unit and seconds.

    Never relabel persisted limits with the currently selected curve's units.
    """
    if limits == {}:
        return {}
    if not isinstance(limits, dict) or set(limits) != set(LIMIT_VALUES):
        raise ValueError("请同时输入斜率上限、噪声上限和最短时长；已有判据不能重新贴单位。")
    unit = _limit_axis(y_unit, x_unit)
    if any(type(v) not in (int, float) or _finite(v, "稳定性门槛") < 0
           for v in limits.values()) or limits["min_duration_s"] <= 0:
        raise ValueError("斜率和噪声上限须为非负有限数，最短时长须为正。")
    return dict(limits, limit_unit=unit, limit_time_unit="s")


def effective_limits(limits, y_unit, x_unit="s"):
    """Convert a frozen request for one dataset; never infer a missing binding."""
    if limits == {}:
        return {}
    if not isinstance(limits, dict) or set(limits) != set(LIMIT_KEYS):
        raise ValueError("稳定性判据不完整或缺少原响应单位、时间基准，请重新设置或清除。")
    bound = bind_limits({k: limits[k] for k in LIMIT_VALUES},
                        limits["limit_unit"], limits["limit_time_unit"])
    source, target = bound["limit_unit"], _limit_axis(y_unit, x_unit)
    if dimension(source) != dimension(target):
        raise ValueError(f"稳定性判据 {source} 与响应 {target} 量纲不同，请重新设置或清除。")
    # Both axes are in seconds. Only the slope numerator and residual SD scale.
    return dict(bound, limit_unit=target,
                max_abs_slope=convert(bound["max_abs_slope"], source, target),
                max_noise_sd=convert(bound["max_noise_sd"], source, target))


def _within_cutoff(value, limit):
    """Allow eight binary64 ULPs at an inclusive, normal positive cutoff.

    Unit scaling and regression can round equal quantities to opposite sides
    of <=. Never add an absolute tolerance to zero or a subnormal threshold.
    """
    return value <= limit or (limit >= sys.float_info.min and
                              value - limit <= 8 * math.ulp(limit))


def analyze(dataset, params=None):
    """Analyze a single selected range in displayed X and Y units, never infer missing units.

    Top-level summaries describe the chosen series (possibly derived); raw_stats and
    raw_y are always the unprocessed selected observations. point is always from the
    input on the exact requested X (including outside the summary range).
    """
    p = deepcopy(dict(params or {}))
    xu, yu = _unit(dataset.get("x_unit")), _unit(dataset.get("y_unit"))
    requested = {k: p[k] for k in LIMIT_KEYS if k in p}
    applied = effective_limits(requested, yu, xu)
    method = normalize_method(dataset.get("method"))
    chrono_method = method in ("i-t", "OCP")
    if chrono_method:
        try:
            chrono._units(method, yu)
        except ValueError as exc:
            raise ValueError("OCP 需要电位单位，i–t 需要电流单位。请在导入时指定。") from exc
        if xu != "s":
            raise ValueError("时间轴请映射到秒 (s)，不会按文件名或数值大小推断。")
    warnings = list(dataset.get("warnings") or [])
    if not xu or not yu:
        warnings.append("缺少轴单位，仅在当前数值尺度做描述统计。")
    warnings.append("时间点不是独立重复；所选窗口未被证明是稳态。")
    full_x = tuple(_finite(v, "X") for v in dataset["x"])
    full_y = dataset["y"]
    if len(full_x) < 2 or len(full_x) != len(full_y):
        raise ValueError("至少需要两个观测点且 X/Y 长度必须一致。")
    if any(b <= a for a, b in zip(full_x, full_x[1:])):
        raise ValueError("窗口计算要求 X 严格递增，不会自动排序或合并。")
    start = full_x[0] if p.get("start") in (None, "") else _finite(p["start"], "起点")
    end = full_x[-1] if p.get("end") in (None, "") else _finite(p["end"], "终点")
    closed = p.get("closed", "both")
    try:
        lo, hi = signal._bounds(full_x, start, end, closed)
    except ValueError as exc:
        raise ValueError("请选有效区间并确认边界；不外推、不自动截断。") from exc
    x = list(full_x[lo:hi])
    y = [_finite(v, "窗口内 Y") for v in full_y[lo:hi]]
    if len(y) < 2:
        raise ValueError("区间内不足两个实测点，无法计算标准差或斜率。")
    floor = _finite(p.get("mean_floor", 0), "RSD 均值下限")
    raw = _summarize(x, y, floor)
    smooth = p.get("smooth", "none") or "none"
    baseline = p.get("baseline", "none") or "none"
    p.update(start=start, end=end, closed=closed, smooth=smooth, baseline=baseline, mean_floor=floor)
    history = [{"op": "select", "start": start, "end": end, "closed": closed, "n": len(x),
                "x_unit": xu, "y_unit": yu, "selected_sha256": _digest(x, y)}]
    z = list(y)
    if baseline == "initial":
        z = [v-y[0] for v in y]
        history.append({"op": "subtract_first", "reference": y[0]})
    elif baseline != "none":
        raise ValueError("仅支持不处理或减去区间首点。")
    if smooth != "none":
        width, degree = p.get("width", 11), p.get("degree", 2)
        if type(width) is not int or width > 1001 or width < 3 or width % 2 == 0 or width > len(x):
            raise ValueError("平滑窗须为 3 至 min(1001, 区间点数) 内的奇数。")
        if smooth not in {"mean", "median", "savgol"}:
            raise ValueError("不支持的平滑方式。")
        z = list(signal.smooth(x, z, method=smooth, width=width, degree=degree))
        p.update(width=width, degree=degree)
        history.append({"op": "smooth", "method": smooth, "width": width, "degree": degree})
        warnings.append("平滑为离线衍生值，中心窗口可能使用后续观测。")
    stats = _summarize(x, z, floor) if len(history) > 1 else deepcopy(raw)
    if stats["gap_after"]:
        warnings.append("疑似缺采样，禁止跨缺口积分；均值按观测点计算。")
    elif not stats["regular"]:
        warnings.append("非等间隔轴，均值为观测点均值，积分按实测间隔用梯形法。")
    if stats["rsd_pct"] is None:
        warnings.append("均值接近零，RSD 不可计算。")
    point = None
    if p.get("read_time") not in ("", None):
        target = p["read_time"] = _finite(p["read_time"], "读数坐标")
        if target in full_x:
            point = _finite(full_y[full_x.index(target)], "原始读数")
        else:
            warnings.append("指定坐标没有实测点，未自动插值。")
    # Do not allow centered smoothing to manufacture stability or event timing.
    stability = {"status": "not_assessed", "reason": "missing_limits_or_time_units", "passes": None}
    transition = None
    if xu == "s":
        stability = chrono._stability({**raw, "start_s": x[0], "end_s": x[-1]}, raw["regular"],
                                      *(applied.get(k) for k in LIMIT_VALUES))
        if (stability["passes"] is False
                and _within_cutoff(abs(raw["slope"]), applied["max_abs_slope"])
                and _within_cutoff(raw["noise_sd"], applied["max_noise_sd"])):
            stability.update(status="within_limits", passes=True, roundoff_tie_ulps=8)
    if "transition" in p:
        if not chrono_method:
            raise ValueError("响应/恢复时间需要明确方法、单位与已核实阶跃。")
        transition = chrono.transition_time(full_x, full_y, **p["transition"])
        if transition["status"] != "observed":
            warnings.append("响应/恢复时间不可计算：" + transition["reason"])
    meta = dataset.get("metadata") or {}
    carry = {k: deepcopy(meta[k]) for k in _CARRY if k in meta}
    if _batch(meta):
        carry["batch_id"] = carry["batch"] = _batch(meta)
    result = {
        **carry, **stats, "dataset_id": dataset["id"], "name": dataset.get("name", ""),
        "start": start, "end": end, "closed": closed, "x_unit": xu, "y_unit": yu, "unit": yu,
        "slope_unit": f"{yu}/{xu}" if xu and yu else "",
        "integral_unit": f"{yu}·{xu}" if xu and yu else "",
        "method": method, "experiment_id": dataset.get("experiment_id"), "params": p,
        "x": x, "y": z, "raw_y": y, "raw_stats": raw, "point": point, "point_kind": "input",
        "kind": "derived" if len(history) > 1 else "input", "stability": stability,
        "effective_limits": applied, "stability_basis": "input", "transition": transition, "warnings": warnings,
        "source_sha256": (dataset.get("source") or {}).get("sha256"), "history": history,
        "mapping": deepcopy(dataset.get("mapping", {})), "trace_sha256": dataset.get("trace_sha256"),
        "first_x": x[0], "last_x": x[-1],
        "result_sha256": _digest(x, z) if len(history) > 1 else history[0]["selected_sha256"],
        "algorithm": "desktop.window/2",
    }
    if "_dependency" in dataset:
        result["dependency"] = deepcopy(dataset["_dependency"])
    json.dumps(result, allow_nan=False)
    return result


_MISSING = {"", "?", "none", "unknown", "nan", "na", "n/a", "待核", "未知", "未确认", "未填写", "-", "—"}


def _known(value, field=None):
    text = str(value).strip() if isinstance(value, (str, int)) and not isinstance(value, bool) else ""
    # Preserve the element symbol only as an analyte. It is not evidence of an
    # electrode or acquisition ID. Units (notably nA) use the SI catalogue.
    if field == "analyte" and text == "Na":
        return text
    return "" if text.casefold() in _MISSING else text


def sample_counts(rows):
    """Distinct recorded IDs, not an automatic assertion of independence.

    Count observed points per dataset and timestamp, not overlapping windows.
    Unknown acquisition identity never falls back to number of files or ELN rows.
    """
    rows = list(rows)
    def distinct(values):
        labels = [_known(v) for v in values]
        return len(set(labels)) if all(labels) else None

    groups = {}
    for row in rows:
        groups.setdefault(_known(row.get("dataset_id")), []).append(row)
    points = 0
    for ds, group in groups.items():
        if not ds or any(type(r.get("n")) is not int or r["n"] < 0 for r in group):
            points = None
            break
        if len(group) == 1:
            points += group[0]["n"]
        elif all(isinstance(r.get("x"), (list, tuple)) and len(r["x"]) == r["n"] for r in group):
            points += len({t for r in group for t in r["x"]})
        else:
            points = None
            break
    return dict(points=points, curves=distinct(groups),
                acquisitions=distinct(r.get("acquisition_id") for r in rows),
                electrodes=distinct(r.get("electrode_id") for r in rows),
                batches=distinct(_batch(r) for r in rows))


def _response_unit(row):
    symbols = {_unit(row.get(key)) for key in ("unit", "y_unit")} - {""}
    if len(symbols) != 1:
        raise ValueError("响应单位缺失或冲突。")
    yu = symbols.pop()
    if dimension(yu) not in {"current", "voltage"}:
        raise ValueError("标曲响应须明确为受支持的电流或电位单位。")
    method = normalize_method(row.get("method"))
    if method in ("i-t", "OCP"):
        try:
            chrono._units(method, yu)
        except ValueError as exc:
            raise ValueError("响应单位与测试方法不一致。") from exc
    return yu


def calibration_axes(fit, residual=False):
    """Render exclusively from a saved fit, never the first row in a run."""
    model = fit.get("model")
    unit, yu = _unit(fit.get("concentration_unit")), _response_unit(fit)
    if model not in {"linear", "log10", "weighted"} or dimension(unit) != "concentration":
        raise ValueError("标曲模型或浓度单位不明，请重新分析。")
    log = model == "log10"
    expected = f"log10(c / 1 {unit})" if log else unit
    if _unit(fit.get("x_unit")) != expected:
        raise ValueError("拟合记录中的浓度单位与坐标冲突，请重新分析。")
    return dict(x_label=expected if log else "Concentration", x_unit="" if log else unit,
                y_label="Residual" if residual else "Response", y_unit=yu)


def _protocol(row):
    p = row.get("params") or {}
    smooth = p.get("smooth", "none")
    return (row.get("start"), row.get("end"), row.get("closed"), _unit(row.get("x_unit")),
            p.get("baseline", "none"), smooth,
            p.get("width") if smooth != "none" else None,
            p.get("degree") if smooth == "savgol" else None,
            row.get("x"))


def _check_group(rows, independent):
    for key in ("dataset_id", "acquisition_id", "source_sha256"):
        values = [_known(r.get(key)) for r in rows]
        known = [v.casefold() if key == "source_sha256" else v for v in values if v]
        if (key == "dataset_id" and len(known) != len(rows)) or len(known) != len(set(known)):
            raise ValueError("数据集缺失或采集、文件来源重复；多列、多窗口不作为新采集。")
    # A re-export may have a different byte hash but the same selected observations.
    # This blocks a suspect pair for review; it does not merge or identify experiments.
    seen = {}
    for row in rows:
        history = row.get("history") or [{}]
        digest = history[0].get("selected_sha256")
        if digest:
            acquisition = _known(row.get("acquisition_id"))
            if digest in seen and not (seen[digest] and acquisition):
                raise ValueError("原始窗口数据完全相同，需核实并填写不同采集编号。")
            seen[digest] = acquisition
    for key, label in (("analyte", "分析物"), ("method", "方法"), ("project_id", "项目"),
                       ("kind", "处理类型"), ("batch", "批次"), ("run_id", "运行")):
        values = {_known(r.get(key), key) for r in rows}
        if len(values) > 1:
            raise ValueError(f"{label}不一致或部分缺失，请核实后再分组。")
    for row in rows:
        if row.get("start") is not None or row.get("end") is not None:
            if dimension(row.get("x_unit")) != "time":
                raise ValueError("窗口标曲必须明确实际时间单位。")
    if any(_protocol(r) != _protocol(rows[0]) for r in rows):
        raise ValueError("实际采样点、读数范围、时间单位或处理方式不同，请统一口径。")
    concentrations = {_unit(r.get("concentration_unit")) for r in rows}
    responses = {_response_unit(r) for r in rows}
    if len(concentrations) != 1 or len(responses) != 1:
        raise ValueError("标曲不混用单位，请先明确换算并重新分析。")
    unit = concentrations.pop()
    if dimension(unit) != "concentration":
        raise ValueError("浓度单位未确认或不受支持。")
    if independent:
        required = ("analyte", "method", "batch", "electrode_id", "acquisition_id")
        if any(not _known(r.get(k), k) for r in rows for k in required):
            raise ValueError("推断需要分析物、方法、批次、独立电极和不同采集编号。")
        for row in rows:
            if ("replicate_type" in row and
                    str(row["replicate_type"]).strip().casefold() not in {"独立重复", "independent"}):
                raise ValueError("未确认重复层级或技术重复，不能用作独立样本。")
    return unit, responses.pop()


def _snapshot(row):
    keys = (*_CARRY, "batch_id", "run_id", "dataset_id", "experiment_id", "method", "name",
            "source_sha256", "trace_sha256", "mapping", "result_sha256", "kind", "mean",
            "n", "start", "end", "closed", "params", "x_unit", "unit", "y_unit", "algorithm")
    return {key: deepcopy(row[key]) for key in keys if key in row}


def calibrate(rows, model="linear", *, independent=False, blanks=None, blank_evidence=""):
    """Descriptive mean response fit; inference requires documented independent units."""
    rows = [dict(r, batch=_batch(r)) for r in rows]
    if model not in {"linear", "log10", "weighted"} or len(rows) < 2:
        raise ValueError("请选择线性、对数或加权拟合，并提供至少两次不同的采集。")
    unit, yu = _check_group(rows, independent)
    c = [_finite(r.get("concentration"), "浓度") for r in rows]
    if len(set(c)) < 2 or min(c) < 0 or model == "log10" and min(c) == 0:
        raise ValueError("需要至少两个不同的非负浓度；对数拟合不能使用零浓度。")
    y = [_finite(r.get("mean"), "响应") for r in rows]
    weights = [_finite(r.get("weight"), "逆方差权重") for r in rows] if model == "weighted" else None
    if weights is not None and min(weights) <= 0:
        raise ValueError("权重必须为明确且为正的逆方差权重。")
    x = [math.log10(v) for v in c] if model == "log10" else list(c)
    ids = [r.get("electrode_id") for r in rows] if independent else None
    fit = quant.fit_calibration(c, y, unit=unit, model="log10" if model == "log10" else "linear",
                                y_unit=yu, weights=weights, ids=ids, independent=independent)
    limit = None
    if blanks is not None:
        blanks = [dict(r, batch=_batch(r)) for r in blanks]
        if (not independent or not _known(blank_evidence)
                or any(_finite(r.get("concentration"), "空白浓度") != 0 for r in blanks)):
            raise ValueError("检测限需要有独立性、零浓度和代表性依据的真实空白。")
        _check_group(rows + blanks, independent=True)
        limit = quant.detection_limits(fit, [_finite(r.get("mean"), "空白") for r in blanks],
                                       blank_ids=[r.get("electrode_id") for r in blanks],
                                       response_unit=yu, evidence=blank_evidence, independent=True)
    warnings = list(fit["warnings"])
    counts = sample_counts(rows)
    if any(not _known(r.get(k), k) for r in rows for k in ("batch", "analyte", "method")):
        warnings.append("批次、方法或分析物未填写，不能确认标定条件可比。")
    if counts["acquisitions"] is None:
        warnings.append("采集编号不完整，不能确认文件间是否来自同次采集。")
    if counts["electrodes"] is not None and counts["electrodes"] < len(rows):
        warnings.append("同一电极多次测量；曲线数不是独立电极数。")
    if not independent:
        warnings.append("仅描述拟合，未确认独立重复；不报告区间推断。")
    if limit is None:
        warnings.append("未验证独立空白噪声，不报告 LOD 或 LOQ。")
    if len(set(x)) < 3:
        warnings.append("仅有两个浓度水平，不能据此评估线性。")
    axis = f"log10(c / 1 {unit})" if model == "log10" else f"c / 1 {unit}"
    sensitivity_unit = f"{yu}/dec" if model == "log10" else f"{yu}/{unit}"
    result = {**fit, "model": model,
              "equation": f"y / 1 {yu} = {fit['slope']:.8g} × ({axis}) {fit['intercept']:+.8g}",
              "x": x, "y": y, "unit": yu, "concentrations": c, "sensitivity": fit["slope"],
              "sensitivity_unit": sensitivity_unit, "slope_unit": sensitivity_unit,
              "intercept_unit": yu, "counts": counts, "row_snapshot": [_snapshot(r) for r in rows],
              "blank_snapshot": [_snapshot(r) for r in blanks] if blanks is not None else [],
              "dataset_ids": [r["dataset_id"] for r in rows], "limits": limit,
              "warnings": warnings, "algorithm": "desktop.calibration/2"}
    json.dumps(result, allow_nan=False)
    return result
