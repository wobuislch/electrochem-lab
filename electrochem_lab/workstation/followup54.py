"""Read-only Home follow-ups derived from known project evidence, not guesses."""
from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from unicodedata import normalize

from .actual_conditions531 import planned_conflicts
from .compare53 import comparison_status
from .compare_adapter53 import CompareSource
from .compare_policy531 import _EXPORT_COPIES, _FAILURES, _REPEATS, inspected_facts, known
from .matrix_adapter53 import _matrix_rows
from .workflow521 import is_cancelled


@dataclass(frozen=True, slots=True)
class FollowUp:
    project_id: str
    kind: str
    title: str
    detail: str
    group_title: str
    experiment_id: str = ""
    batch_id: str = ""
    row_id: str = ""
    acquisition_id: str = ""
    curve_id: str = ""
    entry_id: str = ""
    focus_field: str = ""
    related_experiment_ids: tuple[str, ...] = ()
    missing_fields: tuple[str, ...] = ()

    @property
    def semantic_key(self) -> tuple[str, ...]:
        # Deliberately identity-based. Labels, file names and live ordering do
        # not determine the target. An acquisition can have multiple exports.
        if self.kind == "deferred_matrix":
            # Two executions started from the very same frozen plan can have
            # the same deterministic row ID. The scope must disambiguate them.
            return self.project_id, self.kind, self.experiment_id, self.batch_id, self.row_id
        target = {
            "pending_conditions": self.experiment_id,
            "unconfirmed_import": self.acquisition_id or self.curve_id,
            "stale_comparison": self.entry_id,
        }[self.kind]
        return self.project_id, ("unconfirmed_acquisition"
                                 if self.kind == "unconfirmed_import" and self.acquisition_id
                                 else self.kind), target


_ORDER = {"deferred_matrix": 0, "pending_conditions": 1,
          "unconfirmed_import": 2, "stale_comparison": 3}
_ARCHIVED = {*_FAILURES, "已归档"}
_FIELD_TEXT = {"conditions": "实际条件", "parameters": "实际参数", "protocol": "实际方法"}


def _title(obj, default="未命名"):
    return " · ".join(dict.fromkeys(str(v) for v in (obj.get("code"), obj.get("name")) if v)) or default


def _inactive(obj):
    return str(obj.get("status", "")).strip().casefold() in _ARCHIVED


def _deferred(project, records, create):
    batches = project["lab52"]["batches"]
    events = project["extra53"]["matrix"].get("history", ())
    latest = {}
    for item in events:
        if item.get("project_id") == project["id"]:
            latest[item["experiment_id"], item["row_id"]] = item
    frozen = {}
    for (eid, rid), event in latest.items():
        record = records.get(eid)
        bid = event["batch_id"]
        if event["action"] != "defer" or not record or _inactive(record):
            continue
        if bid not in batches:
            continue
        if eid not in frozen:
            plan, version, rows = _matrix_rows(project, eid)
            frozen[eid] = (plan["id"], version, {row["row_id"]: row for row in rows})
        pid, version, rows = frozen[eid]
        row = rows.get(rid)
        if (not row or is_cancelled(row) or event["plan_id"] != pid or event["plan_version"] != version):
            continue
        planned = row["planned_code"] or "无计划编号"
        why = event["reason"] or "未填写原暂缓原因"
        batch = _title(batches[bid], "已登记制备批次")
        # A failed about-to-replace batch is still known, but must not be
        # suggested as suitable for makeup. Route to the same recorded row.
        inactive_batch = _inactive(batches[bid])
        next_step = "原制备批次不可用于正常实验，请先核对。" if inactive_batch else "核对实物后登记补做。"
        yield create("deferred_matrix", f"补做 · {planned}",
                     f"原暂缓批次：{batch}；原原因：{why}。{next_step}",
                     experiment_id=eid, batch_id=bid, row_id=rid)


def _condition_fields(record, evidence):
    mode, values = inspected_facts(evidence, record["id"])
    plan = record.get("planned_snapshot") or {}
    missing = []
    planned = [p["name"] for p in (plan.get("parameters") or ())
               if isinstance(p, dict) and isinstance(p.get("name"), str) and p["name"].strip()]
    if (mode not in {"as_planned", "actual"} and "conditions" not in values
            and (plan.get("conditions") or not (planned or values.get("parameters")))):
        missing.append(("conditions", _FIELD_TEXT["conditions"]))
    have = {normalize("NFKC", p["name"].strip()) for p in values.get("parameters", ())}
    for name in planned:
        if normalize("NFKC", name.strip()) not in have:
            missing.append(("parameters", _FIELD_TEXT["parameters"] + "：" + name))
    if mode == "partial" and not missing:
        missing.append(("conditions", "部分确认的剩余范围"))
    if not values.get("protocol"):
        missing.append(("protocol", _FIELD_TEXT["protocol"]))
    if mode == "as_planned":
        fields = {"原执行条件": "conditions", "原执行参数": "parameters", "原执行方法": "protocol"}
        for conflict in planned_conflicts(record, plan):
            field = fields[conflict]
            missing.append((field, f"{_FIELD_TEXT[field]}与已确认按计划执行的记录有冲突"))
    elif mode == "actual" and values.get("protocol"):
        # Same three-way test as the 5.3.1 comparison policy: the old ELN
        # method can agree with the confirmed actual method or be unchanged
        # plan text. A third known method requires explicit reconciliation.
        written, planned_method = record.get("protocol"), plan.get("method")
        if known(written) and " ".join(written.split()) not in {
                values["protocol"], " ".join(planned_method.split()) if known(planned_method) else ""}:
            missing.append(("protocol", "登记方法与已确认实际方法有冲突"))
    return missing


def _conditions(project, records, create):
    facts = project.get("extra531", {}).get("facts", {})
    for eid, record in records.items():
        if _inactive(record):
            continue
        missing = _condition_fields(record, facts.get(eid))
        if missing:
            fields = tuple(dict.fromkeys(label for _, label in missing))
            yield create("pending_conditions", "核对实际条件",
                         "待核字段：" + "、".join(fields) + "。计划和旧文字不是已确认依据。",
                         experiment_id=eid, focus_field=missing[0][0], missing_fields=fields)


def _imports(project, records, create):
    notebook = project["lab52"]
    acquisitions = notebook["acquisitions"]
    dataset_ids = {}
    for dataset in project["datasets"]:
        did = dataset["id"]
        link = notebook["dataset_links"].get(did, {})
        aid = link.get("acquisition_id")
        ds_eid = (link.get("experiment_id") or dataset.get("experiment_id") or "")
        if aid in acquisitions:
            dataset_ids.setdefault(aid, []).append(did)
        elif ds_eid not in records or not _inactive(records[ds_eid]):
            # A label from an import is not evidence of an acquisition match.
            yield create("unconfirmed_import", "关联导入数据 · " + _title(dataset, did[-8:]),
                         "这条导入曲线尚未与已登记采集建立明确关联。请核对原始记录再选择。",
                         experiment_id=ds_eid if ds_eid in records else "", curve_id=did)
    for aid, obj in acquisitions.items():
        eid = obj.get("experiment_id") or ""
        if _inactive(obj) or eid in records and _inactive(records[eid]):
            continue
        missing = []
        if obj.get("status") != "已确认":
            missing.append("采集状态")
        if not eid or eid not in records:
            missing.append("实验归属")
        repeat = obj.get("repeat_type")
        if repeat not in _EXPORT_COPIES and (repeat not in _REPEATS
                                             or not known(str(obj.get("replicate_id") or ""))):
            missing.append("重复类型或编号")
        if missing:
            targets = dataset_ids.get(aid) or ()
            only = targets[0] if len(targets) == 1 else ""
            yield create("unconfirmed_import", "核对采集 · " + _title(obj, aid[-8:]),
                         "待核字段：" + "、".join(missing) + f"。关联曲线 {len(targets)} 条；不会自动改绑。",
                         experiment_id=eid if eid in records else "",
                         acquisition_id=aid, curve_id=only, missing_fields=tuple(missing))


def _historical(service, project, records, create):
    history = project["extra53"]["comparisons"]
    if not history:
        return
    source = CompareSource(service)
    try:
        # Project all fits once, and give the existing shared status policy
        # only the records it needs per saved comparison. No external file IO.
        projected = {(x["run_id"], x["fit_id"]): x for x in source.comparison_records()}
        unavailable = False
    except (ValueError, KeyError, TypeError, AttributeError):
        projected = {}
        unavailable = True
    for entry in history:
        snapshot = entry["snapshot"]
        pair = [(s["run_id"], s["fit_id"]) for s in snapshot["series"]]
        selected = tuple(projected[key] for key in pair if key in projected)
        reader = SimpleNamespace(project_id=source.project_id,
                                 comparison_policy=source.comparison_policy,
                                 comparison_records=lambda: selected)
        try:
            state = comparison_status(reader, snapshot)
        except (ValueError, KeyError, TypeError, AttributeError):
            state = {"current": False}
            invalid = True
        else:
            invalid = unavailable
        if state.get("current"):
            continue
        eids = tuple(dict.fromkeys(
            point["experiment_id"] for group in snapshot["series"]
            for point in group.get("sources", ()) if point.get("experiment_id") in records))
        title = " · ".join(_title(records[eid], eid[-8:]) for eid in eids) or entry["entry_id"][-8:]
        detail = ("当前或归档证据未能可靠核验，只能查看原比较和原记录。"
                  if invalid else "该比较的冻结来源已变化或不是当前有效证据；先查看影响与先前的比较。")
        yield create("stale_comparison", "复核历史比较 · " + title, detail,
                     experiment_id=eids[0] if len(eids) == 1 else "",
                     entry_id=entry["entry_id"], related_experiment_ids=eids)


def collect_followups(service) -> tuple[FollowUp, ...]:
    """Project current work under the service lock. No inference, writes or I/O."""
    with service._lock:
        project = service.project
        notebook = project["lab52"]
        records = {base["id"]: {**base, **notebook["records"].get(base["id"], {})}
                   for base in project["experiments"]}
        def create(kind, title, detail, *, experiment_id="", **kwargs):
            group_title = (_title(records[experiment_id], "实验 " + experiment_id[-8:])
                           if experiment_id else "跨实验比较" if kind == "stale_comparison" else "实验未关联")
            return FollowUp(project["id"], kind, title, detail, group_title,
                            experiment_id=experiment_id, **kwargs)

        tasks = (*_deferred(project, records, create), *_conditions(project, records, create),
                 *_imports(project, records, create), *_historical(service, project, records, create))
        return tuple(sorted(tasks, key=lambda v: (_ORDER[v.kind], v.group_title.casefold(),
                                                 v.title.casefold(), v.semantic_key)))


def resolve_followup(service, semantic_key) -> FollowUp | None:
    """Recheck now; opening a former item must not silently fall back to another."""
    if not isinstance(semantic_key, tuple) or len(semantic_key) not in {3, 5}:
        return None
    with service._lock:
        if service.project["id"] != semantic_key[0]:
            return None
        return next((task for task in collect_followups(service)
                     if task.semantic_key == semantic_key), None)
