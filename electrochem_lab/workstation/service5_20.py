"""5.20 has independent local preferences; the scientific project stays .ecl5_17."""
from .profile5_20 import settings_dir
from .service5_19 import Workstation519
from . import resume520


class Workstation520(Workstation519):
    def __init__(self, state_dir=None):
        self._resume_plans_saved = frozenset()
        super().__init__(state_dir=settings_dir() if state_dir is None else state_dir)

    @staticmethod
    def _saved_plans(project):
        if project is None:
            return frozenset()
        return frozenset((r["plan_id"], r["id"], r["digest"])
                         for r in project["extra55"]["plan_drafts"])

    def _switch(self, data, path, dirty):
        super()._switch(data, path, dirty)
        resume520.marker.observe_on_open(self)
        self._resume_plans_saved = self._saved_plans(data if path is not None and not dirty else None)

    def _settle_drafts(self):
        self._resume_plans_saved = self._saved_plans(self.project)
        # Preserve a stale same-path baseline. A plain save never grants permission
        # to replace another window's marker. First save / Save As starts a new slot.
        slot = resume520._slot(self)[1]
        if getattr(self, "_resume_opened_slot", None) != slot:
            resume520.marker.observe_on_open(self)
        super()._settle_drafts()

    pin_resume = resume520.pin
    clear_resume = resume520.clear
    resolve_resume = resume520.resolve
    resume_context = resume520.context
    preview_ac = resume520.preview
    commit_ac = resume520.commit
