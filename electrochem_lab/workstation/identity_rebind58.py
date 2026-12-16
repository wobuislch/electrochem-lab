"""Audited same-execution correction of one already linked curve, not a sample edit."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
import re
from unicodedata import normalize
from uuid import uuid4

from ..desktop import project as core
from ..desktop.units import normalize_method
from .acquisition_evidence57 import verify_archive
from .actual_conditions531 import _UNKNOWN, _known_text, _plain
from .compare_policy531 import _REPEATS, known
from .continuation_source56 import _lineage
from .identity_impact58 import identity_rebind_impact, identity_snapshot
from .lab_records import _LINK, _chain, _key, _retire, bind_dataset, record_view

_ID = re.compile(r"[0-9a-f]{32}")
_SHA = re.compile(r"[0-9a-f]{64}")
_PATH = re.compile(r"[a-z]:[\\/]|\\\\[^\\]+\\|[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_TABLES = {"acquisition_id": "acquisitions", "sample_id": "samples",
           "electrode_id": "electrodes", "batch_id": "batches"}
LABEL_FIELDS = frozenset({*_TABLES, "replicate_id", "replicate_type"})
_LINK_FIELDS = frozenset({"id", "dataset_id", "acquisition_id", *_LINK})
_CONTENT = frozenset({
    "project_id", "experiment_id", "dataset_id", "before", "after", "before_identity", "after_identity",
    "identity_labels_before", "identity_labels_after", "label_origins_before", "label_origins_after",
    "source_sha256", "trace_sha256", "impact", "actor", "reason", "previous_id",
})
_PROPOSAL = _CONTENT | {"window_key", "generation", "warnings", "token"}
_EVENT = _CONTENT | {"id", "confirmed_at", "digest"}
_WARNINGS = (
    "只更正明确选择的一条曲线与既有已确认采集的关系；不更改采集、样品、电极、批次或原始数值。",
    "改动后受影响的既有分析、比较或导出仅作历史，不自动重算、发布或覆盖。",
)


def _sha(value):
    return sha256(core._dump(value)).hexdigest()


def _valid(regex, value):
    return isinstance(value, str) and regex.fullmatch(value) is not None


def _note(actor, reason):
    actor = _known_text(actor, "更正确认人", 80)
    reason = _plain(reason, "核对依据与更正原因", 2000, multiline=True)
    checked = normalize("NFKC",reason).strip(" ，。；,.!?？！")
    if (not any(c.isalnum() for c in reason) or _UNKNOWN.fullmatch(checked)
            or checked in {"猜测", "猜的", "可能", "不确定", "未核实", "没核对", "按文件名猜配"}):
        raise ValueError("必须明示核对依据与更正原因，不能只填猜测或待核占位词。")
    if _PATH.search(actor) or _PATH.search(reason):
        raise ValueError("更正记录请填核对依据或本机登记编号，不抄入路径或网址。")
    return actor, reason


def _ext(p):
    ext = p.get("extra58")
    if (not isinstance(ext, dict) or not isinstance(ext.get("identity_rebinds"), list)
            or not isinstance(ext.get("label_origins"), dict)):
        raise ValueError("需独立 5.8 工程的更正审计与标签来路结构。")
    return ext


def _labels(ds):
    return {key: ds["metadata"][key] for key in LABEL_FIELDS if key in ds["metadata"]}


def _by_curve(p, did):
    rows = [d for d in p["datasets"] if d["id"] == did]
    if len(rows) != 1:
        raise ValueError("该曲线不存在或数据 ID 不唯一。")
    return rows[0]


def _context(service, eid, did):
    p = service.project
    ext = _ext(p)
    if not _valid(_ID, eid) or not _valid(_ID, did):
        raise ValueError("请选择本工程确切执行与曲线的内部标识。")
    record = record_view(p, eid)
    if not record.get("plan_id"):
        raise ValueError("只支持有明确研究来路的 C 执行。")
    _lineage(p, record["plan_id"])
    d = _by_curve(p, did)
    if d.get("experiment_id") != eid:
        raise ValueError("曲线不属于所选的这次执行；不做跨实验更正。")
    old = p["lab52"]["dataset_links"].get(did)
    if (not isinstance(old, dict) or old.keys() != _LINK_FIELDS
            or old["id"] != did or old["dataset_id"] != did or old["experiment_id"] != eid
            or not _valid(_ID, old.get("acquisition_id"))):
        raise ValueError("只更正具有明确且已有采集绑定的曲线；未绑定先走原登记流程。")
    current_a = p["lab52"]["acquisitions"].get(old["acquisition_id"], {})
    if current_a.get("experiment_id") != eid or bind_dataset(
            p, did, old["acquisition_id"], **{k: old[k] for k in _LINK}) != old:
        raise ValueError("现有采集绑定不一致，请先核对，不猜测关系。")
    if not (_valid(_SHA, d.get("trace_sha256")) and _valid(_SHA, d["source"].get("sha256"))
            and d["source"].get("archive_b64")):
        raise ValueError("缺少曲线摘要或工程内归档；不进行更正。")
    origins = ext["label_origins"].get(did, {})
    if (not isinstance(origins, dict) or origins.keys() - LABEL_FIELDS
            or any(d["metadata"].get(k) != v or v in ("", None) for k, v in origins.items())):
        raise ValueError("当前标签与已登记的派生来路不一致，暂不能更正。")
    return p, record, d, old, current_a, origins


def _accepted(key, value, targets):
    if value in ("", None):
        return True
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return False
    permitted = targets[key]
    if key in _TABLES:
        return _key(value) in {_key(v) for v in permitted if v}
    return str(value).strip() == str(permitted[0]).strip()


def _target(p, record, d, before, src, origins, aid):
    eid, did = record["id"], d["id"]
    refs = p["lab52"]
    if not _valid(_ID, aid) or aid == before["acquisition_id"]:
        raise ValueError("请选择另一条确切的已有采集；原关联不会重复登记。")
    raw = refs["acquisitions"].get(aid)
    if not raw or raw.get("experiment_id") != eid:
        raise ValueError("仅能选择同一执行中已经登记的目标采集。")
    if raw.get("status") != "已确认":
        raise ValueError("目标采集必须已明确确认。")
    if any(key != did and link.get("acquisition_id") == aid
           for key,link in refs["dataset_links"].items()):
        raise ValueError("目标采集已关联其他曲线；此处不合并多份导出或不同浓度、方法的数据。")
    if (raw.get("repeat_type") not in _REPEATS or raw.get("repeat_type") != src.get("repeat_type")
            or not known(str(raw.get("replicate_id") or ""))):
        raise ValueError("更正须保留明确的重复类别，目标须有它自己已登记的重复编号。")
    if not normalize_method(raw.get("method")) or normalize_method(raw["method"]) != normalize_method(d["method"]):
        raise ValueError("目标采集方法须与这条现有曲线的技术方法明确一致。")
    chain = _chain(refs, raw)
    targets = {}
    for field, table in _TABLES.items():
        oid = chain.get(field, "") if field != "acquisition_id" else aid
        obj = refs[table].get(oid)
        if not _valid(_ID, oid) or not obj:
            raise ValueError("目标必须有完整的已登记样品、电极和制备批次链。")
        if field == "batch_id" and obj.get("status") != "已完成":
            raise ValueError("目标制备批次尚未确认完成或已失败。")
        targets[field] = (oid, obj.get("code",""))
    targets["replicate_id"] = (raw["replicate_id"],)
    targets["replicate_type"] = (raw["repeat_type"],)

    previous = _labels(d)
    metadata, owned = dict(d["metadata"]), dict(origins)
    external = metadata.get("instrument_record") or {}
    for key in sorted(LABEL_FIELDS):
        if not _accepted(key, record.get(key), targets) or (
                isinstance(external, dict) and not _accepted(key, external.get(key), targets)):
            raise ValueError(f"{key} 的已有实验或仪器登记与目标不一致，不能以曲线标签覆盖原证据。")
        value = previous.get(key)
        if _accepted(key, value, targets) and value not in ("", None):
            continue
        if value not in ("", None) and key not in owned:
            raise ValueError(f"{key} 是独立填写或旧版无法区分来源的标签；不能自动替换。")
        # Use the stable ID for changed identity tags. Retain already
        # consistent stylistic labels and all nonidentity scientific metadata.
        metadata[key] = owned[key] = targets[key][0]
    ds = {**d, "metadata": metadata}
    projected = {**p, "datasets": [ds if r["id"] == did else r for r in p["datasets"]]}
    link = bind_dataset(projected, did, aid)
    # Prevent clients from adjusting experiment, sample or batch independently.
    if link["experiment_id"] != eid:
        raise ValueError("目标登记已经不在所选执行。")
    return ds, link, owned


def identity_rebind_candidates(service, experiment_id, dataset_id):
    """Only explicitly registered acquisitions of this exact execution; no ranking."""
    with service._lock:
        p, record, d, before, src, origins = _context(service, experiment_id, dataset_id)
        rows = []
        for aid, item in p["lab52"]["acquisitions"].items():
            if item.get("experiment_id") != experiment_id:
                continue
            current = aid == before["acquisition_id"]
            try:
                _, candidate, _ = _target(p, record, d, before, src, origins, aid)
            except ValueError as error:
                blockers, link = [str(error)], item
            else:
                blockers, link = [], candidate
            rows.append(dict(
                acquisition_id=aid, current=current, eligible=not blockers, blockers=blockers,
                **{key: value for key,value in [(k,item.get(k,"")) for k in
                    ("code","name","status","repeat_type","replicate_id")]},
                **{key:link.get(key,"") for key in ("sample_id","electrode_id","batch_id")},
            ))
        return deepcopy(dict(project_id=p["id"], experiment_id=experiment_id, dataset_id=dataset_id,
                             before=before,before_identity=identity_snapshot(p,dataset_id),items=rows))


def _build(service, eid, did, aid, *, reason, actor):
    actor, reason = _note(actor,reason)
    p, record, d, before, src, origins = _context(service,eid,did)
    ds, after, owned = _target(p,record,d,before,src,origins,aid)
    past = [r for r in _ext(p)["identity_rebinds"] if r["dataset_id"] == did]
    older = past[-1]["id"] if past else ""
    impact = identity_rebind_impact(p,did)
    impact["retired_active_run"] = _retire({**p, "settings":dict(p["settings"])},"dataset",did)
    warnings = [*_WARNINGS, "核对时目标采集未关联其他曲线；不合并重复导出、不新增独立采集。"]
    body = dict(
        project_id=p["id"],experiment_id=eid,dataset_id=did,before=deepcopy(before),after=after,
        before_identity=identity_snapshot(p,did),after_identity=identity_snapshot(p,did,link=after),
        identity_labels_before=_labels(d),identity_labels_after=_labels(ds),
        label_origins_before=dict(origins),label_origins_after=owned,
        source_sha256=d["source"]["sha256"],trace_sha256=d["trace_sha256"],impact=impact,
        actor=actor,reason=reason,previous_id=older,window_key=service.draft_path.name,
        generation=service.generation,warnings=warnings,
    )
    return {**body,"token":_sha(body)}, ds


def preview_identity_rebind(service, experiment_id, dataset_id, new_acquisition_id, *, reason, actor):
    """Do not write, read archive bytes, allocate a correction ID or set confirmation time."""
    with service._lock:
        proposal, _ = _build(service,experiment_id,dataset_id,new_acquisition_id,reason=reason,actor=actor)
        return deepcopy(proposal)


def commit_identity_rebind(service, proposal):
    """One complete transaction with authoritative archive checks and rollback."""
    with service._lock:
        p = service.project
        if (not isinstance(proposal,dict) or proposal.keys()!=_PROPOSAL
                or proposal.get("project_id")!=p["id"] or proposal.get("generation")!=service.generation
                or proposal.get("window_key")!=service.draft_path.name):
            raise ValueError("预览不属于当前窗口与版本，未更改曲线。请重新预览。")
        proposal = deepcopy(proposal)
        if proposal["token"] != _sha({k:v for k,v in proposal.items() if k!="token"}):
            raise ValueError("更正预览内容有改动，未提交。")
        expected, ds = _build(service,proposal["experiment_id"],proposal["dataset_id"],
                              proposal["after"].get("acquisition_id"),
                              reason=proposal["reason"],actor=proposal["actor"])
        if expected != proposal:
            raise ValueError("所选曲线、标签来路或影响范围已变化，未提交。")
        did = expected["dataset_id"]
        checked = verify_archive(service,expected["experiment_id"],did)
        if not checked["verified"]:
            raise ValueError("所选曲线的内归档或映射摘要未通过核验；未提交。"
                             + "；".join(checked["reasons"]))
        event = {key:deepcopy(expected[key]) for key in _CONTENT}
        event.update(id=uuid4().hex, confirmed_at=core._now())
        event["digest"] = _sha(event)

        links = {**p["lab52"]["dataset_links"],did:expected["after"]}
        notebook = {**p["lab52"],"dataset_links":links}
        ext = _ext(p)
        revised = {**ext,"identity_rebinds":[*ext["identity_rebinds"],event],
                   "label_origins":{**ext["label_origins"],did:dict(expected["label_origins_after"])}}
        publish = dict(datasets=[ds if r["id"]==did else r for r in p["datasets"]],
                       lab52=notebook,extra58=revised,settings=dict(p["settings"]),
                       history=list(p["history"]))
        staged = {**p,**publish}
        retired = _retire(staged,"dataset",did)
        if retired != expected["impact"]["retired_active_run"]:
            raise ValueError("当前分析状态在更正时已变化。")
        validate_identity_rebinds(staged)
        original = {key:p[key] for key in publish}
        generation,dirty = service.generation,service.dirty
        try:
            p.update(publish)
            service._change("确认曲线采集身份关联更正",kind="dataset",object_id=did,
                            experiment_id=expected["experiment_id"],identity_rebind_id=event["id"],
                            retired_run=retired)
        except BaseException:
            p.update(original)
            service.generation,service.dirty = generation,dirty
            raise
        return deepcopy(event)


def validate_label_origins(project):
    """Retain only recognized derived fields, matching the live metadata exactly."""
    ext = _ext(project)
    datasets = {d["id"]:d for d in project["datasets"]}
    for did, values in ext["label_origins"].items():
        if (not _valid(_ID,did) or did not in datasets or not isinstance(values,dict)
                or values.keys()-LABEL_FIELDS or any(
                    v in ("",None) or not isinstance(v,(str,int,float)) or type(v) is bool
                    or datasets[did]["metadata"].get(key)!=v for key,v in values.items())):
            raise ValueError("曲线标签的派生来路不匹配当前元数据。")


def _labels_shape(item):
    return isinstance(item,dict) and not item.keys()-LABEL_FIELDS and all(
        v is None or isinstance(v,(str,int,float)) and type(v) is not bool for v in item.values())


def validate_identity_rebinds(project):
    """Check immutable chains with exact IDs; old influence lists are snapshots."""
    validate_label_origins(project)
    ext = _ext(project)
    datasets = {d["id"]:d for d in project["datasets"]}
    acquisitions = project["lab52"]["acquisitions"]
    by_id, last = set(), {}
    for item in ext["identity_rebinds"]:
        if (not isinstance(item,dict) or item.keys()!=_EVENT or item.get("project_id")!=project["id"]
                or any(not _valid(_ID,item.get(k)) for k in ("id","experiment_id","dataset_id"))
                or item["id"] in by_id):
            raise ValueError("曲线身份更正的本机审计结构不完整或重复。")
        by_id.add(item["id"])
        did,eid = item["dataset_id"],item["experiment_id"]
        ds = datasets.get(did)
        if (not ds or ds.get("experiment_id")!=eid or
                any(not _valid(_SHA,item.get(k)) for k in ("source_sha256","trace_sha256"))
                or ds["source"].get("sha256")!=item["source_sha256"]
                or ds.get("trace_sha256")!=item["trace_sha256"]):
            raise ValueError("更正审计与原曲线、归档摘要或所选执行不一致。")
        if item["digest"] != _sha({k:v for k,v in item.items() if k!="digest"}):
            raise ValueError("曲线身份更正的冻结审计摘要不一致。")
        try:
            at = datetime.fromisoformat(item["confirmed_at"])
        except (TypeError,ValueError) as exc:
            raise ValueError("曲线身份更正审计时间不可解析。") from exc
        if at.utcoffset()!=timedelta(0) or _note(item["actor"],item["reason"]) != (item["actor"],item["reason"]):
            raise ValueError("曲线身份更正确认人、理由或时间不规范。")
        previous = last.get(did)
        if item["previous_id"] != (previous["id"] if previous else ""):
            raise ValueError("不能覆盖或拆开既有曲线身份更正历史。")
        if previous and (item["before"] != previous["after"]
                or item["identity_labels_before"] != previous["identity_labels_after"]
                or item["label_origins_before"] != previous["label_origins_after"]):
            raise ValueError("同一曲线的更正前后关系或标签来路不连续。")
        for side in ("before","after"):
            link, show = item[side], item[side+"_identity"]
            labels, origins = item["identity_labels_"+side], item["label_origins_"+side]
            if (not isinstance(link,dict) or link.keys()!=_LINK_FIELDS or link["id"]!=did
                    or link["dataset_id"]!=did or link["experiment_id"]!=eid
                    or not _valid(_ID,link["acquisition_id"])
                    or acquisitions.get(link["acquisition_id"],{}).get("experiment_id")!=eid
                    or not isinstance(show,dict)
                    or any(show.get(k)!=link[k] for k in ("dataset_id","experiment_id","acquisition_id",*_LINK))
                    or show.get("sha256")!=item["source_sha256"]
                    or show.get("trace_sha256")!=item["trace_sha256"]
                    or not _labels_shape(labels) or not _labels_shape(origins)
                    or any(v in ("",None) or labels.get(k)!=v for k,v in origins.items())):
                raise ValueError("曲线身份更正中的绑定、展示或标签来路不匹配稳定记录。")
        if (item["before"]["acquisition_id"]==item["after"]["acquisition_id"]
                or item["before_identity"].get("repeat_type") != item["after_identity"].get("repeat_type")):
            raise ValueError("更正未改变确切采集，或试图更改重复类别。")
        other = item["impact"]
        if (not isinstance(other,dict) or other.get("dataset_id")!=did or other.get("experiment_id")!=eid
                or any(not isinstance(other.get(key),list) for key in
                       ("runs","fits","unaffected_fits","results","comparisons","tracked_exports","limitations"))):
            raise ValueError("曲线身份更正的影响快照不属于该曲线与执行。")
        last[did]=item
    for did,item in last.items():
        if (item["after"]!=project["lab52"]["dataset_links"].get(did)
                or item["identity_labels_after"]!=_labels(datasets[did])
                or item["label_origins_after"]!=ext["label_origins"].get(did,{})):
            raise ValueError("当前曲线与最后一条经确认的更正不一致；禁止从旧入口覆盖来路。")


def identity_rebind_history(service, experiment_id, dataset_id=None):
    """Read immutable receipts for an exact execution or one existing curve."""
    with service._lock:
        p = service.project
        rec = record_view(p,experiment_id)
        plan = rec.get("plan_id")
        if not plan:
            raise ValueError("没有明确的后续计划来路，不能猜测更正记录。")
        _lineage(p,plan)
        if dataset_id is not None and _by_curve(p,dataset_id).get("experiment_id")!=experiment_id:
            raise ValueError("只查看本次执行的确切曲线历史。")
        return deepcopy([r for r in _ext(p)["identity_rebinds"] if r["experiment_id"]==experiment_id
                         and (dataset_id is None or r["dataset_id"]==dataset_id)])
