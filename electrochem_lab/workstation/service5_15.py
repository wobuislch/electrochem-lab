"""5.15 workbench: explicitly recorded evidence review, without changed science."""
from .profile5_15 import SUFFIX, settings_dir
from .service5_14 import Workstation514


class Workstation515(Workstation514):
    suffix = SUFFIX
    format_id = "ElectroChemLab/0.5.15-preview/1"

    def __init__(self, state_dir=None):
        self._durable_followup_review_ids = frozenset()
        super().__init__(state_dir=state_dir or settings_dir())

    def _make_project(self, name, purpose, plan):
        p = super()._make_project(name, purpose, plan)
        p["extra515"] = {"followup_reviews": []}
        return p

    def _validate(self, data):
        super()._validate(data)
        from .followup_review515 import validate_followup_reviews
        validate_followup_reviews(data)
        return data

    def _set_durable_followup_reviews(self, project=None):
        rows = () if project is None else project["extra515"]["followup_reviews"]
        self._durable_followup_review_ids = frozenset((r["id"], r["digest"]) for r in rows)

    def _switch(self, data, path, dirty):
        super()._switch(data, path, dirty)
        self._set_durable_followup_reviews(data if path is not None and not dirty else None)

    def _settle_drafts(self):
        self._set_durable_followup_reviews(self.project)
        super()._settle_drafts()

    def save(self, path=None):
        if path is None and self.path is None:
            raise ValueError("请把研究复核工程另存为 .ecl5_15；不会修改原项目。")
        return super().save(path)

    def open_legacy_copy(self, path):
        from .lab_trace import _ordinary

        path = _ordinary(path)
        if path.suffix.lower() != ".ecl5_13":
            raise ValueError("只从明确选择的 5.13 或 5.14 的 .ecl5_13 工程建立副本。")
        with self._lock:
            epoch = self.generation
        previous = Workstation514(state_dir=self.state_dir / "readonly-514-reader")
        try:
            data = previous._read_checked(path, False)
        finally:
            previous.release_drafts()
        if "extra515" in data:
            raise ValueError("原工程含未知的 5.15 复核关系；没有猜测或覆盖。")
        data._origin = data._draft = None
        data["workstation_format"] = self.format_id
        data["extra515"] = {"followup_reviews": []}
        self._validate(data)
        with self._lock:
            self._confirm(epoch)
            self._switch(data, None, True)
            self._draft_source = str(path)
            self._change("从旧工程建立独立 5.15 副本，不推定旧研究复核", source_name=path.name)
        return data

    def followup_review_plans(self):
        """Names are hints only; each row preserves the exact stable plan ID."""
        with self._lock:
            project = self.project
            started = {r["plan_id"] for r in project["extra56"]["continuations"]}
            names = project["lab52"]["plans"]
            return tuple(dict(id=r["plan_id"],
                              name=str(names[r["plan_id"]].get("name") or "未命名计划"),
                              started=r["plan_id"] in started)
                         for r in project["extra55"]["plan_drafts"] if r["plan_id"] in names)

    def followup_review_context(self, plan_id):
        from .followup_review515 import followup_review_context
        return followup_review_context(self, plan_id)

    def read_followup_result(self, plan_id, entry_id):
        from .followup_review515 import read_followup_result
        return read_followup_result(self, plan_id, entry_id)

    def read_followup_review(self, plan_id, review_id):
        from .followup_review515 import read_followup_review
        return read_followup_review(self, plan_id, review_id)

    def preview_followup_review(self, plan_id, entry_id, **values):
        from .followup_review515 import preview_followup_review
        return preview_followup_review(self, plan_id, entry_id, **values)

    def commit_followup_review(self, proposal):
        from .followup_review515 import commit_followup_review
        return commit_followup_review(self, proposal)
