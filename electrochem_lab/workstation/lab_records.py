"""5.2 project notebook. Explicit identities; no filename/order/name inference.

All IDs below are internal keys. 5.1 metadata like sample_id is an *external
label*, not a foreign key. Keep optional notebook links in the extension.
A plan describes intent; only a user's explicit start creates an execution.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from itertools import islice, product
import math
import re
from unicodedata import normalize
from uuid import uuid4

from ..desktop import project as core, units

_TABLE = {"plan": "plans", "material": "materials", "batch": "batches",
          "sample": "samples", "electrode": "electrodes", "acquisition": "acquisitions",
          "record": "records", "template": "templates"}
_COMMON = {"name", "code", "status", "notes", "tags"}
_LEGACY = set(core.ELN_FIELDS) | {"name", "weight", "replicate", "conditions", "plan",
           "custom", "operations", "temperature", "potential", "description", "location", "status"}
_PROJECT = {"name", "purpose", "plan"}
_FIELDS = {
    "project": _PROJECT | {"field", "background", "hypothesis", "question", "expected", "start_date"},
    "plan": {"purpose", "hypothesis", "method", "date", "expected", "precautions", "variables",
             "groups", "matrix", "material_ids", "sample_ids", "conditions", "steps", "parameters"},
    "material": {"specification", "source", "lot", "purity"},
    "batch": {"date", "material_ids", "method", "parameters", "steps", "anomalies", "conditions"},
    "sample": {"type", "batch_id", "conditions", "date", "properties"},
    "electrode": {"sample_id", "batch_id", "substrate", "modification", "area", "area_unit", "use_log"},
    "acquisition": {"experiment_id", "sample_id", "electrode_id", "batch_id", "date", "method",
                    "repeat_type", "replicate_id", "conditions", "instrument", "parameters"},
    "record": _LEGACY | {"plan_id", "material_ids", "sample_ids", "steps", "parameters", "preliminary",
                         "conclusion", "next_step", "followup_of", "change_reason", "protocol"},
    "template": {"template_kind", "values"},
}
_RELATIONS = {
    "plan": {"material_ids": "material", "sample_ids": "sample"},
    "record": {"plan_id": "plan", "material_ids": "material", "sample_ids": "sample", "followup_of": "record"},
    "batch": {"material_ids": "material"},
    "sample": {"batch_id": "batch"},
    "electrode": {"sample_id": "sample", "batch_id": "batch"},
    "acquisition": {"experiment_id": "record", "sample_id": "sample", "electrode_id": "electrode",
                    "batch_id": "batch"},
}
_TEMPLATE = {
    "plan": {"purpose", "hypothesis", "method", "precautions", "variables", "groups", "parameters",
             "steps", "conditions"},
    "batch": {"method", "parameters", "steps", "conditions"},
    "record": {"instrument", "conditions", "parameters", "method", "protocol", "steps", "purpose"},
}
_DISPLAY = {"name", "notes", "tags", "status", "purpose", "hypothesis", "observations",
            "anomalies", "conclusion", "preliminary", "summary", "next_steps", "next_step",
            "change_reason", "followup_of", "use_log", "updated_utc", "created_utc"}
_LINK = ("experiment_id", "sample_id", "electrode_id", "batch_id")
_MAX_MATRIX = 10000
_REPEAT_KEYS = {"repeat_type": "replicate_type", "replicate_id": "replicate_id"}


def ensure(project):
    """For a brand new project or an explicit 5.1 copy only; never repair a damaged file."""
    if "lab52" not in project:
        project["lab52"] = {"schema": 1, "project_meta": {"id": project["id"]},
                            "workflow_ids": {name: uuid4().hex for name in project["workflows"]},
                            **{k: {} for k in (*_TABLE.values(), "dataset_links", "attachments",
                                              "figures", "run_links")}}
    return project["lab52"]


def _key(value):
    return normalize("NFKC", str(value)).strip().casefold()


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label}不能为空。")
    return value.strip()


def _shape(values):
    if not isinstance(values, dict) or any(not isinstance(k, str) for k in values):
        raise ValueError("记录需为字段字典。")
    try:
        core._dump(values)
    except (TypeError, ValueError, RecursionError, OverflowError) as exc:
        raise ValueError("记录中有无法保存的字段或非有限数值。") from exc


def _rows(rows, label):
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError(f"{label}应为结构化列表。")
    return rows


def _unique(values, label):
    if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
        raise ValueError(f"{label}应为非空文本列表。")
    if len(set(values)) != len(values):
        raise ValueError(f"{label}重复，请核对。")


def _scalar(v):
    return v is None or type(v) in (str, float, int) and (not isinstance(v, float) or math.isfinite(v))


def _variables(variables):
    names = set()
    for row in _rows(variables, "变量"):
        name = _text(row.get("name"), "变量名")
        # Scientific symbols are case-sensitive: t (time) and T (temperature).
        if name in names:
            raise ValueError("变量名重复，无法区分矩阵列。")
        names.add(name)
        levels = row.get("levels", [])
        if (not isinstance(levels, list) or not all(_scalar(v) and v is not None and str(v).strip() for v in levels)
                or not _scalar(row.get("value")) or not isinstance(row.get("role", ""), str)
                or not isinstance(row.get("unit", ""), str)):
            raise ValueError("请核对变量类型、水平、值和单位。")
        if len({str(v).strip() for v in levels}) != len(levels):
            raise ValueError(f"变量 {name} 的水平重复，请改用重复编号。")
        yield name, _key(row.get("role", "")), levels, row.get("value", "")


def _axes(variables, groups, replicates):
    _unique(groups, "组别")
    if type(replicates) is not int or replicates < 1:
        raise ValueError("重复数必须为正整数。")
    axes = {}
    for name, role, levels, value in _variables(variables):
        if role in ("因变量", "dependent", "response"):
            continue
        if role in ("控制变量", "controlled", "control", "constant"):
            if len(levels) > 1 or levels and value not in ("", None) and str(value) != str(levels[0]):
                raise ValueError(f"控制变量 {name} 应固定为单一取值。")
        axes[name] = levels or [value]
    return axes


def matrix_count(variables, groups, replicates=1):
    axes = _axes(variables, groups, replicates)
    return max(1, len(groups)) * replicates * math.prod(len(v) for v in axes.values())


def generate_matrix(variables, groups, replicates=1, prefix="S", *, limit=None):
    """Plain Cartesian planning grid only, never a claim of statistical efficiency or n."""
    axes = _axes(variables, groups, replicates)
    count = matrix_count(variables, groups, replicates)
    if limit is not None and (type(limit) is not int or limit < 0):
        raise ValueError("预览行数必须为非负整数。")
    count = min(count, limit) if limit is not None else count
    if count > _MAX_MATRIX:
        raise ValueError("实验矩阵超过 10,000 行，请减少组合或分为多个计划。")
    rows = []
    # Keep replicate counts lazy even for previews of very large designs.
    combos = ((group, levels, r) for group in (groups or [""])
              for levels in product(*axes.values()) for r in range(1, replicates + 1))
    for i, (group, levels, r) in enumerate(islice(combos, count), 1):
        rows.append({"sample_code": f"{prefix}{i:03d}", "group": group, "levels": dict(zip(axes, levels)),
                     "replicate": r, "status": "已计划"})
    return rows


def _matrix(values):
    list(_variables(values.get("variables", [])))
    _unique(values.get("groups", []), "组别")
    matrix = _rows(values.get("matrix", []), "矩阵")
    if len(matrix) > _MAX_MATRIX:
        raise ValueError("实验矩阵超过 10,000 行。")
    for row in matrix:
        if (not isinstance(row.get("levels", {}), dict)
                or any(not isinstance(k, str) or not k.strip() or not _scalar(v)
                       for k, v in row.get("levels", {}).items())
                or any(not _scalar(row.get(k)) for k in ("sample_code", "group", "replicate", "status"))):
            raise ValueError("矩阵水平需按变量名记录；请核对值类型。")


def record_view(project, eid):
    base = next((r for r in project["experiments"] if r["id"] == eid), None)
    if not base:
        raise ValueError("关联的实验记录不存在。")
    return {**base, **project["lab52"]["records"].get(eid, {})}


def _view(project, kind, oid):
    lab = project["lab52"]
    if kind == "project" and (not oid or oid == project["id"]):
        return {**{k: project.get(k, "") for k in (*_PROJECT, "created_utc")}, **lab["project_meta"]}
    if kind == "record":
        return record_view(project, oid)
    if kind in _TABLE and oid in lab[_TABLE[kind]]:
        return lab[_TABLE[kind]][oid]
    raise ValueError("请选择本项目内已有的科研对象。")


def _all(project, kind):
    lab = project["lab52"]
    if kind == "project":
        return [_view(project, "project", "")]
    if kind == "record":
        return [{**e, **lab["records"].get(e["id"], {})} for e in project["experiments"]]
    if kind in _TABLE:
        return lab[_TABLE[kind]].values()
    raise ValueError("不支持的科研对象类型。")


def _foreign(lab, key, oid):
    if oid in (None, ""):
        return {}
    if not isinstance(oid, str) or oid not in lab[_TABLE[key]]:
        raise ValueError("关联对象不存在或不属于本项目。")
    return lab[_TABLE[key]][oid]


def _one(label, *values):
    ids = {v for v in values if v not in ("", None)}
    if len(ids) > 1:
        raise ValueError(f"{label}与已有登记冲突；未修改原关联。")
    return next(iter(ids), "")


def _chain(lab, row):
    """Only traverse registered edges. No implicit choice among an ELN's samples."""
    electrode = _foreign(lab, "electrode", row.get("electrode_id"))
    sample_id = _one("样品", row.get("sample_id"), electrode.get("sample_id"))
    sample = _foreign(lab, "sample", sample_id)
    batch_id = _one("制备批次", row.get("batch_id"), electrode.get("batch_id"), sample.get("batch_id"))
    _foreign(lab, "batch", batch_id)
    return dict(row, sample_id=sample_id, batch_id=batch_id)


def _check_record_sample(lab, row):
    record = lab["records"].get(row.get("experiment_id"), {})
    if row.get("sample_id") and record.get("sample_ids") and row["sample_id"] not in record["sample_ids"]:
        raise ValueError("该样品不在实验记录已登记的样品中，请先核对实验记录。")


def bind_dataset(project, did, aid, **fields):
    """Return an explicit, validated link without modifying the project or raw metadata."""
    ds = next((d for d in project["datasets"] if d["id"] == did), None)
    if ds is None or set(fields) - set(_LINK):
        raise ValueError("数据不存在或包含未知的关联字段。")
    link = _bind(project, ds, aid, fields)
    if aid:
        for old in project["lab52"]["dataset_links"].values():
            if old.get("acquisition_id") == aid and old.get("dataset_id") != did:
                for k in _LINK:
                    _one("同次采集不同导出的 " + k, old.get(k), link.get(k))
    return link


def _bind(project, ds, aid, fields):
    lab = project["lab52"]
    acq = _foreign(lab, "acquisition", aid)
    link = {"id": ds["id"], "dataset_id": ds["id"], "acquisition_id": aid or ""}
    for k in _LINK:
        if fields.get(k) is not None and not isinstance(fields[k], str):
            raise ValueError("请使用已登记的内部关联编号。")
        link[k] = _one(k, acq.get(k), fields.get(k),
                       ds.get(k) if k == "experiment_id" else None)
    link = _chain(lab, link)
    _check_record_sample(lab, link)
    eid = link.get("experiment_id")
    base = record_view(project, eid) if eid else {}
    if acq.get("method") and ds.get("method") and (
            units.normalize_method(acq["method"]) != units.normalize_method(ds["method"])):
        raise ValueError("采集方法与仪器数据方法不一致。")
    metadata = {**base, **ds.get("metadata", {})}
    for registered, label in _REPEAT_KEYS.items():
        original, observed = acq.get(registered), metadata.get(label)
        if (original not in (None, "") and observed not in (None, "")
                and str(original).strip() != str(observed).strip()):
            raise ValueError("重复类型或重复编号与选定采集冲突，请核对后重新关联。")
    for key, kind in (("sample_id", "sample"), ("electrode_id", "electrode"),
                      ("batch_id", "batch"), ("acquisition_id", "acquisition")):
        target = _foreign(lab, kind, link[key])
        label = metadata.get(key)
        if (label not in (None, "") and target
                and _key(label) not in {_key(target["id"]), _key(target.get("code", ""))}):
            raise ValueError(f"该数据已有 {key} 标签，与选定对象编号不一致，请核对。")
    return link


def _references(project, kind, row, *, record_ids=None):
    lab = project["lab52"]
    for key, target in _RELATIONS.get(kind, {}).items():
        ids = row.get(key, []) if key.endswith("_ids") else [row.get(key)]
        if key.endswith("_ids"):
            _unique(ids, key)
        for oid in ids:
            if oid in ("", None):
                continue
            if not isinstance(oid, str):
                raise ValueError("请使用关联对象的内部 ID。")
            if target == "record":
                if record_ids is not None:
                    if oid not in record_ids:
                        raise ValueError("关联的实验记录不存在。")
                else:
                    record_view(project, oid)
            else:
                _foreign(lab, target, oid)
    if kind == "record":
        previous = row.get("followup_of")
        seen = {row["id"]}
        while previous:
            if previous in seen:
                raise ValueError("后续实验不能指向自身或形成循环。")
            seen.add(previous)
            previous = lab["records"].get(previous, {}).get("followup_of")
        plan = row.get("planned_snapshot")
        if (row.get("plan_id") or plan is not None) and (
                not isinstance(plan, dict) or not row.get("plan_id") or plan.get("id") != row.get("plan_id")):
            raise ValueError("计划与执行快照不一致。")
    if kind in ("acquisition", "electrode"):
        _check_record_sample(lab, _chain(lab, row))


def _validate_row(kind, row):
    _text(row.get("id"), "对象 ID")
    _text(row.get("name"), "名称")
    for k in ("code", "status", "notes", "steps", "observations", "conditions", "method",
              "purpose", "anomalies", "change_reason", "conclusion", "next_step", "date",
              "field", "background", "hypothesis", "question", "expected", "start_date"):
        if k in row and not isinstance(row[k], str):
            raise ValueError(f"该字段应为文本：{k}")
    if not isinstance(row.get("tags", ""), str):
        _unique(row["tags"], "标签")
    for key in ("parameters", "properties"):
        for item in _rows(row.get(key, []), "参数或属性"):
            _text(item.get("name"), "参数或属性名")
            if not _scalar(item.get("value")) or not isinstance(item.get("unit", ""), str):
                raise ValueError("请核对参数或属性的值及单位。")
    if kind == "plan":
        _matrix(row)
    if kind == "electrode" and row.get("area") not in ("", None):
        try:
            area = float(row["area"])
            if isinstance(row["area"], bool) or not math.isfinite(area) or area <= 0:
                raise ValueError()
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("几何面积应为有限正数；未知时请留空。") from exc
        _text(row.get("area_unit"), "面积单位")
    if kind == "template":
        target = row.get("template_kind")
        values = row.get("values")
        if (target not in _TEMPLATE or not isinstance(values, dict)
                or values != _template_data(target, values)):
            raise ValueError("模板类型或模板内容不安全，请重新创建。")
        _validate_row(target, {"id": "template", "name": row["name"], **values})


def _validate_links(project):
    lab = project["lab52"]
    datasets = {d["id"]: d for d in project["datasets"]}
    by_acquisition = defaultdict(dict)
    for did, row in lab["dataset_links"].items():
        if not isinstance(row, dict) or did not in datasets or row.get("dataset_id") != did:
            raise ValueError("数据关联的编号不存在或不一致。")
        ds = datasets[did]
        if (ds.get("experiment_id") or "") != (row.get("experiment_id") or ""):
            raise ValueError("数据与实验的关联不一致。")
        aid = row.get("acquisition_id")
        if aid:
            group = by_acquisition[aid]
            for k in _LINK:
                group[k] = _one("同次采集不同导出的 " + k, group.get(k), row.get(k))
        current = _bind(project, ds, aid, {k: row.get(k) for k in _LINK})
        if any(row.get(k, "") != v for k, v in current.items()):
            raise ValueError("数据与采集记录的身份不一致。")


def validate(project):
    """Validate a fully populated 5.2 extension at I/O boundaries without repairing it."""
    try:
        lab = project["lab52"]
        if type(lab.get("schema")) is not int or lab["schema"] != 1:
            raise ValueError("实验登记版本不受支持。")
        for table in ("project_meta", *_TABLE.values(), "dataset_links", "attachments", "figures", "run_links",
                      "workflow_ids"):
            if not isinstance(lab.get(table), dict):
                raise ValueError(f"实验登记结构缺失或损坏：{table}")
        if lab["project_meta"].get("id") != project["id"] or set(lab["project_meta"]) & _PROJECT:
            raise ValueError("项目编号或项目扩展字段有冲突。")
        _validate_row("project", _view(project, "project", ""))
        records = {r["id"]: r for r in project["experiments"]}
        if not set(lab["records"]).issubset(records):
            raise ValueError("存在未关联的实验扩展记录。")
        taken = {project["id"], *records, *(d["id"] for d in project["datasets"])}
        workflow_ids = lab["workflow_ids"]
        if (workflow_ids.keys() != project["workflows"].keys()
                or any(not isinstance(uid, str) or not re.fullmatch("[0-9a-f]{32}", uid)
                       for uid in workflow_ids.values())
                or len(set(workflow_ids.values())) != len(workflow_ids)
                or taken.intersection(workflow_ids.values())):
            raise ValueError("工作流名称与内部编号不一致。")
        taken.update(workflow_ids.values())
        for kind, table in _TABLE.items():
            codes = set()
            for oid, row in lab[table].items():
                if not isinstance(row, dict) or row.get("id") != oid:
                    raise ValueError("科研对象编号与索引不一致。")
                if kind == "record":
                    if (set(row) & _LEGACY) or "created_utc" in row:
                        raise ValueError("实验扩展记录不能覆盖原有记录字段。")
                    row = {**records[oid], **row}
                else:
                    if oid in taken:
                        raise ValueError("科研对象内部 ID 冲突。")
                    taken.add(oid)
                _validate_row(kind, row)
                _references(project, kind, row, record_ids=records)
                code = _key(row.get("code", ""))
                if code and code in codes:
                    raise ValueError("同类科研对象编号重复。")
                codes.add(code)
        _validate_links(project)
        from .lab_trace import validate_trace
        validate_trace(project)
    except (KeyError, AttributeError, RecursionError, TypeError, OverflowError) as exc:
        raise ValueError("实验登记损坏或关联不完整。") from exc


def _template_data(kind, values, deny=()):
    """Positive schema for every nesting level; unknowns never become reusable defaults."""
    if kind not in _TEMPLATE:
        raise ValueError("仅支持实验计划、实验记录和制备模板。")
    out = {}
    for k in _TEMPLATE[kind] & values.keys():
        value = values[k]
        if k in ("variables", "parameters"):
            keys = {"name", "value", "unit"} | ({"role", "levels"} if k == "variables" else set())
            cleaned = []
            for row in _rows(value, "变量或参数"):
                if any(t in _key(row.get("name", "")) for t in (
                        "sample_id", "electrode_id", "batch_id", "acquisition_id", "样品编号",
                        "电极编号", "采集编号", "批次编号", "文件路径", "path", "原始文件")):
                    continue
                cleaned.append({key: v for key, v in row.items() if key in keys})
            value = cleaned
        elif k == "groups":
            _unique(value, "组别")
        elif not isinstance(value, str):
            continue
        # Fields may be free text: do not carry known object codes, IDs or file paths.
        blob = str(value)
        if re.search(r"[A-Za-z]:[\\/]|\\\\[^\\]+\\|(?:^|\s)/[^/\s]+/|file://", blob):
            continue
        if any(token and re.search(r"(?<!\w)" + re.escape(token) + r"(?!\w)", blob, re.I) for token in deny):
            continue
        out[k] = deepcopy(value)
    return out


def _retire(project, kind, oid):
    """Remove current authority, never edit the frozen result, run or historical fit."""
    settings = project["settings"]
    run = settings.get("active_run")
    if not run or kind in ("plan", "project", "template"):
        return None
    lab = project["lab52"]
    chosen = {r["dataset_id"] for r in project["results"] if r.get("run_id") == run and "dataset_id" in r}
    for ds in project["datasets"]:
        if ds["id"] not in chosen:
            continue
        eid = ds.get("experiment_id")
        record = lab["records"].get(eid, {})
        link = lab["dataset_links"].get(ds["id"], {})
        samples = set(record.get("sample_ids", ())) | {link.get("sample_id")}
        batches = {lab["samples"].get(sid, {}).get("batch_id") for sid in samples} | {link.get("batch_id")}
        materials = set(record.get("material_ids", ()))
        for bid in batches:
            materials.update(lab["batches"].get(bid, {}).get("material_ids", ()))
        ids = {"dataset": {ds["id"]}, "record": {eid}, "sample": samples, "batch": batches,
               "material": materials, "electrode": {link.get("electrode_id")},
               "acquisition": {link.get("acquisition_id")}}
        if oid in ids.get(kind, ()):
            settings.pop("active_run", None)
            settings.pop("fit", None)
            settings.pop("failed_fit_reference", None)
            return run
    return None


def _reverse_check(candidate, kind, changed):
    """Existing direct children cannot be orphaned by editing a parent."""
    lab = candidate["lab52"]
    if not changed & {"batch_id", "sample_id", "sample_ids", "electrode_id", "experiment_id",
                      "method", "acquisition_id", "code"}:
        return
    if kind == "sample":
        for electrode in lab["electrodes"].values():
            _chain(lab, electrode)
    if kind in ("record", "sample", "electrode"):
        for row in lab["acquisitions"].values():
            _check_record_sample(lab, _chain(lab, row))
    if kind in ("record", "sample", "electrode", "batch", "acquisition"):
        _validate_links(candidate)


def _search_context(project):
    """Index once per query. Exclude point arrays, attachment payloads and paths."""
    lab = project["lab52"]
    refs = defaultdict(list)
    for dataset in project["datasets"]:
        source = dataset.get("source", {})
        labels = dataset.get("metadata", {})
        did, eid = dataset["id"], dataset.get("experiment_id")
        name = re.split(r"[\\/]", source.get("path") or "")[-1]
        refs[eid].extend((dataset.get("name"), name, dataset.get("method")))
        refs[eid].extend(labels.get(k) for k in ("sample_id", "batch_id", "electrode_id",
                                                "acquisition_id", "date", "method", "analyte"))
        for k in _LINK[1:]:
            oid = lab["dataset_links"].get(did, {}).get(k)
            if oid:
                refs[eid].append(lab[_TABLE[k[:-3]]][oid].get("code"))
    for row in lab["acquisitions"].values():
        acq = _chain(lab, row)
        target = refs[acq.get("experiment_id")]
        target.extend((acq["name"], acq.get("code"), acq.get("method"), acq.get("date")))
        for key in _LINK[1:]:
            obj = lab[_TABLE[key[:-3]]].get(acq.get(key), {})
            target.extend((obj.get("code"), obj.get("name")))
    for row in lab["records"].values():
        target = refs[row["id"]]
        for sid in row.get("sample_ids", ()):
            sample = lab["samples"][sid]
            batch = lab["batches"].get(sample.get("batch_id"), {})
            target.extend((sample.get("name"), sample.get("code"), batch.get("name"), batch.get("code")))
        plan = lab["plans"].get(row.get("plan_id"), {})
        target.extend((plan.get("name"), plan.get("code"), plan.get("method")))
    return refs


class LabRecords:
    """Thread-safe PATCH controller. Snapshots returned to editors are detached."""
    def __init__(self, service):
        self.service = service

    @property
    def project(self):
        return self.service.project

    def get(self, kind, id=""):
        with self.service._lock:
            return deepcopy(_view(self.project, kind, id))

    def list(self, kind):
        with self.service._lock:
            return deepcopy(list(_all(self.project, kind)))

    def save(self, kind, values, object_id=None):
        with self.service._lock:
            if kind == "template":
                raise ValueError("请从原记录创建隔离模板。")
            return self._save(kind, values, object_id)

    def _save(self, kind, values, oid):
        _shape(values)
        if kind not in _FIELDS or set(values) - (_FIELDS[kind] | _COMMON):
            raise ValueError("包含未支持字段或尝试修改内部 ID、时间戳、执行快照。")
        project = self.project
        lab = project["lab52"]
        if kind == "project":
            oid = oid or project["id"]
        old = _view(project, kind, oid) if oid else {}
        oid = old.get("id") or uuid4().hex
        values = deepcopy(values)
        if "code" in values:
            if not isinstance(values["code"], str):
                raise ValueError("自定义编号须为文本。")
            values["code"] = values["code"].strip()
        if not old and kind in ("batch", "electrode", "acquisition") and not values.get("name"):
            values["name"] = values.get("code")
        if "name" in values:
            values["name"] = _text(values["name"], "名称")
        if kind == "record":
            from .service import _fields
            values.update(_fields({k: v for k, v in values.items() if k in _LEGACY - {"name"}}))
            if old.get("plan_id") and values.get("plan_id", old["plan_id"]) != old["plan_id"]:
                raise ValueError("不能替换已启动实验的原始计划，请另建实验。")
            if values.get("plan_id") and not old.get("plan_id"):
                values["planned_snapshot"] = deepcopy(_view(project, "plan", values["plan_id"]))
        if kind == "project" and any(not isinstance(values[k], str) for k in _PROJECT & values.keys()):
            raise ValueError("项目名称、目的和研究安排须为文本。")
        changed = {k for k in values if k not in old or values[k] != old[k]}
        if not changed and old:
            return oid
        if (kind == "acquisition" and old
                and any((old.get(k) or "") != (values[k] or "") for k in changed & _REPEAT_KEYS.keys())
                and any(link.get("acquisition_id") == oid for link in lab["dataset_links"].values())):
            raise ValueError("已有数据绑定此采集。请先解除所有相关采集关联，核对并修正双方的重复类型与编号后重新绑定。")
        now = core._now()
        row = {"created_utc": now, **old, **values, "id": oid, "updated_utc": now}
        _validate_row(kind, row)
        _references(project, kind, row)
        code = _key(row.get("code", ""))
        if kind != "project" and code and "code" in changed:
            if any(other["id"] != oid and _key(other.get("code", "")) == code
                   for other in lab[_TABLE[kind]].values()):
                raise ValueError("同类对象编号重复，请更换实验室编号。")
        # Validate edits against a shallow proposed graph. Never clone point arrays.
        if kind == "project":
            project.update({k: row[k] for k in _PROJECT})
            lab["project_meta"] = {k: v for k, v in row.items() if k not in _PROJECT}
        else:
            table = _TABLE[kind]
            proposed = {**project, "lab52": dict(lab)}
            stored = row
            if kind == "record":
                base = {k: v for k, v in row.items() if k in _LEGACY | {"id", "created_utc"}}
                stored = {k: v for k, v in row.items() if k not in _LEGACY | {"created_utc"}}
                proposed["experiments"] = ([base if e["id"] == oid else e for e in project["experiments"]]
                                           if old else [*project["experiments"], base])
            if old:
                proposed["lab52"][table] = {**lab[table], oid: stored}
                _reverse_check(proposed, kind, changed)
            if kind == "record":
                project["experiments"] = proposed["experiments"]
            lab[table][oid] = stored
        retired = _retire(project, kind, oid) if old and changed - _DISPLAY else None
        # Revision deltas only, avoiding a second full copy of large plan matrices.
        track = changed - {"matrix", "planned_snapshot"}
        self.service._change("修订科研记录" if old else "新建科研记录", kind=kind, object_id=oid,
                             fields=sorted(changed), retired_run=retired,
                             before=deepcopy({k: old[k] for k in track & old.keys()}),
                             after=deepcopy({k: row[k] for k in track}))
        return oid

    def start(self, plan_id, values=None):
        with self.service._lock:
            plan = _view(self.project, "plan", plan_id)
            draft = {k: plan[k] for k in ("name", "purpose", "steps", "conditions", "parameters") if k in plan}
            if plan.get("method"):
                draft["protocol"] = plan["method"]
            if values and values.get("plan_id", plan_id) != plan_id:
                raise ValueError("计划不一致，未开始实验。")
            return self._save("record", {"status": "进行中", **draft, **(values or {}),
                                         "plan_id": plan_id}, None)

    def save_template(self, kind, id, name):
        with self.service._lock:
            source = _view(self.project, kind, id)
            deny = set()
            for table in ("samples", "batches", "electrodes", "acquisitions"):
                for obj in self.project["lab52"][table].values():
                    deny.update((obj["id"], obj.get("code", "")))
            deny.update(str(source[k]) for k in ("sample_id", "electrode_id", "batch_id", "acquisition_id")
                        if source.get(k))
            values = _template_data(kind, source, deny)
            return self._save("template", dict(name=name, template_kind=kind, values=values), None)

    def template_values(self, template_id):
        template = self.get("template", template_id)
        _validate_row("template", template)
        return template["values"]

    def link_dataset(self, dataset_id, acquisition_id, **fields):
        with self.service._lock:
            project = self.project
            link = bind_dataset(project, dataset_id, acquisition_id, **fields)
            ds = next(d for d in project["datasets"] if d["id"] == dataset_id)
            links = project["lab52"]["dataset_links"]
            old = links.get(dataset_id)
            if old == link:
                return dataset_id
            if not ds.get("experiment_id") and link["experiment_id"]:
                ds["experiment_id"] = link["experiment_id"]
            if acquisition_id or any(link[k] for k in _LINK[1:]):
                # Use the same confirmed external labels as contextual imports.
                # No guessing from names, file paths or a record's list of candidates.
                base = record_view(project, link["experiment_id"]) if link["experiment_id"] else {}
                for kind in ("sample", "electrode", "batch", "acquisition"):
                    key = kind + "_id"
                    if link[key] and not ds["metadata"].get(key) and not base.get(key):
                        target = _foreign(project["lab52"], kind, link[key])
                        ds["metadata"][key] = target.get("code") or target["id"]
                if acquisition_id:
                    acq = project["lab52"]["acquisitions"][acquisition_id]
                    for registered, label in _REPEAT_KEYS.items():
                        if acq.get(registered) not in ("", None) and ds["metadata"].get(label) in ("", None):
                            ds["metadata"][label] = acq[registered]
                links[dataset_id] = link
            else:
                links.pop(dataset_id, None)
            retired = _retire(project, "dataset", dataset_id)
            self.service._change("修订采集关联", kind="dataset", object_id=dataset_id,
                                 before=deepcopy(old), after=deepcopy(links.get(dataset_id)), retired_run=retired)
            return dataset_id

    def search(self, text="", kind="", status=""):
        with self.service._lock:
            tokens = _key(text or "").split()
            extra = _search_context(self.project) if tokens and kind in ("", "record") else {}
            out = []
            for k in ([kind] if kind else ("project", *_TABLE)):
                for row in _all(self.project, k):
                    if status and row.get("status") != status:
                        continue
                    if tokens:
                        terms = [v for field, v in row.items()
                                 if field not in ("id", "matrix", "planned_snapshot", "created_utc", "updated_utc")
                                 and v is not None and not field.endswith(("_id", "_ids"))]
                        if k == "record":
                            terms.extend(v for v in extra.get(row["id"], ()) if v is not None)
                        haystack = _key(" ".join(map(str, terms)))
                        if not all(t in haystack for t in tokens):
                            continue
                    out.append(dict(row, kind=k))
            return deepcopy(out)

    def related(self, kind, id):
        """One-to-many views of the explicit graph. Dataset counts are never specimen n."""
        with self.service._lock:
            obj = _view(self.project, kind, id)
            lab = self.project["lab52"]
            out = {k: [] for k in (*_TABLE.values(), "datasets", "followups")}
            for field, target in _RELATIONS.get(kind, {}).items():
                vals = obj.get(field, []) if field.endswith("_ids") else [obj.get(field)]
                out[_TABLE[target]].extend(v for v in vals if v)
            for source, mapping in _RELATIONS.items():
                for field, target in mapping.items():
                    if target != kind:
                        continue
                    for row in lab[_TABLE[source]].values():
                        matches = id in row.get(field, []) if field.endswith("_ids") else row.get(field) == id
                        if matches:
                            bucket = "followups" if field == "followup_of" else _TABLE[source]
                            out[bucket].append(row["id"])
            for row in lab["acquisitions"].values():
                acq = _chain(lab, row)
                if kind in ("sample", "batch", "electrode") and acq.get(kind + "_id") == id:
                    out["acquisitions"].append(acq["id"])
                    if acq.get("experiment_id"):
                        out["records"].append(acq["experiment_id"])
            for d in self.project["datasets"]:
                link = lab["dataset_links"].get(d["id"], {})
                if (kind == "record" and d.get("experiment_id") == id) or link.get(kind + "_id") == id:
                    out["datasets"].append(d["id"])
                    if kind in ("sample", "batch", "electrode") and d.get("experiment_id"):
                        out["records"].append(d["experiment_id"])
            return {key: list(dict.fromkeys(ids)) for key, ids in out.items()}

