"""R4: local ordinary-plan navigation and existing ELN services, without migration."""
from dataclasses import dataclass
import json
import re
from types import SimpleNamespace

from ..desktop import project as core
from ..workstation import resume_marker5201 as marker
from ..workstation.continuation_source56 import _actual, _lineage
from ..workstation.lab_trace import _check_digest
from .r1_reader import _stat_hint


_ID = re.compile(r"[0-9a-f]{32}")
_SCHEMA = "ecl.local.resume.2"
_KIND = "ordinary_plan"
_FIRST = "已计划"
_RETRY = {"失败", "已暂停", "已暂缓", "暂缓", "延期"}
_DONE = {"已完成", "已取消", "作废", "已作废"}
_ERRORS = (OSError, ValueError, AttributeError, KeyError, TypeError, IndexError, OverflowError)


@dataclass(frozen=True)
class PlanSummary:
    project_id: str
    plan_id: str
    name: str
    purpose: str
    hypothesis: str
    status: str
    created_utc: str


@dataclass(frozen=True)
class Todo:
    code: str
    kind: str
    object_id: str
    text: str


@dataclass(frozen=True)
class Execution:
    execution_id: str
    name: str
    status: str
    reason: str
    anomalies: str
    next_step: str
    followup_of: str | None
    planned_conditions: str | None
    actual_state: str
    actual_conditions: str | None
    actual_protocol: str | None
    actual_parameters: tuple
    actual_id: str | None
    acquisition_ids: tuple[str, ...]
    dataset_ids: tuple[str, ...]
    attachment_ids: tuple[str, ...]


@dataclass(frozen=True)
class OrdinaryView:
    stamp: tuple
    summary: PlanSummary
    project_question: str
    project_purpose: str
    planned_conditions: str
    planned_method: str
    executions: tuple[Execution, ...]
    todos: tuple[Todo, ...]
    can_start: bool


@dataclass(frozen=True)
class Position:
    state: str  # ready / none / stale / unavailable / unsaved
    stamp: tuple
    revision: str | None
    reason: str
    plan_id: str | None = None
    hints: tuple = ()


@dataclass(frozen=True)
class SourceCheck:
    project_id: str
    plan_id: str
    execution_id: str
    dataset_id: str
    external_state: str  # unknown / ok / missing / changed / unavailable
    archive_state: str    # missing / recorded (not a byte verification)


def _text(value):
    return value if isinstance(value, str) else ""


def _text_arg(value, label, *, required=False):
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValueError(f"{label}必须为{'非空' if required else ''}文字。")
    return value.strip()


def _id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _require_project(p, project_id):
    if not _id(project_id) or p.get("id") != project_id:
        raise ValueError("工程已变化，请明确选择当前工程。")


def _followups(project):
    """Even a damaged lineage remains excluded from ordinary actions."""
    try:
        drafts = project["extra55"]["plan_drafts"]
        runs = project["extra56"]["continuations"]
        history = project["history"]
        if not all(isinstance(a, list) for a in (drafts, runs, history)):
            raise ValueError("缺少完整的后续计划及执行登记。")
        reserved = set()
        for row in (*drafts, *runs):
            if not _id(row.get("plan_id")):
                raise ValueError("后续计划身份登记不完整，不把待核谱系当普通计划。")
            reserved.add(row["plan_id"])
        for row in history:
            event = row.get("event")
            if event == "由研究待验证项创建空计划草稿":
                reserved.add(row["object_id"])
            elif event == "登记后续计划首次执行（实际待核）":
                reserved.add(row["plan_id"])
        return frozenset(reserved)
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError("后续计划谱系不能核对，不猜普通计划来路。") from exc


def _plan(project, pid):
    if not _id(pid) or pid in _followups(project):
        raise ValueError("请明确选择普通计划；比较生成或谱系待核的后续计划须使用原入口。")
    plan = project["lab52"]["plans"].get(pid)
    if not isinstance(plan, dict) or plan.get("id") != pid or not _text(plan.get("created_utc")):
        raise ValueError("本工程没有该确切计划。")
    return plan


def _summary(project_id, plan):
    return PlanSummary(project_id, plan["id"],
        *(_text(plan.get(k)) for k in ("name", "purpose", "hypothesis", "status", "created_utc")))


def _stamp(s):
    # Not keyed to the A/C marker or selected Lab widgets.
    return (id(s.project), s.project.get("id"), str(s.path), getattr(s.project, "_origin", None),
            s.generation, str(s.draft_path), bool(s.dirty))


def _formal_target(service):
    if service.path is None or not getattr(service.project, "_origin", None):
        raise ValueError("未保存或恢复草稿不能继承正式工程的普通计划书签。")
    project_path, _ = service.project._origin
    # Existing path scope and original archive guard; marker writes never enter
    # the project directory and the ordinary/Cas locks are independent.
    key = marker.slot(service)[0]
    return project_path, key, service.state_dir / "resume-60-ordinary" / (key + ".json")


def _local_session(service, observed=None):
    # marker.read_current / change store the seen CAS token on the adapter.
    # Never overwrite Workstation520's *other* A/C marker revision.
    return SimpleNamespace(path=service.path, project=service.project, state_dir=service.state_dir,
                           _resume_observed=observed)


def _hints(target, preference):
    return tuple((p,_stat_hint(p)) for p in (target,preference,preference.with_suffix(".rev")))


def _body(document, pid, key):
    plan = _plan(document, pid)
    return dict(schema=_SCHEMA, kind=_KIND, path_key=key, project_id=document["id"],
                plan_id=pid, plan_created_utc=plan["created_utc"])


def _exact_formal(service, path):
    """Inspect the actual formal copy, not live plan names or recovery state."""
    saved = core.load_project(path)
    if (saved._origin != service.project._origin or saved["id"] != service.project["id"]
            or saved.get("workstation_format") != service.project.get("workstation_format")):
        raise ValueError(marker.REOPEN)
    return saved


def _plan_records(project, pid):
    delta = project["lab52"]["records"]
    for row in project["experiments"]:
        changed = delta.get(row["id"]) or {}
        if changed.get("plan_id") == pid:
            yield {**row, **changed}


def _links_index(project, records):
    """Gather only IDs scoped to these exact executions; no file I/O."""
    wanted = {row["id"] for row in records}
    lab = project["lab52"]
    acquisitions = {eid: [] for eid in wanted}
    datasets = {eid: [] for eid in wanted}
    attachments = {eid: [] for eid in wanted}
    for aid, row in lab["acquisitions"].items():
        eid = row.get("experiment_id")
        if eid in wanted and aid == row["id"]:
            acquisitions[eid].append(row)
    for ds in project["datasets"]:
        eid = ds.get("experiment_id")
        if eid in wanted:
            datasets[eid].append(ds)
    for aid, row in lab["attachments"].items():
        eid = row.get("target_id")
        if eid in wanted and row.get("kind") == "record" and aid == row.get("id"):
            attachments[eid].append(aid)
    analyzed = {(r.get("record_id") or r.get("experiment_id"), r.get("dataset_id"))
                for r in project["results"] if r.get("run_id")
                and (r.get("record_id") or r.get("experiment_id")) in wanted}
    return acquisitions, datasets, attachments, analyzed


def _execution(record, facts, acquisitions, datasets, attachments, analyzed, links, electrodes):
    eid = record["id"]
    state, evidence = _actual(record, facts.get(eid))
    values = evidence["values"] if evidence else {}
    status = _text(record.get("status"))
    result = Execution(eid, _text(record.get("name")), status, _text(record.get("change_reason")),
          _text(record.get("anomalies")), _text(record.get("next_step")),
          _text(record.get("followup_of")) or None, _text((record.get("planned_snapshot") or {}).get("conditions")) or None,
          state, values.get("conditions"), values.get("protocol"),
          tuple((r["name"],r["value"],r.get("unit","")) for r in values.get("parameters",[])),
          evidence["evidence_id"] if evidence else None,
          tuple(a["id"] for a in acquisitions), tuple(d["id"] for d in datasets), tuple(attachments))
    todo = []
    def add(code, text, kind="record", ident=eid):
        todo.append(Todo(code,kind,ident,text))

    if status == "失败":
        add("failed", "失败记录保留；如需补做，明确建立新执行。")
    elif status in _RETRY:
        add("deferred", "已暂缓；可继续此记录，补做须另行确认。")
    elif status in {"待复核", ""} or status not in (_DONE | {"进行中","失败"} | _RETRY):
        add("review_record", "执行状态需要人工复核，不会自动完结。")
    if state not in {"actual","as_planned"}:
        add("actual_pending", "实际条件尚未完整确认；计划文字不算实际。")
    elif not result.actual_protocol:
        add("method_pending", "实际方法未确认。")
    if result.planned_conditions and result.actual_conditions and "".join(result.planned_conditions.split()) != "".join(result.actual_conditions.split()):
        add("condition_difference", "计划条件与已确认文字不同；审阅实验偏离及原因。")
    if not acquisitions:
        add("not_acquired", "尚未登记采集；不是原始文件丢失。")
    known_aids = {r["id"] for r in acquisitions}
    imported = set()
    for ds in datasets:
        did = ds["id"]
        link = links.get(did) or {}
        aid = link.get("acquisition_id")
        if aid not in known_aids or link.get("experiment_id") != eid:
            add("unmatched_acquisition","已有曲线，但未关联本实验的确切采集。","dataset",did)
        else:
            imported.add(aid)
        source = ds.get("source") or {}
        if not source.get("archive_b64"):
            add("archive_absent","项目内归档未登记；外部原件状态需单独核对。","dataset",did)
        # No filesystem scan. Existing reference does not mean present or lost.
        if source.get("path"):
            add("source_unchecked","外部原始位置尚未核验。可检查本条来源。","dataset",did)
        if (eid,did) not in analyzed:
            add("not_analyzed","未找到本执行/本数据的既有分析。","dataset",did)
    for a in acquisitions:
        if a["id"] not in imported:
            add("not_imported","采集已登记，尚无已绑定数据。","acquisition",a["id"])
        if a.get("electrode_id") not in electrodes:
            add("electrode_unknown","未登记或无法确认电极；不创建虚构电极。","acquisition",a["id"])
        if a.get("status") != "已确认":
            add("acquisition_unconfirmed","采集身份尚未确认。","acquisition",a["id"])
    return result,todo


class OrdinaryPlans:
    """Navigation and explicit records only; no comparison, fit, or analysis mutation."""
    def __init__(self, service):
        self.service = service
        self._formal_origin = None
        self._formal_plans = {}

    def classify_plan(self, project_id,plan_id):
        """Guard the legacy start button: an uncertain lineage gets no write route."""
        with self.service._lock:
            p = self.service.project
            _require_project(p,project_id)
            try:
                if plan_id in _followups(p):
                    _lineage(p,plan_id)
                    return "followup"
                _plan(p,plan_id)
                return "ordinary"
            except _ERRORS:
                return "unknown"

    def list_plans(self, project_id):
        with self.service._lock:
            p = self.service.project
            _require_project(p, project_id)
            exclude = _followups(p)
            return tuple(_summary(project_id,v) for k,v in p["lab52"]["plans"].items()
                         if _id(k) and k not in exclude and v.get("id")==k and v.get("created_utc"))

    def set_question(self, project_id, *, question, hypothesis=None):
        fields = dict(question=_text_arg(question,"研究问题",required=True))
        if hypothesis is not None:
            fields["hypothesis"] = _text_arg(hypothesis,"假设")
        with self.service._lock:
            _require_project(self.service.project, project_id)
            return self.service.lab.save("project",fields,project_id)

    def create_plan(self, project_id, *, name, purpose="", hypothesis="", conditions="", method="", status=_FIRST):
        fields = {k:_text_arg(v,k,required=(k in {"name","status"}))
                  for k,v in dict(name=name,purpose=purpose,hypothesis=hypothesis,conditions=conditions,
                                  method=method,status=status).items()}
        if fields["status"] not in (_DONE | _RETRY | {_FIRST,"草稿","待复核"}):
            raise ValueError("计划状态无法识别，请明确选择。")
        with self.service._lock:
            _require_project(self.service.project, project_id)
            return self.service.lab.save("plan",fields)

    def read_plan(self, project_id, plan_id):
        s = self.service
        with s._lock:
            p = s.project
            _require_project(p, project_id)
            plan = _plan(p, plan_id)
            summary = _summary(project_id,plan)
            records = tuple(_plan_records(p,plan_id))
            a,d,att,z = _links_index(p,records)
            lab = p["lab52"]
            facts = p["extra531"]["facts"]
            executions,todos = [],[]
            for r in records:
                rid = r["id"]
                current,pending = _execution(r,facts,a[rid],d[rid],att[rid],z,lab["dataset_links"],lab["electrodes"])
                executions.append(current)
                todos.extend(pending)
            if not executions and summary.status==_FIRST:
                todos.append(Todo("not_started","plan",plan_id,"计划尚无执行；只在显式开始后创建。"))
            elif summary.status in _RETRY:
                todos.append(Todo("deferred_plan","plan",plan_id,"计划已暂缓；不能自动启动实验。"))
            return OrdinaryView(_stamp(s),summary,_text(lab["project_meta"].get("question")), _text(p.get("purpose")),
                                _text(plan.get("conditions")),_text(plan.get("method")),tuple(executions),tuple(todos),
                                summary.status==_FIRST and not executions)

    def delivery_current(self, view):
        if getattr(view,"stamp",None) != _stamp(self.service):
            return False
        try:
            return all(_stat_hint(path)==prior for path,prior in getattr(view,"hints",()))
        except OSError:
            return False

    def _assert_view(self, view):
        if not isinstance(view, OrdinaryView) or not self.delivery_current(view):
            raise ValueError("工程或计划已变化，请重新选择。")
        p = self.service.project
        _require_project(p,view.summary.project_id)
        plan = _plan(p,view.summary.plan_id)
        if _summary(p["id"],plan)!=view.summary:
            raise ValueError("原计划显示身份已变化，请重新确认。")
        return plan

    def start(self, view, *, confirmed=False, retry_of=None):
        """First start or explicit retry with a new immutable execution identity."""
        if confirmed is not True:
            raise ValueError("请明确确认开始或补做；打开位置不会自动创建实验。")
        s = self.service
        with s._lock:
            plan = self._assert_view(view)
            if plan.get("status") != _FIRST:
                raise ValueError("只有明确处于「已计划」的普通计划可以新建执行。")
            if s.path is not None:
                marker._formal_bytes(s)  # reject old window after other writer / replacement
            related = {r["id"]:r for r in _plan_records(s.project,plan["id"])}
            if retry_of is None and related:
                raise ValueError("已有执行；请精确打开已有记录，或明确选择要补做的记录。")
            if retry_of is not None:
                if retry_of not in related or related[retry_of].get("status") not in _RETRY:
                    raise ValueError("补做仅可明确关联本计划的失败或暂缓记录。")
                if any(r.get("status") not in (_RETRY | _DONE) for r in related.values()):
                    raise ValueError("仍有进行中或待核的执行，请先明确处理。")
                if any(r.get("followup_of")==retry_of for r in related.values()):
                    raise ValueError("本记录已有一份明确的补做；请打开该记录。")
            actual = dict(conditions="",steps="",protocol="",parameters=[])
            if retry_of is not None:
                actual["followup_of"] = retry_of
            # Use the established ELN writer with explicit empty execution
            # fields. It freezes planned_snapshot separately and writes history.
            return s.lab.start(plan["id"],actual)

    def inspect_source(self,view,execution_id,dataset_id):
        """Explicit one-source check, not a Home scan or a record modification."""
        s = self.service
        with s._lock:
            self._assert_view(view)
            eid = execution_id
            exact = any(e["id"]==eid for e in _plan_records(s.project,view.summary.plan_id))
            items = [d for d in s.project["datasets"]
                     if d.get("id")==dataset_id and d.get("experiment_id")==eid]
            if not exact or len(items)!=1:
                raise ValueError("原文件必须属于本计划明确选择的执行与数据集。")
            source = items[0].get("source") or {}
            as_recorded = "recorded" if source.get("archive_b64") else "missing"
            ref = {key:source.get(key) for key in ("path","sha256")}
        # Hash only the detached reference captured from the exact old
        # selection, not a different project's dataset after the lock is released.
        state = _check_digest(ref)
        with s._lock:
            self._assert_view(view)
            return SourceCheck(view.summary.project_id,view.summary.plan_id,eid,dataset_id,state,as_recorded)

    def _saved_body(self,target,pid,key):
        """A small, per-formal-revision identity index, no analysis/catalog cache.

        Call after the checked marker read, or before marker.change (which
        checks those same formal bytes again under its CAS guard).
        """
        s = self.service
        origin = s.project._origin
        if self._formal_origin != origin:
            # Workstation dirtiness is cleared only after validated open or
            # successful formal publication. For a dirty window without a
            # prior index, inspect the actual saved file, never its draft.
            p = _exact_formal(s,target) if s.dirty else s.project
            skip = _followups(p)
            self._formal_plans = {k: row["created_utc"] for k,row in p["lab52"]["plans"].items()
                                  if _id(k) and k not in skip and row.get("id")==k and row.get("created_utc")}
            self._formal_origin = origin
        created = self._formal_plans.get(pid)
        if not created:
            raise ValueError("普通计划尚未随本工程正式保存。")
        return dict(schema=_SCHEMA, kind=_KIND,path_key=key,project_id=s.project["id"],
                    plan_id=pid,plan_created_utc=created)

    def position(self):
        s = self.service
        with s._lock:
            stamp = _stamp(s)
            if s.path is None or not getattr(s.project,"_origin",None):
                return Position("unsaved",stamp,None,"未保存或恢复草稿没有正式普通计划位置。")
            token = None
            try:
                target,key,path = _formal_target(s)
                before = _hints(target,path)
                token,raw = marker.read_current(_local_session(s),path)
                if before!=_hints(target,path):
                    raise ValueError(marker.RELOAD)
                if raw is None:
                    return Position("none",stamp,token,"未标记普通计划。",hints=before)
                body = json.loads(raw)
                if (not isinstance(body,dict) or body.get("project_id") != s.project["id"]
                        or body.get("kind")!=_KIND or body.get("schema")!=_SCHEMA):
                    return Position("stale",stamp,token,"此位置不是当前工程的普通计划。",hints=before)
                pid = body.get("plan_id")
                if body != _body(s.project,pid,key) or body != self._saved_body(target,pid,key):
                    raise ValueError("原普通计划身份或正式保存记录已变化。")
                if before!=_hints(target,path):
                    raise ValueError(marker.RELOAD)
                return Position("ready",stamp,token,"已定位到同一份正式工程的确切普通计划。",pid,before)
            except _ERRORS as exc:
                return Position("unavailable",stamp,token,"普通计划位置未通过核验："+str(exc))

    def _position_write(self, previous, plan_id):
        s = self.service
        if (not isinstance(previous,Position) or not previous.revision or not self.delivery_current(previous)
                or previous.state not in {"ready","none","stale"}):
            raise ValueError("普通计划位置或工程已改变，请先刷新再确认。")
        target,key,path = _formal_target(s)
        if plan_id is not None:
            body = _body(s.project,plan_id,key)
            if body != self._saved_body(target,plan_id,key):
                raise ValueError("普通计划尚未随本工程正式保存。")
        else:
            if previous.state == "stale":
                raise ValueError("当前文件不是原书签所属的工程，不能清除原书签。")
            body = None
        marker.change(_local_session(s,previous.revision),path,body,previous.revision)
        return self.position()

    def pin(self,plan_id,previous):
        if not _id(plan_id):
            raise ValueError("请明确选择确切普通计划，不能用空选择覆盖本机位置。")
        with self.service._lock:
            return self._position_write(previous,plan_id)

    def clear(self,previous):
        with self.service._lock:
            return self._position_write(previous,None)

