"""0.5.1 application service. No GUI imports and no alternate scientific algorithms.

The owner serializes short mutations; expensive jobs use isolated state snapshots.
An autosave can run concurrently with any of those operations. Never mutate the
public read views (including raw point arrays); use the service methods instead.
"""
from __future__ import annotations

from concurrent.futures import CancelledError
from copy import deepcopy
import hashlib
import os
from pathlib import Path
from threading import RLock, Lock

from ..desktop import analysis, exporter, importer, project, state, units, workflow
from . import calibration_report
from . import drafts, persistence, workstation_state_dir


EXTENSION = ".ecl51"
_VERSION = "ElectroChemLab/0.5.1-preview/1"
_BOUNDED_LOAD_MIN = 4 << 20
_FIELDS = set(project.ELN_FIELDS) | {
    "weight", "replicate", "conditions", "plan", "custom", "operations",
    "temperature", "potential", "description", "location", "status",
}
_PRIVATE = {"instrument_record", "project_id"}
_MODES = {"fit", "calibration", "residual", "residuals"}
_UNSET = object()


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label}不能为空。")
    return value.strip()


def _fields(fields):
    values = deepcopy(fields)
    if "batch" in values:
        values["batch_id"] = analysis._batch(values)
        values.pop("batch")
    if set(values) - _FIELDS:
        raise ValueError("不支持的记录字段：" + ", ".join(sorted(set(values) - _FIELDS)))
    if "method" in values:
        values["method"] = units.normalize_method(values["method"])
    for k in ("concentration", "weight"):
        if k in values and values[k] not in ("", None):
            v = analysis._finite(values[k], k)
            if v < 0 or (k == "weight" and v == 0):
                raise ValueError("浓度不能为负，逆方差权重必须为正。")
            values[k] = v
    project._dump(values)  # reject non-finite nested values before changing live state
    return values


def _experiment(data, eid):
    expr = next((e for e in data["experiments"] if e["id"] == eid), None)
    if expr is None:
        raise ValueError("请选择已有实验记录。")
    return expr


def _selected(data, ids):
    ids = [ids] if isinstance(ids, str) else list(ids)
    by_id = {d["id"]: d for d in data["datasets"]}
    if not ids or len(set(ids)) != len(ids) or any(i not in by_id for i in ids):
        raise ValueError("需要选择当前项目中不重复的曲线。")
    return [by_id[i] for i in ids]


def _effective(data, ds):
    """ELN defaults plus explicit per-acquisition labels, never guessed from filenames."""
    eid = ds.get("experiment_id")
    base = _experiment(data, eid) if eid else {}
    own = ds.get("metadata") or {}
    meta = {**{k: v for k, v in base.items() if k in _FIELDS}, **own}
    if "batch_id" in meta:
        meta["batch"] = meta["batch_id"]
    meta["project_id"] = data["id"]
    return deepcopy(meta)


def _view(data):
    """Adapt many observations per ELN to the one-condition 0.4.7 contract.

    Each acquisition with local overrides gets an ephemeral linked ELN key. This
    avoids patching the 0.4.7 resolver or losing concentration changes. The actual
    record ID remains on the dataset and the result's record_id field. No raw copy.
    """
    projected = dict(data, datasets=[], experiments=[])
    seen = set()
    for ds in data["datasets"]:
        eid = ds.get("experiment_id")
        if not eid:
            meta = calibration_report.with_conditions(ds["metadata"])
            projected["datasets"].append({**ds, "metadata": meta})
            continue
        m = _effective(data, ds)
        local = set(ds.get("metadata", {})) - _PRIVATE
        key = eid + "@" + ds["id"] if local else eid
        if key not in seen:
            condition = {k: v for k, v in m.items() if k in _FIELDS}
            condition = calibration_report.with_conditions(condition)
            projected["experiments"].append({"id": key, **condition})
            seen.add(key)
        projected["datasets"].append({**ds, "experiment_id": key})
    return projected


def _linked(data, ids, *, verify=False):
    return [state.dataset(data, d, verify=verify) for d in _selected(data, ids)]


def _options(params):
    if params is None:
        return {}
    opts = deepcopy(dict(params))
    opts.pop("model", None)
    for k in list(opts):
        if opts[k] in ("", None):
            opts.pop(k)
    unknown = set(opts) - workflow._KEYS
    if unknown:
        raise ValueError("不支持的分析参数：" + ", ".join(sorted(unknown)))
    if any(k in opts for k in analysis.LIMIT_KEYS):
        if not all(k in opts for k in analysis.LIMIT_KEYS):
            raise ValueError("稳定性判据不完整：需要斜率、噪声、最短时长及响应和时间单位。")
    return opts


def _check(data, *, format_id=_VERSION):
    if data.get("workstation_format") != format_id:
        raise ValueError("需要本预览版创建的工程。不自动迁移、修改或覆盖旧版工程。")
    for k in ("purpose", "plan"):
        if not isinstance(data.get(k), str):
            raise ValueError("工程目的或实验计划字段无效。")
    for e in data["experiments"]:
        _text(e.get("name"), "实验名称")
    for ds in data["datasets"]:
        if not isinstance(ds.get("metadata"), dict):
            raise ValueError("数据来源标签损坏。")
        if (ds.get("source") or {}).get("kind") != "file":
            raise ValueError("预览版仅接受带原始文件及摘要的曲线。")
    for recipe in data["workflows"].values():
        # 0.5.1 could store inactive SG recipes above the kernel's max degree.
        # Retain them verbatim without allowing new saves, import or execution.
        workflow._validated_recipe(recipe, archive_only=True)
    return data


def _target(path, *, suffix=EXTENSION):
    path = project._local(path)
    if path.suffix.lower() != suffix:
        raise ValueError("请使用独立的 .ecl51 工程文件。原有 .eclab 文件保持只读。")
    return path


def _prepare(data, path, draft, *, suffix=EXTENSION, verify=_check):
    """Validate preview target rules before staging compatible canonical JSON."""
    path = project._local(path)
    reserved = getattr(os.path, "isreserved", lambda _: path.is_reserved())
    if path.is_symlink() or path.is_dir() or reserved(path):
        raise ValueError("请选择本地工程文件，不能使用链接、设备名或文件夹。")
    if draft:
        if path.suffix.lower() not in {".recovery", ".autosave"}:
            raise ValueError("恢复副本须用单独的 .recovery 或 .autosave 名称。")
    else:
        _target(path,suffix=suffix)
    verify(data)
    return persistence.prepare(data, path, draft=draft)


class Workstation:
    """One active preview project. File names, selection and dialog decisions belong to the UI."""
    suffix = EXTENSION
    format_id = _VERSION

    def _validate(self, data):
        return _check(data,format_id=self.format_id)

    def _project_target(self,path):
        return _target(path,suffix=self.suffix)

    def _prepare_file(self,data,path,draft):
        if type(self) is Workstation:
            return _prepare(data,path,draft)
        return _prepare(data,path,draft,suffix=self.suffix,verify=self._validate)

    def _read_checked(self,path,draft):
        if path.stat().st_size >= _BOUNDED_LOAD_MIN:
            return self._validate(persistence.load(path,draft=draft))
        return self._validate((project.load_recovery if draft else project.load_project)(path))

    def __init__(self, state_dir=None):
        self.state_dir = project._local(state_dir or workstation_state_dir())
        self.draft_path = drafts.fresh(self.state_dir)
        self._owner = self._recovered = self._draft_stamp = None
        self.cleanup_warning = ""
        self._lock, self._io = RLock(), Lock()
        self.generation = 0
        self._saved_draft = None
        self.new("未命名项目")
        self.dirty = False

    @property
    def datasets(self):
        return self.project["datasets"]

    @property
    def experiments(self):
        return self.project["experiments"]

    @property
    def workflows(self):
        return self.project["workflows"]

    @property
    def params(self):
        return deepcopy(self.project["settings"].get("params51", {}))

    def _switch(self, data, path, dirty):
        self.release_drafts()
        self.cleanup_warning = ""
        self.project, self.path, self.dirty = data, path, dirty
        self._draft_source = None  # optional display label for an explicit legacy copy
        self.generation += 1
        self._saved_draft = None

    def _make_project(self,name,purpose,plan):
        data = project.new_project(_text(name, "项目名称"))
        data.update(purpose=str(purpose),plan=str(plan),workstation_format=self.format_id)
        return data

    def new(self, name, purpose="", plan=""):
        data = self._make_project(name,purpose,plan)
        with self._lock:
            self._switch(data, None, True)
        return data

    def open(self, path):
        return self._load(self._project_target(path), False)

    def restore(self, path=None, *, claim=False, expected=None):
        """Non-UI reads are detached copies, never a transfer of ownership.

        Interactive recovery must explicitly claim an approved, inactive slot.
        A detached inspection cannot overwrite or discard the source, even if
        another process has not edited it since it was read.
        """
        if path is None and not self.draft_path.exists() and not claim:
            available = drafts.slots(self.state_dir)
            if len(available) != 1:
                raise ValueError("请明确选择一份恢复草稿。")
            path = available[0]
        path = project._local(path or self.draft_path)
        if path.is_symlink() or path.suffix.lower() not in {".recovery", ".autosave"}:
            raise ValueError("恢复仅接受独立预览版恢复副本。")
        if not claim:
            return self._load(path, True)
        if path.parent != self.state_dir or not drafts.regular(path):
            raise ValueError("请选择本版状态目录中的未占用草稿。")
        lease = drafts.Lease(path)
        try:
            observed = drafts.stamp(path)
            if expected is not None and expected != observed:
                raise ValueError("草稿在选择后已变化，请重新核对。")
            return self._load(path, True, lease, observed)
        except BaseException:
            lease.close()
            raise

    def _load(self, path, draft, lease=None, observed=None):
        with self._lock:
            epoch = self.generation
        data = self._read_checked(path,draft)
        with self._lock:
            self._confirm(epoch)
            if lease and (not drafts.regular(path) or drafts.stamp(path) != observed):
                raise ValueError("恢复草稿读取期间发生变化，未应用。")
            self._switch(data, None if draft else path, draft)
            if draft:
                if lease:
                    lease.bind(observed, data)
                    self._recovered = (lease, data._draft)
                    self._saved_draft = (self.generation, path)
                    self._draft_stamp = observed
                else:
                    self._draft_source = "独立查看副本：" + str(path)
                # Always fork on edit. A restored file is never our write target.
                if self.draft_path == path:
                    self.draft_path = drafts.fresh(self.state_dir)
                data._draft = None
        return data

    def draft_intact(self):
        """Cheap liveness hint only. Publication and cleanup still require SHA."""
        saved = self._saved_draft
        if not saved or saved[0] != self.generation:
            return False
        try:
            return not saved[1].is_symlink() and drafts.stamp(saved[1]) == self._draft_stamp
        except OSError:
            return False

    def release_drafts(self):
        """Relinquish leases on switch or close, never implicitly delete files."""
        with self._lock:
            if self._owner:
                self._owner.close()
                self._owner = None
                self.draft_path = drafts.fresh(self.state_dir)
            if self._recovered:
                self._recovered[0].close()
                self._recovered = None
            self._draft_stamp = self._saved_draft = None

    def _confirm(self, epoch):
        if self.generation != epoch:
            raise ValueError("项目或记录在任务期间发生变化，未应用旧任务。请重试。")

    def _change(self, event=None, **fields):
        if event:
            self.project["history"].append(dict(event=event, at=project._now(), **fields))
        self.generation += 1
        self.dirty = True

    def _snapshot(self):
        with self._lock:
            return self.generation, state.snapshot(self.project)

    def save(self, path=None):
        with self._lock:
            target = path if path is not None else self.path
            if not target:
                raise ValueError("新项目或恢复项目须先另存为 .ecl51。")
            target, epoch = self._project_target(target), self.generation
        return self._write(target, False, expected=epoch)

    def autosave(self, path=None, *, expected=None):
        return self._write(project._local(path or self.draft_path), True, expected=expected)

    def _write(self, target, draft, *, expected=None):
        # Bind target and revision together before trying the I/O queue. Avoid
        # holding the edit lock while validating, serializing or fsyncing.
        with self._lock:
            epoch = self.generation if expected is None else expected
            if draft and self.generation != epoch:
                return None
            self._confirm(epoch)
            if draft and not self.dirty:
                return None
        with self._io:
            with self._lock:
                if draft and (self.generation != epoch or not self.dirty):
                    return None
                self._confirm(epoch)
                if draft:
                    if target != self.draft_path:
                        raise ValueError("只能写入本窗口独立草稿，不能指定其他会话文件。")
                    if not self._owner:
                        self._owner = drafts.Lease(target)
                current = draft and self._saved_draft == (epoch, target)
                token = self.project._draft if current else None
            # No repeated serialization. Verify ownership of the saved slot in
            # the worker; a lost slot can be rebuilt but never a foreign one.
            if current and (target.exists() or target.is_symlink()):
                same = project._matches(target, token)
                with self._lock:
                    if self.generation != epoch:
                        return None
                    if not same and (target.exists() or target.is_symlink()):
                        raise ValueError("恢复副本在外部发生变化，未覆盖；请手动另存为。")
                    if same:
                        self._draft_stamp = drafts.stamp(target)
                        return None
            with self._lock:
                if draft and self.generation != epoch:
                    return None
                self._confirm(epoch)
                snap = state.snapshot(self.project)
            prep = self._prepare_file(snap,target,draft)
            with self._lock:
                if self.generation != epoch:
                    project._discard_save(prep)
                    if draft:
                        return None
                    self._confirm(epoch)
                if draft and (not self._owner or self._owner.path != target):
                    project._discard_save(prep)
                    return None
                result = project._publish_save(self.project, prep, draft=draft)
                if draft:
                    self._saved_draft = (epoch, target)
                    self._draft_stamp = drafts.stamp(target)
                    parent = self._recovered[0] if self._recovered else None
                    self._owner.describe(self.project, self.path or self._draft_source, parent)
                else:
                    self.path, self.dirty = target, False
                    self.generation += 1
                    self._settle_drafts()
                return result

    def _settle_drafts(self):
        """Retire our autosave, preserve an explicitly claimed source after publication."""
        self.cleanup_warning = ""
        for pair in (self._recovered, (self._owner, self.project._draft)):
            if not pair or not all(pair):
                continue
            lease, token = pair
            try:
                # A recovery source is not a disposable autosave. Even after a
                # successful Save As, keep its exact bytes outside the queue.
                retired = (lease.clear(token) if lease is self._owner else
                           lease.preserve(token, self.path))
                if retired or (lease is self._owner and not lease.path.exists()):
                    continue
            except (OSError, ValueError):
                pass
            self.cleanup_warning = "工程已保存；旧草稿未能归档或清理。下次恢复前请核对名称和时间。"
            try:
                if project._matches(lease.path, token):
                    lease.note_save(self.path)
            except (OSError, ValueError):
                pass
        self.project._draft = None
        self.release_drafts()

    def discard_draft(self):
        with self._lock:
            self.generation += 1  # also revokes any in-flight draft
            self._saved_draft = None
            token = self.project._draft
            removed = self._owner.clear(token) if self._owner and token else False
            # Discarding the edits of a recovered copy never discards its source.
            self.project._draft = None
            self.release_drafts()
            return removed

    def update_project(self, name=None, purpose=None, plan=None):
        with self._lock:
            if name is not None:
                self.project["name"] = _text(name, "项目名称")
            if purpose is not None:
                self.project["purpose"] = str(purpose)
            if plan is not None:
                self.project["plan"] = str(plan)
            self._change("修改项目计划")

    def add_experiment(self, name, **fields):
        item = project.new_experiment(_text(name, "实验名称"), **_fields(fields))
        with self._lock:
            self.experiments.append(item)
            self._change("新建实验", experiment_id=item["id"])
        return item["id"]

    def update_experiment(self, eid, **fields):
        name = fields.pop("name", _UNSET)
        values = _fields(fields)
        if name is not _UNSET:
            values["name"] = _text(name, "实验名称")
        with self._lock:
            exp = _experiment(self.project, eid)
            exp.update(values)
            self._change("修订实验记录", experiment_id=eid, fields=sorted(values))
        return eid

    @staticmethod
    def preview_file(path, mapping=None):
        _, blob, info, _ = importer._prepare(path, mapping)
        return {**info, "sha256": hashlib.sha256(blob).hexdigest()}

    def metadata(self, did):
        with self._lock:
            return _effective(self.project, _selected(self.project, [did])[0])

    def import_file(self, path, eid=None, mapping=None, **metadata):
        return self.import_many([path], eid, mapping, **metadata)[0]

    def _stage_import_link(self, pending, contexts):
        if any(contexts):
            raise ValueError("此版本不支持直接选择科研采集对象。")
        return None

    def _publish_import_link(self, staged):
        pass

    def import_many(self, paths, eid=None, mapping=None, *, per_file=None,
                    expected_columns=None, expected_first_sha256=None, acquisition_refs=None, **metadata):
        """All or nothing; reuse a confirmed mapping only with matching source headers."""
        paths = list(paths)
        canonical = [os.path.normcase(os.path.normpath(project._local(p))) for p in paths]
        if len(canonical) != len(set(canonical)):
            raise ValueError("同批重复选择了同一路径，请取消重复文件。")
        if expected_columns is not None:
            expected_columns = tuple(expected_columns)
            if len(expected_columns) != 2 or not all(isinstance(k, str) for k in expected_columns):
                raise ValueError("请核对原文件中选定的两个完整表头。")
        contexts = list(acquisition_refs) if acquisition_refs is not None else [None for _ in paths]
        if len(contexts)!=len(paths) or any(x is not None and not isinstance(x,str) for x in contexts):
            raise ValueError("每份文件只能指定一个已登记采集。")
        items = list(per_file) if per_file is not None else [{} for _ in paths]
        if len(items) != len(paths) or any(not isinstance(row, dict) for row in items):
            raise ValueError("每份文件需对应一条采集记录。")
        labels = [_fields({k: v for k, v in {**metadata, **row}.items() if v is not None})
                  for row in items]
        with self._lock:
            epoch = self.generation
            exp = _experiment(self.project, eid) if eid else {}
            exp_method = exp.get("method")
        pending = []
        for index, (path, fields) in enumerate(zip(paths, labels)):
            options = deepcopy(mapping or {})
            method = units.normalize_method(fields.get("method") or exp_method)
            if method and not options.get("method"):
                options["method"] = method
            confirmed = expected_first_sha256 if index == 0 else None
            if expected_columns is not None:
                _, blob, info, parsed_rows = importer._prepare(path, options)
                headers = tuple(info["columns"][info[k]] for k in ("x", "y"))
                if headers != expected_columns:
                    raise ValueError(f"{Path(path).name}：选定表头与已核对的文件不同，请分开确认列和单位。")
                preview_sha = hashlib.sha256(blob).hexdigest()
                if confirmed is not None and preview_sha != confirmed:
                    raise ValueError(f"{Path(path).name}：文件在预览后发生变化，请重新核对。")
                confirmed = preview_sha
                del blob, info, parsed_rows
            d = importer.read_dataset(path, options)
            if confirmed is not None and d["source"]["sha256"] != confirmed:
                raise ValueError(f"{Path(path).name}：文件在导入期间发生变化，请重试。")
            if method and d["method"] and d["method"] != method:
                raise ValueError("导入方法与实验记录不一致，请检查列映射。")
            d["experiment_id"] = eid or None
            d["metadata"].update(deepcopy(fields))
            pending.append(d)
        if not pending:
            raise ValueError("请选择要导入的数据文件。")
        ids = [d["id"] for d in pending]
        with self._lock:
            self._confirm(epoch)
            links=self._stage_import_link(pending,contexts)
            self.datasets.extend(pending)
            self._publish_import_link(links)
            self._change("导入并关联数据", dataset_ids=ids, experiment_id=eid)
        return ids

    def associate(self, did, eid, **metadata):
        """On relink, never carry old per-acquisition labels into another experiment."""
        return self._set_dataset(did, eid or None, metadata)

    def update_dataset(self, did, **metadata):
        return self._set_dataset(did, _UNSET, metadata)

    def _set_dataset(self, did, eid, metadata):
        name = metadata.pop("name", _UNSET)
        removals = {"batch_id" if k == "batch" else k for k, v in metadata.items()
                    if v is None and (k in _FIELDS or k == "batch")}
        values = _fields({k: v for k, v in metadata.items() if k not in removals
                          and not (k == "batch" and v is None)})
        if name is not _UNSET:
            name = _text(name, "曲线名称")
        with self._lock:
            ds = _selected(self.project, [did])[0]
            old = ds.get("experiment_id")
            target = old if eid is _UNSET else eid
            if target:
                _experiment(self.project, target)
            if old != target:
                ds["metadata"] = {k: v for k, v in ds["metadata"].items() if k in _PRIVATE}
            ds["experiment_id"] = target
            for key in removals:
                ds["metadata"].pop(key, None)
            ds["metadata"].update(values)
            if name is not _UNSET:
                ds["name"] = name
            self._change("修改采集关联", dataset_id=did, previous_experiment_id=old,
                         experiment_id=target, fields=sorted(set(values) | removals))
        return did


    def _freeze_run(self,data,run_id):
        return ()

    def _freeze_fit(self,data,fit):
        return ()

    def _commit_run(self, epoch, data, rows, options, template=None, *, should_cancel=None):
        # Validate every result against its frozen full input *before* acquiring
        # the project lock. Replace the batch only if nothing intervened.
        projected = _view(data)
        parents = {ds["id"]: ds.get("experiment_id") for ds in data["datasets"]}
        for r in rows:
            r["record_id"] = parents[r["dataset_id"]]
        if template:
            data["history"].append(dict(event="应用工作流", at=project._now(),
                                        workflow_name=template["name"]))
        state.add_run(projected, rows, options, options, template)
        keys=self._freeze_run({**projected,"experiments":data["experiments"],"datasets":data["datasets"]},
                              projected["settings"]["active_run"])
        projected["settings"]["params51"] = deepcopy(options)
        with self._lock:
            if should_cancel and should_cancel():
                raise CancelledError("已取消，未更改工程。")
            self._confirm(epoch)
            # All replacements are isolated snapshot objects. If a late
            # publication/projection step fails, leave no ghost run or stale
            # active slot, and keep generation/dirty exactly as before.
            live = self.project
            publish = {key: projected[key] for key in ("settings", "results", "history", *keys)}
            previous = {key: live[key] for key in publish if key in live}
            generation, dirty = self.generation, self.dirty
            try:
                live.update(publish)
                self._change()
                return state.rows(live)
            except BaseException:
                for key in publish:
                    if key not in previous:
                        live.pop(key, None)
                live.update(previous)
                self.generation, self.dirty = generation, dirty
                raise

    def analyze(self, ids, params=None, *, should_cancel=None, on_progress=None):
        epoch, data = self._snapshot()
        options = _options(params)
        incoming = _linked(_view(data), ids)
        rows = []
        for n, ds in enumerate(incoming, 1):
            if should_cancel and should_cancel():
                raise CancelledError("已取消分析，未更改工程。")
            rows.append(analysis.analyze(ds, options))
            if on_progress:
                on_progress(n, len(incoming))
        if should_cancel and should_cancel():
            raise CancelledError("已取消分析，未更改工程。")
        return self._commit_run(epoch, data, rows, options, should_cancel=should_cancel)

    def current_rows(self, ids, params=None, verify=False):
        with self._lock:
            ids = [d["id"] for d in _selected(self.project, ids)]
            options = self.params if params is None else _options(params)
            return state.require_current(_view(self.project), options, ids, verify=verify)

    def fit(self, ids, model="linear", params=None):
        epoch, data = self._snapshot()
        try:
            projected = _view(data)
            ids = [d["id"] for d in _selected(projected, ids)]
            options = data["settings"].get("params51", {}) if params is None else _options(params)
            rows = state.require_current(projected, options, ids)
            result = analysis.calibrate(rows, model=model)
            result = calibration_report.with_condition_warning(result, rows)
            fit = state.add_fit(projected, result, options)
            keys=self._freeze_fit({**projected,"experiments":data["experiments"],"datasets":data["datasets"]},fit)
        except Exception:
            with self._lock:
                if self.generation == epoch:
                    # A failed attempt invalidates the previous current fit, not
                    # its history entry. Persist the guard across save and reopen.
                    settings = self.project["settings"]
                    ref = (settings.get("fit") or {}).get("fit_id")
                    if ref:
                        settings["failed_fit_reference"] = ref
                        self._change("拟合未成功，上一组仅供历史查看", previous_fit_id=ref)
            raise
        with self._lock:
            self._confirm(epoch)
            self.project["settings"] = data["settings"]
            self.project["history"] = data["history"]
            for key in keys:
                self.project[key]=projected[key]
            self._change()
        return fit

    def current_fit(self, ids, params=None, model=None, verify=False):
        with self._lock:
            ids = [d["id"] for d in _selected(self.project, ids)]
            data = _view(self.project)
            options = self.params if params is None else _options(params)
            fit = data["settings"].get("fit") or {}
            if model is None:
                model = fit.get("model")
            if verify:
                fit = state.require_fit(data, options, model, ids=ids)
            else:
                reason = state.fit_status(data, options, model, ids=ids)
                if reason != state.VALID:
                    raise ValueError("标曲：" + reason + "，请按当前条件重新拟合。")
            return calibration_report.with_condition_warning(fit, state.rows(data, fit["run_id"]))

    def save_workflow(self, name, ids, params=None):
        epoch, data = self._snapshot()
        keys = _linked(_view(data), ids)
        options = data["settings"].get("params51", {}) if params is None else _options(params)
        template = workflow.make_template(name, keys[0], options)
        for d in keys[1:]:
            workflow.apply_template(template, d)
        wid = template["name"]
        with self._lock:
            self._confirm(epoch)
            if wid in self.workflows:
                raise ValueError("已有同名工作流，请另取名称。")
            self.workflows[wid] = template
            self._change("保存分析工作流", workflow_name=wid)
        return wid

    def apply_workflow(self, wid, ids, *, should_cancel=None, on_progress=None):
        epoch, data = self._snapshot()
        if wid not in data["workflows"]:
            raise ValueError("请选择本工程中已有的方法。")
        template = data["workflows"][wid]
        targets = _linked(_view(data), ids)
        options = workflow.apply_template(template, targets[0])
        try:
            output = workflow.run_batch(template, targets, should_cancel=should_cancel, on_progress=on_progress)
        except ValueError as exc:
            if should_cancel and should_cancel():
                raise CancelledError("已取消工作流，未更改工程。") from exc
            raise
        if output["cancelled"] or (should_cancel and should_cancel()):
            raise CancelledError("已取消工作流，未更改工程。")
        if output["errors"]:
            raise ValueError("整批未应用：" + output["errors"][0]["message"])
        return self._commit_run(epoch, data, output["results"], options,
                                {**template, "analysis": options}, should_cancel=should_cancel)

    @staticmethod
    def _consistent(lines):
        labels = {(d.get("method"), d.get("x_unit"), d.get("y_unit")) for d in lines}
        if len(labels) != 1:
            raise ValueError("叠图要求方法、横纵轴单位一致，请分组或重新映射。")
        return lines

    def series(self, ids, kind="curves", params=None, model=None, *, verify=False):
        """Full-resolution series only. Viewport decimation is deliberately outside this service."""
        if kind in _MODES:
            f = self.current_fit(ids, params, model, verify)
            residual = kind in ("residual", "residuals")
            axes = analysis.calibration_axes(f, residual=residual)
            if residual:
                return [dict(axes, x=f["x"], y=f["residuals"], kind="residual",
                             label="Observed - fitted", dataset_id=f["fit_id"])]
            xy = sorted(zip(f["x"], f["fitted"]))
            return [dict(axes, x=f["x"], y=f["y"], label="Response", kind="scatter",
                         dataset_id=f["fit_id"]),
                    dict(axes, x=[p[0] for p in xy], y=[p[1] for p in xy],
                         label="Fit", kind="fit", dataset_id=f["fit_id"])]
        if kind in ("processed", "derived"):
            rows = self.current_rows(ids, params, verify)
            return [dict(r, label=r["name"], x_label="Time", y_label="Response")
                    for r in self._consistent(rows)]
        if kind not in ("curves", "raw"):
            raise ValueError("不支持的绘图模式。")
        incoming = _linked(_view(self.project), ids, verify=verify)
        fields = ("name", "x", "y", "x_label", "y_label", "x_unit", "y_unit", "method")
        return [dict({k: d.get(k) for k in fields}, kind="line", label=d["name"],
                     dataset_id=d["id"], source_sha256=d["source"]["sha256"])
                for d in self._consistent(incoming)]

    def export_plot(self, path, ids, kind="curves", style=None, params=None, model=None):
        effective = dict(style or {})
        # Axis text cannot silently override a verified calibration unit.
        if kind in _MODES:
            for key in ("xlabel", "ylabel"):
                effective.pop(key, None)
        series = self.series(ids, kind, params, model, verify=True)
        return exporter.export_plot(project._local(path), series, effective)

    def export_table(self, path, ids, kind="statistics", params=None, model=None):
        if kind in ("raw", "curves"):
            from .raw_export import export_raw

            _, frozen = self._snapshot()
            links = {d["id"]: d.get("experiment_id") for d in frozen["datasets"]}
            incoming = _linked(_view(frozen), ids, verify=True)
            for ds in incoming:
                project.archived_bytes(ds)
            return export_raw(project._local(path), incoming, links, frozen["id"],
                              exact="lab52" in frozen)
        if kind in _MODES:
            # Check and join within one revision, release before any disk I/O.
            with self._lock:
                fit = self.current_fit(ids, params, model, verify=True)
                records = calibration_report.records(self.project, fit)
        elif kind in ("statistics", "stats", "results"):
            records = [dict({k: v for k, v in r.items() if k not in ("x", "y", "raw_y")},
                            export_status="当前分析") for r in self.current_rows(ids, params, verify=True)]
            if "lab52" in self.project:
                for row in records:
                    row["identity_utf8_json"]=calibration_report.exact_identities({**row,
                        "batch_id":row.get("batch"),"replicate_id":row["dependency"]["conditions"].get("replicate_id")})
        else:
            raise ValueError("未知导出内容，请明确选择原始数据、分析或标曲。")
        return exporter.export_table(project._local(path), records)

