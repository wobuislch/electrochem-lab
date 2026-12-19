"""Phase 5.3: compare two explicit, frozen fit subsets; never fit or pool again.

Adapter protocol: service.project_id and service.comparison_records() yielding
one record per (project_id, run_id, fit_id), never the current fit slot. Sources
are the frozen members of THIS subset, not all curves in the run. Adapters must
supply live validity in 'current' and a revision or changed status for edited
dependencies. No instrument paths need to be read by this module.

All numeric x including log10 models are *physical concentrations*. Report
residual convention: observed minus predicted. Comparison is descriptive:
matching an x is not pairing observations nor establishing independence.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import re
from typing import Protocol
from uuid import uuid4

from ..desktop.analysis import _known


class ComparisonSource(Protocol):
    project_id: str

    def comparison_records(self):
        """Return frozen fit records and their explicit live validity."""
        ...


_SCHEMA = "ecl.compare.1"
_PROVENANCE_SCHEMA = "ecl.compare.2"
_METRICS = ("slope", "intercept", "r2", "observed", "predicted")
_SOURCE_FIELDS = ("dataset_id", "experiment_id", "experiment", "sample_id", "sample",
                  "electrode_id", "electrode", "batch_id", "batch", "acquisition_id",
                  "sha256", "conditions", "repeat_id", "repeat_kind")
_PREFIX = {"": 0, "m": -3, "u": -6, "n": -9, "p": -12, "f": -15}
_SCALES = {prefix + base: (dimension, power)
           for prefix, power in _PREFIX.items()
           for base, dimension in (("M", "molar"), ("mol/L", "molar"), ("g/L", "mass"),
                                   ("A", "current"), ("V", "potential"))}


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(",", ":"))


def _digest(obj):
    return sha256(_json(obj).encode("utf-8")).hexdigest()


def _text(value, field, *, optional=False):
    if not isinstance(value, str) or (not optional and not value.strip()):
        raise ValueError(f"{field} 必须为有效文本。")
    return value


def _num(value, field):
    if type(value) not in (int, float):
        raise ValueError(f"{field} 需要数值。")
    try:
        if math.isfinite(value):
            return float(value)
    except OverflowError:
        pass
    raise ValueError(f"{field} 必须为有限数。")


def _list(value, field):
    if not isinstance(value, list):
        raise ValueError(f"{field} 需要列表。")
    return value


def _record_id(rec):
    return _digest([_text(rec.get(k), k) for k in ("project_id", "run_id", "fit_id")])


def _indexed(service):
    project = _text(service.project_id, "项目 ID")
    records = {}
    for rec in service.comparison_records():
        if not isinstance(rec, dict) or rec.get("project_id") != project:
            raise ValueError("仅允许同一项目内的拟合记录。")
        key = _record_id(rec)
        if key in records:
            raise ValueError("同一分析下出现重复拟合 ID，无法可靠定位。")
        records[key] = rec
    return records


_IDENTITIES = ("dataset", "acquisition", "sample", "electrode", "batch", "experiment")


def _identity(src, key):
    value = src.get(key + "_id")
    if key == "acquisition" and src.get("acquisition_confirmed") is not True:
        return ""
    return _known(value) if isinstance(value, str) else ""


def _values(s, key):
    return {_identity(src, key) for src in s["sources"]} - {""}


def _counts(sources):
    # Unresolved identities: count rows with no evidence, not inferred individuals.
    counts, unknown = {}, {}
    for key in _IDENTITIES:
        ids = [_identity(src, key) for src in sources]
        counts[key] = len(set(ids) - {""})
        unknown[key] = ids.count("")
    return dict(counts, unknown=unknown)


def _summary(rec):
    if (not isinstance(rec.get("sources"), list) or
            not all(isinstance(src, dict) for src in rec["sources"]) or
            not isinstance(rec.get("settings", {}), dict)):
        raise ValueError("拟合来源或参数格式错误。")
    def labels(field):
        return "、".join(dict.fromkeys(str(src.get(field) or "未登记")
                                  for src in rec["sources"]))

    result = {k: _text(rec.get(k, ""), k, optional=True)
              for k in ("project_id", "run_id", "fit_id", "analyte", "method",
                        "model", "x_unit", "y_unit")}
    settings = rec.get("settings") or {}
    span = settings.get("window")
    win = ("[{}, {}] s".format(*span) if isinstance(span, (list, tuple))
           and len(span) == 2 and settings.get("closed") == "both" else "窗口待核")
    return dict(result, id=_record_id(rec), label=rec.get("label") or rec["fit_id"],
                experiment=labels("experiment"), batch=labels("batch"), window=win,
                experiment_id=labels("experiment_id"), batch_id=labels("batch_id"),
                fit_time=_text(rec.get("fit_time", ""), "拟合时间", optional=True),
                historical=rec.get("historical") is True, current=rec.get("current") is True,
                warnings=list(_list(rec.get("warnings", []), "警告")))


def list_candidates(service):
    """A chooser must retain these opaque IDs; names and row positions are not keys."""
    return tuple(_summary(r) for r in _indexed(service).values())


def _fitted(s, x):
    x_value = math.log10(x) if s["model"] == "log10" else x
    return _num(s["slope"] * x_value + s["intercept"], "拟合响应")


def _check_points(s):
    if len(_list(s["points"], "标曲点")) < 2:
        raise ValueError("标曲至少需要两个浓度。")
    source_ids = []
    for src in _list(s["sources"], "来源"):
        if not isinstance(src, dict):
            raise ValueError("无效来源。")
        source_ids.append(_text(src.get("dataset_id"), "数据 ID"))
    used = []
    for p in s["points"]:
        if not isinstance(p, dict) or not _list(p.get("dataset_ids"), "标曲点来源"):
            raise ValueError("每个浓度必须有明确的输入曲线。")
        used.extend(_text(k, "标曲点来源") for k in p["dataset_ids"])
        x, y, predicted, residual = (_num(p.get(k), k) for k in ("x", "y", "predicted", "residual"))
        if x < 0 or (s["model"] == "log10" and x == 0):
            raise ValueError("浓度不能为负，对数标定要求浓度为正。")
        # Bound cancellation at near-zero responses in units of machine precision.
        scale = max(abs(y), abs(predicted), abs(s["intercept"]))
        tolerance = 64 * math.ulp(scale)
        if abs(y - predicted - residual) > tolerance:
            raise ValueError("残差必须为实测值减拟合值，请核查原标曲。")
        if s["model"] in ("linear", "log10") and abs(_fitted(s, x) - predicted) > tolerance:
            raise ValueError("预测值与拟合参数不符，请核查原标曲。")
    if len(set(source_ids)) != len(source_ids) or sorted(source_ids) != sorted(used):
        raise ValueError("拟合子集与标曲点来源不一致，或同一数据被重复计入。")
    if len(set(p["x"] for p in s["points"])) < 2:
        raise ValueError("缺少不同浓度。")


def _ols_issue(s):
    """Check supported unweighted OLS with an intercept, without replacing any fit.

    Centering around the first observation before taking a mean limits
    cancellation. Scale residuals and centered x, y by separate maxima before
    sums of products. Reject unresolved variation rather than relaxing checks.
    """
    config = s["settings"]
    if (config.get("weighting", "none") not in ("none", "uniform", None)
            or config.get("fit_method", "ols") != "ols"
            or config.get("weights") is not None or config.get("weighted", False)
            or config.get("intercept", True) is not True):
        return "仅支持无权重且带截距的普通最小二乘标曲。"
    if s["model"] not in ("linear", "log10"):
        return ""
    pts = s["points"]
    xs = [(math.log10(p["x"]) if s["model"] == "log10" else p["x"]) for p in pts]
    ys = [p["y"] for p in pts]

    def centered(seq):
        offset = [v - seq[0] for v in seq]
        if not all(map(math.isfinite, offset)):
            raise ValueError("标曲范围过大。")
        mean = math.fsum(x / len(seq) for x in offset)
        diffs = [v - mean for v in offset]
        scale = max(map(abs, diffs))
        if scale <= 64 * math.ulp(max(map(abs, seq))):
            raise ValueError("标曲浓度或响应无可分辨变化，R² 不可核验。")
        return [v / scale for v in diffs], scale

    x, _ = centered(xs)
    if s["r2"] is None:
        return "各浓度的窗口均值相同，斜率为 0，R² 无定义；不能用作此项比较。"
    y, sy = centered(ys)
    err = [p["residual"] / sy for p in pts]
    if not all(map(math.isfinite, err)) or max(map(abs, err)) > len(pts):
        raise ValueError("残差超过可核验范围。")
    # Fixed dimensionless checks; failures are never rewritten or re-fitted.
    expected = 1 - math.fsum(e*e for e in err) / math.fsum(t*t for t in y)
    if not math.isclose(expected, s["r2"], rel_tol=0, abs_tol=2e-12):
        raise ValueError("R² 与冻结实测值及残差不一致。")
    if (abs(math.fsum(err)) > 2e-12 * len(pts) or
            abs(math.fsum(t*e for t, e in zip(x, err))) > 2e-12 * len(pts)):
        raise ValueError("残差不满足带截距普通最小二乘拟合的正交条件。")
    return ""


def _series(raw, *, inspect_flat=False):
    # Stable, strict JSON copy. Keep the original ID and all source fields,
    # including frozen prep and ELN links if supplied. Never alias mutable inputs.
    try:
        rec = json.loads(_json(raw))
        s = _summary(rec)
    except (KeyError, TypeError, AttributeError, OverflowError, ValueError) as err:
        raise ValueError("拟合记录不是有效的有限 JSON 数据。") from err
    _text(s["label"], "名称")
    s.update(native_x_unit=s["x_unit"], native_y_unit=s["y_unit"],
             source_digest=_digest(rec), sources=rec.get("sources"), points=rec.get("points"),
             settings=rec.get("settings", {}), excluded=rec.get("excluded", []),
             observed=None, predicted=None)
    if not isinstance(s["settings"], dict):
        raise ValueError("未找到有效的标曲参数。")
    for k in ("slope", "intercept"):
        s[k] = _num(rec.get(k), k)
    # Only the read-only C chooser may inspect a specifically recorded null.
    # Missing R², NaN/inf, or an inconsistent non-flat null still fail closed.
    s["r2"] = (None if inspect_flat and "r2" in rec and rec["r2"] is None
               else _num(rec.get("r2"), "r2"))
    if s["r2"] is not None and s["r2"] > 1 + 1e-12:
        raise ValueError("R² 超过有效范围。")
    for warn in _list(rec.get("warnings", []), "科研警告"):
        _text(warn, "科研警告")
    _check_points(s)
    if s["r2"] is None and not (
            s["model"] in {"linear", "log10"} and s["slope"] == 0
            and all(p["y"] == p["predicted"] == s["intercept"] and p["residual"] == 0
                    for p in s["points"])):
        raise ValueError("R² 未登记，且冻结观测、拟合参数或残差不是同一恒定响应。")
    if "weights" in rec and s["settings"].get("fit_method", "ols") == "ols":
        weights = _list(rec["weights"], "拟合权重")
        if len(weights) != len(s["points"]) or any(_num(w, "权重") != 1 for w in weights):
            raise ValueError("普通最小二乘拟合需要逐点单位权重。")
    for src in s["sources"]:
        for k in _SOURCE_FIELDS:
            src[k] = _text(src.get(k, ""), k, optional=True)
    s["counts"] = _counts(s["sources"])
    for exc in _list(s["excluded"], "排除记录"):
        if not isinstance(exc, dict):
            raise ValueError("排除记录缺失。")
        _text(exc.get("dataset_id"), "排除 ID")
        _text(exc.get("reason"), "排除原因")
    if {i["dataset_id"] for i in s["sources"]} & {i["dataset_id"] for i in s["excluded"]}:
        raise ValueError("同一曲线同时列作参与和排除。")
    s["points"].sort(key=lambda p: p["x"])
    return s


def _unit(name):
    # Preserve case: e.g. M is not m, Na is not nA.
    return _SCALES.get(name.strip().replace("µ", "u").replace("μ", "u"))


def _shift(number, power):
    if power == 0:
        return number
    # Decimal power shifts on round-trippable text avoid introducing a second
    # rounding step for x (0.003 mM corresponds to 3 µM).
    significand, _, exponent = str(number).partition("e")
    scaled = _num(float(f"{significand}e{int(exponent or '0') + power}"), "换算值")
    if number and not scaled:
        raise ValueError("单位换算下溢。")
    return scaled


def _convert(s, ref):
    dx, dy = (_unit(s[key])[1] - _unit(ref[key])[1] for key in ("x_unit", "y_unit"))
    s["x_unit"], s["y_unit"] = ref["x_unit"], ref["y_unit"]
    if s["model"] == "linear":
        s["slope"] = _shift(s["slope"], dy - dx)
        s["intercept"] = _shift(s["intercept"], dy)
    else:
        # log10(x_ref) = log10(x_native) + dx. Scale of m is Y/decade.
        s["intercept"] = _shift(s["intercept"] - dx * s["slope"], dy)
        s["slope"] = _shift(s["slope"], dy)
    for p in s["points"]:
        p["x"] = _shift(p["x"], dx)
        for key in ("y", "predicted", "residual"):
            p[key] = _shift(p[key], dy)
    _check_points(s)


def _assess(a, b):
    blockers, review, warnings = [], [], []
    for name, label in (("method", "实验方法"), ("analyte", "分析物"), ("model", "拟合模型")):
        if not _known(a[name], name) or a[name].strip() != b[name].strip():
            blockers.append(f"{label}缺失或不一致。")
    if a["model"] not in ("linear", "log10") or b["model"] not in ("linear", "log10"):
        blockers.append("当前只支持线性或常用对数标曲。")
    for name, label, valid in (("x_unit", "浓度", {"molar", "mass"}),
                               ("y_unit", "响应", {"current", "potential"})):
        u, v = _unit(a[name]), _unit(b[name])
        if not u or not v or u[0] != v[0] or u[0] not in valid:
            blockers.append(f"{label}单位未知或量纲不同。")
    for key, label in (("window", "统计窗口"), ("closed", "端点规则"),
                       ("level", "汇总层级"), ("statistic", "读数定义")):
        val = a["settings"].get(key)
        if not val or val != b["settings"].get(key):
            blockers.append(f"{label}未确认或不一致。")
    if a["settings"] != b["settings"] and not blockers:
        blockers.append("分析参数不一致。")

    def values(s, key):
        if key.endswith("_id"):
            return _values(s, key[:-3])
        if key == "sha256":
            return {src[key].lower() for src in s["sources"]}
        return {src[key] for src in s["sources"] if src[key].strip()}

    for tag, s in zip("AB", (a, b)):
        warnings.extend(f"{tag}：{w}" for w in s["warnings"])
        issue = _ols_issue(s)
        if issue:
            blockers.append(f"{tag}：{issue}")
        if not s["current"]:
            blockers.append(f"{tag} 为历史结果或最新拟合无效，请重新核验。")
        span = s["settings"].get("window")
        if (not isinstance(span, list) or len(span) != 2 or
                _num(span[1], "统计窗终点") < _num(span[0], "统计窗起点") or
                s["settings"].get("closed") != "both"):
            blockers.append(f"{tag} 缺少已确认的双闭时间窗。")
        for key, label in (("experiment_id", "实验"), ("batch_id", "批次")):
            if len(values(s, key)) != 1 or s["counts"]["unknown"][key[:-3]]:
                blockers.append(f"{tag} 的{label}不完整或混合。")
        for key, label in (("sample_id", "样品"), ("electrode_id", "电极"),
                           ("acquisition_id", "采集")):
            if s["counts"]["unknown"][key[:-3]]:
                blockers.append(f"{tag} 缺少{label}身份。")
        if any(not re.fullmatch(r"[0-9a-fA-F]{64}", src["sha256"]) for src in s["sources"]):
            blockers.append(f"{tag} 原始文件哈希缺失或无效。")
        for key in ("acquisition_id", "sha256"):
            if len(values(s, key)) != len(s["sources"]):
                blockers.append(f"{tag} 有重复或未确认的采集/文件。")
                break
        if any(not _known(src["conditions"]) for src in s["sources"]):
            blockers.append(f"{tag} 实际实验条件不完整。")
        if len(values(s, "conditions")) > 1:
            review.append(f"{tag} 组内实际条件存在差异。")
        if any(not _known(src["repeat_kind"]) or not _known(src["repeat_id"])
               for src in s["sources"]):
            blockers.append(f"{tag} 重复编号或重复类型未明确。")
        if s["excluded"]:
            warnings.append(f"{tag} 有排除数据，请核对排除原因。")
    if any(values(a, key) & values(b, key) for key in ("dataset_id", "acquisition_id", "sha256")):
        blockers.append("两组共用曲线、采集或文件内容，不得作为独立实验比较。")
    if values(a, "conditions") != values(b, "conditions"):
        review.append("两组实际实验条件不同。")
    if values(a, "repeat_kind") != values(b, "repeat_kind"):
        blockers.append("两组重复类型不同。")
    if any(values(a, key) & values(b, key) for key in ("sample_id", "electrode_id")):
        blockers.append("两组包含相同样品或电极，不能视作独立重复。")
    if not blockers:
        if a["x_unit"] != b["x_unit"] or a["y_unit"] != b["y_unit"]:
            warnings.append(f"B 已由 {b['x_unit']}、{b['y_unit']} 换算至 A 的单位。")
        _convert(b, a)
        xa, xb = ({p["x"] for p in s["points"]} for s in (a, b))
        if xa != xb:
            blockers.append("浓度范围或实测水平不同，不允许裁剪、插值或按顺序配对。")
        if not xa & xb:
            blockers.append("没有共同实测浓度。")
        if any(len({p["x"] for p in s["points"]}) != len(s["points"]) for s in (a, b)):
            blockers.append("同一浓度有多条未汇总记录，不能按顺序配对。")
        elif xa == xb and [len(p["dataset_ids"]) for p in a["points"]] != [
                len(p["dataset_ids"]) for p in b["points"]]:
            blockers.append("各浓度的输入数不同。")
    warnings.append("仅为描述性对照。相同浓度不代表配对或独立重复，不能据此判定显著性、等效性或机理。")
    return blockers, review, warnings

def _difference(a, b):
    def delta(x, y):
        if x is None or y is None:
            return None
        return _num(y - x, "差值")

    out = {k: delta(a[k], b[k]) for k in _METRICS}
    # Both groups have unique and identical physical levels, sorted only in copies.
    out["id"] = b["id"]
    out["points"] = [dict(x=pa["x"], **{k: delta(pa[k], pb[k])
                                         for k in ("y", "predicted", "residual")})
                     for pa, pb in zip(a["points"], b["points"], strict=True)]
    return out


def _evaluate(raw, *, title, target_x, confirmation, schema=_SCHEMA, inspect_flat_c=False):
    a_raw, b_raw = raw
    a, b = _series(a_raw), _series(b_raw, inspect_flat=inspect_flat_c)
    if a["project_id"] != b["project_id"] or a["id"] == b["id"]:
        raise ValueError("请选择同一项目内两份不同的拟合。")
    title = _text(title, "标题", optional=True).strip() or f'{a["label"]} 与 {b["label"]}'
    confirmation = _text(confirmation, "条件差异说明", optional=True).strip()
    if target_x is not None:
        target_x = _num(target_x, "目标浓度")
        if target_x < 0:
            raise ValueError("浓度不能为负。")
    blockers, review, warnings = _assess(a, b)
    extra = {}
    if schema == _PROVENANCE_SCHEMA:
        from .compare_policy531 import known, qualify
        issues, method_review, notices, details, diagnostic = qualify(a, b)
        blockers.extend(issues)
        review.extend(method_review)
        warnings.extend(notices)
        if confirmation and not known(confirmation):
            # A placeholder is not a user's scientific explanation.
            confirmation = ""
        if any(row.get("run_evidence_frozen") is not True
               for group in (a, b) for row in group["sources"]):
            eligibility = "historical"
        elif diagnostic:
            eligibility = "diagnostic"
        elif not a["current"] or not b["current"]:
            eligibility = "historical"
        elif blockers or (review and not confirmation):
            eligibility = "draft"
        else:
            eligibility = "publishable"
        extra.update(eligibility=eligibility, blocker_details=details)
    elif schema != _SCHEMA:
        raise ValueError("不支持的比较记录版本。")
    compatible = not blockers and (not review or bool(confirmation))
    if not compatible:
        # Side-by-side only. Always show the original units and numbers here.
        b = _series(raw[1], inspect_flat=inspect_flat_c)
    elif target_x is not None:
        for series in (a, b):
            match = next((p for p in series["points"] if p["x"] == target_x), None)
            if match:
                series["observed"], series["predicted"] = match["y"], match["predicted"]
            else:
                warnings.append("目标浓度没有实测标曲点；不插值、不外推，指标留空。")
                break
    return dict(schema=schema, project_id=a["project_id"], reference_id=a["id"],
                title=title, target_x=target_x, x_unit=a["x_unit"], y_unit=a["y_unit"],
                counts=_counts(a["sources"] + b["sources"]),
                overlap={key: len(_values(a, key) & _values(b, key)) for key in _IDENTITIES},
                series=[a, b], deltas=[_difference(a, b)] if compatible else [],
                warnings=warnings, blockers=blockers, requires_confirmation=review,
                confirmation=confirmation, compatible=compatible, publishable=compatible, **extra)


def build_comparison(service, ids, *, reference_id=None, title="", target_x=None,
                     confirmation=""):
    """Return detached evidence: A is the reference, all differences are B−A.

    Unsupported comparisons return a blocked side-by-side summary. Missing or
    inconsistent identities/values raise; neither case falls back to an old fit.
    """
    ids = list(ids)
    if len(ids) != 2 or any(not isinstance(i, str) for i in ids) or ids[0] == ids[1]:
        raise ValueError("请明确选择两份不同的拟合。")
    if reference_id is not None:
        if reference_id not in ids:
            raise ValueError("参照组不在所选拟合中。")
        if ids[0] != reference_id:
            ids.reverse()
    by_id = _indexed(service)
    if any(i not in by_id for i in ids):
        raise ValueError("原拟合不存在，不能使用其它拟合替代。")
    raw = json.loads(_json([by_id[i] for i in ids]))
    schema = _PROVENANCE_SCHEMA if getattr(service, "comparison_policy", 1) == 2 else _SCHEMA
    snapshot = _evaluate(raw, title=title, target_x=target_x, confirmation=confirmation, schema=schema)
    snapshot.update(id=uuid4().hex, created_at=datetime.now(timezone.utc).isoformat(),
                    native_records=raw)
    snapshot["digest"] = _digest(snapshot)
    return snapshot


def validate_snapshot(snapshot):
    """Offline check and deterministic replay on *frozen* inputs, not live data.

    This verifies internal consistency only. An unkeyed digest does not establish
    authenticity. Recheck against active project records separately for export.
    """
    if not isinstance(snapshot, dict):
        raise ValueError("比较记录必须是对象。")
    try:
        body = dict(snapshot)
        if body.pop("digest") != _digest(body):
            raise ValueError("比较记录摘要不符。")
        if not re.fullmatch("[0-9a-f]{32}", body.pop("id")):
            raise ValueError("比较记录 ID 无效。")
        if datetime.fromisoformat(body.pop("created_at")).tzinfo is None:
            raise ValueError("比较记录缺少时区。")
        native = _list(body.pop("native_records"), "冻结输入")
        replay = _evaluate(native, title=body["title"], target_x=body["target_x"],
                           confirmation=body["confirmation"], schema=body["schema"])
        if _json(body) != _json(replay):
            raise ValueError("冻结来源与比较结果不一致。")
    except (KeyError, AttributeError, TypeError, OverflowError) as err:
        raise ValueError("比较记录不完整或字段格式错误。") from err


def _source_matches(adapter, series, live, frozen):
    """Current-source comparison, without rewriting the archived proof."""
    if _digest(live) == series["source_digest"]:
        return True
    equivalence = getattr(adapter, "matches_source_display_only", None)
    return (callable(equivalence) and _digest(frozen) == series["source_digest"]
            and equivalence(live, frozen) is True)


def comparison_status(service, snapshot):
    """Does the original evidence still exist, unchanged and valid? No file IO."""
    validate_snapshot(snapshot)
    try:
        by_id = _indexed(service)
        unchanged = all(s["id"] in by_id and _source_matches(service, s, by_id[s["id"]], raw)
                        for s, raw in zip(snapshot["series"], snapshot["native_records"], strict=True))
        current = unchanged and all(s["current"] and by_id[s["id"]].get("current") is True
                                    for s in snapshot["series"])
    except (ValueError, TypeError, KeyError, AttributeError):
        unchanged = current = False
    warnings = list(snapshot["warnings"])
    strict = getattr(service, "comparison_policy", 1) == 2
    legacy = strict and snapshot["schema"] != _PROVENANCE_SCHEMA
    if legacy:
        current = False
        warnings.append("5.3 旧存档只读：旧格式不含 5.3.1 冻结条件证据，不允许普通导出。")
    if not current:
        warnings.append("历史比较：来源、实验条件或拟合状态已变化或无法核验。保留原记录，请重新分析。")
    if snapshot["requires_confirmation"] and not snapshot["confirmation"]:
        warnings.append("需要研究者说明实际条件的设计差异。")
    warnings.extend(snapshot["blockers"])
    status = dict(current=current, publishable=current and snapshot["publishable"], warnings=warnings)
    if strict or snapshot["schema"] == _PROVENANCE_SCHEMA:
        status["eligibility"] = ("historical" if legacy or not unchanged
                                 else snapshot["eligibility"])
        if status["eligibility"] != "publishable":
            status["publishable"] = False
    return status


def require_publishable(service, snapshot):
    """Call at save/export time instead of trusting a cached GUI state."""
    status = comparison_status(service, snapshot)
    if not status["publishable"]:
        raise ValueError("当前比较不能保存或导出：" + "；".join(status["warnings"]))
    if hasattr(service, "verify_comparison"):
        service.verify_comparison(snapshot)
    return status

