"""Additive version boundary. An existing notebook is never upgraded in place."""
from __future__ import annotations

from ..desktop import project
from .journal53 import append_entry, validate_history
from .matrix_adapter53 import MatrixLabRecords, validate_matrix
from .profile53 import SUFFIX, settings_dir
from .service52 import Workstation52


def _empty():
    return {"matrix": {}, "comparisons": []}


class Workstation53(Workstation52):
    suffix = SUFFIX
    format_id = "ElectroChemLab/0.5.3-preview/1"

    def __init__(self, state_dir=None):
        super().__init__(state_dir=state_dir or settings_dir())
        self.lab = MatrixLabRecords(self)

    def _make_project(self, name, purpose, plan):
        data = super()._make_project(name, purpose, plan)
        data["extra53"] = _empty()
        return data

    def _validate(self, data):
        super()._validate(data)
        extra = data.get("extra53")
        if not isinstance(extra, dict) or extra.keys() != _empty().keys():
            raise ValueError("5.3 的矩阵或比较记录缺失，不能作为新工程打开。")
        validate_matrix(data)
        validate_history(data["id"], extra["comparisons"])
        return data

    def save(self, path=None):
        if path is None and self.path is None:
            raise ValueError("新工程或恢复副本须先另存为 .ecl53。")
        return super().save(path)

    def open_legacy_copy(self, path):
        path = project._local(path)
        if path.suffix.lower() != ".ecl52" or path.is_symlink() or not path.is_file():
            raise ValueError("仅支持从选定的 .ecl52 工程创建新副本。")
        with self._lock:
            epoch = self.generation
        data = Workstation52(state_dir=self.state_dir)._read_checked(path, False)
        if "extra53" in data:
            raise ValueError("源文件已含新版扩展，拒绝覆盖。")
        data._origin = data._draft = None
        data.update(workstation_format=self.format_id, extra53=_empty())
        self._validate(data)
        with self._lock:
            self._confirm(epoch)
            self._switch(data, None, True)
            self._draft_source = str(path)
            self._change("从 5.2 创建副本", source_name=path.name, previous_version="0.5.2")
        return data

    def save_comparison(self, snapshot, notes):
        from .compare_adapter53 import CompareSource
        with self._lock:
            extra = self.project["extra53"]
            updated = append_entry(CompareSource(self), extra["comparisons"], snapshot, notes)
            extra["comparisons"] = updated
            self._change("追加实验比较", comparison_entry_id=updated[-1]["entry_id"],
                         comparison_id=snapshot["id"])
            return updated[-1]["entry_id"]
