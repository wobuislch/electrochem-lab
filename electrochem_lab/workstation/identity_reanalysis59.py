"""Explicit reanalysis of one fit affected by one confirmed curve-identity correction."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import re
from uuid import uuid4

from ..desktop import analysis, project, state
from . import calibration_report
from .compare_adapter53 import _checked_fit
from .reanalysis54 import _cancelled, _check_reproduced, _digest, _fit, _seal
from .service import _linked, _options, _view


_ID = re.compile(r"[0-9a-f]{32}")
_KINDS = ("record", "acquisition", "sample", "electrode", "batch")
_DESCRIPTION = ("仅按原标曲所用的全组曲线、固定窗口和算法复算一次；"
                "不改变当前选择，不恢复旧结果，不自动比较或导出。")
_LOG_KEYS = frozenset({
    "id", "project_id", "record_id", "correction_id", "correction_digest", "corrected_dataset_id",
    "dataset_ids", "source_run_id", "source_fit_id", "source_fit_sha256", "run_id", "fit_id",
    "fit_sha256", "params", "model", "previous_workflow_id", "previous_workflow_sha256", "at", "digest"
})


def _logs(data):
    ext = data.get("extra59")
    if (not isinstance(ext, dict) or set(ext) != {"identity_reanalysis"}
            or not isinstance(ext["identity_reanalysis"], list)):
        raise ValueError("5.9 关联更正定向重算登记不完整。")
    return ext["identity_reanalysis"]


def _events(data):
    return data["extra58"]["identity_rebinds"]


def _event(data, correction_id):
    if not isinstance(correction_id, str) or not _ID.fullmatch(correction_id):
        raise ValueError("请选择本工程一条已确认关联更正的确切编号。")
    found = [event for event in _events(data) if event["id"] == correction_id]
    if len(found) != 1 or found[0]["project_id"] != data["id"]:
        raise ValueError("未找到本工程已确认的关联更正。")
    event = found[0]
    if event["digest"] != _digest({k: v for k, v in event.items() if k != "digest"}):
        raise ValueError("本次关联更正摘要不一致。")
    return event


def _in_scope(event, run_id, fit_id, ids):
    return event["dataset_id"] in ids and any(
        f["run_id"] == run_id and f["id"] == fit_id and f["dataset_ids"] == [event["dataset_id"]]
        and f["total_inputs"] == len(ids) for f in event["impact"]["fits"]
    )


def _retired_by(event, run_id, ids):
    return (event["dataset_id"] in ids
            and any(r["id"] == run_id and r["dataset_ids"] == [event["dataset_id"]]
                    for r in event["impact"]["runs"]))


def _was_current(event, run_id):
    return any(r["id"] == run_id and not r["already_history"] for r in event["impact"]["runs"])


def _actual_ids(origin):
    return tuple((origin.get(k) or {}).get("id") for k in _KINDS)


def _record_rows(data, run_id, ids):
    rows = {}
    for row in data["results"]:
        if row.get("run_id") == run_id and row.get("dataset_id") in ids:
            did = row["dataset_id"]
            if did in rows:
                raise ValueError("原运行同一曲线记录不唯一。")
            rows[did] = row
    if set(rows) != set(ids):
        raise ValueError("原运行的部分统计结果缺失。")
    return [rows[did] for did in ids]


def _preview(data, epoch, window_key, correction_id, run_id, fit_id):
    from .identity_reanalysis_policy59 import preflight_identity_inputs

    event = _event(data, correction_id)
    run, fit = _fit(data, run_id, fit_id)
    ids = list(fit["dataset_ids"])
    eid, did = event["experiment_id"], event["dataset_id"]
    blockers = []
    receipt = next((r for r in _logs(data)
                    if (r["correction_id"], r["source_run_id"], r["source_fit_id"])
                    == (correction_id, run_id, fit_id)), None)
    if receipt:
        blockers.append("这条更正已按该原标曲重算，请按登记的拟合编号查看，不重复写入。")
    table = {row["dataset_id"]: row for row in run["inputs"]}
    single_group = bool(ids) and len(ids) == len(set(ids)) and all(
        i in table and _actual_ids(table[i])[0] == eid for i in ids
    )
    if not single_group:
        blockers.append("原拟合并非本次更正的同一次执行内完整曲线组，不能截取、扩充或混用。")
    affected = _in_scope(event, run_id, fit_id, ids)
    if not affected:
        blockers.append("该原拟合不在这次更正冻结的影响范围。")
    more = [e["id"] for e in _events(data) if _retired_by(e, run_id, ids)]
    if more != [correction_id] or not _was_current(event, run_id):
        blockers.append("原标曲或同行曲线曾有其它身份更正，不能只按所选这一条恢复。")
    latest = next((e["id"] for e in reversed(_events(data)) if e["dataset_id"] == did), None)
    if latest != correction_id:
        blockers.append("已有更新的曲线关联更正；该条仅作历史回查。")
    supported = fit.get("model") in {"linear", "log10"} and fit.get("method") == "OLS" and not fit.get("independent")
    if not supported:
        blockers.append("仅复用原线性或常用对数的描述性普通最小二乘标曲，不切换模型。")
    try:
        options = _options(run["params"])
    except (ValueError, TypeError, KeyError):
        options = {}
        blockers.append("原标曲没有可复用的固定计算参数。")
    if single_group and affected and supported:
        blockers.extend(preflight_identity_inputs(data, event, run_id, fit_id)["blockers"])
    inputs = [
        dict(dataset_id=i, data_source_sha256=(table[i].get("source") or {}).get("sha256"),
             trace_sha256=table[i].get("trace_sha256"), x_unit=table[i].get("x_unit"),
             y_unit=table[i].get("y_unit")) for i in ids if i in table
    ]
    return _seal(dict(schema=1, project_id=data["id"], record_id=eid, correction_id=correction_id,
                      correction_digest=event["digest"], run_id=run_id, fit_id=fit_id,
                      dataset_ids=ids, params=options, model=fit.get("model"),
                      algorithm=fit.get("algorithm"), inputs=inputs, corrected_dataset_id=did,
                      before_identity=deepcopy(event["before_identity"]),
                      after_identity=deepcopy(event["after_identity"]),
                      source_fit_sha256=_digest(fit), description=_DESCRIPTION,
                      blockers=list(dict.fromkeys(blockers)), can_apply=not blockers,
                      generation=epoch, window_key=window_key, receipt=deepcopy(receipt)))


def identity_reanalysis_candidates(service, correction_id):
    """Return exact fits frozen at correction, with no implied selection."""
    with service._lock:
        data = service.project
        event = _event(data, correction_id)
        return [_preview(data, service.generation, service.draft_path.name, correction_id,
                         row["run_id"], row["id"]) for row in event["impact"]["fits"]]


def preview_identity_reanalysis(service, correction_id, run_id, fit_id):
    """Preview what may be run; this does not read instrument/archive bytes or write."""
    with service._lock:
        return _preview(service.project, service.generation, service.draft_path.name,
                        correction_id, run_id, fit_id)


def apply_identity_reanalysis(service, proposal, *, on_progress=None, should_cancel=None):
    """Execute existing science on a detached view, then append in one epoch-checked swap."""
    from .identity_reanalysis_policy59 import check_recomputed_input, check_recomputed_row

    _cancelled(should_cancel)
    if not isinstance(proposal, dict) or not all(isinstance(proposal.get(k), str)
                                                 for k in ("correction_id", "run_id", "fit_id")):
        raise ValueError("请选择本工程的有效重算预览。")
    scope = proposal["correction_id"], proposal["run_id"], proposal["fit_id"]
    with service._lock:
        epoch, data = service._snapshot()
        window = service.draft_path.name
    current = _preview(data, epoch, window, *scope)
    if proposal != current:
        raise ValueError("重算预览已过期、来自其它窗口或已更改，请重新核对。")
    if not current["can_apply"]:
        raise ValueError("；".join(current["blockers"]))

    cid, old_rid, old_fid = scope
    event = _event(data, cid)
    ids, options = current["dataset_ids"], current["params"]
    old_run, old_fit = _fit(data, old_rid, old_fid)
    old_inputs = {row["dataset_id"]: row for row in old_run["inputs"]}
    previous = _record_rows(data, old_rid, ids)
    _checked_fit({"fit": old_fit, "inputs": [old_inputs[i] for i in ids]}, previous)
    if old_fit["result_hashes"] != state._fit_inputs(old_fit, previous):
        raise ValueError("原标曲登记与原统计窗口的摘要不一致。")

    staged = _view(data)
    # A separate staging history prevents controller helper events from updating an
    # existing trailing event. The live settings are never published by this action.
    staged["history"] = []
    datasets = _linked(staged, ids, verify=True)
    rows = []
    for prev, ds in zip(previous, datasets, strict=True):
        _cancelled(should_cancel)
        project.archived_bytes(ds)
        check_recomputed_input(event, prev, ds)
        new = analysis.analyze(ds, options)
        check_recomputed_row(prev, new, event=event)
        new["record_id"] = current["record_id"]
        rows.append(new)
        if on_progress:
            on_progress(len(rows), len(datasets))
    _cancelled(should_cancel)

    rid = state.add_run(staged, rows, options, options)
    child_view = {**staged, "experiments": data["experiments"], "datasets": data["datasets"]}
    publish_keys = set(service._freeze_run(child_view, rid))
    stats = state.require_current(staged, options, ids)
    computed = calibration_report.with_condition_warning(
        analysis.calibrate(stats, model=current["model"]), stats
    )
    child_fit = state.add_fit(staged, computed, options)
    _check_reproduced(old_fit, child_fit)
    publish_keys.update(service._freeze_fit(child_view, child_fit))
    entry = _seal(dict(id=uuid4().hex, project_id=data["id"], record_id=current["record_id"],
                       correction_id=cid, correction_digest=event["digest"],
                       corrected_dataset_id=event["dataset_id"], dataset_ids=ids,
                       source_run_id=old_rid, source_fit_id=old_fid, source_fit_sha256=_digest(old_fit),
                       run_id=rid, fit_id=child_fit["fit_id"], fit_sha256=_digest(child_fit),
                       params=options, model=current["model"], at=project._now(),
                       previous_workflow_id=old_run.get("workflow_id") or "",
                       previous_workflow_sha256=_digest(old_run.get("workflow"))))
    staged["extra59"]["identity_reanalysis"].append(entry)
    staged["history"] = data["history"] + staged["history"] + [
        dict(event="按曲线关联更正定向重算", at=entry["at"], reanalysis_id=entry["id"],
             correction_id=cid, run_id=rid, fit_id=entry["fit_id"])
    ]
    child_view["history"] = staged["history"]
    _validate_entries(child_view, [entry])
    publish_keys.update(("history", "results", "extra59"))
    if publish_keys - {"history", "results", "extra59", "lab52", "extra531"}:
        raise ValueError("运行登记返回了未授权修改的记录类别。")
    with service._lock:
        _cancelled(should_cancel)
        service._confirm(epoch)
        if current != _preview(service.project, epoch, service.draft_path.name, *scope):
            raise ValueError("科研登记已变化，未追加定向重算。")
        old = {key: service.project[key] for key in publish_keys}
        counters = service.generation, service.dirty
        try:
            for key in publish_keys:
                service.project[key] = child_view[key]
            service._change()
        except BaseException:
            service.project.update(old)
            service.generation, service.dirty = counters
            raise
    return deepcopy(entry)


def identity_reanalysis_history(service, correction_id=None):
    with service._lock:
        if correction_id is not None:
            _event(service.project, correction_id)
        return deepcopy([r for r in _logs(service.project)
                         if correction_id is None or r["correction_id"] == correction_id])


def _validate_entries(data, entries):
    from .identity_reanalysis_policy59 import validate_frozen_replay

    seen, used, children = set(), set(), {}
    for r in entries:
        core = {k: v for k, v in r.items() if k != "digest"}
        scope = r["correction_id"], r["source_run_id"], r["source_fit_id"]
        if (set(r) != _LOG_KEYS or not _ID.fullmatch(r["id"]) or r["digest"] != _digest(core)
                or r["project_id"] != data["id"] or datetime.fromisoformat(r["at"]).utcoffset() is None
                or r["id"] in seen or scope in used or r["run_id"] in children
                or r["run_id"] == r["source_run_id"]):
            raise ValueError("关联更正重算的身份、摘要、时间或唯一性无效。")
        seen.add(r["id"])
        used.add(scope)
        children[r["run_id"]] = r["source_run_id"]
        e = _event(data, r["correction_id"])
        journal_events = []
        for prior_event in _events(data):
            if _retired_by(prior_event, r["source_run_id"], r["dataset_ids"]):
                journal_events.append(prior_event["id"])
            if prior_event["id"] == e["id"]:
                break
        expected_log = dict(event="按曲线关联更正定向重算", at=r["at"], reanalysis_id=r["id"],
                            correction_id=e["id"], run_id=r["run_id"], fit_id=r["fit_id"])
        if journal_events != [e["id"]] or [h for h in data["history"]
                if h.get("reanalysis_id") == r["id"]] != [expected_log]:
            raise ValueError("重算事件未对应原更正时的冻结范围和唯一审计记录。")
        a, source = _fit(data, r["source_run_id"], r["source_fit_id"])
        b, child = _fit(data, r["run_id"], r["fit_id"])
        ids = r["dataset_ids"]
        if (not ids or len(ids) != len(set(ids)) or not _in_scope(e, *scope[1:], ids)
                or not _was_current(e, r["source_run_id"])
                or r["correction_digest"] != e["digest"] or r["corrected_dataset_id"] != e["dataset_id"]
                or r["record_id"] != e["experiment_id"]
                or source["dataset_ids"] != ids or child["dataset_ids"] != ids
                or _digest(source) != r["source_fit_sha256"] or _digest(child) != r["fit_sha256"]
                or source["model"] != r["model"] or child["model"] != r["model"]
                or _options(a["params"]) != r["params"] or _options(b["params"]) != r["params"]
                or (a.get("workflow_id") or "") != r["previous_workflow_id"]
                or _digest(a.get("workflow")) != r["previous_workflow_sha256"]):
            raise ValueError("关联更正与原标曲、新标曲、参数或输入登记不一致。")
        _check_reproduced(source, child)
        prior = {i["dataset_id"]: i for i in a["inputs"]}
        fresh = {i["dataset_id"]: i for i in b["inputs"]}
        pre_facts = data["extra531"]["run"][r["source_run_id"]]
        post_facts = data["extra531"]["run"][r["run_id"]]
        if len(b["inputs"]) != len(ids) or set(fresh) != set(ids) or set(post_facts) != set(ids):
            raise ValueError("新运行的曲线身份与指定原标曲组不一致。")
        for i in ids:
            old = prior[i]
            new = fresh[i]
            a_ids, b_ids = _actual_ids(old), _actual_ids(new)
            changed = i == r["corrected_dataset_id"]
            expected_a = (r["record_id"], *(e["before"][k+"_id"] for k in _KINDS[1:]))
            expected_b = (r["record_id"], *(e["after"][k+"_id"] for k in _KINDS[1:]))
            if (a_ids[0] != r["record_id"] or not all(a_ids) or not all(b_ids)
                    or ((a_ids, b_ids) != (expected_a, expected_b) if changed else a_ids != b_ids)
                    or any(old[k] != new[k] for k in ("params", "trace_sha256", "result_sha256", "mapping", "x_unit", "y_unit"))
                    or old["source"]["sha256"] != new["source"]["sha256"]
                    or pre_facts[i]["facts"] != post_facts[i]["facts"]):
                raise ValueError("定向重算曲线、来源或冻结科研依据不一致。")
        validate_frozen_replay(data, e, a, b, ids)
    done = set()
    for child in children:
        route = set()
        while child in children and child not in done:
            if child in route:
                raise ValueError("关联更正重算来源链不能有循环。")
            route.add(child)
            child = children[child]
        done.update(route)


def validate_identity_reanalyses(data):
    """Reopen old→new genealogy using frozen evidence, not mutable current facts."""
    try:
        _validate_entries(data, _logs(data))
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("关联更正重算登记缺失或损坏。") from exc
