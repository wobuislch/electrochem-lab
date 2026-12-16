"""Scientific scope of a 5.9 identity-only replay, separate from writes and UI.

Preview checks metadata and provenance only. The caller verifies embedded file
bytes and full mapped arrays, computes through the existing kernels, and commits.
"""
from __future__ import annotations

from ..desktop import analysis, project as core
from ..desktop.units import normalize_method
from .actual_conditions531 import planned_conflicts, validate_evidence
from .compare_policy531 import _REPEATS, known
from .identity_rebind58 import LABEL_FIELDS
from .lab_records import _DISPLAY, _LINK, bind_dataset, record_view
from .lab_trace import _origin, _records
from .service import _linked, _view
from .service531 import _claims

_OBJECTS = ("record", "acquisition", "sample", "electrode", "batch")
# Status, preparation anomalies and electrode use history are not merely captions.
_DISPLAY_ONLY = (_DISPLAY - {"status", "anomalies", "use_log"}) | {"code"}
_DEPS_IGNORE = {"requested", "workflow"}
_ID_FIELDS = LABEL_FIELDS | {"batch"}
_ROW_IGNORE = {"dependency", "run_id", "run_utc", "name", "record_id"}


def _equal(a, b):
    """Literal proof equality, not case-folding, unit conversion or fuzzy matching."""
    return core._dump(a) == core._dump(b)


def _identity(obj, roles):
    return {k: (obj.get(k) or {}).get("id") for k in roles}


def _signature(obj, ignoring=()):
    return {k: v for k, v in obj.items() if k not in _DISPLAY_ONLY and k not in ignoring}


def _labels(event, side):
    values = event[f"identity_labels_{side}"]
    if "batch_id" in values:
        values = {**values, "batch": values["batch_id"]}
    return values


def _label_delta(event, did, original, current):
    """Permit only mutable values actually attested by this event; top-level only."""
    for key in original.keys() | current.keys():
        a = {key: original[key]} if key in original else {}
        b = {key: current[key]} if key in current else {}
        if _equal(a, b):
            continue
        if did != event["dataset_id"] or key not in _ID_FIELDS:
            return False
        before, after = _labels(event, "before"), _labels(event, "after")
        if not (_equal(a, {key: before[key]} if key in before else {}) and
                _equal(b, {key: after[key]} if key in after else {})):
            return False
    return True


def _compare_dependency(event, previous, current):
    old = previous["dependency"]
    did, eid = previous["dataset_id"], event["experiment_id"]
    allow = _DEPS_IGNORE | {"conditions"}
    # _view may use a per-curve compatibility key once a first local label
    # is present. The old and new real ELN are separately bound by exact ID.
    if did == event["dataset_id"] and all(
            dep.get("experiment_id") in {eid, f"{eid}@{did}"} for dep in (old, current)):
        allow |= {"experiment_id"}
    if not _equal({k: v for k, v in old.items() if k not in allow},
                  {k: v for k, v in current.items() if k not in allow}):
        raise ValueError("原窗与当前曲线的身份范围、技术、列映射、单位或来源摘要已变动。")
    if not _label_delta(event, did, old["conditions"], current["conditions"]):
        raise ValueError("除本次明示的身份标签外，浓度、分组、权重、制备或其他分析元数据不可变化。")


def check_recomputed_input(event, previous, current_dataset):
    """Check pre-dispatch dependency and integrity of the old processed/raw window."""
    if current_dataset.get("id") != previous.get("dataset_id"):
        raise ValueError("复算数据不是原拟合的这条确切曲线。")
    _compare_dependency(event, previous, current_dataset["_dependency"])
    if (analysis._digest(previous["x"], previous["y"]) != previous["result_sha256"] or
            analysis._digest(previous["x"], previous["raw_y"])
            != previous["history"][0]["selected_sha256"]):
        raise ValueError("原窗的处理数值或所选原始点与其摘要不一致。")


def check_recomputed_row(previous, new, *, event=None):
    """A replay must retain decoded data, point mask, effective params and warnings.

    The only exclusions here are identities already attested in
    check_recomputed_input, textual name, and append-only run/evidence stamps.
    """
    def numeric_and_proof(row):
        return {k: v for k, v in row.items()
                if k not in _ROW_IGNORE and k not in _ID_FIELDS and k != "experiment_id"}
    if event is not None:
        _compare_dependency(event, previous, new["dependency"])
        if not _label_delta(event, previous["dataset_id"],
                            {k: v for k, v in previous.items() if k in _ID_FIELDS},
                            {k: v for k, v in new.items() if k in _ID_FIELDS}):
            raise ValueError("复算结果的样品或采集标签不在本次已证实的更正范围。")
    if not _equal(numeric_and_proof(previous), numeric_and_proof(new)):
        raise ValueError("旧窗口、读数、点掩码、处理参数、科学警告或数值没有原样复现。")


def _matrix_now(data, live):
    pair = _identity(live, ("record", "sample", "batch", "plan"))
    findings = [r for r in data["extra53"]["matrix"].get("history", ())
                if r.get("confirmed_at") and r.get("sample_id")
                and (r["experiment_id"], r["sample_id"], r["batch_id"], r["plan_id"]) ==
                (pair["record"], pair["sample"], pair["batch"], pair["plan"])]
    return findings[-1] if findings else None


def _matrix_consistent(old, current, corrected):
    if not corrected:
        # Later matrix events cannot manufacture analysis-time proof.
        return _equal(old, current)
    if not old:
        # An actual event for a *different* corrected sample may be captured
        # truthfully by the new run, not attached to the old one.
        return current is None or current.get("action") != "defer"
    return (bool(current) and current.get("action") not in {"defer"}
            and current.get("plan_id") == old.get("plan_id")
            and current.get("plan_version") == old.get("plan_version"))


def _failed(project, fit_id):
    return (fit_id == project["settings"].get("failed_fit_reference")
            or fit_id in project["extra53"].get("failed_fit_ids", ())
            or any(e.get("event") == "拟合未成功，上一组仅供历史查看"
                   and e.get("previous_fit_id") == fit_id for e in project["history"]))


def _same_scientific_evidence(data, event, run, old, live, imported, dataset, rows):
    did, eid = old["dataset_id"], event["experiment_id"]
    correct = did == event["dataset_id"]
    roles = _OBJECTS[1:]
    old_ids, now_ids = _identity(old, _OBJECTS), _identity(live, _OBJECTS)
    if not all(old_ids.values()) or not all(now_ids.values()) or any(
            obj["record"] != eid for obj in (old_ids, now_ids)):
        raise ValueError("旧拟合与当前曲线须保有同一确切执行及完整采集、样品、电极和制备身份。")
    if correct:
        if event["before"].get("batch_id") != event["after"].get("batch_id"):
            raise ValueError("更正跨越不同制备批次，不能沿用原标曲分组；请明确另开分析。")
        for k in roles:
            if old_ids[k] != event["before"].get(f"{k}_id") or now_ids[k] != event["after"].get(f"{k}_id"):
                raise ValueError("此原窗身份不是本次更正的准确前序，或当前关联不再是已确认目标。")
        if (any(origin.get("trace_sha256") != event["trace_sha256"] or
                origin["source"].get("sha256") != event["source_sha256"] for origin in (old, live))
                or not _equal({k: v for k, v in imported["metadata"].items() if k in LABEL_FIELDS},
                              event["identity_labels_after"])):
            raise ValueError("本次更正的原始、映射或已确认标签凭证不再吻合。")
    elif old_ids != now_ids:
        raise ValueError("原拟合另有曲线的采集、样品、电极或制备关联发生变化。")
    p = data["lab52"]["dataset_links"].get(did)
    if (not p or not _equal(p, bind_dataset(data, did, now_ids["acquisition"], **{k: p[k] for k in _LINK}))
            or len([r for r in data["lab52"]["dataset_links"].values()
                    if r.get("acquisition_id") == now_ids["acquisition"]]) != 1):
        raise ValueError("曲线登记关联冲突，或同一采集仍绑定多份导出。")
    if any(not _equal(old.get(k), live.get(k)) for k in ("dataset_id", "method", "mapping", "trace_sha256",
                                                        "x_unit", "y_unit", "plan")) or (
            not _equal({k: v for k, v in old["source"].items() if k != "path"},
                       {k: v for k, v in live["source"].items() if k != "path"})):
        raise ValueError("原始来源摘要、列映射、单位、实验计划快照或技术已变化。")
    if (live["source"].get("kind") != "file" or not imported["source"].get("archive_b64")
            or not live["source"].get("sha256") or not live.get("trace_sha256")
            or not live.get("x_unit") or not live.get("y_unit")):
        raise ValueError("缺少内归档、原始和映射摘要或确切轴单位，不能按原口径复算。")

    for name in _OBJECTS:
        a, b = old[name], live[name]
        ignore = ({"id", "sample_id", "electrode_id", "batch_id", "replicate_id"}
                  if correct and name != "record" else ())
        if not _equal(_signature(a, ignore), _signature(b, ignore)):
            raise ValueError("分析时与当前的实验、采集、样品、电极或制备条件另有变化；请另行明确分析。")
    for origin in (old, live):
        q = origin["acquisition"]
        if (q.get("status") != "已确认" or origin["batch"].get("status") != "已完成"
                or origin["record"].get("status") not in {"进行中", "已完成", "已归档"}
                or q.get("repeat_type") not in _REPEATS or not known(q.get("replicate_id"))
                or not normalize_method(q.get("method"))
                or normalize_method(q["method"]) != normalize_method(origin.get("method"))):
            raise ValueError("采集仍待核、技术或重复身份不一致，或实验/制备状态不允许复算。")

    record = record_view(data, eid)
    fact = data["extra531"]["facts"].get(eid)
    validate_evidence(fact, record)
    old_capsule = data["extra531"]["run"].get(run["run_id"], {}).get(did)
    if (not fact or fact.get("mode") not in {"actual", "as_planned"}
            or not known(fact["values"].get("protocol"))
            or (fact["mode"] == "as_planned" and planned_conflicts(record, record.get("planned_snapshot") or {}))):
        raise ValueError("需要分析时及当前同一份完整确认的实际条件和实验方法。")
    if (not isinstance(old_capsule, dict) or not _equal(old_capsule,
            _claims(data["id"], run["run_id"], did, fact, old_capsule.get("matrix")))):
        raise ValueError("原运行没有当前这份冻结实际条件，或证据摘要失配；不以补录事实代替原证据。")
    old_matrix = old_capsule["matrix"]
    if old_matrix:
        expected = (eid, old_ids["sample"], old_ids["batch"], old["plan"]["id"])
        registration = (old_matrix["experiment_id"], old_matrix["sample_id"],
                        old_matrix["batch_id"], old_matrix["plan_id"])
        if (expected != registration or old_matrix["project_id"] != data["id"]
                or not old_matrix.get("confirmed_at") or old_matrix.get("action") == "defer"
                or not any(_equal(e, old_matrix) for e in data["extra53"]["matrix"].get("history", ()))):
            raise ValueError("原采集对应的正式样品登记凭证不一致。")
    # Matrix changes may be legitimate when selecting a genuinely different
    # sample, not when changing only the code of the same acquisition.
    matrix_change = correct and any(old_ids[k] != now_ids[k] for k in ("sample", "batch"))
    if not _matrix_consistent(old_matrix, _matrix_now(data, live), matrix_change):
        raise ValueError("正式登记行新增、变更或计划版本不一致，不能作为仅身份更正复算。")
    _compare_dependency(event, rows[did], dataset["_dependency"])


def preflight_identity_inputs(project, event, run_id, fit_id):
    """Cheap metadata diagnostics; no external files or embedded bytes are read."""
    blockers = []
    try:
        run = project["lab52"]["run_links"][run_id]
        fit = run["fits"][fit_id]
        if _failed(project, fit_id):
            raise ValueError("原拟合已标为失败后的历史留档，不能借身份更正恢复为当前拟合。")
        wanted = fit["dataset_ids"]
        tally = set(wanted)
        if not wanted or len(wanted) != len(tally) or event["dataset_id"] not in tally:
            raise ValueError("原拟合必须完整且包含本次明确更正的那一条曲线。")
        old = [r for r in run["inputs"] if r["dataset_id"] in tally]
        rows = [r for r in project["results"] if r.get("run_id") == run_id and r.get("dataset_id") in tally]
        if not (len(old) == len(rows) == len(wanted) and
                {r["dataset_id"] for r in old} == {r["dataset_id"] for r in rows} == tally):
            raise ValueError("原拟合没有一一对应的冻结输入、原窗口或结果。")
        by_source = {r["dataset_id"]: r for r in old}
        by_row = {r["dataset_id"]: r for r in rows}
        present_rows = [d for d in project["datasets"] if d["id"] in tally]
        present = {r["id"]: r for r in present_rows}
        if present.keys() != tally or len(present_rows) != len(tally):
            raise ValueError("所选历史拟合有缺失曲线或当前项目身份不唯一。")
        # Latest 5.9 cohort is exact; never silently collapse corrected
        # replicates or add another observation for the same raw bytes.
        if len({r["source"].get("sha256") for r in present_rows}) != len(wanted):
            raise ValueError("原拟合包含字节等同的曲线；无法安全视为不同的确切输入。")
        records = _records(project)
        for dataset in _linked(_view(project), wanted):
            did = dataset["id"]
            live = _origin(project, present[did], records)
            try:
                _same_scientific_evidence(project, event, run, by_source[did], live, present[did], dataset, by_row)
            except ValueError as exc:
                blockers.append(f"{did}：{exc}")
    except ValueError as exc:
        blockers.append(str(exc))
    except (KeyError, TypeError, AttributeError) as exc:
        blockers.append(f"冻结输入或证据结构不完整（{type(exc).__name__}），不能按原口径复算。")
    return {"blockers": list(dict.fromkeys(blockers))}


def validate_frozen_replay(project, event, old_run, new_run, dataset_ids):
    """Reopen using strictly the frozen endpoints, never mutable current objects."""
    rid1, rid2 = old_run["run_id"], new_run["run_id"]
    wanted = set(dataset_ids)
    catalog = {rid: {x["dataset_id"]: x for x in r["inputs"]}
               for rid, r in ((rid1, old_run), (rid2, new_run))}
    saved = [q for q in project["results"] if q.get("run_id") in catalog and q.get("dataset_id") in wanted]
    indices = {(q["run_id"], q["dataset_id"]): q for q in saved}
    if len(saved) != len(indices) or len(indices) != 2 * len(wanted):
        raise ValueError("旧、新复算窗口必须一一对应，禁止复用同名统计。")
    for did in dataset_ids:
        original, computed = (indices[rid, did] for rid in (rid1, rid2))
        before, after = (catalog[rid][did] for rid in (rid1, rid2))
        prior, fresh = (project["extra531"]["run"][rid][did] for rid in (rid1, rid2))
        changed = did == event["dataset_id"]
        # Keep the validated old selection honest when the package is reopened.
        check_recomputed_input(event, original, {"id": did, "_dependency": computed["dependency"]})
        check_recomputed_row(original, computed, event=event)
        if not _equal(before.get("plan"), after.get("plan")):
            raise ValueError("新旧原冻结计划不一致。")
        if changed and (before["batch"]["id"] != after["batch"]["id"]
                        or before["batch"]["id"] != event["before"]["batch_id"]):
            raise ValueError("重算登记不得跨制备批次。")
        for name in _OBJECTS:
            ignore = ({"id", "sample_id", "electrode_id", "batch_id", "replicate_id"}
                      if changed and name != "record" else ())
            if not _equal(_signature(before[name], ignore), _signature(after[name], ignore)):
                raise ValueError("原及新冻结的科研条件或制备证据不一致。")
        fact = prior.get("facts")
        if (not fact or fact["mode"] not in {"actual", "as_planned"}
                or not known(fact["values"].get("protocol"))):
            raise ValueError("原窗口缺乏冻结且完整的实际条件或方法确认。")
        validate_evidence(fact)
        if not _equal(prior, _claims(project["id"], rid1, did, fact, prior.get("matrix"))) or (
                not _equal(fresh, _claims(project["id"], rid2, did, fact, fresh.get("matrix")))):
            raise ValueError("原或新窗口冻结实际条件与凭证摘要不一致。")
        matrix_change = changed and (before["sample"]["id"] != after["sample"]["id"])
        if not _matrix_consistent(prior["matrix"], fresh["matrix"], matrix_change):
            raise ValueError("重算的冻结登记行与原计划版本不一致。")
        for origin, row in ((before, original), (after, computed)):
            if (origin.get("result_sha256") != row.get("result_sha256")
                    or not _equal(origin.get("conditions"), row["dependency"]["conditions"])
                    or (fact["mode"] == "as_planned" and planned_conflicts(origin["record"], origin["plan"]))):
                raise ValueError("冻结来源或实际方法与原窗口内容不符。")
