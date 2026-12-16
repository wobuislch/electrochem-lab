"""Read-only comparison preparation after one documented correction and rerun."""
from copy import deepcopy

from .profile510 import SUFFIX, settings_dir
from .service52 import Workstation52
from .service53 import Workstation53, _empty
from .service531 import Workstation531, _empty531
from .service54 import Workstation54, _empty54
from .service55 import Workstation55, _empty55
from .service56 import Workstation56, _empty56
from .service57 import Workstation57
from .service58 import Workstation58, _empty58
from .service59 import Workstation59, _empty59


class Workstation510(Workstation59):
    suffix = SUFFIX
    format_id = "ElectroChemLab/0.5.10-preview/1"

    def __init__(self, state_dir=None):
        super().__init__(state_dir=state_dir or settings_dir())

    def save(self, path=None):
        if path is None and self.path is None:
            raise ValueError("请先将工程或恢复副本另存为 .ecl510。")
        return super().save(path)

    def comparison_revision_candidates(self, reanalysis_id):
        from .compare_revision510 import comparison_revision_candidates
        with self._lock:
            return deepcopy(comparison_revision_candidates(self, reanalysis_id))

    def preview_comparison_revision(self, reanalysis_id, old_entry_id):
        from .compare_revision510 import preview_comparison_revision
        with self._lock:
            return deepcopy(preview_comparison_revision(self, reanalysis_id, old_entry_id))

    def resolve_comparison_revision(self, proposal):
        from .compare_revision510 import resolve_comparison_revision
        with self._lock:
            return deepcopy(resolve_comparison_revision(self, proposal))

    def recheck_comparison_revision_seed(self, seed):
        from .compare_revision510 import recheck_comparison_revision_seed
        with self._lock:
            return deepcopy(recheck_comparison_revision_seed(self, seed))

    def open_legacy_copy(self, path):
        from .lab_trace import _ordinary

        path = _ordinary(path)
        suffix = path.suffix.lower()
        keys = ("extra53", "extra531", "extra54", "extra55", "extra56", "extra58", "extra59")
        readers = {
            ".ecl59": (Workstation59, 7), ".ecl58": (Workstation58, 6), ".ecl57": (Workstation57, 5),
            ".ecl56": (Workstation56, 5), ".ecl55": (Workstation55, 4), ".ecl54": (Workstation54, 3),
            ".ecl531": (Workstation531, 2), ".ecl53": (Workstation53, 1), ".ecl52": (Workstation52, 0),
        }
        if suffix not in readers:
            raise ValueError("只支持从明确选择的 5.2–5.9 工程建立独立 5.10 副本。")
        reader_type, count = readers[suffix]
        with self._lock:
            epoch = self.generation
        reader = reader_type(state_dir=self.state_dir)
        try:
            data = reader._read_checked(path, False)
        finally:
            reader.release_drafts()
        if any(k in data for k in keys[count:]) or "extra510" in data:
            raise ValueError("所选旧工程含不属于该版本的结构，没有创建新副本。")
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
            self._change("从旧工程创建独立 5.10 副本", source_name=path.name, previous_suffix=suffix)
        return data
