"""Apply only explicitly requested identity-correction recomputations."""
from copy import deepcopy

from .profile59 import SUFFIX, settings_dir
from .service52 import Workstation52
from .service53 import Workstation53, _empty
from .service531 import Workstation531, _empty531
from .service54 import Workstation54, _empty54
from .service55 import Workstation55, _empty55
from .service56 import Workstation56, _empty56
from .service57 import Workstation57
from .service58 import Workstation58, _empty58


def _empty59():
    return {"identity_reanalysis": []}


class Workstation59(Workstation58):
    suffix = SUFFIX
    format_id = "ElectroChemLab/0.5.9-preview/1"

    def __init__(self, state_dir=None):
        super().__init__(state_dir=state_dir or settings_dir())

    def _make_project(self, name, purpose, plan):
        project = super()._make_project(name, purpose, plan)
        project["extra59"] = _empty59()
        return project

    def _validate(self, data):
        super()._validate(data)
        from .identity_reanalysis59 import validate_identity_reanalyses
        extra = data.get("extra59")
        if (not isinstance(extra, dict) or extra.keys() != _empty59().keys()
                or not isinstance(extra["identity_reanalysis"], list)):
            raise ValueError("曲线关联更正后的重算登记不完整。")
        validate_identity_reanalyses(data)
        return data

    def save(self, path=None):
        if path is None and self.path is None:
            raise ValueError("请先将工程或恢复副本另存为 .ecl59。")
        return super().save(path)

    def identity_reanalysis_candidates(self, correction_id):
        from .identity_reanalysis59 import identity_reanalysis_candidates
        with self._lock:
            return deepcopy(identity_reanalysis_candidates(self, correction_id))

    def preview_identity_reanalysis(self, correction_id, run_id, fit_id):
        from .identity_reanalysis59 import preview_identity_reanalysis
        with self._lock:
            return deepcopy(preview_identity_reanalysis(self, correction_id, run_id, fit_id))

    def apply_identity_reanalysis(self, proposal, *, on_progress=None, should_cancel=None):
        from .identity_reanalysis59 import apply_identity_reanalysis
        return apply_identity_reanalysis(self, proposal, on_progress=on_progress, should_cancel=should_cancel)

    def identity_reanalysis_history(self, correction_id=None):
        with self._lock:
            if correction_id is not None and not any(
                    c["id"] == correction_id and c["project_id"] == self.project["id"]
                    for c in self.project["extra58"]["identity_rebinds"]):
                raise ValueError("当前工程没有这一确切更正。")
            return deepcopy([r for r in self.project["extra59"]["identity_reanalysis"]
                             if correction_id is None or r["correction_id"] == correction_id])

    def open_legacy_copy(self, path):
        from .lab_trace import _ordinary

        path = _ordinary(path)
        suffix = path.suffix.lower()
        keys = ("extra53", "extra531", "extra54", "extra55", "extra56", "extra58", "extra59")
        readers = {
            ".ecl58": (Workstation58, 6), ".ecl57": (Workstation57, 5), ".ecl56": (Workstation56, 5),
            ".ecl55": (Workstation55, 4), ".ecl54": (Workstation54, 3), ".ecl531": (Workstation531, 2),
            ".ecl53": (Workstation53, 1), ".ecl52": (Workstation52, 0),
        }
        if suffix not in readers:
            raise ValueError("只支持从明确选择的 5.2–5.8 工程建立独立 5.9 副本。")
        reader_type, count = readers[suffix]
        with self._lock:
            epoch = self.generation
        reader = reader_type(state_dir=self.state_dir)
        try:
            data = reader._read_checked(path, False)
        finally:
            reader.release_drafts()
        if any(k in data for k in keys[count:]):
            raise ValueError("所选旧工程含不属于该版本的记录，没有创建新副本。")
        data._origin = data._draft = None
        data["workstation_format"] = self.format_id
        for k, init in zip(keys, (_empty, _empty531, _empty54, _empty55, _empty56, _empty58, _empty59),
                           strict=True):
            data.setdefault(k, init())
        self._validate(data)
        with self._lock:
            self._confirm(epoch)
            self._switch(data, None, True)
            self._draft_source = str(path)
            self._change("从旧工程创建独立 5.9 副本", source_name=path.name, previous_suffix=suffix)
        return data
