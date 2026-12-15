"""Additive local research notes and a plan-only next round."""
from copy import deepcopy

from .matrix_adapter53 import MatrixLabRecords
from .profile55 import SUFFIX, settings_dir
from .service54 import Workstation54, _empty54
from .service531 import Workstation531, _empty531
from .service53 import Workstation53, _empty
from .service52 import Workstation52


def _empty55():
    return {"research_notes": [], "research_task_events": [], "plan_drafts": []}


class DraftLabRecords55(MatrixLabRecords):
    def start(self, plan_id, values=None):
        """Only an explicit start creates a C execution, without prefilled actual values."""
        with self.service._lock:
            if not any(r["plan_id"] == plan_id for r in self.project["extra55"]["plan_drafts"]):
                return super().start(plan_id, values)
            plan = self.get("plan", plan_id)
            if plan.get("status") == "已取消":
                raise ValueError("该后续计划已取消，未开始实验。")
            if values and values.get("plan_id", plan_id) != plan_id:
                raise ValueError("计划不一致，未开始实验。")
            intent = {k: plan[k] for k in ("name", "purpose") if k in plan}
            return self._save("record", {"status":"进行中", **intent, **(values or {}),
                                         "plan_id":plan_id}, None)


class Workstation55(Workstation54):
    suffix = SUFFIX
    format_id = "ElectroChemLab/0.5.5-preview/1"

    def __init__(self, state_dir=None):
        super().__init__(state_dir=state_dir or settings_dir())
        self.lab = DraftLabRecords55(self)

    def _make_project(self, name, purpose, plan):
        p = super()._make_project(name, purpose, plan)
        p["extra55"] = _empty55()
        return p

    def _validate(self, data):
        super()._validate(data)
        from .research_notes55 import validate_research_notes
        from .plan_draft55 import validate_plan_drafts
        ext = data.get("extra55")
        if not isinstance(ext, dict) or set(ext) != set(_empty55()) or any(
                not isinstance(val, list) for val in ext.values()):
            raise ValueError("5.5 研究记录或后续计划来源结构不完整。")
        validate_research_notes(data)
        validate_plan_drafts(data)
        return data

    def save(self, path=None):
        if path is None and self.path is None:
            raise ValueError("请把新工程或恢复副本另存为 .ecl55。")
        return super().save(path)

    def open_legacy_copy(self, path):
        from .lab_trace import _ordinary
        path = _ordinary(path)
        readers = {".ecl54": (Workstation54, 54), ".ecl531": (Workstation531, 531),
                   ".ecl53": (Workstation53, 53), ".ecl52": (Workstation52, 52)}
        if path.suffix.lower() not in readers:
            raise ValueError("只支持从选定的 .ecl54/.ecl531/.ecl53/.ecl52 建立 5.5 副本。")
        typ, rev = readers[path.suffix.lower()]
        with self._lock:
            epoch = self.generation
        reader = typ(state_dir=self.state_dir)
        try:
            data = reader._read_checked(path, False)
        finally:
            reader.release_drafts()
        if ("extra55" in data or (rev != 54 and "extra54" in data)
                or (rev in (52, 53) and "extra531" in data) or (rev == 52 and "extra53" in data)):
            raise ValueError("旧工程含不属于其版本的记录，没有创建副本。")
        data._origin = data._draft = None
        data["workstation_format"] = self.format_id
        data.setdefault("extra53", _empty())
        data.setdefault("extra531", _empty531())
        data.setdefault("extra54", _empty54())
        data["extra55"] = _empty55()
        self._validate(data)
        with self._lock:
            self._confirm(epoch)
            self._switch(data, None, True)
            self._draft_source = str(path)
            self._change("从旧预览创建 5.5 独立副本", source_name=path.name, previous_suffix=path.suffix.lower())
        return data

    def capture_research_source(self, entry_id, *, verify=False):
        from .source_anchor55 import capture_source
        with self._lock:
            return deepcopy(capture_source(self, entry_id, verify=verify))

    def add_research_note(self, entry_id, *, observation="", hypotheses="", evidence_gaps="",
                          tasks=(), author):
        from .research_notes55 import build_research_note, validate_research_notes
        with self._lock:
            p = self.project
            ext = p["extra55"]
            report = self.capture_research_source(entry_id)
            note = build_research_note(p, report["anchor"], observation=observation, hypotheses=hypotheses,
                                       evidence_gaps=evidence_gaps, tasks=tasks, author=author)
            newer = {**ext, "research_notes":[*ext["research_notes"], note]}
            validate_research_notes({**p, "extra55":newer})
            p["extra55"] = newer
            self._change("人工登记研究观察与待验证项", note_id=note["id"], comparison_entry=entry_id)
            return deepcopy(note)

    def research_comparisons(self):
        with self._lock:
            return deepcopy(self.project["extra53"]["comparisons"])

    def research_notes(self, entry_id=None):
        with self._lock:
            if entry_id is not None and not any(x["entry_id"]==entry_id
                                               for x in self.project["extra53"]["comparisons"]):
                raise ValueError("找不到本项目匹配的已保存比较。")
            return deepcopy([n for n in reversed(self.project["extra55"]["research_notes"])
                             if entry_id is None or n["source_anchor"]["entry_id"]==entry_id])

    def research_task(self, task_id):
        from .research_notes55 import resolve_research_task
        with self._lock:
            return deepcopy(resolve_research_task(self.project, task_id))

    def set_research_task_state(self, task_id, state, expected_revision_id, *, author, reason):
        from .research_notes55 import build_task_event, validate_research_notes
        with self._lock:
            p = self.project
            ext = p["extra55"]
            event = build_task_event(p, task_id, state, expected_revision_id, author=author, reason=reason)
            newer = {**ext, "research_task_events":[*ext["research_task_events"], event]}
            validate_research_notes({**p, "extra55":newer})
            p["extra55"] = newer
            self._change("人工更新研究待办状态", task_id=task_id, state=state)
            return deepcopy(event)

    def preview_plan_draft(self, task_id, **values):
        from .plan_draft55 import preview_plan_draft
        return preview_plan_draft(self, task_id, **values)

    def commit_plan_draft(self, proposal):
        from .plan_draft55 import commit_plan_draft
        with self._lock:
            pid = commit_plan_draft(self, proposal)
            return self.source_for_plan(pid)

    def source_for_plan(self, plan_id):
        from .plan_draft55 import source_for_plan
        with self._lock:
            return deepcopy(source_for_plan(self.project, plan_id))
