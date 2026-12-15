"""Read-only preview for deliberate 5.4 condition/method correction.

Provenance is by stable experiment, dataset, run and result IDs, not labels.
A preview contains no confirmed_at/evidence_id for the proposed replacement.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import re
from uuid import uuid4

from ..desktop import project as core
from .actual_conditions531 import build_evidence, validate_evidence
from .lab_records import record_view

_PREVIEW_KEYS = {"project_id", "record_id", "previous", "new", "impact", "token"}
# Imported legacy programs already have this exact copy shape. Drafts use
# current record revisions and never search data by name/number/time order.
_ATTESTATION_KEYS = {"confirmed_utc", "evidence_id"}


def _intent(evidence):
    return {k: v for k, v in evidence.items() if k not in _ATTESTATION_KEYS}


def _token(value):
    return sha256(core._dump(value)).hexdigest()


def correction_impact(project, record_id, previous=None):
    """Current rerun candidates and frozen descendants, separated by authority.

    Only tracked computed exports are listed. No external file is opened, nor
    are unrelated datasets pulled into a rerun because they share a full run.
    """
    lab = project["lab52"]
    dataset_ids = sorted({d["id"] for d in project["datasets"]
                          if d.get("experiment_id") == record_id})
    runs, fits, history, files = [], [], [], []
    related_run_ids = {}
    fit_ids = set()
    freeze = project["extra531"]["run"]
    for rid, run in sorted(lab["run_links"].items()):
        part = sorted({item["dataset_id"] for item in run["inputs"]
                       if (item.get("record") or {}).get("id") == record_id})
        if not part:
            continue
        related_run_ids[rid] = set(part)
        already_history = not any(previous is not None and
                                  freeze.get(rid, {}).get(did, {}).get("facts") == previous
                                  for did in part)
        runs.append(dict(id=rid, at=run.get("at", ""), dataset_ids=part,
                         total_inputs=len(run["inputs"]), already_history=already_history))
        for fid, fit in sorted(run["fits"].items()):
            hit = sorted(set(fit.get("dataset_ids", ())) & related_run_ids[rid])
            if not hit:
                continue
            fit_ids.add(fid)
            fits.append(dict(id=fid, run_id=rid, dataset_ids=hit, model=fit.get("model", ""),
                             total_inputs=len(fit.get("dataset_ids", ()))))
    for entry in project["extra53"]["comparisons"]:
        snap = entry["snapshot"]
        affected = sorted({s["fit_id"] for s in snap["series"] if s.get("fit_id") in fit_ids})
        if affected:
            history.append(dict(id=entry["entry_id"], snapshot_id=snap["id"],
                                at=entry["recorded_at"], fit_ids=affected))
    for xid, export in sorted(lab["figures"].items()):
        rid, fid = export.get("run_id"), export.get("fit_id")
        affected = rid in related_run_ids and bool(
            related_run_ids[rid] & set(export.get("dataset_ids", ())))
        if fid in fit_ids or affected:
            files.append(dict(id=xid, name=export.get("name", ""), at=export.get("at", ""),
                              run_id=rid, fit_id=fid, sha256=export.get("sha256", "")))
    return dict(dataset_ids=dataset_ids, runs=runs, fits=fits, comparisons=history,
                tracked_exports=files)


def preview_correction(project, record_id, *, mode, values, actor, reason):
    """Validate requested form input; compute dependency impact without writing."""
    record = record_view(project, record_id)
    previous = project["extra531"]["facts"].get(record_id)
    if previous is None:
        raise ValueError("这次实验尚无已确认依据。请先用「确认实际条件」。")
    validate_evidence(previous, record)
    new = _intent(build_evidence(project, record_id, mode, values, actor=actor, reason=reason))
    if new == _intent(previous):
        raise ValueError("本次与已有依据完全相同，无需重复登记。")
    impact = correction_impact(project, record_id, previous)
    impact["scientific_values_changed"] = any(previous[k] != new[k] for k in ("values", "mode"))
    body = dict(project_id=project["id"], record_id=record_id, previous=deepcopy(previous),
                new=new, impact=impact)
    return {**body, "token": _token(body)}


def validate_preview(project, proposal):
    """Reject stale/altered previews; return fresh, complete confirmation evidence.

    Hold one workstation lock over this check plus the caller's journal/facts
    publication. Neither preview payload nor its digest is an authorization
    token: only an explicit fresh confirmation should call this path.
    """
    if (not isinstance(proposal, dict) or proposal.keys() != _PREVIEW_KEYS
            or proposal.get("project_id") != project["id"]):
        raise ValueError("预览格式或工程不一致，请重新预览。")
    try:
        new = proposal["new"]
        mode = new["mode"]
        args = dict(mode=mode, values=None if mode == "as_planned" else new["values"],
                    actor=new["actor"], reason=new["reason"])
        expected = preview_correction(project, proposal["record_id"], **args)
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError("预览内容无效，请重新预览。") from exc
    if proposal != expected:
        raise ValueError("实际依据或依赖结果已有变化，请重新预览影响。")
    final = build_evidence(project, proposal["record_id"], **args)
    if _intent(final) != expected["new"]:
        raise ValueError("实际依据已变化，请重新预览。")
    return final



_EVENT_KEYS = {"id", "at", "project_id", "record_id", "previous", "new", "impact", "digest"}
_IMPACT_KEYS = {"dataset_ids", "runs", "fits", "comparisons", "tracked_exports", "scientific_values_changed"}
_COLUMNS = {
    "runs": {"at", "id", "dataset_ids", "total_inputs", "already_history"},
    "fits": {"id", "run_id", "dataset_ids", "model", "total_inputs"},
    "comparisons": {"id", "snapshot_id", "at", "fit_ids"},
    "tracked_exports": {"id", "name", "at", "run_id", "fit_id", "sha256"},
}


def _ids(values, label, *, allow_empty=True):
    if (not isinstance(values, list) or not allow_empty and not values
            or any(not isinstance(v, str) or not v.strip() for v in values)
            or len(set(values)) != len(values)):
        raise ValueError(label + "的历史标识无效。")
    return set(values)


def _validate_impact(impact):
    if (not isinstance(impact, dict) or set(impact) != _IMPACT_KEYS
            or type(impact["scientific_values_changed"]) is not bool):
        raise ValueError("更正影响摘要缺失或格式不明。")
    _ids(impact["dataset_ids"], "可定位曲线")
    ids = {}
    for key, columns in _COLUMNS.items():
        rows = impact[key]
        if not isinstance(rows, list) or any(not isinstance(r, dict) or set(r) != columns for r in rows):
            raise ValueError("更正影响关系结构无效。")
        ids[key] = _ids([r["id"] for r in rows], "受影响结果")
        for r in rows:
            if key in ("runs", "fits"):
                pts = _ids(r["dataset_ids"], "受影响输入", allow_empty=False)
                if type(r["total_inputs"]) is not int or r["total_inputs"] < len(pts):
                    raise ValueError("更正影响输入数与记录不一致。")
            for name in columns & {"at", "name", "sha256", "model"}:
                if not isinstance(r[name], str):
                    raise ValueError("更正影响对象说明不是文本。")
    by_run = {e["id"]: set(e["dataset_ids"]) for e in impact["runs"]}
    if any(type(r["already_history"]) is not bool for r in impact["runs"]):
        raise ValueError("更正影响的历史状态不明。")
    if any(not isinstance(f["run_id"], str) or f["run_id"] not in by_run
           or not set(f["dataset_ids"]) <= by_run[f["run_id"]] for f in impact["fits"]):
        raise ValueError("更正影响中拟合未连接到相应运行输入。")
    for row in impact["comparisons"]:
        _ids([row["snapshot_id"]], "比较快照", allow_empty=False)
        if not _ids(row["fit_ids"], "比较拟合", allow_empty=False) <= ids["fits"]:
            raise ValueError("更正影响中比较未连接到相应拟合。")
    for row in impact["tracked_exports"]:
        if (any(v is not None and not isinstance(v, str) for v in (row["run_id"], row["fit_id"]))
                or row["run_id"] not in ids["runs"] and row["fit_id"] not in ids["fits"]):
            raise ValueError("更正影响中已登记导出缺少运行或拟合。")


def make_correction_entry(project, proposal):
    """Return a detached event. Caller writes it and current evidence together."""
    evidence = validate_preview(project, proposal)
    event = dict(id=uuid4().hex, at=evidence["confirmed_utc"], project_id=project["id"],
                 record_id=proposal["record_id"], previous=deepcopy(proposal["previous"]),
                 new=evidence, impact=deepcopy(proposal["impact"]))
    return {**event, "digest": _token(event)}


def validate_correction_journal(project):
    """Pure file guard. Validate the immutable captured impact, not today's graph."""
    try:
        rows = project["extra54"]["corrections"]
        facts = project["extra531"]["facts"]
        if not isinstance(rows, list):
            raise ValueError("条件更正历史不是列表。")
        revisions, ids, new_ids = {}, set(), set()
        for event in rows:
            if not isinstance(event, dict) or set(event) != _EVENT_KEYS:
                raise ValueError("条件更正历史字段无效。")
            key = event["id"]
            if (not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key)
                    or key in ids or event["project_id"] != project["id"]
                    or event["digest"] != _token({k: v for k, v in event.items() if k != "digest"})):
                raise ValueError("条件更正历史标识或摘要无效。")
            ids.add(key)
            record_id = event["record_id"]
            if not isinstance(record_id, str) or not record_id:
                raise ValueError("条件更正没有关联实验。")
            record = record_view(project, record_id)
            previous = validate_evidence(event["previous"], record)
            new = validate_evidence(event["new"], record)
            if (previous is None or new is None or event["at"] != new["confirmed_utc"]
                    or _intent(previous) == _intent(new)
                    or previous["evidence_id"] == new["evidence_id"]
                    or new["evidence_id"] in new_ids
                    or record_id in revisions and previous != revisions[record_id]):
                raise ValueError("条件更正的新旧证据不能连续核对。")
            new_ids.add(new["evidence_id"])
            revisions[record_id] = new
            _validate_impact(event["impact"])
            if event["impact"]["scientific_values_changed"] != any(
                    previous[k] != new[k] for k in ("values", "mode")):
                raise ValueError("条件更正的比较字段与影响声明不一致。")
        for record_id, accepted in revisions.items():
            if accepted != facts.get(record_id):
                raise ValueError("当前条件与最终更正记录不一致。")
    except (KeyError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
        raise ValueError("条件更正历史格式无效。") from exc
