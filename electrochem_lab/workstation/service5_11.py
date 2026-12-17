"""Keep an explicitly saved comparison revision and its lineage atomic."""
from .profile5_11 import SUFFIX, settings_dir
from .service52 import Workstation52
from .service53 import Workstation53, _empty
from .service531 import Workstation531, _empty531
from .service54 import Workstation54, _empty54
from .service55 import Workstation55, _empty55
from .service56 import Workstation56, _empty56
from .service57 import Workstation57
from .service58 import Workstation58, _empty58
from .service59 import Workstation59, _empty59
from .service510 import Workstation510


def _empty511():
    return {"comparison_revisions": []}


class Workstation511(Workstation510):
    suffix = SUFFIX
    format_id = "ElectroChemLab/0.5.11-preview/1"

    def __init__(self, state_dir=None):
        super().__init__(state_dir=state_dir or settings_dir())

    def _make_project(self, name, purpose, plan):
        project = super()._make_project(name, purpose, plan)
        project["extra511"] = _empty511()
        return project

    def _validate(self, data):
        super()._validate(data)
        from .comparison_lineage511 import validate_comparison_lineages
        extra = data.get("extra511")
        if not isinstance(extra, dict) or extra.keys() != _empty511().keys():
            raise ValueError("比较来路账本结构不完整。")
        validate_comparison_lineages(data)
        return data

    def save(self, path=None):
        if path is None and self.path is None:
            raise ValueError("请先将工程或恢复副本另存为 .ecl5_11。")
        return super().save(path)

    def save_linked_comparison(self, seed, snapshot, notes):
        from .comparison_lineage_save511 import save_linked_comparison
        return save_linked_comparison(self, seed, snapshot, notes)

    def prepare_sources(self, entry_id, snapshot_digest, side, point_index):
        from .source_copy5_11_3 import prepare_sources
        return prepare_sources(self, entry_id, snapshot_digest, side, point_index)

    def write_source_copy(self, token, target):
        from .source_copy5_11_3 import write_source_copy
        return write_source_copy(self, token, target)

    def comparison_lineage(self, entry_id):
        from .comparison_lineage_save511 import comparison_lineage
        return comparison_lineage(self, entry_id)

    def open_legacy_copy(self, path):
        from .lab_trace import _ordinary

        path = _ordinary(path)
        suffix = path.suffix.lower()
        keys = ("extra53", "extra531", "extra54", "extra55", "extra56", "extra58", "extra59", "extra511")
        readers = {
            ".ecl510": (Workstation510, 7), ".ecl59": (Workstation59, 7), ".ecl58": (Workstation58, 6),
            ".ecl57": (Workstation57, 5), ".ecl56": (Workstation56, 5), ".ecl55": (Workstation55, 4),
            ".ecl54": (Workstation54, 3), ".ecl531": (Workstation531, 2), ".ecl53": (Workstation53, 1),
            ".ecl52": (Workstation52, 0),
        }
        if suffix not in readers:
            raise ValueError("只支持从明确选择的 5.2–5.10 工程建立独立 5.11 副本。")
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
        for k, init in zip(keys, (_empty, _empty531, _empty54, _empty55, _empty56, _empty58, _empty59,
                                 _empty511), strict=True):
            data.setdefault(k, init())
        self._validate(data)
        with self._lock:
            self._confirm(epoch)
            self._switch(data, None, True)
            self._draft_source = str(path)
            self._change("从旧工程创建独立 5.11 副本，未推定旧比较来路", source_name=path.name,
                         previous_suffix=suffix)
        return data
