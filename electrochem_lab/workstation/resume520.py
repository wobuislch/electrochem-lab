"""5.20 local bookmarks and an explicitly scoped ordinary A/C comparison.

Only pin/clear touch preferences. Context and preview have no project side effects.
Scientific observations, fits, comparisons and human judgements keep their earlier
schemas and authoritative validation paths; a bookmark is never scientific evidence.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import compare53 as comp
from .compare_adapter53 import CompareSource
from .continuation_source56 import _lineage
from .followup_evidence515 import _confirmed_c, _experiment, _frozen, followup_evidence_status
from . import followup_review515 as rev


def _slot(service):
    if service.path is None or not service.project._origin:
        raise ValueError("未保存的工程或恢复草稿没有正式路径；请先另存工程。")
    path = Path(service.path).resolve()
    if path != Path(service.project._origin[0]).resolve():
        raise ValueError("当前工程没有一致的正式文件来路。")
    key = sha256(os.path.normcase(str(path)).encode("utf-8")).hexdigest()
    return key, service.state_dir / "resume-520" / (key + ".json")


def _pin_body(service, plan_id, key):
    ctx = rev._context(service.project, plan_id)
    line = _lineage(service.project, plan_id)
    if (plan_id, line["id"], line["digest"]) not in service._resume_plans_saved:
        raise ValueError("此后续计划尚未正式保存，不能建立本机续做位置。")
    if not rev._formal(service, ctx["origin"]):
        raise ValueError("原比较尚未正式保存，不能建立位置。")
    return dict(schema="ecl.local.resume.1", path_key=key, project_id=service.project["id"],
                kind="followup_plan", plan_id=plan_id, lineage_id=line["id"],
                lineage_digest=line["digest"], note_id=line["note_id"], task_id=line["task_id"])


def pin(service, plan_id):
    """Explicitly replace exactly one path-local bookmark; never save the project."""
    with service._lock:
        key, path = _slot(service)
        body = _pin_body(service, plan_id, key)
        folder = path.parent
        folder.mkdir(parents=True, exist_ok=True)
        if folder.is_symlink() or path.is_symlink():
            raise ValueError("本机标记路径不可为链接。")
        temp = None
        try:
            with NamedTemporaryFile(dir=folder, prefix=".position-", delete=False) as f:
                temp = f.name
                f.write(json.dumps(body, ensure_ascii=True, sort_keys=True).encode("ascii"))
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, path)
        finally:
            if temp and os.path.exists(temp):
                os.unlink(temp)
        return dict(state="ready", plan_id=plan_id)


def clear(service):
    """Forget the local location only; clearing stale locations is allowed."""
    with service._lock:
        _, path = _slot(service)
        if path.parent.is_symlink() or path.is_symlink():
            raise ValueError("本机标记路径不可为链接。")
        path.unlink(missing_ok=True)
        return dict(state="none", plan_id=None)


def resolve(service):
    """Recover a navigation target, never selected controls or write authority."""
    result = dict(state="none", plan_id=None, context=None,
                  reason="未为这份正式工程设置本机续做位置；仍可使用最近工作。")
    with service._lock:
        if service.path is None or not service.project._origin:
            return dict(result, reason="未保存工程或恢复草稿不能继承正式工程的位置。")
        try:
            key, path = _slot(service)
            if path.parent.is_symlink() or path.is_symlink():
                raise ValueError("位置文件不可为链接。")
            if not path.exists():
                return result
            with path.open("rb") as f:
                raw = f.read(2049)
            if len(raw) > 2048:
                raise ValueError("位置记录异常。")
            body = json.loads(raw)
            if (not isinstance(body, dict) or body.get("project_id") != service.project["id"]
                    or body != _pin_body(service, body.get("plan_id"), key)):
                raise ValueError("位置记录不属于当前工程或原对象已改变。")
            current = context(service, body["plan_id"])
        except (ValueError, KeyError, TypeError, UnicodeError, OSError) as exc:
            return dict(result, state="stale", reason=f"原位置不可核实；请清除或重新指定。{exc}")
        return dict(state="ready", reason=current["reason"], plan_id=body["plan_id"], context=current)


def _side(series, experiment):
    xs = [p["x"] for p in series["points"]]
    return dict(id=series["id"], run_id=series["run_id"], fit_id=series["fit_id"],
                experiment_id=experiment, window=series["window"], x_unit=series["x_unit"],
                y_unit=series["y_unit"], span=[min(xs), max(xs)] if xs else [],
                sample_count=len(series["sources"]), source_digest=series["source_digest"],
                sources=[{k: s.get(k) for k in ("dataset_id", "experiment_id", "acquisition_id", "sample_id",
                         "filename", "sha256", "run_evidence_sha256")} for s in series["sources"]])


def _entry_row(entry, durable):
    snap = entry["snapshot"]
    return dict(entry_id=entry["entry_id"], entry_digest=entry["digest"], snapshot_id=snap["id"],
                snapshot_digest=snap["digest"], recorded_at=entry["recorded_at"],
                title=snap["title"], project_saved=durable)


def context(service, plan_id):
    """Read exact plan and C execution, never infer A or C from labels, time or y."""
    with service._lock:
        project = service.project
        data = rev._context(project, plan_id)
        rev.validate_followup_reviews(project)
        origin, execution = data["origin"], data["execution"]
        aid, a_raw = _frozen(origin)[0]
        xp = execution["id"] if execution else None
        ref = _side(aid, _experiment(aid))
        report = dict(project_id=project["id"], plan_id=plan_id, name=data["plan"]["name"],
                      question=data["question"], note_id=data["note_id"], task_id=data["task"]["id"],
                      experiment_id=xp, execution_name=execution["name"] if execution else "",
                      origin_entry_id=origin["entry_id"], origin_entry_digest=origin["digest"],
                      origin_snapshot_id=origin["snapshot"]["id"], origin_snapshot_digest=origin["snapshot"]["digest"],
                      reference=ref, candidates=[], target_x=origin["snapshot"].get("target_x"),
                      generation=service.generation, pending_entries=[], formal_entries=[],
                      reviews=[rev._record_view(service,r) for r in rev._reviews(project,data)],
                      state="plan", reason="已定位原计划，尚未登记本计划的执行。")
        def finish(stage, reason):
            report.update(state=stage, reason=reason, review_count=len(report["reviews"]),
                          latest_review_saved=bool(report["reviews"] and report["reviews"][-1]["project_saved"]))
            # Session epoch/document/slot make a UI selection non-portable. No token is stored.
            report["token"] = comp._digest([report, id(project), service.draft_path.name])
            return report
        if not xp:
            return finish("plan", report["reason"])
        for entry in project["extra53"]["comparisons"]:
            if entry["entry_id"] == origin["entry_id"]:
                continue
            try:
                rev._bind(project, data, entry["entry_id"])
            except ValueError:
                continue
            saved = rev._formal(service, entry)
            row = _entry_row(entry, saved)
            if saved:
                row["evidence_state"] = followup_evidence_status(service, entry)["state"]
            report["formal_entries" if saved else "pending_entries"].append(row)
        if report["pending_entries"]:
            return finish("pending", "已登记确切 A/C 比较但未正式保存。请关闭对话框并 Ctrl+S；不要重复登记。")
        if report["formal_entries"]:
            return finish("formal", "有正式 A/C；请明确选择登记条目。比较或人工判断不代表研究问题自动关闭。")
        if not rev._formal(service, origin) or (plan_id, _lineage(project,plan_id)["id"],
                _lineage(project,plan_id)["digest"]) not in service._resume_plans_saved:
            return finish("blocked", "请先正式保存原比较及后续计划，再准备 A/C。")
        adapter = CompareSource(service)
        records = comp._indexed(adapter)
        live = records.get(aid["id"])
        if not (live and live.get("current") is True and
                comp._source_matches(adapter, aid, live, a_raw)):
            return finish("blocked", "原 A 的确切拟合、运行或冻结科学来源已失效；不会用其他同值 A 代替。")
        status = service.inspect_execution_review(xp)
        for raw in records.values():
            # A mixed fit, an unknown execution, or identical data from another C is not this C.
            if {s.get("experiment_id") for s in raw["sources"]} != {xp} or not raw["sources"]:
                continue
            c = comp._series(raw)
            row = _side(c, xp)
            issues = []
            try:
                _confirmed_c(c, xp, plan_id)
            except ValueError as exc:
                issues.append(str(exc))
            # Ordinary policy evaluates the exact live pair; never replace a blocker with a confirmation.
            screen = comp._evaluate([live, raw], title="A/C", target_x=None,
                                    confirmation="", schema=comp._PROVENANCE_SCHEMA)
            issues.extend(screen["blockers"])
            if screen["eligibility"] in {"diagnostic", "historical"} and not issues:
                issues.append("该组合只可诊断或查看历史。")
            report["candidates"].append(dict(row, eligible=not issues,
                       reason="；".join(dict.fromkeys(issues)) if issues else "当前可选；仍须人工核对。"))
        # Missing unrelated items are informative; the ordinary per-fit policy governs selected inputs.
        if not any(r["eligible"] for r in report["candidates"]):
            if not status["minimum_ready"]:
                return finish("handoff", "执行待核：" + "；".join(status["blockers"]))
            return finish("fit", "没有可选的合格 C 拟合。请查看本执行的数据、分析和下列不可用原因。")
        return finish("prepare", "原 A 已定位。只列本次 C 执行；请明确选择拟合并重新核对目标浓度。")


def preview(service, plan_id, context_token, candidate_id, *, target_x, confirmation="", title="A/C 复核"):
    """Use existing ordinary comparison engine. No auto selection and no scientific writes."""
    with service._lock:
        now = context(service, plan_id)
        if now["state"] != "prepare" or now["token"] != context_token:
            raise ValueError("准备上下文已变化或不可写，请刷新后重新明确选择。")
        chosen = next((r for r in now["candidates"] if r["id"] == candidate_id and r["eligible"]), None)
        if chosen is None:
            raise ValueError("请明确选本次 C 执行且当前可用的一份拟合。")
        if type(target_x) not in (int, float) or not math.isfinite(target_x):
            raise ValueError("请重新核对并输入共同实测的有限目标浓度。")
        adapter = CompareSource(service)
        a = now["reference"]["id"]
        snap = comp.build_comparison(adapter, [a, candidate_id], reference_id=a, title=title,
                                     target_x=target_x, confirmation=confirmation)
        if snap["compatible"] and any(s["observed"] is None for s in snap["series"]):
            raise ValueError("所选浓度没有双方共同实测点；不能用插值或模型值代替。")
        if snap["publishable"] and snap["eligibility"] == "publishable":
            comp.require_publishable(adapter, snap)
        result = dict(plan_id=plan_id, context_token=context_token, candidate_id=candidate_id,
                      snapshot=snap)
        result["token"] = comp._digest(result)
        return result


def commit(service, proposal, notes):
    """A normal 5.3 history entry only. Does not save project / mark reviewed / imply a correction."""
    with service._lock:
        if (not isinstance(proposal, dict) or set(proposal) !=
                {"plan_id", "context_token", "candidate_id", "snapshot", "token"}):
            raise ValueError("缺少完整比较预览。")
        p = deepcopy(proposal)
        if p.pop("token") != comp._digest(p):
            raise ValueError("比较预览已更改。")
        s = p["snapshot"]
        comp.validate_snapshot(s)
        fresh = preview(service, p["plan_id"], p["context_token"], p["candidate_id"],
                        target_x=s["target_x"], confirmation=s["confirmation"], title=s["title"])["snapshot"]
        scientific = lambda row: {k:v for k,v in row.items() if k not in {"id","created_at","digest"}}
        if scientific(fresh) != scientific(s):
            raise ValueError("冻结来源或比较方向变化；不得登记旧预览。")
        # Keep the ordinary journal/validation path, but publish the joined task evidence
        # as one in-memory transaction if a journal event or postcondition fails.
        project = service.project
        history = project["history"]
        entries = project["extra53"]["comparisons"]
        generation, dirty = service.generation, service.dirty
        project["history"] = list(history)
        try:
            entry_id = service.save_comparison(s, notes)
            rev._bind(project, rev._context(project, p["plan_id"]), entry_id)
        except BaseException:
            project["extra53"]["comparisons"], project["history"] = entries, history
            service.generation, service.dirty = generation, dirty
            raise
        return entry_id
