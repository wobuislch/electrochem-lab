"""Read only the existing workstation graph. Do not load an external path.

An explicitly chosen, still valid historical fit is not the most recent fit.
The current analysis screen's selection is never promoted or modified.
"""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
import math
from pathlib import PureWindowsPath

from ..desktop import analysis, project, state, units
from .actual_conditions531 import planned_conflicts
from .compare53 import _digest, _json, _source_matches
from .compare_policy531 import inspected_facts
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


def _source(origin, row, events, *, strict=False, proof=None):
    q = origin.get("acquisition") or {}
    record = origin.get("record") or {}
    plan = origin.get("plan") or {}
    src = origin["source"]
    fields = dict(dataset_id=origin["dataset_id"],
                  filename=PureWindowsPath(src.get("path") or "").name,
                  sha256=src["sha256"], trace_sha256=origin["trace_sha256"],
                  result_sha256=origin["result_sha256"], mapping=origin["mapping"],
                  conditions="" if strict else _conditions(origin), planned_conditions=plan.get("conditions", ""),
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
    if strict:
        _with_frozen_proof(fields, origin, proof)
        return fields
    key = fields["experiment_id"], fields["sample_id"]
    for event in events.get(key, ()):
        if (event["at"] and datetime.fromisoformat(event["at"]) <= datetime.fromisoformat(row["run_utc"])
                and event["plan_id"] == fields["plan_id"] and event["batch_id"] == fields["batch_id"]):
            fields.update(_fields(event, "row_id event_id planned_code plan_version"))
            if event["action"] == "replace":
                fields["replacement_reason"] = event["reason"]
    return fields


def _with_frozen_proof(fields, origin, proof):
    """Expose only evidence frozen with the window, never a later association."""
    has_proof = proof is not None
    if has_proof and (not isinstance(proof, dict) or set(proof) != {"facts", "matrix", "digest"}):
        raise ValueError("冻结科研依据不完整。")
    evidence = proof["facts"] if has_proof else None
    record = origin.get("record") or {}
    plan = origin.get("plan") or {}
    batch = origin.get("batch") or {}
    acquisition = origin.get("acquisition") or {}
    mode, scientific = inspected_facts(evidence, fields["experiment_id"])
    confirmed_protocol = scientific.pop("protocol", "")
    registered = record.get("protocol") or ""
    planned = plan.get("method") or ""
    conflicts = planned_conflicts(record, plan) if mode == "as_planned" else ()
    confirmed_mode = mode in ("as_planned", "actual") and not conflicts
    actual_protocol = confirmed_protocol if confirmed_mode else ""
    fields.update(
        run_evidence_frozen=has_proof,
        run_evidence_sha256=proof["digest"] if has_proof else "",
        condition_status="unconfirmed" if conflicts else mode,
        planned_conflicts=list(conflicts),
        condition_evidence=evidence,
        conditions=_json(scientific) if confirmed_mode else "",
        actual_protocol=actual_protocol,
        method_evidence=dict(
            status="confirmed" if actual_protocol else "unconfirmed",
            record_id=fields["experiment_id"], evidence_id=(evidence or {}).get("evidence_id", "")
            if confirmed_mode and confirmed_protocol else "",
            protocol_recorded=registered, protocol_planned=planned,
            plan_version=fields["plan_version"],
            provenance="冻结执行记录及条件确认；不以仪器技术标签替代实验方法。"),
        batch_status=batch.get("status", ""),
        record_status=record.get("status", ""),
        acquisition_status=acquisition.get("status", ""),
        frozen_analysis_input=origin.get("conditions"),
    )
    event = proof["matrix"] if has_proof else None
    if event:
        frozen = (event.get("project_id"), event.get("experiment_id"), event.get("sample_id"),
                  event.get("plan_id"), event.get("batch_id"))
        expected = ((origin.get("project") or {}).get("id"), fields["experiment_id"], fields["sample_id"],
                    fields["plan_id"], fields["batch_id"])
        if (frozen != expected or event.get("action") == "defer" or not event.get("event_id")
                or not event.get("confirmed_at")):
            raise ValueError("冻结登记事件与分析输入的实验、样品、计划或批次不符。")
        fields.update(_fields(event, "row_id event_id planned_code plan_version confirmed_at code"))
        fields["registration_evidence"] = event
        if event["action"] == "replace":
            fields["replacement_reason"] = event["reason"]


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
    def comparison_policy(self):
        return getattr(self.service, "comparison_policy", 1)

    @property
    def project_id(self):
        return self.service.project["id"]

    def comparison_records(self):
        return self._read()

    def matches_source_display_only(self, live, frozen):
        """Only 5.8+: distinguish the active slot badge from scientific provenance."""
        if getattr(self.service, "comparison_display_independent", False) is not True:
            return False
        if live.get("current") is not True or frozen.get("current") is not True:
            return False
        notice = "显式选取当时记录，不代表当前拟合槽。"
        def scientific(row):
            # No field affecting science is discarded. Only the live slot
            # badge and exactly its accompanying warning may differ.
            return {**row, "historical": False,
                    "warnings": [msg for msg in row["warnings"] if msg != notice]}
        return _json(scientific(live)) == _json(scientific(frozen))

    def verify_comparison(self, snapshot):
        # Authoritative operation: also verify full trace and archive hashes,
        # restricted to the two selected fit subsets. No external files opened.
        wanted = {(s["run_id"], s["fit_id"]):(s,native)
                  for s,native in zip(snapshot["series"],snapshot["native_records"],strict=True)}
        verified = self._read(wanted)
        if len(verified) != len(wanted):
            raise ValueError("比较来源发生变化，不能发布。")
        for rec in verified:
            series,native = wanted[(rec["run_id"],rec["fit_id"])]
            if not rec["current"] or not _source_matches(self,series,rec,native):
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
            extension = data.get("extra531", {})
            strict = self.comparison_policy == 2
            retired = set()
            if getattr(svc,"comparison_display_independent",False) is True:
                from .identity_impact58 import retired_identity_inputs
                retired = retired_identity_inputs(data)
            if not strict:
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
                        record = self._record(
                            trace, run, rows, datasets, projected, failed, events,
                            verify=wanted is not None, strict=strict,
                            proof=extension.get("run", {}).get(rid, {}),
                            facts=extension.get("facts", {}), retired=retired)
                        records.append(dict(record, excluded=excluded))
                    except (KeyError, IndexError, TypeError, AttributeError, ArithmeticError) as err:
                        raise ValueError("冻结拟合字段缺失或损坏，无法可靠定位来源。") from err
            return records

    def _record(self, trace, run, rows, datasets, projected, failed, events, *,
                verify, strict, proof, facts, retired):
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
            if (fit["run_id"],did) in retired:
                reason = reason or "此拟合使用了后来更正关联的曲线；即使恢复旧编号，仍须新运行。"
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
            run_proof = proof.get(did)
            if strict and run_proof is not None:
                expected = sha256(project._dump([self.project_id, fit["run_id"], did,
                                                run_proof["facts"], run_proof["matrix"]])).hexdigest()
                if run_proof.get("digest") != expected:
                    raise ValueError("分析时冻结的条件或登记依据摘要不一致。")
            source = _source(origin, row, events, strict=strict, proof=run_proof)
            if strict and source["run_evidence_frozen"] and (
                    source["condition_evidence"] != facts.get(source["experiment_id"])):
                reason = reason or "实验条件确认依据已更新；请在新依据下重新分析。"
            sources.append(source)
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

