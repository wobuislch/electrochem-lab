"""5.17 explicit verified attachment carry, no change to scientific operations."""
from .profile5_17 import SUFFIX, settings_dir
from .service5_16 import Workstation516


class Workstation517(Workstation516):
    suffix = SUFFIX
    format_id = "ElectroChemLab/0.5.17-preview/1"

    def __init__(self, state_dir=None):
        self._durable_attachment_archives = frozenset()
        self._durable_attachment_targets = frozenset()
        super().__init__(state_dir=state_dir or settings_dir())

    def _make_project(self, name, purpose, plan):
        data = super()._make_project(name, purpose, plan)
        data["extra517"] = {"attachment_archives": {}}
        return data

    def _validate(self, data):
        super()._validate(data)
        from .attachment_archive517 import validate_attachment_archives
        validate_attachment_archives(data)
        return data

    def _attachment_archive_durability(self, data=None):
        rows = {} if data is None else data["extra517"]["attachment_archives"]
        self._durable_attachment_archives = frozenset((r["id"], r["digest"]) for r in rows.values())
        self._durable_attachment_targets = frozenset(rows)

    def _switch(self, data, path, dirty):
        super()._switch(data, path, dirty)
        self._attachment_archive_durability(data if path is not None and not dirty else None)

    def _settle_drafts(self):
        self._attachment_archive_durability(self.project)
        super()._settle_drafts()

    def save(self, path=None):
        if path is None and self.path is None:
            raise ValueError("请先另存 .ecl5_17；不会替换原工程。")
        return super().save(path)

    def open_legacy_copy(self, path):
        from .lab_trace import _ordinary
        target = _ordinary(path)
        if target.suffix.lower() != ".ecl5_15":
            raise ValueError("请选择一份已有的 5.15 或 5.16 .ecl5_15 工程。")
        with self._lock:
            epoch = self.generation
        previous = Workstation516(state_dir=self.state_dir / "readonly-516-reader")
        try:
            data = previous._read_checked(target, False)
        finally:
            previous.release_drafts()
        if "extra517" in data:
            raise ValueError("旧工程含不明内档关系，不能推定其来源。")
        data._origin = data._draft = None
        data["workstation_format"] = self.format_id
        data["extra517"] = {"attachment_archives": {}}
        self._validate(data)
        with self._lock:
            self._confirm(epoch)
            self._switch(data, None, True)
            self._draft_source = str(target)
            self._change("从旧工程建立附件随工程预览副本", previous_format=".ecl5_15")

    def attachment_archive_state(self, aid):
        from .attachment_archive517 import attachment_archive_state
        return attachment_archive_state(self, aid)

    def prepare_attachment_archive(self, aid, source_path):
        from .attachment_archive517 import prepare_attachment_archive
        return prepare_attachment_archive(self, aid, source_path)

    def confirm_attachment_archive(self, token):
        from .attachment_archive517 import confirm_attachment_archive
        return confirm_attachment_archive(self, token)

    def prepare_attachment_recovery(self, aid):
        from .attachment_archive517 import prepare_attachment_recovery
        return prepare_attachment_recovery(self, aid)

    def write_attachment_copy(self, token, path):
        from .attachment_copy517 import write_attachment_copy
        return write_attachment_copy(self, token, path)

    def preview_attachment_archive_removal(self, aid):
        from .attachment_archive517 import preview_attachment_archive_removal
        return preview_attachment_archive_removal(self, aid)

    def confirm_attachment_archive_removal(self, token):
        from .attachment_archive517 import confirm_attachment_archive_removal
        return confirm_attachment_archive_removal(self, token)
