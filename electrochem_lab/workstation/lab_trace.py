"""Offline provenance for Phase 5.2. No automatic dereferencing of paths on load.

Only explicit associations are traversed. Attachments are external references;
instrument data remain independently archived in the 5.1 dataset. A result
records input snapshots at commit, not mutable lookups into today's notebook.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import hashlib
import os
from pathlib import Path
import re
import stat
from uuid import uuid4

from ..desktop.project import _local, _now


_ATTACHABLE = {"record", "sample", "batch"}
_OBJECTS = ("project", "record", "plan", "acquisition", "electrode", "sample", "batch")
_DIGEST = re.compile("[0-9a-f]{64}")


def _collection(kind):
    return "batches" if kind == "batch" else kind + "s"


def _absolute(path):
    # Not Path.resolve(): JSON paths are untrusted, and even resolving an
    # untrusted link / mapped network drive can initiate a connection.
    if not str(path).strip() or "\x00" in str(path):
        raise ValueError("文件位置无效。")
    p = _local(path)
    reserved = getattr(os.path, "isreserved", lambda _: p.is_reserved())
    if reserved(p) or any(part.endswith((" ", ".")) and part != ".." for part in p.parts):
        raise ValueError("请使用普通本地文件。")
    return Path(os.path.normpath(p))


def _ordinary(path, *, output=False):
    p = _absolute(path)
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(str(p.anchor)) == 4:  # DRIVE_REMOTE
            raise ValueError("不使用网络磁盘。")
    for entry in (*reversed(p.parents), p):
        if output and entry == p:
            continue
        try:
            mode = entry.lstat()
        except FileNotFoundError:
            if output:
                break
            raise
        if (stat.S_ISLNK(mode.st_mode) or
                getattr(mode, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("请直接选择本地原件，不使用链接或云占位文件。")
        if entry == p and not stat.S_ISREG(mode.st_mode):
            raise ValueError("请选取普通文件。")
    return p


def _fingerprint(path):
    p = _ordinary(path)
    h = hashlib.sha256()
    with p.open("rb") as f:
        s = os.fstat(f.fileno())
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
        t = p.stat()
        if (s.st_size, s.st_mtime_ns, s.st_dev, s.st_ino) != (
                t.st_size, t.st_mtime_ns, t.st_dev, t.st_ino):
            raise ValueError("核验期间文件有变化，请重新选择。")
    return dict(path=str(p), size=s.st_size, sha256=h.hexdigest())


def _check_digest(ref):
    try:
        if not ref.get("path") or not ref.get("sha256"):
            return "unknown"
        return "ok" if _fingerprint(ref["path"])["sha256"] == ref["sha256"] else "changed"
    except FileNotFoundError:
        return "missing"
    except (ValueError, OSError):
        return "unavailable"


def _locations(item):
    yield item.get("original_path")
    yield item.get("path")
    for move in item.get("relocations", []):
        yield move.get("path")


def guard_output(project, path, *, saving=False):
    """Metadata-only collision guard. Existing atomic writers own publication.

    The base project writer additionally checks origin tokens and file digest
    before replacing an owned draft or formal project.
    """
    p = _ordinary(path, output=True)
    lab = project["lab52"]
    protected = [ds.get("source", {}).get("path") for ds in project["datasets"]]
    for item in lab["attachments"].values():
        protected.extend(_locations(item))
    for item in project["history"]:
        if item.get("event") == "解除附件关联":
            protected.extend(item.get("protected_paths") or [])
    protected.extend(row["path"] for row in lab["figures"].values())
    if not saving:
        for attr in ("_origin", "_draft"):
            token = getattr(project, attr, None)
            if token:
                protected.append(token[0])
    for candidate in protected:
        if candidate and p == Path(os.path.normpath(candidate)):
            raise ValueError("该位置由原件、附件、工程或已有导出占用，请另存。")
    if p.is_symlink() or (not saving and p.exists()):
        raise ValueError("不覆盖已有文件，请使用新文件名。")


def _datasets(project):
    return {item["id"]: item for item in project["datasets"]}


def _records(project):
    ext = project["lab52"]["records"]
    return {e["id"]: {**e, **ext.get(e["id"], {})} for e in project["experiments"]}


def _target(project, kind, target_id):
    if kind == "project" and target_id == project["id"]:
        return {**project["lab52"]["project_meta"], "id": project["id"], "name": project["name"],
                "purpose": project.get("purpose"), "plan": project.get("plan")}
    if kind == "record":
        from .lab_records import record_view
        return record_view(project, target_id)
    if kind == "dataset":
        item = _datasets(project).get(target_id)
    elif kind in _OBJECTS or kind == "material":
        item = project["lab52"].get(_collection(kind), {}).get(target_id)
    else:
        item = None
    if not item:
        raise ValueError("请选择本工程已登记的对象。")
    return item


def _origin(project, ds, records=None):
    """Do not assign one of a record's candidate samples to a specific curve."""
    lab = project["lab52"]
    links = lab["dataset_links"].get(ds["id"], {})
    eid = ds.get("experiment_id")
    record = (records.get(eid) if records is not None else _target(project, "record", eid)) if eid else None
    source = ds.get("source") or {}
    # The plan version attached at experiment start is the evidence. The live
    # plan may have changed by the time of analysis. Never copy a 10k-row
    # planning matrix into each curve: preserve its digest and the plan ID.
    plan = (record or {}).get("planned_snapshot")
    if record:
        record = {k: v for k, v in record.items() if k != "planned_snapshot"}
    if plan and "matrix" in plan:
        from ..desktop.project import _dump
        plan = dict(plan)
        matrix = plan.pop("matrix")
        plan.update(matrix_count=len(matrix), matrix_sha256=hashlib.sha256(_dump(matrix)).hexdigest())
    return deepcopy(dict(
        dataset_id=ds["id"], name=ds["name"], method=ds.get("method"), x_unit=ds.get("x_unit"),
        y_unit=ds.get("y_unit"), mapping=ds.get("mapping"), trace_sha256=ds.get("trace_sha256"),
        source={k: source.get(k) for k in ("kind", "path", "sha256", "size_bytes")},
        project=_target(project, "project", project["id"]), record=record,
        plan=plan,
        **{kind: lab[_collection(kind)].get(links.get(kind + "_id"))
           for kind in ("acquisition", "electrode", "sample", "batch")}))


def freeze_run(project, run_id):
    """Freeze one whole, just-committed run. No point vectors or file payloads."""
    runs = project["lab52"]["run_links"]
    if run_id in runs:
        raise ValueError("该分析已有来源快照，不允许重新绑定。")
    if not run_id or run_id != project["settings"].get("active_run"):
        raise ValueError("只能为刚提交的分析建立快照。")
    rows = [r for r in project["results"] if r.get("run_id") == run_id]
    if not rows:
        raise ValueError("没有可登记的分析。")
    ds, records = _datasets(project), _records(project)
    inputs = []
    for row in rows:
        item = _origin(project, ds[row["dataset_id"]], records)
        item.update(result_sha256=row.get("result_sha256"), params=deepcopy(row.get("params")),
                    conditions=deepcopy(row["dependency"].get("conditions")))
        inputs.append(item)
    dep = rows[0]["dependency"]
    wid = (dep.get("workflow") or {}).get("name")
    uid = project["lab52"].get("workflow_ids", {}).get(wid)
    if wid and not uid:
        raise ValueError("本次分析未登记有效的工作流身份。")
    runs[run_id] = dict(id=run_id, run_id=run_id, at=rows[0]["run_utc"], inputs=inputs, workflow_id=uid,
                        params=deepcopy(dep.get("requested")), workflow=deepcopy(dep.get("workflow")),
                        fits={})


def freeze_fit(project, run_id, fit):
    run = project["lab52"]["run_links"].get(run_id)
    if not run:
        return  # older projects did not freeze laboratory evidence
    fid = fit["fit_id"]
    if (fit.get("run_id") != run_id or fid in run["fits"] or not fit["dataset_ids"]
            or set(fit["dataset_ids"]) - {r["dataset_id"] for r in run["inputs"]}):
        raise ValueError("标曲与冻结来源不一致。")
    run["fits"][fid] = deepcopy(fit)


def register_export(project, path, ids, kind, run=None, fit=None):
    """Only after publication, and only in the dispatch revision."""
    lab = project["lab52"]
    target = _fingerprint(path)
    fid = fit.get("fit_id") if isinstance(fit, dict) else fit
    entry = lab["run_links"].get(run)
    if entry and (set(ids) - {item["dataset_id"] for item in entry["inputs"]}
                  or (fid and set(ids) != set(entry["fits"].get(fid, {}).get("dataset_ids", ())))):
        raise ValueError("导出选择与来源不符。")
    if entry:
        origins = [item for item in entry["inputs"] if item["dataset_id"] in ids]
    elif not run:  # raw exports, captured at publication, not a computed result
        ds, records = _datasets(project), _records(project)
        origins = [_origin(project, ds[did], records) for did in ids]
    else:
        origins = []  # legacy output: preserve its IDs, do not fabricate lineage
    key, p = uuid4().hex, Path(path)
    lab["figures"][key] = dict(
        id=key, name=p.name, type=p.suffix.lower().lstrip("."), at=_now(), kind=kind,
        dataset_ids=list(ids), run_id=run, fit_id=fid, legacy=bool(run and not entry),
        inputs=[{k: (item[k] or {}).get("id") for k in _OBJECTS} for item in origins],
        **target)
    return key


def _require(value):
    if not value:
        raise ValueError("工程附件或科研来源记录无效，请核对工程副本。")


def validate_trace(project):
    """In-memory integrity checks only, including during draft verification."""
    lab = project["lab52"]
    records = _records(project)
    ds = _datasets(project)
    try:
        for coll in ("attachments", "run_links", "figures"):
            _require(isinstance(lab[coll], dict))
            for key, row in lab[coll].items():
                _require(isinstance(key, str) and key and row["id"] == key)
                if coll != "run_links":
                    _require(_DIGEST.fullmatch(row["sha256"]) and row["name"] and row["path"]
                             and isinstance(row["size"], int) and row["size"] >= 0)
        for a in lab["attachments"].values():
            _require(a["kind"] in _ATTACHABLE and a["added_at"] and isinstance(a["type"], str))
            items = records if a["kind"] == "record" else lab[_collection(a["kind"])]
            _require(a["target_id"] in items and a["original_path"] and isinstance(a["relocations"], list))
            _require(all(isinstance(p, str) and p for p in _locations(a)))
            _require((a["relocations"] or [{"path": a["original_path"]}])[-1]["path"] == a["path"])
        results = {(r.get("run_id"), r.get("dataset_id")): r for r in project["results"]}
        for rid, run in lab["run_links"].items():
            ids = [s["dataset_id"] for s in run["inputs"]]
            _require(run["run_id"] == rid and ids and len(set(ids)) == len(ids))
            wid = (run["workflow"] or {}).get("name")
            for did in ids:
                dep = results[rid, did]["dependency"]
                _require(run["params"] == dep.get("requested") and run["workflow"] == dep.get("workflow"))
            if wid:
                _require(run.get("workflow_id") and run["workflow_id"] in lab["workflow_ids"].values())
            else:
                _require(not run.get("workflow_id"))
            for origin in run["inputs"]:
                did = origin["dataset_id"]
                row = results[rid, did]
                _require(did in ds and origin["project"]["id"] == project["id"]
                         and origin["result_sha256"] == row.get("result_sha256")
                         and origin["source"]["sha256"] == row.get("source_sha256")
                         and (origin["record"] or {}).get("id") == (row.get("record_id") or None)
                         and origin["params"] == row.get("params")
                         and origin["conditions"] == row["dependency"].get("conditions"))
                _require(origin["trace_sha256"] == ds[did].get("trace_sha256")
                         and origin["mapping"] == ds[did].get("mapping"))
                for kind, fields in (("record", ("plan",)), ("sample", ("batch",)),
                                     ("electrode", ("batch", "sample")),
                                     ("acquisition", ("record", "electrode", "sample", "batch"))):
                    for field in fields:
                        relation = "experiment_id" if field == "record" else field + "_id"
                        oid = (origin[kind] or {}).get(relation)
                        if oid:
                            _require(oid == (origin[field] or {}).get("id"))
                for key in _OBJECTS[1:]:
                    targets = records if key == "record" else lab[_collection(key)]
                    _require(origin[key] is None or origin[key]["id"] in targets)
            for fid, fit in run["fits"].items():
                _require(fid == fit["fit_id"] and rid == fit["run_id"] and fit["dataset_ids"]
                         and set(fit["dataset_ids"]) <= set(ids))
                _require(fit["result_hashes"] == [results[rid, d]["result_sha256"] for d in fit["dataset_ids"]])
        for f in lab["figures"].values():
            _require(f["dataset_ids"] and set(f["dataset_ids"]) <= ds.keys())
            if f.get("run_id") and not f.get("legacy"):
                run = lab["run_links"][f["run_id"]]
                _require(set(f["dataset_ids"]) <= {r["dataset_id"] for r in run["inputs"]})
                _require(f["inputs"] == [
                    {k: (item[k] or {}).get("id") for k in _OBJECTS}
                    for item in run["inputs"] if item["dataset_id"] in f["dataset_ids"]])
                if f["fit_id"]:
                    _require(set(f["dataset_ids"]) == set(run["fits"][f["fit_id"]]["dataset_ids"]))
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError("科研来源字段损坏或身份冲突。") from exc


def _label_fields(obj):
    return tuple(str(obj.get(k) or "") for k in ("id", "name", "code", "number"))


def _matching(value, needle):
    if isinstance(value, (tuple, list)):
        return any(_matching(it, needle) for it in value)
    return needle in str(value or "").casefold()


class _Index:
    """One linear in-memory pass. No scans of raw files or point vectors."""

    def __init__(self, project):
        self.lab = lab = project["lab52"]
        self.records = _records(project)
        self.datasets = _datasets(project)
        self.by_record = defaultdict(list)
        self.analyzed = defaultdict(set)
        for row in project["results"]:
            if row.get("record_id") and row.get("dataset_id"):
                self.analyzed[row["record_id"]].add(row["dataset_id"])
        for eid, r in self.records.items():
            for sid in r.get("sample_ids", []):
                self._add(eid, {"sample_id": sid})
        for aid, a in lab["acquisitions"].items():
            self._add(a.get("experiment_id"), {**a, "acquisition_id": aid})
        for did, ds in self.datasets.items():
            self._add(ds.get("experiment_id"), lab["dataset_links"].get(did, {}), did)

    def _add(self, eid, links, did=None):
        if not eid:
            return
        # Each path remains separate. A filename from one sample cannot satisfy
        # a joint sample + filename filter on another path of the same experiment.
        el = self.lab["electrodes"].get(links.get("electrode_id"), {})
        sid = links.get("sample_id") or el.get("sample_id")
        sample = self.lab["samples"].get(sid, {})
        self.by_record[eid].append({
            "sample": sid, "electrode": el.get("id"), "dataset": did,
            "batch": links.get("batch_id") or el.get("batch_id") or sample.get("batch_id"),
            "acquisition": links.get("acquisition_id")})

    def _matches(self, row, key, needle):
        if key == "filename":
            ds = self.datasets.get(row["dataset"], {})
            filename = Path(ds.get("source", {}).get("path") or "").name
            return _matching((filename, ds.get("name")), needle)
        if key == "method":
            ds = self.datasets.get(row["dataset"], {})
            a = self.lab["acquisitions"].get(row["acquisition"], {})
            return _matching((ds.get("method"), a.get("method")), needle)
        entity = self.lab[_collection(key)].get(row[key], {})
        return _matching(_label_fields(entity), needle)

    def find(self, filters):
        args = {k: str(v).strip().casefold() for k, v in filters.items() if v is not None and str(v).strip()}
        active = args.pop("data_state", "")
        if active not in ("", "empty", "pending", "analyzed"):
            raise ValueError("未知数据状态。")
        paths = ("sample", "electrode", "batch", "filename", "method", "acquisition")
        if set(args) - {*paths, "q", "name", "code", "date", "tag", "status", "followup_of"}:
            raise ValueError("未知检索条件。")
        for eid, r in self.records.items():
            items = self.by_record[eid]
            if active:
                attached = {row["dataset"] for row in items if row["dataset"]}
                if active == "empty" and attached:
                    continue
                if active == "pending" and not (attached - self.analyzed[eid]):
                    continue
                if active == "analyzed" and not (attached & self.analyzed[eid]):
                    continue
            fields = dict(name=r.get("name"), code=(r.get("code"), r.get("number"), eid),
                          date=r.get("date"), tag=r.get("tags"), status=r.get("status"))
            if any(not _matching(v, args[k]) for k, v in fields.items() if k in args):
                continue
            if "followup_of" in args and args["followup_of"] != (r.get("followup_of") or "").casefold():
                continue
            requested = [(k, args[k]) for k in paths if k in args]
            if "method" in args and _matching((r.get("method"), r.get("protocol")), args["method"]):
                requested = [(k, v) for k, v in requested if k != "method"]
            if requested and not any(all(self._matches(row, k, v) for k, v in requested) for row in items):
                continue
            q = args.get("q")
            if q and not _matching((*fields.values(), r.get("method"), r.get("protocol")), q):
                if not any(self._matches(row, k, q) for row in items for k in paths):
                    continue
            yield r

    def forward(self, kind, target):
        result = {key: set() for key in ("records", "datasets", "samples", "acquisitions",
                  "electrodes", "batches", "runs", "fits", "exports", "workflows", "followups")}
        for eid, record in self.records.items():
            direct = (kind == "record" and eid == target) or (
                kind == "plan" and record.get("plan_id") == target) or kind == "project"
            if direct:
                result["records"].add(eid)
            if kind == "record" and record.get("followup_of") == target:
                result["followups"].add(eid)
            for row in self.by_record[eid]:
                if direct or row.get(kind) == target:
                    result["records"].add(eid)
                    for field, value in row.items():
                        if value:
                            result[_collection(field)].add(value)
        if kind == "batch":
            result["samples"].update(sid for sid, s in self.lab["samples"].items() if s.get("batch_id") == target)
        if kind in ("sample", "batch"):
            result["electrodes"].update(key for key, el in self.lab["electrodes"].items()
                                       if el.get(kind + "_id") == target)
        # Acquisition count is a count of registered acquisition IDs, never
        # inferred from file names, hashes, analyses, or number of exports.
        if kind in ("sample", "batch", "electrode"):
            result["acquisitions"].update(key for key, a in self.lab["acquisitions"].items()
                                          if a.get(kind + "_id") == target)
        if kind == "project":
            result["datasets"].update(self.datasets)
            for key in ("samples", "batches", "acquisitions", "electrodes", "figures"):
                result["exports" if key == "figures" else key].update(self.lab[key])
        for rid, run in self.lab["run_links"].items():
            dids = {i["dataset_id"] for i in run["inputs"]
                    if (i["dataset_id"] == target if kind == "dataset"
                        else (i.get(kind) or {}).get("id") == target)}
            if not dids:
                continue
            result["runs"].add(rid)
            template = run.get("workflow") or {}
            if template.get("name"):
                result["workflows"].add(template["name"])
            result["fits"].update(k for k, fit in run["fits"].items() if dids.intersection(fit["dataset_ids"]))
        for key, f in self.lab["figures"].items():
            if ((kind == "dataset" and target in f["dataset_ids"]) or
                    any(item.get(kind) == target for item in f["inputs"])):
                result["exports"].add(key)
        return {key: sorted(values) for key, values in result.items()}


class LabTrace:
    """Queries return detached metadata. No raw files are read except by request."""

    def __init__(self, service):
        self.service = service

    def attach(self, kind, target_id, path):
        if kind not in _ATTACHABLE:
            raise ValueError("仅实验记录、样品、制备批次可以添加附件。")
        svc = self.service
        with svc._lock:
            epoch = svc.generation
            _target(svc.project, kind, target_id)
            if _absolute(path) in (getattr(svc, "path", None), getattr(svc, "draft_path", None)):
                raise ValueError("当前工程或恢复草稿不能作为附件。")
        ref = _fingerprint(path)
        key = uuid4().hex
        p = Path(ref["path"])
        with svc._lock:
            svc._confirm(epoch)
            svc.project["lab52"]["attachments"][key] = dict(
                id=key, kind=kind, target_id=target_id, name=p.name,
                type=p.suffix.lower().lstrip(".") or "其他", added_at=_now(),
                original_path=str(p), relocations=[], **ref)
            svc._change("登记外部附件", attachment_id=key, target_id=target_id,
                        sha256=ref["sha256"], name=p.name)
        return key

    def _attachment(self, aid):
        row = self.service.project["lab52"]["attachments"].get(aid)
        if not row:
            raise ValueError("附件关联不存在。")
        return row

    def attachments(self, kind=None, target_id=None):
        with self.service._lock:
            selected = (item for item in self.service.project["lab52"]["attachments"].values()
                        if (kind is None or item["kind"] == kind)
                        and (target_id is None or item["target_id"] == target_id))
            # JSON serializes attachment keys in ID order. Keep the read view
            # chronological with a stable tie-break on both sides of reopening.
            return [deepcopy(item) for item in sorted(
                selected, key=lambda item: (str(item["added_at"]), item["id"]))]

    def verify(self, attachment_id):
        with self.service._lock:
            ref = deepcopy(self._attachment(attachment_id))
        return _check_digest(ref)

    def source_status(self, did):
        with self.service._lock:
            src = _target(self.service.project, "dataset", did)["source"]
            ref = {k: src.get(k) for k in ("path", "sha256")}
        return _check_digest(ref)

    def relink(self, attachment_id, path):
        svc = self.service
        with svc._lock:
            epoch = svc.generation
            item = self._attachment(attachment_id)
            if _absolute(path) in (getattr(svc, "path", None), getattr(svc, "draft_path", None)):
                raise ValueError("当前工程或恢复草稿不能作为附件。")
        ref = _fingerprint(path)
        with svc._lock:
            svc._confirm(epoch)
            if item["sha256"] != ref["sha256"] or item["size"] != ref["size"]:
                raise ValueError("内容摘要与原件不一致。请另行登记新版本，不替换旧附件。")
            item["relocations"].append(dict(path=ref["path"], at=_now()))
            item["path"] = ref["path"]
            svc._change("重定位附件", attachment_id=attachment_id, sha256=ref["sha256"])

    def detach(self, attachment_id):
        svc = self.service
        with svc._lock:
            item = self._attachment(attachment_id)
            active = svc.project.get("extra517", {}).get("attachment_archives", {})
            if attachment_id in active or attachment_id in getattr(svc, "_durable_attachment_targets", ()):
                raise ValueError("本附件仍有已存内档或待保存移除操作。请先明确移除内档并 Ctrl+S；不要静默丢失唯一副本。")
            del svc.project["lab52"]["attachments"][attachment_id]
            svc._change("解除附件关联", attachment_id=attachment_id, target_id=item["target_id"],
                        sha256=item["sha256"], protected_paths=list(_locations(item)))

    def duplicates(self):
        with self.service._lock:
            groups = defaultdict(list)
            for ds in self.service.project["datasets"]:
                digest = ds.get("source", {}).get("sha256")
                if digest:
                    groups[digest].append(ds["id"])
            return {digest: ids for digest, ids in groups.items() if len(ids) > 1}

    def search(self, **filters):
        with self.service._lock:
            return deepcopy(list(_Index(self.service.project).find(filters)))

    def forward(self, kind, target_id):
        with self.service._lock:
            _target(self.service.project, kind, target_id)
            return _Index(self.service.project).forward(kind, target_id)

    def dataset(self, did):
        with self.service._lock:
            p = self.service.project
            return _origin(p, _target(p, "dataset", did))

    def result(self, run_id, fit_id=None):
        with self.service._lock:
            run = self.service.project["lab52"]["run_links"].get(run_id)
            if not run or (fit_id and fit_id not in run["fits"]):
                raise ValueError("没有相应的冻结来源；旧版未登记的层级不会用当前记录补写。")
            result = deepcopy(run)
            if fit_id:
                fit = result["fits"][fit_id]
                inputs = {i["dataset_id"]: i for i in result["inputs"]}
                result["inputs"] = [inputs[k] for k in fit["dataset_ids"]]
                result["fits"] = {fit_id: fit}
                result["fit"] = fit
            return result
