"""Guard one linked curve's correction while preserving its evidence history."""
from copy import deepcopy

from .lab_records import _REPEAT_KEYS
from .profile58 import SUFFIX, settings_dir
from .service52 import Workstation52
from .service53 import Workstation53, _empty
from .service531 import Workstation531, _empty531
from .service54 import Workstation54, _empty54
from .service55 import Workstation55, _empty55
from .service56 import ContinuationLab56, Workstation56, _empty56
from .service57 import Workstation57


_IDENTITY_LABELS = frozenset(("sample_id", "electrode_id", "batch_id", "acquisition_id", *_REPEAT_KEYS.values()))


def _empty58():
    return {"identity_rebinds": [], "label_origins": {}}


def _dataset(p, did):
    return next((d for d in p["datasets"] if d["id"] == did), None)


def _extra_history(p):
    return p["extra58"]["identity_rebinds"]


def _guarded(service, ds):
    if not ds:
        return False
    link = service.project["lab52"]["dataset_links"].get(ds["id"]) or {}
    return bool(link.get("acquisition_id") and service.is_execution_review(ds.get("experiment_id")))


def _contextual_fill(before, ds):
    return {key: ds["metadata"][key] for key in _IDENTITY_LABELS
            if before.get(key) in (None, "") and ds["metadata"].get(key) not in (None, "")}


class IdentityLab58(ContinuationLab56):
    def link_dataset(self, dataset_id, acquisition_id, **fields):
        with self.service._lock:
            p = self.project
            ds = _dataset(p, dataset_id)
            old = p["lab52"]["dataset_links"].get(dataset_id) or {}
            if _guarded(self.service, ds):
                if acquisition_id != old.get("acquisition_id") or fields:
                    raise ValueError("已有正式采集关联。请到本执行交接使用「更正所选曲线关联」，先查看影响。")
                return dataset_id
            before = dict(ds["metadata"]) if ds else {}
            previous = super().link_dataset(dataset_id, acquisition_id, **fields)
            if ds and acquisition_id and self.service.is_execution_review(ds.get("experiment_id")):
                origins = _contextual_fill(before, ds)
                if origins:
                    p["extra58"]["label_origins"][dataset_id] = origins
            return previous


class Workstation58(Workstation57):
    suffix = SUFFIX
    format_id = "ElectroChemLab/0.5.8-preview/1"
    comparison_display_independent = True

    def __init__(self, state_dir=None):
        super().__init__(state_dir=state_dir or settings_dir())
        self.lab = IdentityLab58(self)

    def _make_project(self, name, purpose, plan):
        p = super()._make_project(name, purpose, plan)
        p["extra58"] = _empty58()
        return p

    def _validate(self, data):
        super()._validate(data)
        from .identity_rebind58 import validate_identity_rebinds
        e = data.get("extra58")
        if (not isinstance(e, dict) or e.keys() != _empty58().keys()
                or not isinstance(e["identity_rebinds"], list)
                or not isinstance(e["label_origins"], dict)):
            raise ValueError("5.8 关联更正记录不完整。")
        validate_identity_rebinds(data)
        return data

    def save(self, path=None):
        if path is None and self.path is None:
            raise ValueError("请先将工程或恢复副本另存为 .ecl58。")
        return super().save(path)

    def associate(self, did, eid, **metadata):
        with self._lock:
            ds = _dataset(self.project, did)
            if _guarded(self, ds):
                if eid != ds.get("experiment_id"):
                    raise ValueError("不能在数据页将已确认的后续实验曲线移动到另一次执行。")
                effective = self.metadata(did)
                if any(k in metadata and metadata[k] != effective.get(k) for k in _IDENTITY_LABELS):
                    raise ValueError("采集关联和身份标签须在本执行交接中预览更正。")
            return super().associate(did, eid, **metadata)

    def _stage_import_link(self, pending, contexts):
        before = {d["id"]: dict(d["metadata"]) for d in pending}
        links = super()._stage_import_link(pending, contexts)
        origins = {}
        for d in pending:
            if (links.get(d["id"], {}).get("acquisition_id")
                    and self.is_execution_review(d.get("experiment_id"))):
                inferred = _contextual_fill(before[d["id"]], d)
                if inferred:
                    origins[d["id"]] = inferred
        return links, origins

    def _publish_import_link(self, staged):
        links, origins = staged
        super()._publish_import_link(links)
        self.project["extra58"]["label_origins"].update(origins)

    def _current_proof(self, data, run_id, ids=None):
        from .identity_impact58 import identity_review_needed
        if run_id and identity_review_needed(data, run_id, ids):
            raise ValueError("此结果关联的曲线身份已更正。旧结果仅供回查；请明确重新分析。")
        return super()._current_proof(data, run_id, ids)


    def identity_rebind_candidates(self, experiment_id, dataset_id):
        from .identity_rebind58 import identity_rebind_candidates
        with self._lock:
            return deepcopy(identity_rebind_candidates(self, experiment_id, dataset_id))

    def preview_identity_rebind(self, experiment_id, dataset_id, new_acquisition_id, *, reason, actor):
        from .identity_rebind58 import preview_identity_rebind
        with self._lock:
            return deepcopy(preview_identity_rebind(
                self, experiment_id, dataset_id, new_acquisition_id, reason=reason, actor=actor))

    def commit_identity_rebind(self, proposal):
        from .identity_rebind58 import commit_identity_rebind
        with self._lock:
            return deepcopy(commit_identity_rebind(self, proposal))

    def identity_rebind_history(self, experiment_id, dataset_id=None):
        with self._lock:
            if not self.is_execution_review(experiment_id):
                raise ValueError("请选择同一项目的准确后续执行。")
            return deepcopy([row for row in _extra_history(self.project)
                             if row["experiment_id"] == experiment_id
                             and (dataset_id is None or row["dataset_id"] == dataset_id)])

    def open_legacy_copy(self, path):
        from .lab_trace import _ordinary

        path = _ordinary(path)
        suffix = path.suffix.lower()
        keys = ("extra53", "extra531", "extra54", "extra55", "extra56", "extra58")
        readers = {
            ".ecl57": (Workstation57, 5), ".ecl56": (Workstation56, 5),
            ".ecl55": (Workstation55, 4), ".ecl54": (Workstation54, 3),
            ".ecl531": (Workstation531, 2), ".ecl53": (Workstation53, 1), ".ecl52": (Workstation52, 0),
        }
        if suffix not in readers:
            raise ValueError("只支持从明确选择的 5.2–5.7 工程建立独立 5.8 副本。")
        typ, num = readers[suffix]
        with self._lock:
            epoch = self.generation
        reader = typ(state_dir=self.state_dir)
        try:
            p = reader._read_checked(path, False)
        finally:
            reader.release_drafts()
        if any(k in p for k in keys[num:]):
            raise ValueError("旧工程含不属于该版本的记录；未创建副本。")
        p._origin = p._draft = None
        p["workstation_format"] = self.format_id
        for k, init in zip(keys, (_empty, _empty531, _empty54, _empty55, _empty56, _empty58), strict=True):
            p.setdefault(k, init())
        self._validate(p)
        with self._lock:
            self._confirm(epoch)
            self._switch(p, None, True)
            self._draft_source = str(path)
            self._change("从旧工程创建独立 5.8 副本", source_name=path.name, previous_suffix=suffix)
        return p
