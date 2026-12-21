"""A narrow read boundary; commands and UI state never enter the evidence projection."""
from dataclasses import dataclass
from typing import Protocol
from .evidence import project_context

class ResearchSource(Protocol):
    def followup_review_plans(self): ...
    def resume_context(self, plan_id): ...

@dataclass(frozen=True)
class Choice:
    id: str
    name: str
    has_execution: bool

class QuestionReader:
    def __init__(self, source: ResearchSource):
        self.source = source

    def choices(self):
        """The lightweight list performs no evidence/history queries."""
        rows = tuple(Choice(r["id"], r["name"], r["started"])
                     for r in self.source.followup_review_plans())
        ids = [r.id for r in rows]
        if not all(isinstance(i, str) and i.strip() for i in ids) or len(set(ids)) != len(ids):
            raise ValueError("研究问题缺少唯一计划身份；未选取任何记录。")
        return rows

    def read(self, project_id, plan_id):
        """Exactly one lookup; never fall back to the first or last matching display name."""
        if not project_id or not plan_id:
            raise ValueError("请明确选择工程和研究问题。")
        ctx = self.source.resume_context(plan_id)
        if ctx["project_id"] != project_id or ctx["plan_id"] != plan_id:
            raise ValueError("工程或计划身份已变化，请重新选择。")
        return project_context(ctx)

