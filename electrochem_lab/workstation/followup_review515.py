"""Manual C evidence reviews: exact frozen provenance, append-only, no conclusions inferred."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
import re
from uuid import uuid4

from ..desktop import project as core
from .continuation56 import validate_continuations
from .continuation_source56 import _lineage
from .followup_evidence515 import bind_followup_result, followup_evidence_status, target_scope
from .lab_records import record_view
from .research_notes55 import _safe_text, resolve_research_task, validate_research_notes
from .source_anchor55 import _selected_entry


DECISIONS = {"tentative_support": "暂支持", "tentative_no_support": "暂不支持",
             "unresolved": "仍缺证据"}
AUDIT_EVENT = "人工登记后续实验的原问题复核"
_ID = re.compile(r"[0-9a-f]{32}")
_STAMP_FIELDS = ("project_id", "note_id", "note_digest", "task_id", "task_text",
                 "plan_id", "plan_draft_id", "plan_draft_digest", "continuation_id",
                 "continuation_digest", "experiment_id", "question", "frozen_plan_digest")
_CONTENT = ("decision", "author", "basis", "gap")
_BODY = frozenset(("id", *_STAMP_FIELDS, "binding", "previous_id", "previous_digest",
                   *_CONTENT, "created_at"))
_PREVIEW = frozenset((*_STAMP_FIELDS, "binding", "previous_id", "previous_digest", *_CONTENT,
                      "window", "document", "generation", "formal_digest", "token"))
_SHORT = ("id", "name", "code", "status")


def _stable(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _digest(body):
    return sha256(core._dump(body)).hexdigest()


def _without(item, field):
    return {k: v for k, v in item.items() if k != field}


def _ledger(project):
    ext = project.get("extra515")
    if (not isinstance(ext, dict) or set(ext) != {"followup_reviews"}
            or not isinstance(ext["followup_reviews"], list)):
        raise ValueError("后续证据复核的本机登记不完整。")
    return ext["followup_reviews"]


def _normalize(decision, author, basis, gap):
    if not isinstance(decision, str) or decision not in DECISIONS:
        raise ValueError("请选择人工判断，不从数据自动推断。")
    clean = dict(decision=decision,
                 author=_safe_text(author, "记录人", 80, needed=True, multiline=False),
                 basis=_safe_text(basis, "依据", 2400, needed=True),
                 gap=_safe_text(gap, "尚缺证据或下一步", 2400, needed=decision == "unresolved"))
    for key in ("author", "basis", "gap"):
        if clean[key] and clean[key].casefold().strip("。.!！") in {
                "无", "未填", "待补", "待核", "未知", "不详", "n/a", "none", "unknown"}:
            if key != "gap" or decision == "unresolved":
                raise ValueError("请填写确切的记录人、依据或证据缺口，不使用占位文字。")
    return clean


def _context(project, plan_id, *, verified=False):
    if not _stable(plan_id):
        raise ValueError("请选择一份确切后续计划。")
    if not verified:
        validate_research_notes(project)
        validate_continuations(project)
    line = _lineage(project, plan_id)
    linked = resolve_research_task(project, line["task_id"])
    note, task = linked["note"], linked["task"]
    if (linked["state"] != "converted" or linked["plan_id"] != plan_id
            or note["digest"] != _digest(_without(note, "digest"))
            or note["id"] != line["note_id"] or note["source_anchor"] != line["source_anchor"]):
        raise ValueError("本次后续计划和原待办的确切来路不一致。")
    origin = _selected_entry(project, line["source_anchor"]["entry_id"])
    if origin["snapshot"]["schema"] != "ecl.compare.2":
        raise ValueError("原问题没有结构完整的 V2 保存比较，不能作为复核来路。")
    starts = [r for r in project["extra56"]["continuations"] if r["plan_id"] == plan_id]
    live = project["lab52"]["plans"][plan_id]
    data = dict(plan={key: live.get(key, "") for key in _SHORT},
                task=deepcopy(task), note_id=note["id"], origin=origin, start=None,
                execution=None, question=line["initial"].get("purpose", ""), stamp=None)
    if not starts:
        return data
    if len(starts) != 1:
        raise ValueError("后续计划缺少唯一的已登记执行，不能按名称或顺序选择。")
    start = starts[0]
    execution = record_view(project, start["experiment_id"])
    frozen = execution.get("planned_snapshot")
    if (start["draft_id"] != line["id"] or execution["plan_id"] != plan_id
            or not isinstance(frozen, dict) or frozen.get("id") != plan_id
            or _digest(frozen) != start["plan_sha256"]):
        raise ValueError("后续 C 执行、初始来路或执行时的冻结计划不匹配。")
    question = frozen.get("purpose")
    if not isinstance(question, str) or not question.strip():
        raise ValueError("没有执行时冻结的研究问题；不从当前计划或后续输入补写。")
    data.update(start=start, execution={key: execution.get(key, "") for key in _SHORT}, question=question,
        stamp=dict(project_id=project["id"], note_id=note["id"], note_digest=note["digest"],
            task_id=task["id"], task_text=task["text"], plan_id=plan_id, plan_draft_id=line["id"],
            plan_draft_digest=line["digest"], continuation_id=start["id"], continuation_digest=start["digest"],
            experiment_id=execution["id"], question=question, frozen_plan_digest=start["plan_sha256"]))
    return data


def _bind(project, data, entry_id):
    if not data["stamp"] or not _stable(entry_id):
        raise ValueError("需要有准确来路的 C 执行和明确选定的比较。")
    stamp = data["stamp"]
    return bind_followup_result(project, data["origin"]["entry_id"], stamp["experiment_id"],
                                stamp["plan_id"], entry_id)


def _audit_fields(row):
    return {"followup_review_id": row["id"], "followup_review_digest": row["digest"],
            "followup_review_continuation_id": row["continuation_id"]}


def _is_utc(value):
    return isinstance(value, str) and datetime.fromisoformat(value).utcoffset() == timedelta(0)


def _equivalent(a, b):
    return a["binding"] == b["binding"] and all(a[k] == b[k] for k in _CONTENT)


def validate_followup_reviews(project):
    """Validate frozen evidence/revision links; no current scientific gate on history."""
    try:
        ledger = _ledger(project)
        if ledger:
            validate_research_notes(project)
            validate_continuations(project)
        contexts, bindings, last, expected = {}, {}, {}, {}
        for row in ledger:
            if (not isinstance(row, dict) or set(row) != _BODY | {"digest"}
                    or not _stable(row["id"]) or row["id"] in expected
                    or not _is_utc(row["created_at"]) or row["project_id"] != project["id"]
                    or row["digest"] != _digest(_without(row, "digest"))):
                raise ValueError("复核记录的工程、结构、编号或摘要不一致。")
            norm = _normalize(*(row[k] for k in _CONTENT))
            if any(row[k] != v for k, v in norm.items()):
                raise ValueError("人工复核的文字不是规范格式。")
            pid = row["plan_id"]
            if pid not in contexts:
                contexts[pid] = _context(project, pid, verified=True)
            ctx = contexts[pid]
            if (not ctx["stamp"] or any(row[k] != ctx["stamp"][k] for k in _STAMP_FIELDS)):
                raise ValueError("复核不属于冻结的原问题、待办、计划或确切 C 执行。")
            key = pid, row["binding"]["entry_id"]
            if key not in bindings:
                bindings[key] = _bind(project, ctx, key[1])[2]
            if row["binding"] != bindings[key]:
                raise ValueError("复核所记确切比较或 A/C 输入来源不一致。")
            old = last.get(row["continuation_id"])
            if ((row["previous_id"], row["previous_digest"]) !=
                    ((old["id"], old["digest"]) if old else (None, None))
                    or old is not None and _equivalent(old, row)):
                raise ValueError("复核没有衔接准确的前一版本，或重复了同一判断。")
            last[row["continuation_id"]] = row
            expected[row["id"]] = _audit_fields(row)
        actual = []
        for log in project["history"]:
            if log.get("event") != AUDIT_EVENT:
                continue
            ident = log.get("followup_review_id")
            if (ident not in expected or not _is_utc(log.get("at"))
                    or {k: v for k, v in log.items() if k not in ("event","at")} != expected[ident]):
                raise ValueError("复核缺少确切独立审计记录。")
            actual.append(ident)
        if actual != list(expected):
            raise ValueError("复核和审计记录数量或登记顺序不一致。")
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        raise ValueError("后续证据复核的关系或来源损坏。") from exc


def _formal(service, row):
    return (row["entry_id"], row["digest"]) in service._durable_comparison_ids


def _formal_review(service, review):
    return (review["id"], review["digest"]) in service._durable_followup_review_ids


def _record_view(service, row):
    return {**deepcopy(row), "project_saved": _formal_review(service, row)}


def _reviews(project, ctx):
    start = ctx["start"]
    return [r for r in _ledger(project) if start and r["continuation_id"] == start["id"]]


def followup_review_context(service, plan_id):
    """Find the original question and list saved, structural A/C candidates by ID only."""
    with service._lock:
        p = service.project
        validate_followup_reviews(p)
        ctx = _context(p, plan_id)
        origin = ctx["origin"]
        statuses = followup_evidence_status(service, origin)
        reviews = _reviews(p, ctx)
        last = reviews[-1] if reviews else None
        candidates = []
        blockers = []
        if not _formal(service, origin):
            blockers.append("原 A/B 比较尚未随本工程正式保存。")
        if not ctx["start"]:
            blockers.append("这份后续计划尚无确切已登记的 C 执行。")
        else:
            for candidate in p["extra53"]["comparisons"]:
                if not _formal(service, candidate) or candidate["entry_id"] == origin["entry_id"]:
                    continue
                try:
                    _, exact, bind = _bind(p, ctx, candidate["entry_id"])
                except ValueError:
                    continue  # An unrelated comparison is not a candidate.
                snap = exact["snapshot"]
                candidates.append(dict(entry_id=exact["entry_id"], entry_digest=exact["digest"],
                    snapshot_id=snap["id"], snapshot_digest=snap["digest"], title=snap["title"],
                    recorded_at=exact["recorded_at"], project_saved=True))
            if not candidates:
                blockers.append("没有找到已正式保存且精确对应此 C 执行的 A/C 比较。")
        if last and not _formal_review(service, last):
            blockers.append("上一版人工复核还未正式保存；请先 Ctrl+S 再另记一版。")
        return deepcopy(dict(project_id=p["id"], plan_id=plan_id, plan=ctx["plan"], task=ctx["task"],
            note_id=ctx["note_id"], question=ctx["question"],
            continuation_id=ctx["start"]["id"] if ctx["start"] else None,
            experiment_id=ctx["execution"]["id"] if ctx["execution"] else None, execution=ctx["execution"],
            origin=origin, origin_status=statuses, candidates=candidates,
            reviews=[_record_view(service,row) for row in reviews], latest_review_id=last["id"] if last else None,
            latest_review_saved=_formal_review(service,last) if last else False,
            blockers=blockers, can_review=not blockers))


def _read_result(service, ctx, entry_id):
    origin, entry, binding = _bind(service.project, ctx, entry_id)
    return deepcopy(dict(entry=entry, origin=origin, binding=binding,
                         evidence=followup_evidence_status(service, entry),
                         project_saved=_formal(service, entry),
                         origin_project_saved=_formal(service, origin)))


def read_followup_result(service, plan_id, entry_id):
    with service._lock:
        return _read_result(service, _context(service.project, plan_id), entry_id)


def read_followup_review(service, plan_id, review_id):
    """Return the historical human assessment separately from today's evidence status."""
    if not _stable(review_id):
        raise ValueError("请明确选择一条既有人工复核。")
    with service._lock:
        p = service.project
        validate_followup_reviews(p)
        ctx = _context(p, plan_id)
        row = next((r for r in _reviews(p,ctx) if r["id"] == review_id), None)
        if row is None:
            raise ValueError("此人工复核不属于选定的后续计划。")
        data = _read_result(service, ctx, row["binding"]["entry_id"])
        if data["binding"] != row["binding"]:
            raise ValueError("无法核对该人工复核的准确冻结证据。")
        return {**data, "review": _record_view(service,row)}


def _formal_pin(service):
    return _digest([sorted(service._durable_comparison_ids),
                    sorted(service._durable_followup_review_ids)])


def _prepared(service, plan_id, entry_id, content, expected_previous_id):
    p = service.project
    validate_followup_reviews(p)
    ctx = _context(p, plan_id)
    origin, entry, binding = _bind(p, ctx, entry_id)
    if not (_formal(service, origin) and _formal(service, entry)):
        raise ValueError("先把确切的原 A/B 和这份 A/C 比较随本工程正式保存。")
    reviews = _reviews(p, ctx)
    last = reviews[-1] if reviews else None
    if expected_previous_id != (last["id"] if last else None):
        raise ValueError("须确认准确的最新复核版本，不能跳过或覆盖。")
    if last and not _formal_review(service, last):
        raise ValueError("须先将上一版人工复核随本工程正式保存。")
    latest = {**ctx["stamp"], "binding":binding, **content}
    if last and _equivalent(last, latest):
        raise ValueError("相同证据和人工判断已经记录，不重复新增。")
    evidence = followup_evidence_status(service, entry)
    if (evidence["state"] != "current" or evidence["current"] is not True
            or evidence["publishable"] is not True):
        raise ValueError("所选 A/C 仅供历史或当前无法核验，不能作为新复核证据。")
    if (hasattr(service, "preview_ac") and content["decision"] != "unresolved"
            and target_scope(origin, entry)["planned_target_met"] is False):
        raise ValueError("本条未核对原计划目标的共同实测；仅可记录“仍缺证据”，不能支持或否定该目标。")
    body = dict(**latest, previous_id=last["id"] if last else None,
                previous_digest=last["digest"] if last else None,
                window=service.draft_path.name, document=id(p), generation=service.generation,
                formal_digest=_formal_pin(service))
    return {**body, "token":_digest(body)}


def preview_followup_review(service, plan_id, entry_id, *, decision, author, basis, gap="",
                            expected_previous_id=None, expected_generation=None):
    content = _normalize(decision, author, basis, gap)
    with service._lock:
        if expected_generation is not None and (type(expected_generation) is not int
                                               or expected_generation != service.generation):
            raise ValueError("选定证据时的工程版本已变化，请重新选择。")
        return deepcopy(_prepared(service, plan_id, entry_id, content, expected_previous_id))


def commit_followup_review(service, proposal):
    """Append one human assessment only after explicit, fresh confirmation."""
    proposal = deepcopy(proposal)
    with service._lock:
        p = service.project
        if (not isinstance(proposal, dict) or set(proposal) != _PREVIEW
                or proposal["window"] != service.draft_path.name or proposal["document"] != id(p)
                or proposal["project_id"] != p["id"] or type(proposal["generation"]) is not int
                or proposal["generation"] != service.generation
                or proposal["formal_digest"] != _formal_pin(service)
                or proposal["token"] != _digest(_without(proposal,"token"))):
            raise ValueError("复核预览已过期、来源或内容改变，请重新预览。")
        try:
            latest = _prepared(service, proposal["plan_id"], proposal["binding"]["entry_id"],
                               _normalize(*(proposal[k] for k in _CONTENT)), proposal["previous_id"])
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError("复核预览缺少准确证据。") from exc
        if latest != proposal:
            raise ValueError("复核依据或前一版本已变化，请重新预览。")
        record = {k: latest[k] for k in _BODY - {"id","created_at"}}
        record.update(id=uuid4().hex, created_at=core._now())
        record["digest"] = _digest(record)
        previous, audit = p["extra515"], p["history"]
        counters = service.generation, service.dirty
        try:
            p["extra515"] = {"followup_reviews": [*previous["followup_reviews"], record]}
            p["history"] = list(audit)
            service._change(AUDIT_EVENT, **_audit_fields(record))
            validate_followup_reviews(p)
        except BaseException:
            p["extra515"], p["history"] = previous, audit
            service.generation, service.dirty = counters
            raise
        return _record_view(service, record)
