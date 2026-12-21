"""Explicit same-recipe reanalysis from a correction; no live mutation until commit."""
from __future__ import annotations

from concurrent.futures import CancelledError
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
from pathlib import PureWindowsPath
from uuid import uuid4
import math
import re

from ..desktop import analysis, project, state
from . import calibration_report
from .actual_conditions531 import planned_conflicts
from .compare53 import validate_snapshot
from .compare_adapter53 import _checked_fit
from .compare_policy531 import _REPEATS, inspected_facts, known
from .lab_records import record_view
from .lab_trace import _origin
from .service import _linked, _options, _view


def _digest(item):
    return sha256(project._dump(item)).hexdigest()


def _seal(item):
    return {**item, "digest": _digest(item)}


def _attested_binding(event):
    return event.get("new", {}).get("evidence_id")


def _event(data, correction_id):
    matches = [r for r in data["extra54"]["corrections"] if r.get("id") == correction_id]
    if len(matches) != 1 or matches[0].get("project_id") != data["id"]:
        raise ValueError("未找到本工程的这次登记更正。")
    return matches[0]


def _fit(data, run_id, fit_id):
    run = data["lab52"]["run_links"].get(run_id)
    fit = (run or {}).get("fits", {}).get(fit_id)
    if not fit or fit.get("fit_id") != fit_id or fit.get("run_id") != run_id:
        raise ValueError("未找到指定运行下的指定拟合。请按稳定编号选择，不使用最近拟合。")
    return run, fit


def _identities(origin):
    return {k: (origin.get(k) or {}).get("id") for k in
            ("record", "sample", "electrode", "batch", "acquisition")}


def _impact_has_fit(event, run_id, fit_id, datasets):
    """Only the impact captured at correction time, never infer a new parent."""
    return any(isinstance(x, dict) and x.get("run_id") == run_id and x.get("id") == fit_id
               and x.get("total_inputs") == len(datasets)
               and x.get("dataset_ids") == sorted(datasets)
               for x in event["impact"].get("fits", []))


def _preview(data, epoch, correction_id, run_id, fit_id):
    event = _event(data, correction_id)
    run, fit = _fit(data, run_id, fit_id)
    eid = event["record_id"]
    ids = list(fit["dataset_ids"])
    table = {x["dataset_id"]: x for x in run["inputs"]}
    frozen = data["extra531"]["run"].get(run_id, {})
    options = _options(run.get("params"))
    blockers = []
    if any((prior["correction_id"],prior["source_run_id"],prior["source_fit_id"]) ==
           (correction_id,run_id,fit_id) for prior in data["extra54"]["reanalysis"]):
        blockers.append("本次更正已从这一原拟合重算，请直接使用已登记的新拟合。")
    if (not ids or len(ids) != len(set(ids)) or any(i not in table for i in ids)
            or any(_identities(table[i])["record"] != eid for i in ids)):
        blockers.append("原标曲并非本次更正对应的单一执行记录，不能截取或混合重算。")
    if not _impact_has_fit(event, run_id, fit_id, ids):
        blockers.append("该运行和拟合不在本次更正冻结的影响范围。")
    if not all(i in frozen for i in ids):
        blockers.append("旧运行没有可核对的冻结来源，不从旧格式自动迁移重算。")
    if fit.get("model") not in {"linear", "log10"} or fit.get("method") != "OLS" or fit.get("independent"):
        blockers.append("只支持按原设置重算线性或常用对数的描述性普通最小二乘标曲。")
    current = data["extra531"]["facts"].get(eid)
    if not current or current != event["new"]:
        blockers.append("已有更新的更正或确认，不能用该条历史更正重算。")
    else:
        mode, values = inspected_facts(current, eid)
        record = record_view(data,eid)
        if (mode not in {"actual", "as_planned"} or not values.get("protocol") or
                (mode == "as_planned" and planned_conflicts(record,record.get("planned_snapshot") or {}))):
            blockers.append("当前尚无已确认的完整实际条件与实验方法，或已有书面差异待更正。")

    datasets = {d["id"]: d for d in data["datasets"]}
    for did in ids:
        if did not in datasets or did not in table:
            blockers.append("旧标曲的指定采集曲线已缺失。")
            continue
        present = _origin(data, datasets[did])
        old = table[did]
        if _identities(present) != _identities(old) or not all(_identities(old).values()):
            blockers.append("采集、样品、电极、批次或执行的身份已变化，不能自动重用原分组。")
        if any(present.get(k) != old.get(k) for k in ("mapping", "trace_sha256", "x_unit", "y_unit", "method")) or (
                present["source"].get("sha256") != old["source"].get("sha256")):
            blockers.append("映射、单位或来源摘要已变化，不能复用原分析。")
        if (present.get("batch") or {}).get("status") != "已完成" or (
                present.get("record") or {}).get("status") not in {"进行中","已完成","已归档"} or (
                present.get("acquisition") or {}).get("status") != "已确认":
            blockers.append("至少一条记录的采集、执行或制备状态不支持普通重算。")
        acq = present.get("acquisition") or {}
        if acq.get("repeat_type") not in _REPEATS or not known(acq.get("replicate_id")):
            blockers.append("至少一条曲线没有已确认的适用重复类型或编号。")
    blockers = list(dict.fromkeys(blockers))
    return dict(schema=1, project_id=data["id"], generation=epoch, correction_id=correction_id,
                record_id=eid, run_id=run_id, fit_id=fit_id, dataset_ids=ids, params=options,
                model=fit["model"], source_fit_sha256=_digest(fit),
                previous_workflow_id=run.get("workflow_id") or "",
                previous_workflow_sha256=_digest(run.get("workflow")),
                prior_evidence_ids=sorted({(frozen.get(i, {}).get("facts") or {}).get("evidence_id", "")
                                           for i in ids} - {""}),
                new_evidence_id=_attested_binding(event), blockers=blockers, can_apply=not blockers)


def preview_reanalysis(service, correction_id, run_id, fit_id):
    """Describe one exact old fit and the conditions for recomputing that fit."""
    with service._lock:
        return _preview(service.project, service.generation, correction_id, run_id, fit_id)


def reanalysis_candidates(service, correction_id):
    """List the impacted fits explicitly; no auto-selection or calculation."""
    with service._lock:
        data = service.project
        event = _event(data, correction_id)
        return [_preview(data, service.generation, correction_id, x["run_id"], x["id"])
                for x in event["impact"].get("fits", [])]


# Quantitative identity and grouping are outside this condition-correction path.
_CARRY_SAFE = ("analyte", "concentration", "concentration_unit", "sample_id", "electrode_id",
               "batch", "batch_id", "acquisition_id", "replicate", "replicate_id", "replicate_type",
               "project_id", "group", "weight")
_META_FIXED = _CARRY_SAFE + ("date", "number", "instrument", "preparation", "operations",
                             "switch_times", "order", "control", "instrument_record")


def _unchanged_compute(previous, current):
    a, b = previous["dependency"], current["_dependency"]
    if any(a[k] != b[k] for k in state._TRACE_KEYS + (
            "experiment_id","method","experiment_method","source_project_label")):
        raise ValueError("精确的曲线来源、技术、单位或身份已变化。")
    if any(a["conditions"].get(k) != b["conditions"].get(k) for k in _META_FIXED):
        raise ValueError("浓度、分组、制备或采集元数据另有变化；请手工建立新的分析口径。")
    if (analysis._digest(previous["x"], previous["y"]) != previous["result_sha256"] or
            analysis._digest(previous["x"], previous["raw_y"])
            != previous["history"][0]["selected_sha256"]):
        raise ValueError("原运行数据摘要不符，不能用作复算依据。")


def _check_reproduced(old, new):
    for key in ("dataset_ids","model","method","x_unit","unit","concentration_unit","algorithm","weights"):
        if old[key] != new[key]:
            raise ValueError("新拟合的模型、单位、输入顺序或计算算法与原设置不一致。")
    for key in ("slope", "intercept", "r2"):
        if not math.isclose(old[key], new[key], rel_tol=0, abs_tol=2e-12):
            raise ValueError("只更正条件不应改变数值；重算未通过原 2×10⁻¹² 容差。")
    for key in ("x","y","fitted","residuals"):
        if len(old[key]) != len(new[key]) or any(
                not math.isclose(v,w,rel_tol=0,abs_tol=2e-12) for v,w in zip(old[key],new[key],strict=True)):
            raise ValueError("只更正条件不应改变标曲数据或残差。")


def _cancelled(should_cancel):
    if should_cancel and should_cancel():
        raise CancelledError("已取消定向重算，未更改工程。")


def apply_reanalysis(service, preview, *, on_progress=None, should_cancel=None):
    """Atomically append a new run, fitted record and genealogy after explicit confirmation."""
    _cancelled(should_cancel)
    epoch, data = service._snapshot()
    try:
        check = _preview(data, epoch, preview["correction_id"], preview["run_id"], preview["fit_id"])
    except (KeyError, TypeError) as exc:
        raise ValueError("请选择本工程中已有的重算预览。") from exc
    if preview != check:
        raise ValueError("重算预览已过期或被更改。请重新核对本次更正及指定拟合。")
    if not check["can_apply"]:
        raise ValueError("；".join(check["blockers"]))
    options, ids = check["params"], check["dataset_ids"]
    old_run, old_fit = _fit(data, check["run_id"], check["fit_id"])
    old_rows = {r["dataset_id"]: r for r in data["results"] if r.get("run_id") == check["run_id"]}
    old_inputs = {r["dataset_id"]: r for r in old_run["inputs"]}
    ordered_rows = [old_rows[i] for i in ids]
    _checked_fit({"fit":old_fit,"inputs":[old_inputs[i] for i in ids]}, ordered_rows)
    if old_fit["result_hashes"] != state._fit_inputs(old_fit, ordered_rows):
        raise ValueError("原拟合登记与原统计窗口的摘要不一致。")
    projected = _view(data)
    incoming = _linked(projected, ids, verify=True)
    rows = []
    for previous, dataset in zip(ordered_rows, incoming, strict=True):
        _cancelled(should_cancel)
        project.archived_bytes(dataset)
        _unchanged_compute(previous, dataset)
        new = analysis.analyze(dataset, options)
        if (new["result_sha256"] != previous["result_sha256"] or
                new["history"][0]["selected_sha256"] != previous["history"][0]["selected_sha256"]
                or state._params(new["params"]) != state._params(previous["params"])):
            raise ValueError("原窗口、点掩码、单位或处理结果未精确复现；未追加任何结果。")
        new["record_id"] = check["record_id"]
        rows.append(new)
        if on_progress:
            on_progress(len(rows),len(incoming))
    _cancelled(should_cancel)

    # Use the frozen concrete parameters. A reused template may have been renamed,
    # updated or deleted; preserve its previous identity and hash in lineage only.
    rid = state.add_run(projected, rows, options, options)
    expanded = {**projected,"experiments":data["experiments"],"datasets":data["datasets"]}
    keys = set(service._freeze_run(expanded, rid))
    stats = state.require_current(projected, options, ids)
    fit = calibration_report.with_condition_warning(analysis.calibrate(stats, model=check["model"]), stats)
    new_fit = state.add_fit(projected,fit,options)
    _check_reproduced(old_fit,new_fit)
    keys.update(service._freeze_fit(expanded,new_fit))
    projected["settings"]["params51"] = deepcopy(options)
    log = _seal(dict(id=uuid4().hex, project_id=data["id"], record_id=check["record_id"],
                     correction_id=check["correction_id"], dataset_ids=list(ids),
                     source_run_id=check["run_id"], source_fit_id=check["fit_id"],
                     source_fit_sha256=check["source_fit_sha256"],
                     run_id=rid, fit_id=new_fit["fit_id"], fit_sha256=_digest(new_fit),
                     params=deepcopy(options), model=check["model"], at=project._now(),
                     previous_workflow_id=check["previous_workflow_id"],
                     previous_workflow_sha256=check["previous_workflow_sha256"],
                     previous_evidence_ids=check["prior_evidence_ids"],
                     new_evidence_id=check["new_evidence_id"]))
    projected["extra54"]["reanalysis"].append(log)
    projected["history"].append(dict(event="按更正定向重算", at=log["at"], reanalysis_id=log["id"],
                                     correction_id=log["correction_id"], run_id=rid, fit_id=log["fit_id"]))
    validate_reanalysis(expanded)
    with service._lock:
        _cancelled(should_cancel)
        service._confirm(epoch)
        publish_keys = {"settings", "results", "history", "extra54"} | keys
        live = service.project
        prior = {key: live[key] for key in publish_keys}
        counters = service.generation, service.dirty
        try:
            for key in publish_keys:
                live[key] = projected[key]
            service._change()
        except BaseException:
            # Reanalysis is a session registration, not a project save. A
            # failed final publish must leave no child fit, receipt or event.
            live.update(prior)
            service.generation, service.dirty = counters
            raise
    return deepcopy(log)


_LOG_FIELDS = {
    "id","project_id","record_id","correction_id","dataset_ids","source_run_id","source_fit_id",
    "source_fit_sha256","run_id","fit_id","fit_sha256","params","model","at","previous_workflow_id",
    "previous_workflow_sha256","previous_evidence_ids","new_evidence_id","digest",
}


def validate_reanalysis(data):
    """Validate detached genealogy against the actual parent, child and correction."""
    try:
        entries = data["extra54"]["reanalysis"]
        if not isinstance(entries, list):
            raise ValueError("定向重算登记格式不明。")
        events, seen, graph, scopes = {}, set(), {}, set()
        for r in entries:
            if not isinstance(r, dict) or set(r) != _LOG_FIELDS:
                raise ValueError("定向重算的登记字段或版本不支持。")
            plain = {k: v for k, v in r.items() if k != "digest"}
            if (r != _seal(plain) or r["project_id"] != data["id"] or r["id"] in seen
                    or not re.fullmatch("[0-9a-f]{32}", r["id"]) or
                    datetime.fromisoformat(r["at"]).utcoffset() is None):
                raise ValueError("定向重算的身份、摘要或时间无效。")
            seen.add(r["id"])
            xid = r["correction_id"]
            if xid not in events:
                events[xid] = _event(data,xid)
            event = events[xid]
            scope = xid, r["source_run_id"], r["source_fit_id"]
            if scope in scopes:
                raise ValueError("同次更正和同一原拟合的定向重算记录重复。")
            scopes.add(scope)
            old, source_fit = _fit(data,r["source_run_id"],r["source_fit_id"])
            new, child_fit = _fit(data,r["run_id"],r["fit_id"])
            capsules = data["extra531"]["run"][r["run_id"]]
            graph[r["run_id"]] = r["source_run_id"]
            if (len(graph) != len(seen) or r["source_run_id"] == r["run_id"]
                    or not _impact_has_fit(event,r["source_run_id"],r["source_fit_id"],r["dataset_ids"])
                    or event["record_id"] != r["record_id"]
                    or r["new_evidence_id"] != _attested_binding(event)
                    or r["source_fit_sha256"] != _digest(source_fit) or r["fit_sha256"] != _digest(child_fit)
                    or source_fit["dataset_ids"] != r["dataset_ids"] or child_fit["dataset_ids"] != r["dataset_ids"]
                    or source_fit["model"] != r["model"] or child_fit["model"] != r["model"]
                    or _options(old["params"]) != r["params"] or _options(new["params"]) != r["params"]
                    or sorted(capsules) != sorted(r["dataset_ids"])
                    or any(capsules[did]["facts"] != event["new"] for did in r["dataset_ids"])):
                raise ValueError("定向重算登记与原拟合、指定更正或新运行不一致。")
            _check_reproduced(source_fit,child_fit)
            if (r["previous_workflow_sha256"] != _digest(old.get("workflow"))
                    or r["previous_workflow_id"] != (old.get("workflow_id") or "")
                    or r["previous_evidence_ids"] != sorted({
                        (data["extra531"]["run"][r["source_run_id"]][did]["facts"] or {}).get("evidence_id","")
                        for did in r["dataset_ids"]} - {""})):
                raise ValueError("原工作流或条件前序证据不一致。")
        complete = set()
        for initial in graph:
            route = set()
            current = initial
            while current in graph and current not in complete:
                if current in route:
                    raise ValueError("定向重算的来源链不应形成闭环。")
                route.add(current)
                current = graph[current]
            complete.update(route)
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("定向重算登记字段缺失或损坏。") from exc


def _label(item):
    return " · ".join(dict.fromkeys(item[k] for k in ("code","name") if item.get(k)))


def _live_source(data, did):
    hit = next((d for d in data["datasets"] if d["id"] == did), None)
    if hit is None:
        return None
    origin = _origin(data, hit)
    rec = origin.get("record") or {}
    if not rec.get("id"):
        return None
    batch = origin.get("batch") or {}
    acq = origin.get("acquisition") or {}
    plan = origin.get("plan") or {}
    item = data["extra531"]["facts"].get(rec.get("id"))
    mode, scientific = inspected_facts(item, rec.get("id"))
    conflict = planned_conflicts(rec,plan) if mode=="as_planned" else ()
    if conflict:
        mode, scientific = "unconfirmed", {}
    protocol = scientific.get("protocol", "")
    source = dict(dataset_id=did, filename=PureWindowsPath(origin["source"].get("path") or "").name,
                  sha256=origin["source"].get("sha256"),
                  source_state="当前登记 · 未读取外部文件",
                  source_status="当前登记 · 未读取外部文件",
                  planned_conflicts=list(conflict),
                  conditions=scientific.get("conditions",""),
                  run_evidence_frozen=False,
                  condition_evidence=deepcopy(item) if mode!="unconfirmed" else None,
                  condition_status=mode, actual_protocol=protocol,
                  method_evidence=dict(status="confirmed" if protocol else "unconfirmed",
                                       protocol_planned=plan.get("method",""),
                                       protocol_recorded=rec.get("protocol","")),
                  planned_conditions=plan.get("conditions",""),
                  plan_id=plan.get("id",""), plan_version=plan.get("updated_utc",""),
                  deviation=rec.get("change_reason",""),
                  acquisition_status=acq.get("status",""), batch_status=batch.get("status",""),
                  record_status=rec.get("status",""), repeat_kind=acq.get("repeat_type",""),
                  repeat_id=acq.get("replicate_id",""))
    for name, label in (("record","experiment"),("sample","sample"),("electrode","electrode"),
                        ("batch","batch"),("acquisition","acquisition")):
        obj=origin.get(name) or {}
        source[label+"_id"]=obj.get("id","")
        source[label]=_label(obj)
    return source


def point_evidence_for_source(service, snapshot, frozen_source):
    """Separate frozen and current fields; never read external paths or promote the old record."""
    validate_snapshot(snapshot)
    matches = [r for s in snapshot["series"] for r in s["sources"] if r == frozen_source]
    if not matches:
        raise ValueError("请选择冻结比较中的一条精确数据来源。")
    did = frozen_source["dataset_id"]
    old = deepcopy(frozen_source)
    if snapshot["schema"] == "ecl.compare.1":
        old.update(conditions="",condition_evidence=None,condition_status="unconfirmed",actual_protocol="")
    with service._lock:
        data = service.project
        if snapshot["project_id"] != data["id"]:
            raise ValueError("比较记录不属于当前工程。")
        live = _live_source(data,did)
        if not live:
            return dict(at_analysis=old,current=None,changed_fields=[],corrections=[],
                        note="无法核对该曲线的当前记录；未按名称或文件猜配。")
        keys = ("experiment_id","sample_id","electrode_id","batch_id","acquisition_id","sha256",
                "condition_evidence","actual_protocol","condition_status","batch_status","record_status",
                "acquisition_status","repeat_kind","repeat_id","experiment","sample","electrode","batch","acquisition")
        changes = [k for k in keys if old.get(k) != live.get(k)]
        effects = [dict(id=c["id"], at=c["at"], record_id=c["record_id"],
                        previous=deepcopy(c["previous"]), new=deepcopy(c["new"]))
                   for c in data["extra54"]["corrections"]
                   if c["record_id"] in {old.get("experiment_id"),live.get("experiment_id")}
                   and did in c["impact"].get("dataset_ids",[])]
    return dict(at_analysis=old,current=live,changed_fields=changes,corrections=effects,
                note="当前登记另列，不改写当时的分析依据。")

