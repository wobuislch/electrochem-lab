"""5.13: exact, revisioned comparison figures in an independent project copy."""
from .profile5_13 import SUFFIX, settings_dir
from .service5_12 import Workstation512


class Workstation513(Workstation512):
    suffix = SUFFIX
    format_id = "ElectroChemLab/0.5.13-preview/1"

    def __init__(self, state_dir=None):
        self._durable_comparison_ids = frozenset()
        self._durable_figure_draft_ids = frozenset()
        self._durable_figure_export_ids = frozenset()
        super().__init__(state_dir=state_dir or settings_dir())

    def _make_project(self, name, purpose, plan):
        project = super()._make_project(name, purpose, plan)
        project["extra513"] = {"figure_drafts": [], "figure_exports": []}
        return project

    def _validate(self, data):
        super()._validate(data)
        from .comparison_figure_drafts513 import validate_figure_drafts
        from .comparison_figure_output513 import validate_figure_exports
        validate_figure_drafts(data)
        validate_figure_exports(data)
        return data

    def _set_durable_figures(self, project=None):
        if project is None:
            self._durable_comparison_ids = frozenset()
            self._durable_figure_draft_ids = frozenset()
            self._durable_figure_export_ids = frozenset()
            return
        self._durable_comparison_ids = frozenset(
            (row["entry_id"], row["digest"]) for row in project.get("extra53", {}).get("comparisons", []))
        self._durable_figure_draft_ids = frozenset(
            (row["id"], row["digest"]) for row in project.get("extra513", {}).get("figure_drafts", []))
        self._durable_figure_export_ids = frozenset(
            (row["id"], row["digest"]) for row in project.get("extra513", {}).get("figure_exports", []))

    def _switch(self, data, path, dirty):
        super()._switch(data, path, dirty)
        self._set_durable_figures(data if path is not None and not dirty else None)

    def _settle_drafts(self):
        self._set_durable_figures(self.project)
        super()._settle_drafts()

    def save(self, path=None):
        if path is None and self.path is None:
            raise ValueError("请先将工程或恢复副本另存为 .ecl5_13。")
        return super().save(path)

    def open_legacy_copy(self, path):
        from .lab_trace import _ordinary
        path = _ordinary(path)
        if path.suffix.lower() != ".ecl5_12":
            raise ValueError("5.13 只从明确选择的 .ecl5_12 工程建立副本，较早项目请使用原版入口。")
        with self._lock:
            epoch = self.generation
        original = Workstation512(state_dir=self.state_dir / "readonly-512-reader")
        try:
            data = original._read_checked(path, False)
        finally:
            original.release_drafts()
        if "extra513" in data:
            raise ValueError("源工程包含未知的 5.13 图稿关系，没有猜测或覆盖。")
        data._origin = data._draft = None
        data["workstation_format"] = self.format_id
        data["extra513"] = {"figure_drafts": [], "figure_exports": []}
        self._validate(data)
        with self._lock:
            self._confirm(epoch)
            self._switch(data, None, True)
            self._draft_source = str(path)
            self._change("从旧工程建立独立 5.13 副本，不推定旧图稿", source_name=path.name)
        return data

    def list_figure_sources(self):
        from .comparison_figure_drafts513 import list_figure_sources
        return list_figure_sources(self)

    def list_figure_drafts(self):
        from .comparison_figure_drafts513 import list_figure_drafts
        return list_figure_drafts(self)

    def read_figure_source(self, entry_id):
        from .comparison_figure_drafts513 import read_figure_source
        return read_figure_source(self, entry_id)

    def save_figure_draft(self, entry_id, style, *, reuse_from=None, expected_generation=None):
        from .comparison_figure_drafts513 import save_figure_draft
        return save_figure_draft(self, entry_id, style, reuse_from=reuse_from, expected_generation=expected_generation)

    def render_figure_preview(self, entry_id, style, *, draft_id=None, render_on_ui=None):
        from .comparison_figure_drafts513 import normalize_figure_style, validated_figure_draft
        from .comparison_figure_output513 import render_figure_draft
        with self._lock:
            epoch = self.generation
            source = self.read_figure_source(entry_id)
            entry, status = source["entry"], source["status"]
            skin = normalize_figure_style(style)
            current = bool(status.get("current") and status.get("publishable"))
            draft = None
            if draft_id is not None:
                draft, pinned = validated_figure_draft(self, draft_id)
                if (pinned["entry_id"], pinned["digest"]) != (entry["entry_id"], entry["digest"]):
                    raise ValueError("图稿的准确来源不是当前选中的条目。")
                if not current and draft["style"] != skin:
                    raise ValueError("历史图稿仅可按原版式回看。")
        # Render only the detached values on the application GUI thread when requested.
        def paint():
            return render_figure_draft(entry, skin, status=status, history=not current, draft=draft)
        data = render_on_ui(paint) if render_on_ui is not None else paint()
        with self._lock:
            self._confirm(epoch)
        return {"png": data, "status": status, "entry_id": entry_id,
                "entry_digest": entry["digest"], "draft_id": draft_id}

    def prepare_figure_svg(self, draft_id):
        from .comparison_figure_output513 import prepare_figure_svg
        return prepare_figure_svg(self, draft_id)

    def write_figure_svg(self, token, target, *, render_on_ui=None):
        from .comparison_figure_output513 import write_figure_svg
        return write_figure_svg(self, token, target, render_on_ui=render_on_ui)

    def figure_exports_for(self, draft_id):
        from .comparison_figure_output513 import figure_exports_for
        return figure_exports_for(self, draft_id)
