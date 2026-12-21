"""Staged R5 exact local batch preview, commit and existing-ledger readback."""
from concurrent.futures import CancelledError
from dataclasses import dataclass, replace
from hashlib import sha256
import re

from ..desktop import analysis, project, state, workflow
from ..workstation import drafts
from ..workstation.compare_adapter53 import _signature
from ..workstation.continuation_source56 import _actual
from ..workstation.identity_impact58 import retired_identity_inputs
from ..workstation.lab_trace import _origin, _records
from ..workstation.method_card516 import project_recipe, recipe_sha256
from ..workstation.method_transfer516 import _checked_disk, _still_on_disk
from ..workstation.service import _linked, _view


_ID = re.compile(r"[0-9a-f]{32}")
_HASH = re.compile(r"[0-9a-f]{64}")
_FAILURE = {"失败","作废","已作废","已取消","无效","failed","invalid"}
_ERR = (ValueError,TypeError,AttributeError,KeyError,IndexError,ArithmeticError,OSError)
_CANCEL = "已取消批处理；当前批次未写入运行。"


@dataclass(frozen=True)
class BatchMethod:
    workflow_id: str
    name: str
    recipe_sha256: str


@dataclass(frozen=True)
class BatchTarget:
    dataset_id: str
    name: str
    batch_id: str | None
    batch: str
    experiment_id: str | None
    experiment: str
    acquisition_id: str | None
    x_unit: str
    y_unit: str
    source_x_unit: str
    source_y_unit: str
    method: str
    sample_id: str | None
    electrode_id: str | None


@dataclass(frozen=True)
class BatchRow:
    target: BatchTarget
    status: str
    reason: str
    run_id: str | None = None
    n: int | None = None
    mean: float | None = None
    unit: str = ""
    point: float | None = None
    sampling_s: float | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class BatchPreview:
    project_id: str
    workflow_id: str
    batch_id: str
    recipe_sha256: str
    rows: tuple[BatchRow, ...]
    stamp: tuple
    hints: tuple = ()


@dataclass(frozen=True)
class BatchCommit:
    run_id: str
    dataset_ids: tuple[str, ...]
    state: str = "session"


@dataclass(frozen=True)
class BatchReceipt:
    project_id: str
    run_id: str
    dataset_ids: tuple[str, ...]
    state: str   # formal / session / draft / unknown
    reason: str
    workflow_id: str | None = None
    recipe_sha256: str | None = None
    receipt_sha256: str | None = None


def _present(v,pattern=_ID):
    return isinstance(v,str) and pattern.fullmatch(v) is not None


def _digest(v):
    return sha256(project._dump(v)).hexdigest()


def _scope(s):
    p = s.project
    recovered = getattr(s,"_recovered",None)
    claimed = recovered[1] if recovered else None
    return (id(p),p["id"],str(s.path),p._origin,p._draft,s.generation,
            str(s.draft_path),bool(s.dirty),claimed)


def _check_project(p, pid):
    if not _present(pid) or pid != p.get("id"):
        raise ValueError("工程已变化，请重新选择目标。")


def _choice(p,wid):
    names = [n for n,i in p["lab52"]["workflow_ids"].items() if i==wid]
    if not _present(wid) or len(names)!=1 or names[0] not in p["workflows"]:
        raise ValueError("当前工程没有这条唯一的工作流。")
    name = names[0]
    template = p["workflows"][name]
    if template.get("name")!=name:
        raise ValueError("工作流与本工程正式标识不一致。")
    return BatchMethod(wid,name,recipe_sha256(project_recipe(template))),template


def _title(row):
    return str((row or {}).get("name") or (row or {}).get("code") or "")


def _target(ds, records, lab):
    link = lab["dataset_links"].get(ds["id"],{})
    eid = ds.get("experiment_id")
    bid,aid,sid,elid = (link.get(k) or None for k in ("batch_id","acquisition_id","sample_id","electrode_id"))
    mapped = ds.get("mapping") or {}
    return BatchTarget(ds["id"],ds.get("name") or "",bid,_title(lab["batches"].get(bid)),
        eid,_title(records.get(eid)),aid,ds.get("x_unit") or "",ds.get("y_unit") or "",
        mapped.get("x_source_unit") or "",mapped.get("y_source_unit") or "",ds.get("method") or "",
        sid,elid)


def _known_input(target, dest, records, lab):
    t = target
    if t.batch_id != dest or not _present(t.batch_id):
        return "此曲线不属于所选确切批次；未混合不同批次。"
    a,b,sp,el,r = (lab["acquisitions"].get(t.acquisition_id),lab["batches"].get(t.batch_id),
                  lab["samples"].get(t.sample_id),lab["electrodes"].get(t.electrode_id),
                  records.get(t.experiment_id))
    if not all((a,b,sp,el,r)):
        return "采集、样品、电极、批次和实验须按实际情况明确关联；不继承旧身份。"
    link = lab["dataset_links"].get(t.dataset_id) or {}
    if (link.get("experiment_id")!=t.experiment_id
        or [a.get(k) for k in ("experiment_id","batch_id","sample_id","electrode_id")]
               != [t.experiment_id,t.batch_id,t.sample_id,t.electrode_id]
        or sp.get("batch_id")!=t.batch_id or el.get("sample_id")!=t.sample_id
        or el.get("batch_id")!=t.batch_id):
        return "采集和本批对象关系不一致，请在实验管理中核对。"
    if a.get("status")!="已确认" or any(obj.get("status") in _FAILURE for obj in (b,sp,el,r)):
        return "采集未确认或目标实验/样品/制备已失败或取消，不能作本批依据。"
    return ""


def _duplicate_trace(ds):
    source,m = ds.get("source") or {}, ds.get("mapping") or {}
    sh,tr = source.get("sha256"), ds.get("trace_sha256")
    return (sh,tr,m.get("sheet"),m.get("x"),m.get("y")) if _present(sh,_HASH) and _present(tr,_HASH) else None


def _run(p,rid):
    """Verify a complete, explicit existing workbench run; never use active slot."""
    actions = [e for e in p["history"] if e.get("run_id")==rid and e.get("event")=="应用工作流"]
    if len(actions)!=1 or not _present(rid):
        raise ValueError("没有唯一的已登记工作流运行。")
    action = actions[0]
    frozen = p["lab52"]["run_links"][rid]
    capsule = p["extra531"]["run"][rid]
    results = state.rows(p,rid)
    dsids = tuple(action["dataset_ids"])
    workflow_id = frozen["workflow_id"]
    if (frozen.get("id")!=rid or frozen.get("run_id")!=rid or not _present(workflow_id)
        or not dsids or len(set(dsids))!=len(dsids) or not all(_present(did) for did in dsids)
        or tuple(r["dataset_id"] for r in results)!=dsids
        or tuple(r["dataset_id"] for r in frozen["inputs"])!=dsids or set(capsule)!=set(dsids)
        or action.get("run_utc")!=frozen.get("at")):
        raise ValueError("运行、记录和冻结输入集合不一致。")
    recipe = None
    proofs = []
    for row, origin in zip(results,frozen["inputs"],strict=True):
        did = row["dataset_id"]
        evidence = capsule[did]
        dep = row["dependency"]
        # Separate immutable recorded run from its possible present-day inputs.
        sh = origin["source"]["sha256"]
        actual = analysis._digest(row["x"],row["y"])
        selected = analysis._digest(row["x"],row["raw_y"])
        digest = _digest([p["id"],rid,did,evidence["facts"],evidence["matrix"]])
        r_recipe = recipe_sha256(project_recipe(dep["workflow"]))
        if (row.get("run_utc")!=action["run_utc"] or (origin.get("record") or {}).get("id")!=row.get("record_id")
            or row.get("source_sha256")!=sh or dep.get("source_sha256")!=sh
            or dep.get("trace_sha256")!=origin.get("trace_sha256")
            or dep.get("dataset_id")!=did or dep.get("project_id")!=p["id"]
            or row.get("result_sha256")!=actual or origin.get("result_sha256")!=actual
            or row["history"][0].get("selected_sha256")!=selected
            or origin.get("conditions")!=dep.get("conditions") or origin.get("mapping")!=dep.get("mapping")
            or origin.get("params")!=row.get("params") or dep.get("requested")!=frozen["params"]
            or evidence.get("digest")!=digest or recipe is not None and recipe!=r_recipe):
            raise ValueError("冻结配方、原始窗口或运行依赖不足，不能确认完成。")
        # Include the persisted scalar outputs and window metadata, not just
        # the point-vector digest. Equal run IDs cannot mask a changed summary.
        summary = {k:v for k,v in row.items() if k not in ("x","y","raw_y","dependency")}
        proofs.append(_digest([summary,dep,actual,selected,evidence["digest"],origin]))
        recipe = r_recipe
    signature = _digest([p["id"],rid,workflow_id,recipe,list(dsids),proofs])
    return BatchReceipt(p["id"],rid,dsids,"session","已登记确切运行，尚未核对正式保存。",
                        workflow_id,recipe,signature)


def _read_disk(token, loader):
    proof = _checked_disk(token)
    doc = loader(token[0])
    _still_on_disk(proof)
    if token not in (doc._origin,doc._draft):
        raise ValueError("正式工程或恢复副本在核验后已变化。")
    return doc,proof


def _proofs(data,scope):
    # Capture formal state by exact bytes; an autosave is never promoted.
    origin, draft, dirty = scope[3],scope[4] or scope[8],scope[7]
    if origin and not dirty:
        official, official_check = data, _checked_disk(origin)
    elif origin:
        official, official_check = _read_disk(origin,project.load_project)
    else:
        official,official_check = None,None
    ddoc,dcheck = _read_disk(draft,project.load_recovery) if draft else (None,None)
    return [(doc,why,checked) for doc,why,checked in
            ((official,"formal",official_check),(ddoc,"draft",dcheck)) if doc is not None]


def _receipt_state(record, proofs):
    for doc,label,check in proofs:
        try:
            match = _run(doc,record.run_id)
        except _ERR:
            continue
        if match!=record:
            return replace(record,state="unknown",reason="同一运行编号的冻结摘要不同；不认作正式或草稿副本。")
        return replace(record,state=label,
           reason="已在确切正式工程中保存并核验。" if label=="formal"
                  else "在当前明确核对的恢复副本；未视为正式保存。")
    return record


def _check_proofs(proofs):
    for _,_,f in proofs:
        _still_on_disk(f)


def _pending_other_draft(service,data,scope):
    """Bounded metadata only. Never auto-open another window's scientific draft."""
    own = {t[0] for t in (scope[4],scope[8]) if t}
    project_key = drafts._key(data)
    for path in drafts.slots(service.state_dir):
        if path in own:
            continue
        try:
            hint = drafts._read_hint(path,drafts.stamp(path))
        except OSError:
            continue
        if hint.get("project")==project_key and not hint.get("saved_as"):
            return True
    return False


def _candidate_runs(p,wid,selected):
    out = {}
    for rid,raw in p["lab52"]["run_links"].items():
        if raw.get("workflow_id")==wid:
            ds = {i.get("dataset_id") for i in raw.get("inputs",())}
            if ds & selected:
                out[rid] = ds
    return out


def _active_as_input(p, v, rid, target, retired, raw, records):
    """Exact present eligibility is separate from durable historical evidence."""
    did = target.dataset_id
    f = p["lab52"]["run_links"][rid]
    old, = (x for x in f["inputs"] if x["dataset_id"]==did)
    row, = (x for x in state.rows(p,rid) if x["dataset_id"]==did)
    current = _origin(p, raw, records)
    roles = ("record","batch","sample","electrode","acquisition","plan")
    capsule = p["extra531"]["run"][rid][did]
    plan = (current.get("plan") or {}).get("id")
    live_matrix = None
    for event in p["extra53"]["matrix"].get("history",()):
        if (event.get("confirmed_at") and event.get("sample_id") and
            (event.get("experiment_id"),event.get("sample_id"),event.get("batch_id"),event.get("plan_id"))
            == (target.experiment_id,target.sample_id,target.batch_id,plan)):
            live_matrix = event
    if ((rid,did) in retired or capsule["facts"]!=p["extra531"]["facts"].get(target.experiment_id)
        or capsule["matrix"]!=live_matrix
        or any(_signature(old.get(k))!=_signature(current.get(k)) for k in roles)
        or state._input_status(v,row,verify=True)!=state.VALID):
        return False
    return True



def _same_scope(old,new):
    # The autosave byte token may refresh without any content/edit. Preserve
    # the actual project/window fence; don't block merely because autosave ran.
    return old[:4]==new[:4] and old[5:]==new[5:]


def _cancel(pred):
    if pred is not None and pred():
        raise CancelledError(_CANCEL)


def _stats(answer):
    from ..science.signal import time_axis
    return dict(n=answer["n"],mean=answer["mean"],unit=answer["unit"],point=answer.get("point"),
                sampling_s=time_axis(answer["x"])["dt_s"],warnings=tuple(answer.get("warnings",())))


class BatchWorkflows:
    """One explicit destination batch, one current preview, one atomic run."""

    def __init__(self, service):
        self.service = service
        self._issued = None

    def methods(self,project_id):
        s = self.service
        with s._lock:
            p = s.project
            _check_project(p,project_id)
            output = []
            for wid in p["lab52"]["workflow_ids"].values():
                try:
                    output.append(_choice(p,wid)[0])
                except _ERR:
                    continue  # archived unsupported methods remain in their historical view
            return tuple(output)

    def targets(self,project_id):
        s = self.service
        with s._lock:
            p = s.project
            _check_project(p,project_id)
            records = _records(p)
            return tuple(_target(d,records,p["lab52"]) for d in p["datasets"])

    def validate_current(self, preview):
        s = self.service
        with s._lock:
            if (not isinstance(preview,BatchPreview) or self._issued is not preview
                    or not _same_scope(preview.stamp,_scope(s))):
                return False
            try:
                for f in preview.hints:
                    _still_on_disk(f)
            except _ERR:
                return False
            return True

    def preview(self,project_id,workflow_id,batch_id,dataset_ids,*,should_cancel=None,on_progress=None):
        s = self.service
        ids = tuple(dataset_ids) if not isinstance(dataset_ids,str) else (dataset_ids,)
        if not ids or not all(_present(i) for i in ids) or len(set(ids))!=len(ids):
            raise ValueError("请明确勾选本批不同数据 ID，不能重复选择。")
        with s._lock:
            self._issued = None
            saved_scope = _scope(s)
            _check_project(s.project,project_id)
            _, p = s._snapshot()
        _cancel(should_cancel)
        lab = p["lab52"]
        if not _present(batch_id) or batch_id not in lab["batches"]:
            raise ValueError("请选择本工程一份明确的批次。")
        method,template = _choice(p,workflow_id)
        v = _view(p)
        ds_by_id = {ds["id"]:ds for ds in p["datasets"]}
        if any(did not in ds_by_id for did in ids):
            raise ValueError("本批选择的曲线已变化或不属于此工程。")
        records = _records(p)
        named = {d:_target(ds_by_id[d],records,lab) for d in ids}
        duplicates = {}
        selected_set = set(ids)
        proofs = _proofs(p,saved_scope)
        drafts_waiting = _pending_other_draft(s,p,saved_scope)
        retired = retired_identity_inputs(p)
        run_proofs, uncertain, durable_absent_live = {},set(),set()
        for rid,covered in _candidate_runs(p,workflow_id,selected_set).items():
            _cancel(should_cancel)
            try:
                witness = _run(p,rid)
                if witness.recipe_sha256==method.recipe_sha256:
                    run_proofs[rid] = covered,_receipt_state(witness,proofs)
            except _ERR:
                uncertain.update(covered)
        for doc,mode,_ in proofs:
            if mode=="formal" and doc is not p:
                for rid,covered in _candidate_runs(doc,workflow_id,selected_set).items():
                    if rid not in p["lab52"]["run_links"]:
                        # A session undo or partial history cannot authorize
                        # silently rerunning the saved official inputs.
                        durable_absent_live.update(covered)

        # Same captured byte and mapping can be a duplicate export; different
        # sheets/columns from the same workbook are not one physical curve.
        for d in ids:
            key = _duplicate_trace(ds_by_id[d])
            if key is not None:
                duplicates.setdefault(key,[]).append(d)

        output = []
        for n,did in enumerate(ids,1):
            _cancel(should_cancel)
            raw = ds_by_id[did]
            t = named[did]
            reason = _known_input(t,batch_id,records,lab)
            found = []
            before = []
            key = _duplicate_trace(raw)
            if reason:
                row = BatchRow(t,"failed",reason)
            elif key is None:
                row = BatchRow(t,"failed","缺少可核文件或映射摘要。")
            else:
                try:
                    project.archived_bytes(raw)
                    if project.trace_digest(raw)!=raw.get("trace_sha256"):
                        raise ValueError("登记曲线与其冻结摘要不同。")
                    for rid,(covered,receipt) in run_proofs.items():
                        if did in covered:
                            if _active_as_input(p,v,rid,t,retired,raw,records):
                                found.append(receipt)
                            else:
                                before.append(rid)
                    if did in uncertain or did in durable_absent_live or len(found)>1:
                        row = BatchRow(t,"unknown","曾有多个或无法验证的确切运行候选；先核对，不自动重复。")
                    elif found:
                        r,=found
                        row = BatchRow(t,r.state,r.reason,r.run_id)
                    elif len(duplicates.get(key,()))>1:
                        row = BatchRow(t,"duplicate","本次同时选择同一档案及映射；明确只选一条代表。")
                    elif drafts_waiting:
                        row = BatchRow(t,"unknown","本工程有其他本机恢复稿待核，先检查恢复列表以免重复。")
                    else:
                        # A durable/session result of a previously chosen
                        # duplicate representative is not this dataset's run.
                        peers = [other["id"] for other in ds_by_id.values()
                                 if other["id"]!=did and _duplicate_trace(other)==key]
                        alias = (bool(peers) and bool(_candidate_runs(p,workflow_id,set(peers))))
                        if alias:
                            row = BatchRow(t,"duplicate","相同档案及映射有其他执行候选；先核对其确切编号。")
                        else:
                            z, = _linked(v,[did],verify=True)
                            calculated = workflow.run_batch(template,[z],should_cancel=should_cancel)
                            _cancel(should_cancel)
                            if calculated["cancelled"]:
                                raise CancelledError(_CANCEL)
                            if calculated["errors"]:
                                raise ValueError(calculated["errors"][0]["message"])
                            answer, = calculated["results"]
                            options = workflow.apply_template(template,z)
                            state._check_result(v,answer,options,{**template,"analysis":options})
                            text = ("原输入另有历史运行；本次是经更改后核对的新任务。"
                                    if before else "本项预检合格；尚未执行或保存。")
                            stats = _stats(answer)
                            fact_state,fact = _actual(records[t.experiment_id],
                                                     p["extra531"]["facts"].get(t.experiment_id))
                            if (fact_state not in ("actual","as_planned") or
                                    not (fact or {}).get("values",{}).get("protocol")):
                                stats["warnings"] += ("实际条件或方法未完整确认；只演示可计算性，不决定比较或发表。",)
                            row = BatchRow(t,"eligible",text,**stats)
                except _ERR as exc:
                    row = BatchRow(t,"failed",str(exc))
            output.append(row)
            if on_progress is not None:
                on_progress(n,len(ids))
        _cancel(should_cancel)
        # Draft availability is reported for rows, but a mere draft rewrite
        # need not invalidate a scientific preview. Formal bytes must match.
        formal = tuple(f for _,mode,f in proofs if mode=="formal")
        with s._lock:
            if not _same_scope(saved_scope,_scope(s)):
                raise ValueError("预检期间工程、运行或采集关联已变；请重新选择。")
            for f in formal:
                _still_on_disk(f)
            out = BatchPreview(project_id,workflow_id,batch_id,method.recipe_sha256,
                               tuple(output),saved_scope,formal)
            self._issued = out
            return out

    def execute(self,preview,chosen_ids,*,confirmed=False,should_cancel=None,on_progress=None):
        if confirmed is not True:
            raise ValueError("请选择并明确确认只运行本次预检合格的目标。")
        chosen = tuple(chosen_ids) if not isinstance(chosen_ids,str) else (chosen_ids,)
        s = self.service
        with s._lock:
            if not self.validate_current(preview):
                raise ValueError("预检已过期或不是本窗口最近一份；请重新预检。")
            accepted = {row.target.dataset_id for row in preview.rows if row.status=="eligible"}
            if not chosen or not all(_present(d) for d in chosen) or len(set(chosen))!=len(chosen) or not set(chosen)<=accepted:
                raise ValueError("只能应用至明确选中的合格且未完成条目。")
            _cancel(should_cancel)
            # Close the gap between confirmation and snapshot under one lock.
            epoch,p = s._snapshot()
            self._issued = None
            method,template = _choice(p,preview.workflow_id)
            if method.recipe_sha256!=preview.recipe_sha256:
                raise ValueError("同名方法参数已改变，请重新预检。")
        if _pending_other_draft(s,p,preview.stamp):
            raise ValueError("预检后发现同工程其他恢复稿；请先核对恢复列表。")
        if preview.stamp[3] is not None:
            _checked_disk(preview.stamp[3])
        v = _view(p)
        targets = _linked(v,chosen,verify=True)
        for target in targets:
            _cancel(should_cancel)
            project.archived_bytes(target)
        options = workflow.apply_template(template,targets[0])
        computed = workflow.run_batch(template,targets,should_cancel=should_cancel,on_progress=on_progress)
        _cancel(should_cancel)
        if computed["cancelled"]:
            raise CancelledError(_CANCEL)
        if computed["errors"]:
            raise ValueError("本次整批未执行："+computed["errors"][0]["message"])

        def final_cancel():
            if should_cancel is not None and should_cancel():
                return True
            # _commit_run calls this just before mutating inside the lock;
            # native _confirm(epoch) rejects literal content edits.
            for f in preview.hints:
                _still_on_disk(f)
            return False

        rows = s._commit_run(epoch,p,computed["results"],options,
                             {**template,"analysis":options},should_cancel=final_cancel)
        rid = rows[0]["run_id"]
        return BatchCommit(rid,tuple(r["dataset_id"] for r in rows))

    def receipt(self,project_id,run_id):
        s = self.service
        with s._lock:
            scope = _scope(s)
            _check_project(s.project,project_id)
            _,p = s._snapshot()
        try:
            found = _run(p,run_id)
            proofs = _proofs(p,scope)
            verified = _receipt_state(found,proofs)
            _check_proofs(proofs)
            with s._lock:
                if not _same_scope(scope,_scope(s)):
                    raise ValueError("查看回执时工程已变化，请重开。")
                return verified
        except _ERR as exc:
            return BatchReceipt(project_id,run_id,(),"unknown","不能核验该确切运行或保存状态："+str(exc))

