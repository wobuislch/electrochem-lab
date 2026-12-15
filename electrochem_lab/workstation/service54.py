"""5.4 additive transactional correction, retaining native evidence gates."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
from uuid import uuid4

from ..desktop import project
from .lab_records import record_view
from .profile54 import SUFFIX, settings_dir
from .service531 import Workstation531, _empty531
from .service53 import _empty


def _empty54():
    return {"corrections": [], "reanalysis": []}


def _item_digest(row):
    return sha256(project._dump({k: v for k, v in row.items() if k != "digest"})).hexdigest()


def _run_needs_review(data, run_id, ids=None):
    """Scope changed evidence to each run and (when supplied) selected dataset."""
    if not run_id:
        return False
    lab = data.get("lab52", {})
    run = lab.get("run_links", {}).get(run_id)
    if not run:
        return False
    if ids is not None:
        ids = set(ids)
    extra = data.get("extra531", {})
    now = extra.get("facts", {})
    before = extra.get("run", {}).get(run_id, {})
    for origin in run["inputs"]:
        did = origin["dataset_id"]
        if ids is not None and did not in ids:
            continue
        eid = (origin["record"] or {}).get("id")
        if now.get(eid) != (before.get(did) or {}).get("facts"):
            return True
    return False


class Workstation54(Workstation531):
    """Separate format. A correction appends evidence instead of overwriting history."""
    suffix = SUFFIX
    format_id = "ElectroChemLab/0.5.4-preview/1"

    def __init__(self, state_dir=None):
        super().__init__(state_dir=state_dir or settings_dir())

    def _make_project(self, name, purpose, plan):
        if hasattr(self, "_active_correction"):
            self._active_correction = None
        out = super()._make_project(name, purpose, plan)
        out["extra54"] = _empty54()
        return out

    def _validate(self, data):
        super()._validate(data)
        ext = data.get("extra54")
        if not isinstance(ext, dict) or set(ext) != set(_empty54()) or any(
                not isinstance(ext[k], list) for k in _empty54()):
            raise ValueError("5.4 更正或重算记录结构不完整。")
        from .correction54 import validate_correction_journal
        from .reanalysis54 import validate_reanalysis
        validate_correction_journal(data)
        validate_reanalysis(data)
        return data

    def save(self, path=None):
        if path is None and self.path is None:
            raise ValueError("请把新工程或恢复副本另存为 .ecl54。")
        return super().save(path)

    def open_legacy_copy(self, path):
        """A read-only conversion of authorized previous *copies*, not a repair."""
        from .lab_trace import _ordinary
        from .service52 import Workstation52
        from .service53 import Workstation53
        path = _ordinary(path)
        readers = {".ecl531": Workstation531, ".ecl53": Workstation53, ".ecl52": Workstation52}
        suffix = path.suffix.lower()
        if suffix not in readers:
            raise ValueError("只支持从选定 .ecl531/.ecl53/.ecl52 创建独立副本。")
        with self._lock:
            epoch = self.generation
        reader = readers[suffix](state_dir=self.state_dir)
        try:
            data = reader._read_checked(path, False)
        finally:
            reader.release_drafts()
        if ("extra54" in data or (suffix != ".ecl531" and "extra531" in data)
                or (suffix == ".ecl52" and "extra53" in data)):
            raise ValueError("旧工程已含不属于其版本的记录，未创建副本。")
        data._origin = data._draft = None
        data["workstation_format"] = self.format_id
        data.setdefault("extra53", _empty())
        data.setdefault("extra531", _empty531())
        data["extra54"] = _empty54()
        self._validate(data)
        with self._lock:
            self._confirm(epoch)
            self._switch(data, None, True)
            self._draft_source = str(path)
            self._change("从旧预览创建 5.4 独立副本", source_name=path.name, previous_suffix=suffix)
        return data

    def confirm_conditions(self, record_id, *, mode, values, actor, reason):
        # The 531 route is safe for first evidence only. Replacing it directly
        # would bypass the project-specific impact preview and journal.
        with self._lock:
            if self.project["extra531"]["facts"].get(record_id) is not None:
                raise ValueError("已确认过条件。请先预览影响，再使用「登记更正」。")
            return super().confirm_conditions(record_id, mode=mode, values=values, actor=actor, reason=reason)

    def preview_condition_correction(self, record_id, *, mode, values, actor, reason):
        from .correction54 import preview_correction
        with self._lock:
            return deepcopy(preview_correction(self.project, record_id, mode=mode,
                                               values=values, actor=actor, reason=reason))

    def condition_corrections(self, record_id=None):
        with self._lock:
            if record_id is not None:
                record_view(self.project, record_id)
            return deepcopy([e for e in self.project["extra54"]["corrections"]
                             if record_id is None or e["record_id"] == record_id])

    def commit_condition_correction(self, proposal):
        from .correction54 import validate_preview, validate_correction_journal
        with self._lock:
            p = self.project
            proposal = deepcopy(proposal)
            newer = validate_preview(p, proposal)
            rid = proposal["record_id"]
            before = p["extra531"]["facts"].get(rid)
            if before is None or proposal["previous"] != before:
                raise ValueError("当前依据已发生变化，请重新预览，不重复登记。")
            item = {"id": uuid4().hex, "at": newer["confirmed_utc"], "project_id": p["id"],
                    "record_id": rid, "previous": deepcopy(before), "new": deepcopy(newer),
                    "impact": deepcopy(proposal["impact"])}
            item["digest"] = _item_digest(item)
            ext = {**p["extra54"], "corrections": [*p["extra54"]["corrections"], item]}
            base531 = {**p["extra531"], "facts": {**p["extra531"]["facts"], rid: deepcopy(newer)}}
            staged = {**p, "extra54": ext, "extra531": base531}
            validate_correction_journal(staged)
            p["extra54"] = ext
            p["extra531"] = base531
            self._change("登记已确认条件更正", experiment_id=rid, correction_id=item["id"])
            return deepcopy(item)

    def source_current_evidence(self, snapshot, frozen_source):
        from .reanalysis54 import point_evidence_for_source
        report = point_evidence_for_source(self, snapshot, frozen_source)
        if not isinstance(report, dict):
            raise ValueError("无法读取当前关联的科研依据。")
        if "current_source_found" not in report:
            report = {**report, "current_source_found": isinstance(report.get("current"), dict)}
        return report

    def _current_proof(self, data, run_id, ids=None):
        if _run_needs_review(data, run_id, ids):
            raise ValueError("条件依据已变更。保留过去结果，请使用更正记录选择确切的拟合重新计算。")

    def current_rows(self, ids, params=None, verify=False):
        with self._lock:
            ids = list(ids)
            self._current_proof(self.project, self.project["settings"].get("active_run"), ids)
            return super().current_rows(ids, params=params, verify=verify)

    def current_fit(self, ids, params=None, model=None, verify=False):
        with self._lock:
            ids = list(ids)
            fit = self.project["settings"].get("fit") or {}
            self._current_proof(self.project, fit.get("run_id"), ids)
            return super().current_fit(ids, params=params, model=model, verify=verify)

    def fit(self, ids, model="linear", params=None):
        with self._lock:
            ids = list(ids)
            self._current_proof(self.project, self.project["settings"].get("active_run"), ids)
        return super().fit(ids, model=model, params=params)

    def _freeze_fit(self, data, fit):
        self._current_proof(data, fit.get("run_id"), fit.get("dataset_ids"))
        return super()._freeze_fit(data, fit)

