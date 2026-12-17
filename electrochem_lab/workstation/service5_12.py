"""Independent 5.12 project format; only a formal save establishes durable CSV receipts."""
from .profile5_12 import SUFFIX, settings_dir
from .service5_11 import Workstation511


class Workstation512(Workstation511):
    suffix = SUFFIX
    format_id = "ElectroChemLab/0.5.12-preview/1"

    def __init__(self, state_dir=None):
        self._durable_receipt_ids = frozenset()
        super().__init__(state_dir=state_dir or settings_dir())

    def _make_project(self, name, purpose, plan):
        data = super()._make_project(name, purpose, plan)
        data["extra512"] = {"comparison_csv_receipts": []}
        return data

    def _validate(self, data):
        super()._validate(data)
        from .comparison_export_receipt512 import validate_receipts
        validate_receipts(data)
        return data

    def _switch(self, data, path, dirty):
        super()._switch(data, path, dirty)
        self._durable_receipt_ids = self._receipt_ids(data) if path is not None and not dirty else frozenset()

    def _settle_drafts(self):
        # Base _write invokes this only after a completed non-draft publication,
        # with the edit lock held. No extra lock spans serialization or fsync.
        self._durable_receipt_ids = self._receipt_ids(self.project)
        super()._settle_drafts()

    @staticmethod
    def _receipt_ids(project):
        return frozenset(r["id"] for r in project.get("extra512", {}).get("comparison_csv_receipts", []))

    def save(self, path=None):
        if path is None and self.path is None:
            raise ValueError("请先将工程或恢复副本另存为 .ecl5_12。")
        return super().save(path)

    def prepare_csv_receipt(self, entry_id, snapshot_digest):
        from .comparison_export_receipt512 import prepare_csv_receipt
        return prepare_csv_receipt(self, entry_id, snapshot_digest)

    def write_csv_receipt(self, token, target):
        from .comparison_export_receipt512 import write_csv_receipt
        return write_csv_receipt(self, token, target)

    def comparison_csv_receipts(self, entry_id):
        from .comparison_export_receipt512 import receipts_for
        with self._lock:
            return [{**row, "project_saved": row["id"] in self._durable_receipt_ids}
                    for row in receipts_for(self.project, entry_id)]

    def verify_saved_csv_file(self, entry_id, receipt_id, target, *, cancelled=None):
        from .comparison_csv_check5121 import verify_saved_csv_file
        return verify_saved_csv_file(self, entry_id, receipt_id, target, cancelled=cancelled)

    def comparison_csv_impact(self, impact, *, event_at=None):
        from .comparison_export_impact512 import affected_csv_receipts
        with self._lock:
            return affected_csv_receipts(self.project, impact,
                                         self._durable_receipt_ids, event_at=event_at)

    def open_legacy_copy(self, path):
        from .lab_trace import _ordinary
        path = _ordinary(path)
        if path.suffix.lower() != ".ecl5_11":
            raise ValueError("5.12 只从明确选择的 .ecl5_11 工程创建副本；较早项目请使用原版入口。")
        with self._lock:
            epoch = self.generation
        original = Workstation511(state_dir=self.state_dir)
        try:
            data = original._read_checked(path, False)
        finally:
            original.release_drafts()
        if "extra512" in data:
            raise ValueError("旧版工程不应提前包含比较 CSV 回执，不推断或覆盖。")
        data._origin = data._draft = None
        data["workstation_format"] = self.format_id
        data["extra512"] = {"comparison_csv_receipts": []}
        self._validate(data)
        with self._lock:
            self._confirm(epoch)
            self._switch(data, None, True)
            self._draft_source = str(path)
            self._change("从旧工程创建独立 5.12 副本，不补登记旧导出", source_name=path.name)
        return data
