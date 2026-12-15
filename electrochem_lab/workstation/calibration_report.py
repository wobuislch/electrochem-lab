"""Self-contained descriptive calibration tables for the workstation.

All fields come from an authorized fit and its own frozen run, never from a
currently selected ELN, another run or the current state of an input widget.
"""
from __future__ import annotations

from ..desktop import analysis, project, state

IDENTITY_FIELDS = ("project_id","record_id","sample_id","electrode_id","batch_id","acquisition_id","replicate_id")


def exact_identities(row):
    """A JSON object lets a CSV reader recover exact IDs despite sheet escaping."""
    return {k: row.get(k) for k in IDENTITY_FIELDS if row.get(k) not in (None,"")}


CONDITION_FIELDS = ("conditions", "temperature", "potential", "location")
CONDITION_WARNING = "实验条件记录不一致或部分缺失；请核对原始记录，确认条件可比后再解释标曲。"


def with_conditions(metadata):
    """Save the effective condition fields in the existing dependency snapshot."""
    extra = {k: metadata[k] for k in CONDITION_FIELDS if metadata.get(k) not in ("", None)}
    if extra:
        return {**metadata, "custom": {"conditions51": extra, "custom": metadata.get("custom")}}
    return metadata


def _conditions(row):
    custom = row["dependency"]["conditions"].get("custom")
    values = custom.get("conditions51") if isinstance(custom, dict) else None
    return {k: values[k] for k in CONDITION_FIELDS if isinstance(values, dict) and k in values}


def with_condition_warning(fit, rows):
    """Free-text differences flag a review, never imply a mechanism or bar a fit.

    Limit this comparison to *fitted* curves. An old project can be viewed
    without modifying either its historical record or the active saved fit.
    """
    warnings = fit["warnings"]
    if CONDITION_WARNING not in warnings:
        selected = set(fit["dataset_ids"])
        observed = set()
        for row in rows:
            if row["dataset_id"] not in selected:
                continue
            condition = {k: v.strip() if isinstance(v, str) else v
                         for k, v in _conditions(row).items()}
            observed.add(project._dump({k: v for k, v in condition.items() if v not in ("", None)}))
            if len(observed) > 1:
                return {**fit, "warnings": [*warnings, CONDITION_WARNING]}
    return fit


def records(data, fit):
    """Keep the original column prefix; repeat context so a row can travel alone."""
    linked = {d["id"]: d.get("experiment_id") for d in data["datasets"]}
    rows = {r["dataset_id"]: r for r in state.rows(data, fit["run_id"])}
    axes = analysis.calibration_axes(fit)
    base = {k: fit.get(k) for k in ("model", "unit", "concentration_unit", "slope",
                                     "slope_unit", "intercept", "r2", "fit_id", "run_id")}
    provenance = ("project_id", "sample_id", "electrode_id", "acquisition_id",
                  "source_sha256", "trace_sha256", "result_sha256", "method",
                  "start", "end", "closed")
    result = []
    for i, did in enumerate(fit["dataset_ids"]):
        row = rows[did]
        if row.get("record_id") != linked[did]:
            raise ValueError("标曲与实验记录归属不一致，请重新分析并拟合。")
        params = row["params"]
        smooth = params["smooth"]
        conditions = _conditions(row)
        # The run snapshot holds the effective ELN + acquisition overrides.
        # Legacy "replicate" is a separate field, not evidence for an absent ID.
        frozen = row["dependency"]["conditions"]
        workflow = row["dependency"].get("workflow") or {}
        result.append(dict(
            base, **{k: row.get(k) for k in provenance},
            record_id=linked[did], batch_id=row.get("batch"),
            x=fit["x"][i], x_axis=axes["x_label"], x_unit=axes["x_unit"],
            concentration=fit["concentrations"][i], dataset_id=did,
            weight=row.get("weight") if fit["model"] == "weighted" else None,
            response=fit["y"][i], fitted=fit["fitted"][i],
            residual=fit["residuals"][i], export_status="当前标曲",
            # x_unit is the calibration coordinate, NOT the selected time unit.
            analyte=row.get("analyte"), kind=row["kind"], response_statistic="window_mean",
            window_unit=row["x_unit"], first_x=row["first_x"], last_x=row["last_x"], n=row["n"],
            raw_mean=row["raw_stats"]["mean"], baseline=params["baseline"], smooth=smooth,
            width=params["width"] if smooth != "none" else None,
            degree=params["degree"] if smooth == "savgol" else None,
            analysis_params=params, effective_limits=row["effective_limits"],
            analysis_warnings=row["warnings"], analysis_algorithm=row["algorithm"],
            mapping=row["mapping"], selected_sha256=row["history"][0]["selected_sha256"],
            run_utc=row["run_utc"], workflow_name=workflow.get("name"),
            conditions=conditions.get("conditions"), condition_fields=conditions,
            replicate_type=frozen.get("replicate_type", row.get("replicate_type")),
            replicate=row.get("replicate"),
            fit_method=fit["method"], fit_algorithm=fit["algorithm"], fit_utc=fit["fit_utc"],
            independent=fit["independent"], fit_counts=fit["counts"], fit_warnings=fit["warnings"],
            replicate_id=frozen.get("replicate_id"),
        ))
        if "lab52" in data:
            result[-1]["identity_utf8_json"]=exact_identities(result[-1])
    return result
