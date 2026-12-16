"""Exact dependency impact of an explicit, same-execution curve binding correction."""
from __future__ import annotations

from pathlib import PureWindowsPath

_LIMITS = (
    "只列本工程内已有稳定关联的已冻结结果和登记导出；未登记或外部文件的影响未知。",
    "受影响的是身份与科学依据，不重写原曲线、旧拟合、旧比较或已经输出的文件。",
    "同一原运行中的其他拟合，只有实际输入包含此曲线才认作直接受影响；未受此更正波及不等于已通过其他核验。",
)
_IDS = ("record","acquisition","sample","electrode","batch")


def _selected(project, dataset_id):
    if not isinstance(dataset_id,str) or not dataset_id.strip():
        raise ValueError("请明确选择当前工程中要更正的一条曲线。")
    rows = [d for d in project["datasets"] if d["id"] == dataset_id]
    if len(rows) != 1 or not rows[0].get("experiment_id"):
        raise ValueError("此曲线不在当前已登记的执行中，或数据标识不唯一。")
    return rows[0]


def _look(lab, kind, oid):
    table = "batches" if kind == "batch" else kind + "s"
    return lab[table].get(oid) or {}


def _label(row):
    return " · ".join(dict.fromkeys(row[k] for k in ("code","name") if row.get(k)))


def identity_snapshot(project, dataset_id, *, link=None):
    """Return only the exact registration identities, not a guessed sample or source path.

    The optional link is the staged, fully validated result of the transaction's
    existing native binding validator. This function does not authorize it.
    """
    d = _selected(project,dataset_id)
    lab = project["lab52"]
    raw = lab["dataset_links"].get(dataset_id) if link is None else link
    eid = d["experiment_id"]
    if (not isinstance(raw,dict) or raw.get("id") != dataset_id
            or raw.get("dataset_id") != dataset_id or raw.get("experiment_id") != eid):
        raise ValueError("曲线关联与当前登记的执行不一致，不能从名称补身份。")
    result = dict(dataset_id=dataset_id,experiment_id=eid,
                  sha256=d["source"].get("sha256",""),trace_sha256=d.get("trace_sha256",""))
    for kind in _IDS[1:]:
        key = kind+"_id"
        oid = raw.get(key) or ""
        row = _look(lab,kind,oid)
        if oid and (not row or row.get("id") != oid):
            raise ValueError("曲线的关联对象已缺失，不能使用近似名称替代。")
        result[key],result[kind] = oid,_label(row)
    q = _look(lab,"acquisition",result["acquisition_id"])
    if not q or q.get("experiment_id") != eid:
        raise ValueError("仅支持已经绑定、采集明确属于同一执行的曲线。")
    return dict(result,repeat_type=q.get("repeat_type",""),replicate_id=q.get("replicate_id",""))


def _frozen_ancestor(origin, did, eid, current):
    historical = (origin.get("record") or {}).get("id") != eid
    historical |= any((origin.get(kind) or {}).get("id","") != (current.get(kind+"_id") or "")
                      for kind in _IDS[1:])
    historical |= (origin.get("source") or {}).get("sha256") != current.get("sha256")
    historical |= origin.get("trace_sha256") != current.get("trace_sha256")
    return dict(dataset_id=did,
                experiment_id=(origin.get("record") or {}).get("id",""),
                acquisition_id=(origin.get("acquisition") or {}).get("id",""),
                sample_id=(origin.get("sample") or {}).get("id",""),
                electrode_id=(origin.get("electrode") or {}).get("id",""),
                batch_id=(origin.get("batch") or {}).get("id",""),
                already_history=bool(historical))


def identity_binding_impact(project, dataset_id):
    """List direct frozen dependencies of exactly one imported dataset.

    No current-slot flags, filenames, digests or shared run names establish
    identity membership. A mixed run is scoped to each fit's actual input list.
    """
    current = identity_snapshot(project,dataset_id)
    eid = current["experiment_id"]
    lab = project["lab52"]
    results,runs,fits,unaffected,comparisons,exports = [],[],[],[],[],[]
    affected_fits = set()
    retired = retired_identity_inputs(project)
    for rid, row in sorted(lab["run_links"].items()):
        match = [r for r in row["inputs"] if r["dataset_id"] == dataset_id]
        if not match:
            continue
        if len(match) != 1:
            raise ValueError("一个历史运行重复登记同一条曲线，须核对后再更正。")
        ancestor = _frozen_ancestor(match[0],dataset_id,eid,current)
        ancestor["already_history"] |= (rid,dataset_id) in retired
        count = len(row["inputs"])
        runs.append(dict(id=rid,at=row.get("at",""),dataset_ids=[dataset_id],total_inputs=count,
                         already_history=ancestor["already_history"],frozen_source=ancestor))
        for fid, f in sorted(row["fits"].items()):
            ids = list(f["dataset_ids"])
            entry = dict(id=fid,run_id=rid,model=f.get("model",""),
                         dataset_ids=[dataset_id] if dataset_id in ids else ids,total_inputs=len(ids))
            if dataset_id in ids:
                affected_fits.add((rid,fid))
                fits.append(entry)
            else:
                unaffected.append(entry)
    for row in project["results"]:
        if row.get("dataset_id") == dataset_id and row.get("run_id"):
            results.append(dict(run_id=row["run_id"],dataset_id=dataset_id,
                                result_sha256=row.get("result_sha256","")))
    results.sort(key=lambda row:row["run_id"])
    for row in project["extra53"]["comparisons"]:
        snap = row["snapshot"]
        hits = sorted({
            s["fit_id"] for s in snap["series"]
            if (s["run_id"],s["fit_id"]) in affected_fits
            or any(p.get("dataset_id")==dataset_id for p in s.get("sources",()))
        })
        if hits:
            comparisons.append(dict(id=row["entry_id"],snapshot_id=snap["id"],
                                    at=row.get("recorded_at",""),fit_ids=hits))
    for xid,row in sorted(lab["figures"].items()):
        rid, fid = row.get("run_id"), row.get("fit_id")
        if (rid,fid) not in affected_fits and dataset_id not in row.get("dataset_ids",()):
            continue
        exports.append(dict(id=xid,name=PureWindowsPath(row.get("name") or "").name,at=row.get("at",""),
                            run_id=rid,fit_id=fid,sha256=row.get("sha256","")))
    return dict(dataset_id=dataset_id,experiment_id=eid,runs=runs,fits=fits,unaffected_fits=unaffected,
                comparisons=comparisons,tracked_exports=exports,results=results,limitations=list(_LIMITS))


def identity_rebind_impact(project, dataset_id):
    """An explicit alias for the correction service."""
    return identity_binding_impact(project,dataset_id)


def retired_identity_inputs(project):
    """Return exact run/dataset pairs retired by a committed correction.

    Returning to a previous acquisition ID is another correction, not evidence
    that an old run once again reflects a currently selected analysis.
    """
    return {(r["id"], e["dataset_id"])
            for e in project.get("extra58",{}).get("identity_rebinds",())
            for r in e["impact"]["runs"] if e["dataset_id"] in r["dataset_ids"]}


def identity_review_needed(project, run_id, dataset_ids=None):
    selected = None if dataset_ids is None else set(dataset_ids)
    return any(rid == run_id and (selected is None or did in selected)
               for rid,did in retired_identity_inputs(project))
