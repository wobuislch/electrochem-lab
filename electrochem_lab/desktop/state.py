"""Provenance and validity rules. No Tk dependencies or automatic recalculation.

Immutable datasets/results share only large point vectors between undo snapshots.
The UI may edit metadata, replace/import a dataset or append a result, never edit
a vector in place. For authoritative actions we also verify its full trace digest.
"""
from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

from . import project
from .units import normalize

VALID = "当前有效"
HISTORICAL = "历史结果"
CONDITIONS = "实验条件已更新"
SOURCE = "数据来源或映射已更新"
PARAMS = "参数已修改"
RECALC = "需要重新计算"
FIT_PARAMS = "拟合参数已修改"
from .analysis import LIMIT_KEYS
# Deliberately omit descriptive notes, names, UI selection, line/plot style and file location.
_FIELDS = ("acquisition_id", "analyte", "concentration", "concentration_unit", "electrode_id", "sample_id", "batch_id",
           "group", "weight", "date", "number", "replicate_type", "replicate_id", "replicate",
           "instrument", "preparation", "operations", "switch_times", "order", "control", "custom")
_DEFAULTS = {"closed": "both", "smooth": "none", "baseline": "none", "mean_floor": 0,
             "width": 11, "degree": 2}
_TRACE_KEYS = ("project_id", "dataset_id", "mapping", "source_sha256", "trace_sha256",
               "x_unit", "y_unit", "source_method")


def snapshot(data):
    """Copy editable state; arrays are read-only and only ever replaced as a whole."""
    memo = {id(row[k]): row[k] for row in data["datasets"] + data["results"]
            for k in ("x", "y", "raw_y", "invalid_rows", "suspect_indices") if isinstance(row.get(k), list)}
    return deepcopy(data, memo)


def restore_snapshot(data, saved):
    """Undo/redo edits, not disk revisions or ownership of a recovery draft."""
    if data["id"] != saved["id"]:
        raise ValueError("不能将另一工程的撤销记录用于当前工程。")
    for key in ("revision", "saved_utc"):
        if key in data:
            saved[key] = data[key]
        else:
            saved.pop(key, None)
    if hasattr(data, "_origin") and hasattr(saved, "_origin"):
        saved._origin, saved._draft = data._origin, data._draft
    return saved


def dataset(data, ds, *, verify=False):
    """Freeze calculation inputs at dispatch. Never inherit a previous linked ELN's labels."""
    eid = ds.get("experiment_id") or None
    exp = next((e for e in data["experiments"] if e["id"] == eid), {})
    if eid and not exp:
        raise ValueError("关联实验不存在，请重新检查。")
    meta = deepcopy(ds.get("metadata") or {})
    # Instrument record is immutable file evidence, not a user-assigned
    # independent acquisition. A project label copied with a linked sample
    # must not masquerade as this project's own identity.
    if exp:
        for k in (*_FIELDS, "batch", "project_id"):
            meta.pop(k, None)
        meta.update({k: deepcopy(exp[k]) for k in _FIELDS if k in exp})
        if "batch_id" in exp or "batch" in exp:
            meta["batch"] = meta["batch_id"] = exp.get("batch_id", exp.get("batch"))
    meta["project_id"] = data["id"]
    method = ds.get("method") or exp.get("method") or ""
    trace = ds.get("trace_sha256")
    if verify or not trace:
        current = project.trace_digest(ds)
        if trace and current != trace:
            raise ValueError("映射列与导入时不一致，请重新导入为新曲线。")
        trace = current
    evidence = {"schema": 1, "project_id": data["id"], "dataset_id": ds["id"],
                "experiment_id": eid, "method": method, "source_method": ds.get("method"),
                "experiment_method": exp.get("method") or "",
                "source_project_label": (ds.get("metadata") or {}).get("project_id"),
                "conditions": {k: deepcopy(meta[k]) for k in (*_FIELDS, "batch",
                                                             "instrument_record", "project_id")
                               if k in meta and meta[k] not in ("", None, {})},
                "mapping": deepcopy(ds.get("mapping") or {}), "source_sha256": (ds.get("source") or {}).get("sha256"),
                "trace_sha256": trace, "x_unit": ds.get("x_unit"), "y_unit": ds.get("y_unit")}
    return {**ds, "metadata": meta, "method": method, "_dependency": evidence}


def _params(opts):
    """Account for effective defaults; dormant filter parameters and the fit model do not affect a window."""
    keys = {k: v for k, v in opts.items() if k != "model" and v not in (None, "")}
    p = {**_DEFAULTS, **keys}
    if p["smooth"] != "savgol":
        p.pop("degree")
    if p["smooth"] == "none":
        p.pop("width")
    return p


def _input_status(data, row, *, verify=False):
    dep = row.get("dependency") or {}
    if dep.get("schema") != 1 or dep.get("project_id") != data["id"]:
        return RECALC
    ds = next((d for d in data["datasets"] if d["id"] == row.get("dataset_id")), None)
    if not ds:
        return SOURCE
    try:
        current = dataset(data, ds, verify=verify)["_dependency"]
    except ValueError:
        return SOURCE
    if any(current[k] != dep.get(k) for k in _TRACE_KEYS):
        return SOURCE
    if any(current[k] != dep.get(k) for k in ("experiment_id", "conditions", "method",
                                               "experiment_method", "source_project_label")):
        return CONDITIONS
    return VALID


def rows(data, run_id=None):
    """Return frozen records, including stale results. Never use this alone to authorize a fit/export."""
    if run_id is None:
        run_id = data["settings"].get("active_run")
    return [r for r in data["results"] if r.get("run_id") == run_id and "dataset_id" in r]


def status(data, row, opts, *, verify=False):
    if not row.get("run_id") or row["run_id"] != data["settings"].get("active_run"):
        return HISTORICAL
    reason = _input_status(data, row, verify=verify)
    if reason != VALID:
        return reason
    dep = row["dependency"]
    if "requested" not in dep:
        return RECALC
    if opts is None or _params(dep["requested"]) != _params(opts):
        return PARAMS
    return VALID


def require_current(data, opts, ids=None, *, verify=True):
    """Return the exact selected rows of this run, or fail closed. No fallback to partial data."""
    chosen = None if ids is None else set(ids)
    result = [r for r in rows(data) if chosen is None or r["dataset_id"] in chosen]
    actual = {r["dataset_id"] for r in result}
    if not actual or len(actual) != len(result) or (chosen is not None and actual != chosen):
        raise ValueError("所选曲线本轮未完整分析，或存在重复。请重新选择并更新分析。")
    for row in result:
        reason = status(data, row, opts, verify=verify)
        if reason != VALID:
            raise ValueError(f"{row.get('name', '')}：{reason}，请先更新分析。")
    return result


def _check_result(data, row, opts, template):
    reason = _input_status(data, row, verify=True)
    if reason != VALID:
        raise ValueError(f"任务期间{reason}，本次计算未应用。")
    dep = row["dependency"]
    method = str(dep["method"]).strip().replace("–", "-")
    exp_method = str(dep["experiment_method"]).strip().replace("–", "-")
    if exp_method and method and method.casefold() != exp_method.casefold():
        raise ValueError("实验记录中的方法与数据来源不一致，请先核对。")
    if (normalize(row.get("x_unit")) != normalize(dep["x_unit"])
            or normalize(row.get("unit")) != normalize(dep["y_unit"])
            or row.get("source_sha256") != dep["source_sha256"]
            or (row.get("experiment_id") or None) != dep["experiment_id"]):
        raise ValueError("分析结果与原始曲线身份或单位不一致。")
    p = _params(opts)
    # Empty start/end mean full support; analyze records actual effective endpoints.
    for k in ("start", "end"):
        p.setdefault(k, row[k])
    if p != _params(row["params"]) or (template is not None and _params(template["analysis"]) != p):
        raise ValueError("计算参数与提交快照不一致，请重新执行。")


def add_run(data, rows, opts, form, template=None):
    """Only call after the whole job succeeds and the controller confirms cancellation/epoch."""
    rows = list(rows)
    if not rows or len({r["dataset_id"] for r in rows}) != len(rows):
        raise ValueError("无结果或同轮中重复数据，未写入分析。")
    batch, now = uuid4().hex, project._now()
    pending = []
    for r in rows:
        _check_result(data, r, opts, template)
        dep = {**deepcopy(r["dependency"]), "requested": deepcopy(opts), "workflow": deepcopy(template)}
        pending.append({**r, "run_id": batch, "run_utc": now, "dependency": dep})
    limits = {k: opts[k] for k in LIMIT_KEYS if opts.get(k) is not None}
    if 0 < len(limits) < len(LIMIT_KEYS):
        raise ValueError("稳定性门槛须同时设置或全部留空。")
    saved_form = deepcopy(form)
    if opts.get("mean_floor"):
        saved_form["mean_floor"] = str(opts["mean_floor"])
    data["results"].extend(pending)
    data["settings"].update(active_run=batch, form=saved_form, limits=limits)
    data["settings"].pop("fit", None)
    data["settings"].pop("failed_fit_reference", None)
    _event(data, "分析选中区间", run_id=batch, run_utc=now,
           dataset_ids=[r["dataset_id"] for r in pending])
    return batch


def _event(data, name, **fields):
    """Attach to a controller's fresh change record, or create one for service-only clients."""
    hist = data["history"]
    if not hist or hist[-1].get("event") not in (name, "应用工作流") or "run_id" in hist[-1]:
        hist.append({"event": name, "at": project._now()})
    hist[-1].update(fields)


def _fit_inputs(fit, chosen):
    """Fit must carry the IDs and the actual numeric input of the linked window rows."""
    by_id = {r["dataset_id"]: r for r in chosen}
    ids = fit["dataset_ids"]
    ordered = [by_id[i] for i in ids]
    if (len(ids) != len(by_id) or len(ids) != len(set(ids))
            or fit["concentrations"] != [float(r["concentration"]) for r in ordered]
            or fit["y"] != [float(r["mean"]) for r in ordered]):
        raise ValueError("标曲输入与关联分析不一致。")
    saved = fit.get("row_snapshot") or ()
    keys = ("dataset_id", "experiment_id", "run_id", "algorithm", "method", "source_sha256",
            "result_sha256", "trace_sha256", "mapping", "params", "unit", "concentration_unit", "weight")
    if len(saved) != len(ordered) or any(
            old.get(k) != new.get(k) for old, new in zip(saved, ordered) for k in keys):
        raise ValueError("标曲输入快照与当前分析批次不一致。")
    return [r["result_sha256"] for r in ordered]


def add_fit(data, fit, opts):
    chosen = require_current(data, opts, fit["dataset_ids"])
    linked = {**deepcopy(fit), "run_id": data["settings"]["active_run"], "fit_id": uuid4().hex,
              "fit_utc": project._now(), "result_hashes": _fit_inputs(fit, chosen)}
    data["settings"]["fit"] = linked
    data["settings"].pop("failed_fit_reference", None)
    data["settings"].setdefault("form", {})["model"] = fit["model"]
    _event(data, "描述性标曲", run_id=linked["run_id"], fit=deepcopy(linked))
    return linked


def fit_status(data, opts, model, *, verify=False, ids=None):
    fit = data["settings"].get("fit") or {}
    if not fit.get("fit_id") or fit.get("run_id") != data["settings"].get("active_run"):
        return RECALC
    if model != fit.get("model"):
        return FIT_PARAMS
    if data["settings"].get("failed_fit_reference") == fit["fit_id"]:
        return "最近拟合未成功；上次标曲只能从历史查看"
    fitted_ids = set(fit.get("dataset_ids") or ())
    if ids is not None and set(ids) != fitted_ids:
        return "当前选择与上次拟合组不同；上次标曲只能从历史查看"
    ids=fitted_ids
    chosen = [r for r in rows(data) if r["dataset_id"] in ids]
    if not ids or {r["dataset_id"] for r in chosen} != ids:
        return RECALC
    for row in chosen:
        reason = status(data, row, opts, verify=verify)
        if reason != VALID:
            return reason
    try:
        if fit["result_hashes"] != _fit_inputs(fit, chosen):
            return RECALC
    except (KeyError, TypeError, ValueError):
        return RECALC
    return VALID


def require_fit(data, opts, model, *, ids=None):
    reason = fit_status(data, opts, model, verify=True, ids=ids)
    if reason != VALID:
        raise ValueError(f"标曲：{reason}，请按当前条件重新分析并拟合。")
    return data["settings"]["fit"]

