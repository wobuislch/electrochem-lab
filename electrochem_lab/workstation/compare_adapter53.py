"""Read only the existing workstation graph. Do not load an external path.

An explicitly chosen, still valid historical fit is not the most recent fit.
The current analysis screen's selection is never promoted or modified.
"""
from __future__ import annotations

from datetime import datetime
import math
from pathlib import PureWindowsPath

from ..desktop import analysis, project, state, units
from .compare53 import _digest, _json
from .lab_records import _DISPLAY
from .lab_trace import LabTrace
from .service import _view


def _label(item):
    return " · ".join(dict.fromkeys(item[k] for k in ("code", "name") if item.get(k)))


def _fields(obj, keys):
    return {k: obj[k] for k in keys.split() if obj.get(k) not in ("", None, [], {})}


def _conditions(origin):
    record = origin.get("record") or {}
    info = origin.get("conditions") or {}
    custom = info.get("custom") or {}
    effective = custom.get("conditions51", {}) if isinstance(custom, dict) else {}
    actual = _fields(record, "conditions parameters temperature potential location instrument")
    if not (actual.get("parameters") or any(analysis._known(obj.get(k))
            for obj in (actual, effective, origin.get("acquisition") or {})
            for k in ("conditions", "temperature", "potential"))):
        return ""  # Do not take a planned condition or preparation as an actual measurement.
    items = {
        "实际": actual,
        "分析采用": effective,
        "采集": _fields(origin.get("acquisition") or {}, "conditions parameters instrument"),
        "制备": _fields(origin.get("batch") or {}, "method parameters conditions steps material_ids"),
        "样品": _fields(origin.get("sample") or {}, "conditions type properties"),
        "电极": _fields(origin.get("electrode") or {}, "substrate area area_unit modification"),
    }
    return _json({k: v for k, v in items.items() if v})


def _signature(obj):
    # Editing prose must not change saved scientific facts. Status changes on
    # confirmed acquisitions or failures are different from descriptive prose.
    return {k: v for k, v in (obj or {}).items() if k not in _DISPLAY or k == "status"}


def _source(origin, row, events):
    q = origin.get("acquisition") or {}
    record = origin.get("record") or {}
    plan = origin.get("plan") or {}
    src = origin["source"]
    fields = dict(dataset_id=origin["dataset_id"],
                  filename=PureWindowsPath(src.get("path") or "").name,
                  sha256=src["sha256"], trace_sha256=origin["trace_sha256"],
                  result_sha256=origin["result_sha256"], mapping=origin["mapping"],
                  conditions=_conditions(origin), planned_conditions=plan.get("conditions", ""),
                  plan_id=plan.get("id", ""), plan_version=plan.get("updated_utc", ""),
                  deviation=record.get("change_reason", ""), repeat_id=q.get("replicate_id", ""),
                  repeat_kind=q.get("repeat_type", ""), acquisition_confirmed=q.get("status") == "已确认",
                  parameters=origin["params"], n=row["n"], raw_mean=row["raw_stats"]["mean"],
                  selected_sha256=row["history"][0]["selected_sha256"],
                  warnings=row.get("warnings", []), algorithm=row["algorithm"])
    for field, name in (("record", "experiment"), ("batch", "batch"), ("sample", "sample"),
                        ("electrode", "electrode"), ("acquisition", "acquisition")):
        item = origin.get(field) or {}
        fields[name + "_id"] = item.get("id", "")
        fields[name] = _label(item)
    key = fields["experiment_id"], fields["sample_id"]
    for event in events.get(key, ()):
        if (event["at"] and datetime.fromisoformat(event["at"]) <= datetime.fromisoformat(row["run_utc"])
                and event["plan_id"] == fields["plan_id"] and event["batch_id"] == fields["batch_id"]):
            fields.update(_fields(event, "row_id event_id planned_code plan_version"))
            if event["action"] == "replace":
                fields["replacement_reason"] = event["reason"]
    return fields


def _settings(fit, rows):
    # Use the existing engine's semantics, not dict equality on dormant SG
    # options. The original, unmodified options also travel with every source.
    row = rows[0]
    params = state._params(row["params"])
    return dict(window=[row["start"], row["end"]], closed=row["closed"], statistic="mean",
                level="per_dataset", window_unit=row["x_unit"], parameters=params,
                analysis_algorithm=row["algorithm"], fit_algorithm=fit["algorithm"],
                response_kind=row["kind"], n=row["n"], time_sha256=_digest(row["x"]),
                fit_method=fit["method"].lower(), weighted=fit["method"] != "OLS")


def _data_status(projected, fit, opts, failed, verify):
    """Re-use state.fit_status scoped to this explicit run in a detached view."""
    if fit["fit_id"] in failed:
        return "最近重新拟合失败，此份旧标曲不能作为新结果。"
    scope = dict(projected, settings={**projected["settings"], "active_run": fit["run_id"], "fit": fit})
    reason = state.fit_status(scope, opts, fit["model"], ids=fit["dataset_ids"], verify=verify)
    return "" if reason == state.VALID else reason


def _checked_fit(run, rows):
    fit = run["fit"]
    ids = fit["dataset_ids"]
    if not ids or len(ids) != len(set(ids)) or fit["n"] != len(ids):
        raise ValueError("标曲输入数或身份冲突。")
    for key in ("x", "y", "concentrations", "fitted", "residuals", "weights", "row_snapshot"):
        if len(fit[key]) != len(ids):
            raise ValueError("拟合数据、来源和残差必须逐项对应。")
    if fit["method"] == "OLS" and any(type(x) not in (int, float) or x != 1 for x in fit["weights"]):
        raise ValueError("普通最小二乘拟合含非单位权重。")
    if (fit["method"] == "WLS") != (fit["model"] == "weighted"):
        raise ValueError("拟合方法与模型记录冲突。")
    analysis.calibration_axes(fit)
    unit, response = analysis._check_group(rows, False)
    if (unit != units.normalize(fit["concentration_unit"]) or response != units.normalize(fit["unit"])
            or units.normalize(rows[0]["x_unit"]) != "s"):
        raise ValueError("拟合单位与所选窗口或浓度不一致。")
    for row, origin, saved, x, concentration in zip(
            rows, run["inputs"], fit["row_snapshot"], fit["x"], fit["concentrations"], strict=True):
        expected = math.log10(concentration) if fit["model"] == "log10" else concentration
        if not math.isclose(x, expected, rel_tol=2e-15, abs_tol=0):
            raise ValueError("浓度与坐标变换不符。")
        if (row["dataset_id"] != origin["dataset_id"]
                or (origin.get("record") or {}).get("id") != row.get("record_id")
                or origin["conditions"] != row["dependency"]["conditions"]
                or origin["params"] != row["params"] or origin["result_sha256"] != row["result_sha256"]
                or origin["source"]["sha256"] != row["source_sha256"]
                or any(saved.get(k) != row.get(k) for k in (
                    "analyte", "acquisition_id", "sample_id", "electrode_id", "concentration", "mean",
                    "batch_id", "project_id", "replicate_type", "kind", "n"))):
            raise ValueError("拟合来源与冻结窗口记录不一致。")


class CompareSource:
    """Service adapter for a single open project, with no write access."""

    def __init__(self, service):
        self.service = service

    @property
    def project_id(self):
        return self.service.project["id"]

    def comparison_records(self):
        return self._read()

    def verify_comparison(self, snapshot):
        # Authoritative operation: also verify full trace and archive hashes,
        # restricted to the two selected fit subsets. No external files opened.
        wanted = {(s["run_id"], s["fit_id"]): s["source_digest"] for s in snapshot["series"]}
        verified = self._read(wanted)
        if (len(verified) != len(wanted) or any(
                not r["current"] or _digest(r) != wanted[(r["run_id"], r["fit_id"])] for r in verified)):
            raise ValueError("比较来源发生变化，不能发布。")

    def _read(self, wanted=None):
        svc = self.service
        trace = LabTrace(svc)
        with svc._lock:
            data = svc.project
            projected = _view(data)
            datasets = {ds["id"]: ds for ds in data["datasets"]}
            results = {(r["run_id"], r["dataset_id"]): r for r in data["results"] if r.get("run_id")}
            failed = {e.get("previous_fit_id") for e in data["history"]
                      if e.get("event") == "拟合未成功，上一组仅供历史查看"}
            failed.add(data["settings"].get("failed_fit_reference"))
            extra = data.get("extra53", {})
            failed.update(extra.get("failed_fit_ids", []))
            events = {}
            for event in extra.get("matrix", {}).get("history", []):
                if event["action"] != "defer" and event["sample_id"] and event["project_id"] == data["id"]:
                    events.setdefault((event["experiment_id"], event["sample_id"]), []).append(event)
            records = []
            for rid, full in data["lab52"]["run_links"].items():
                for fid in full["fits"]:
                    if wanted is not None and (rid, fid) not in wanted:
                        continue
                    try:
                        run = trace.result(rid, fid)
                        rows = [results[rid, key] for key in run["fit"]["dataset_ids"]]
                        if rid != run["fit"]["run_id"] or fid != run["fit"]["fit_id"]:
                            raise ValueError("标曲标识与登记索引不符。")
                        selected = set(run["fit"]["dataset_ids"])
                        excluded = [dict(dataset_id=i["dataset_id"], reason="该次分析中未选入此标曲；未另记原因")
                                    for i in full["inputs"] if i["dataset_id"] not in selected]
                        record = self._record(trace, run, rows, datasets, projected, failed, events,
                                              verify=wanted is not None)
                        records.append(dict(record, excluded=excluded))
                    except (KeyError, IndexError, TypeError, AttributeError, ArithmeticError) as err:
                        raise ValueError("冻结拟合字段缺失或损坏，无法可靠定位来源。") from err
            return records

    def _record(self, trace, run, rows, datasets, projected, failed, events, verify):
        fit = run["fit"]
        _checked_fit(run, rows)
        reason = _data_status(projected, fit, run["params"], failed, verify)
        historical = (projected["settings"].get("fit") or {}).get("fit_id") != fit["fit_id"]
        warnings = list(fit["warnings"])
        if historical:
            warnings.append("显式选取当时记录，不代表当前拟合槽。")
        points, sources = [], []
        for i, (row, origin) in enumerate(zip(rows, run["inputs"], strict=True)):
            did = row["dataset_id"]
            if verify:
                project.archived_bytes(datasets[did])
                if (analysis._digest(row["x"], row["y"]) != row["result_sha256"]
                        or analysis._digest(row["x"], row["raw_y"]) != row["history"][0]["selected_sha256"]):
                    raise ValueError("分析窗口数据摘要不符。")
            live = trace.dataset(did)
            if any(_signature(origin.get(key)) != _signature(live.get(key)) for key in
                   ("record", "batch", "electrode", "sample", "acquisition", "plan")):
                reason = reason or "关联实验、样品、制备批次或采集已更新。"
            if (origin.get("record") or {}).get("status") in {"失败", "作废", "已作废"}:
                reason = reason or "该记录为失败或作废实验。"
            points.append(dict(x=fit["concentrations"][i], y=fit["y"][i],
                               predicted=fit["fitted"][i], residual=fit["residuals"][i], dataset_ids=[did]))
            sources.append(_source(origin, row, events))
            warnings.extend(row.get("warnings", []))
        if reason:
            warnings.append(reason)
        return dict(project_id=self.project_id, run_id=fit["run_id"], fit_id=fit["fit_id"],
                    historical=historical, current=not reason, fit_time=fit["fit_utc"],
                    label="、".join(dict.fromkeys(s["experiment"] for s in sources)) or "未关联实验",
                    model=fit["model"], method=units.normalize_method(rows[0]["method"]),
                    analyte=analysis._known(rows[0].get("analyte"), "analyte"),
                    x_unit=fit["concentration_unit"], y_unit=fit["unit"], slope=fit["slope"],
                    intercept=fit["intercept"], r2=fit["r2"], settings=_settings(fit, rows),
                    requested=run["params"], workflow_id=run.get("workflow_id"),
                    algorithm=fit["algorithm"], fit_hash=_digest(fit), weights=fit["weights"],
                    points=points, sources=sources, warnings=list(dict.fromkeys(warnings)))

