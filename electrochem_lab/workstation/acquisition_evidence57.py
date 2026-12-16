"""Explicit acquisition and curve evidence for one execution, with no source-path reads."""
from __future__ import annotations

from collections import Counter
from pathlib import PureWindowsPath
import re

from ..desktop import project as core
from .compare_policy531 import _EXPORT_COPIES, _REPEATS, known
from .lab_records import _bind, _chain, _LINK, record_view

_SHA = re.compile(r"[0-9a-fA-F]{64}")
_SCOPE = "仅核对工程内归档字节与登记 SHA-256、已映射曲线与登记摘要；不重解析、不读取外部原件，不确认采集身份、实验事实或统计独立性。"


def _sha(value):
    return value.lower() if isinstance(value,str) and _SHA.fullmatch(value) else ""


def _scope(project, experiment_id):
    if not isinstance(experiment_id,str) or not experiment_id.strip():
        raise ValueError("请选择本工程已登记的准确执行记录。")
    return record_view(project,experiment_id)


def _curve(dataset, source_counts, trace_counts):
    source = dataset.get("source") or {}
    source_sha, trace_sha = _sha(source.get("sha256")), _sha(dataset.get("trace_sha256"))
    path = source.get("path") or ""
    return dict(
        id=dataset["id"],dataset_id=dataset["id"],name=dataset.get("name",""),
        filename=PureWindowsPath(path).name if isinstance(path,str) else "",
        acquisition_id="",x_unit=dataset.get("x_unit",""),y_unit=dataset.get("y_unit",""),
        sha256=source_sha,trace_sha256=trace_sha,n=len(dataset.get("x",())),
        archive_state=("unverified" if source_sha and source.get("archive_b64") else "missing"),
        trace_state="unverified" if trace_sha else "missing",
        duplicate_source_count=max(0,source_counts[source_sha]-1) if source_sha else 0,
        duplicate_trace_count=max(0,trace_counts[trace_sha]-1) if trace_sha else 0,
        binding_state="unbound",binding_reason="尚无明确采集关联；不按文件名、重复编号或数值猜配。",
    )


def _identified_item(lab, raw):
    aid = raw["id"]
    issues = []
    chain_known = True
    try:
        identity = _chain(lab,raw)
    except (ValueError, KeyError, TypeError) as exc:
        identity = raw
        chain_known = False
        issues.append("采集登记身份链无法核对：" + str(exc))
    if raw.get("status") != "已确认":
        issues.append("采集登记尚未确认或标记为无效。")
    repeat, rep_id = raw.get("repeat_type") or "",raw.get("replicate_id") or ""
    if repeat not in _REPEATS | _EXPORT_COPIES or not known(rep_id):
        issues.append("重复类别或编号待核；不从数据条数推断独立实验。")
    elif repeat in _EXPORT_COPIES:
        issues.append("已登记为重复导出或同曲线的不同分析区间；不算新采集。")
    labels = {}
    for field, table, title in (("sample","samples","样品"),("electrode","electrodes","电极"),
                                ("batch","batches","制备批次")):
        oid = identity.get(field+"_id") or ""
        linked = lab[table].get(oid) or {}
        labels[field+"_id"] = oid
        labels[field] = " · ".join(dict.fromkeys(linked[k] for k in ("code","name") if linked.get(k)))
        if not linked:
            issues.append(f"采集登记未完整提供{title}身份，请按显式关联逐项核对。")
    batch_status = (lab["batches"].get(labels["batch_id"]) or {}).get("status","")
    if batch_status != "已完成" and labels["batch_id"]:
        issues.append("制备批次未登记完成（或已失败），不得视作普通资料就绪。")
    return dict(id=aid,acquisition_id=aid,batch_status=batch_status,code=raw.get("code",""),name=raw.get("name",""),
                status=raw.get("status",""),method=raw.get("method",""),
                repeat_type=repeat,replicate_id=rep_id,experiment_id=raw["experiment_id"],
                dataset_ids=[],datasets=[],issues=issues,cross_scope_conflicts=0,
                identity_complete=chain_known and all(labels[k] for k in ("sample_id","electrode_id","batch_id")),
                minimum_ready=False,**labels)


def _link_state(project, dataset, link, acquisition_ids, experiment_id):
    """Classify an already explicit edge, never bind or fall back to nearby labels."""
    if link is None:
        return "unbound","这条曲线尚未关联采集。"
    if (not isinstance(link,dict) or link.get("dataset_id") != dataset["id"]
            or link.get("id") != dataset["id"] or link.get("experiment_id") != experiment_id):
        return "conflict","数据端与采集登记的执行或数据 ID 不一致。"
    aid = link.get("acquisition_id")
    if not aid:
        return "unbound","已有样品或执行标签，但尚无明确采集关联。"
    if aid not in acquisition_ids:
        return "conflict","关联的采集不属于这条执行、未登记执行归属，或采集已缺失。"
    try:
        expected = _bind(project,dataset,aid,{k:link.get(k) for k in _LINK})
        if any(link.get(k,"") != v for k,v in expected.items()):
            return "conflict","当前曲线与登记的样品、电极或制备批次链不一致。"
    except (ValueError, KeyError, TypeError) as exc:
        return "conflict","这条曲线的现有采集链需核对：" + str(exc)
    return "linked",""


def inspect_acquisitions(service, experiment_id):
    """Read acquisition memberships and warnings; absence is never filled from old plans."""
    with service._lock:
        project = service.project
        _scope(project,experiment_id)
        lab = project["lab52"]
        links = lab["dataset_links"]
        datasets = project["datasets"]
        source_counts = Counter(_sha(d.get("source",{}).get("sha256")) for d in datasets)
        trace_counts = Counter(_sha(d.get("trace_sha256")) for d in datasets)
        items = {r["id"]:_identified_item(lab,r) for r in lab["acquisitions"].values()
                 if r.get("experiment_id") == experiment_id}
        unbound, conflicts, blockers = [], [], []
        outside = 0
        for d in datasets:
            did = d["id"]
            link = links.get(did)
            if d.get("experiment_id") != experiment_id:
                # Only count a conflicting edge. Do not disclose another
                # execution's labels, source paths or IDs via this view.
                if isinstance(link,dict):
                    claimed = link.get("acquisition_id")
                    if claimed in items:
                        items[claimed]["cross_scope_conflicts"] += 1
                    if link.get("experiment_id") == experiment_id or claimed in items:
                        outside += 1
                continue
            view = _curve(d,source_counts,trace_counts)
            state,why = _link_state(project,d,link,items,experiment_id)
            view["binding_state"], view["binding_reason"] = state,why
            if state == "linked":
                aid = link["acquisition_id"]
                view["acquisition_id"] = aid
                view.update({key:link.get(key,"") for key in ("sample_id","electrode_id","batch_id")})
                items[aid]["datasets"].append(view)
                items[aid]["dataset_ids"].append(did)
            elif state == "unbound":
                unbound.append(view)
            else:
                conflicts.append(view)
        for item in items.values():
            ncurves = len(item["datasets"])
            if ncurves > 1:
                item["issues"].append("同一采集有多个已关联数据集，保留逐条曲线，不把它们计成独立重复。")
            elif not ncurves:
                item["issues"].append("已登记采集，但尚无可核对的已关联曲线。")
            if item["cross_scope_conflicts"]:
                item["issues"].append("其他执行的曲线与本采集关联矛盾；已从列表排除，须人工核对。")
            for view in item["datasets"]:
                view.update(curves_for_acquisition=ncurves)
                if view["archive_state"] == "missing":
                    item["issues"].append("一条或多条曲线没有可核验的工程内归档。")
                if view["trace_state"] == "missing":
                    item["issues"].append("一条或多条曲线缺少已登记的映射数据摘要。")
            if any(view["duplicate_source_count"] or view["duplicate_trace_count"] for view in item["datasets"]):
                item["issues"].append("项目中存在相同归档摘要或相同映射曲线；不能据此猜测采集关系。")
            item["issues"] = list(dict.fromkeys(item["issues"]))
            item["minimum_ready"] = (
                item["status"] == "已确认" and item["batch_status"] == "已完成"
                and item["identity_complete"] and not item["cross_scope_conflicts"]
                and item["repeat_type"] in _REPEATS and known(item["replicate_id"])
                and bool(item["datasets"])
                and all(v["archive_state"] == "unverified" and v["trace_state"] == "unverified"
                        for v in item["datasets"])
            )
        if unbound:
            blockers.append("有曲线尚未关联明确采集；不会自动关联。")
        if conflicts or outside:
            blockers.append("存在执行或采集身份冲突；不会借用其他实验的曲线。")
        if not items:
            blockers.append("本执行尚无明确登记的采集。")
        elif not all(row["minimum_ready"] for row in items.values()):
            blockers.append("至少一条已登记采集缺身份、确认、重复层级、关联曲线或内归档资料。")
        counts = dict(acquisition_records=len(items),
                      confirmed_acquisition_records=sum(row["status"]=="已确认" for row in items.values()),
                      linked_datasets=sum(len(row["datasets"]) for row in items.values()),
                      unbound_datasets=len(unbound),conflicted_datasets=len(conflicts),
                      cross_scope_conflicts=outside,independent_n=None)
        return dict(project_id=project["id"],experiment_id=experiment_id,items=list(items.values()),
                    unbound_dataset_ids=[r["id"] for r in unbound],unbound_datasets=unbound,
                    conflicted_dataset_ids=[r["id"] for r in conflicts],conflicted_datasets=conflicts,
                    blockers=blockers,counts=counts,minimum_ready=not blockers,
                    readiness_scope="资料登记就绪不等于内档已经复核、实际条件已确认或科学比较可发布。")


def verify_archive(service, experiment_id, dataset_id):
    """Recompute two stored integrity claims for one same-execution curve only."""
    if not isinstance(dataset_id,str) or not dataset_id.strip():
        raise ValueError("请明确选择本次执行中要核验的一条曲线。")
    with service._lock:
        project = service.project
        _scope(project,experiment_id)
        found = [d for d in project["datasets"] if d["id"] == dataset_id]
        if len(found) != 1 or found[0].get("experiment_id") != experiment_id:
            raise ValueError("曲线不属于该执行或编号不唯一；不会按原文件名或其他实验替代。")
        d = found[0]
        lab = project["lab52"]
        known_acquisitions = {row["id"] for row in lab["acquisitions"].values()
                              if row.get("experiment_id") == experiment_id}
        state,reason = _link_state(project,d,lab["dataset_links"].get(dataset_id),
                                   known_acquisitions,experiment_id)
        if state == "conflict":
            raise ValueError("这条曲线的明确关联有冲突，不在当前执行中核验：" + reason)
        source = d.get("source") or {}
        sha,trace = _sha(source.get("sha256")),_sha(d.get("trace_sha256"))
        reasons = []
        if not sha or not source.get("archive_b64"):
            archive_state = "missing"
            reasons.append("缺少原始文件的工程内归档副本或有效摘要。")
        else:
            try:
                core.archived_bytes(d)
            except (ValueError, TypeError, KeyError, OverflowError) as exc:
                archive_state = "mismatch"
                reasons.append("工程内归档字节核验未通过：" + str(exc))
            else:
                archive_state = "verified"
        if not trace:
            trace_state = "missing"
            reasons.append("缺少映射曲线摘要，未补写。")
        else:
            try:
                equal = core.trace_digest(d) == trace
            except (ValueError, TypeError, KeyError, OverflowError):
                equal = False
            trace_state = "verified" if equal else "mismatch"
            if not equal:
                reasons.append("映射曲线、单位或列设置与登记摘要不一致。")
        return dict(project_id=project["id"],experiment_id=experiment_id,dataset_id=dataset_id,
                    verified=archive_state==trace_state=="verified",
                    archive_state=archive_state,trace_state=trace_state,sha256=sha,trace_sha256=trace,
                    scope=_SCOPE,reasons=reasons,reparsed=False,external_access=False)

