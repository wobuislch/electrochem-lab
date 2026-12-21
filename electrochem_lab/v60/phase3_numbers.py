"""Frozen numeric evidence for a single explicitly selected question; no fitting or interpolation."""
from dataclasses import dataclass, fields
from math import isfinite

from .evidence import QuestionEvidence, project_context
from .reader import QuestionReader


@dataclass(frozen=True)
class Numbers:
    entry_id: str
    reason: str = ""
    y_unit: str = ""
    # Each tuple is (original A, selected execution C, stored C minus A).
    measured: tuple = (None, None, None)
    model: tuple = (None, None, None)


@dataclass(frozen=True)
class NumericView(QuestionEvidence):
    numbers: tuple
    review_links: tuple  # (review ID, exact entry ID) validated against the entire binding


def _num(value):
    if type(value) not in (int, float):
        return None
    try:
        return value if isfinite(value) else None
    except OverflowError:
        return None


def _one(rows):
    result = tuple(rows)
    if len(result) != 1:
        raise ValueError("未能唯一匹配冻结身份。")
    return result[0]


def _extract(v, row, payload):
    """Input is the detached result of read_followup_result, never an arbitrary project lookup."""
    entry, binding = payload["entry"], payload["binding"]
    snap = entry["snapshot"]
    expect = dict(project_id=v.project_id, plan_id=v.plan_id, experiment_id=v.execution_id,
                  origin_entry_id=v.origin_entry_id, origin_entry_digest=v.origin_entry_digest,
                  entry_id=row.entry_id, entry_digest=row.entry_digest,
                  snapshot_id=row.snapshot_id, snapshot_digest=row.snapshot_digest)
    if (not all(expect.values()) or any(binding.get(k) != val for k, val in expect.items())
            or (entry["entry_id"], entry["digest"], snap["id"], snap["digest"]) !=
               (row.entry_id, row.entry_digest, row.snapshot_id, row.snapshot_digest)
            or snap["project_id"] != v.project_id or payload.get("project_saved") is not True
            or not row.project_saved or payload["evidence"]["state"] != row.whole_fit_state
            or snap["reference_id"] != v.reference_id or snap["compatible"] is not True):
        raise ValueError("条目、快照、工程或保存状态不一致。")
    if row.whole_fit_state not in ("current", "historical"):
        return Numbers(row.entry_id, "冻结证据状态待核。")
    if (row.target_state == "unknown" or _num(row.selected_target) is None
            or _num(snap.get("target_x")) != row.selected_target
            or not snap.get("x_unit") or snap["x_unit"] != v.concentration_unit):
        return Numbers(row.entry_id, "未确认同一所选目标浓度及其单位。")
    sides = snap["series"]
    if len(sides) != 2:
        raise ValueError("两侧不能唯一识别。")
    a = _one(s for s in sides if s["id"] == v.reference_id)
    c = _one(s for s in sides if s["id"] != v.reference_id)
    y_unit = snap.get("y_unit")
    if not isinstance(y_unit, str) or not y_unit.strip():
        raise ValueError("缺少响应单位。")
    for key, side, experiment in (("a", a, v.reference_experiment_id), ("c", c, v.execution_id)):
        if (side["run_id"] != binding[key+"_run_id"] or side["fit_id"] != binding[key+"_fit_id"]
                or side["x_unit"] != v.concentration_unit or side["y_unit"] != y_unit
                or {s["experiment_id"] for s in side["sources"]} != {experiment}):
            raise ValueError("A/C 拟合、实验或冻结单位不一致。")
    delta = _one(d for d in snap["deltas"] if d.get("id") == c["id"])
    target = row.selected_target

    def series(metric):
        values = []
        for side in (a, c):
            value = _num(side.get(metric))
            if metric == "observed":
                matches = [p for p in side["points"] if _num(p.get("x")) == target]
                if len(matches) != 1 or _num(matches[0].get("y")) != value:
                    value = None
            values.append(value)
        d = _num(delta.get(metric))
        # Check the recorded direction/value, but never supply a missing delta by subtraction.
        if (None in values or d is None or d != values[1] - values[0]
                or (metric == "observed" and row.common_observed is not True)):
            d = None
        return (*values, d)

    return Numbers(row.entry_id, y_unit=y_unit, measured=series("observed"), model=series("predicted"))


class NumericQuestionReader(QuestionReader):
    def read(self, project_id, plan_id):
        if not project_id or not plan_id:
            raise ValueError("请选择明确的工程和研究问题。")
        with self.source._lock:
            ctx = self.source.resume_context(plan_id)
            if ctx["project_id"] != project_id or ctx["plan_id"] != plan_id:
                raise ValueError("工程或计划身份已变化，请重新选择。")
            view = project_context(ctx)
            frames, bindings = [], {}
            for row in view.comparisons:
                if not row.project_saved:
                    frames.append(Numbers(row.entry_id, "尚未正式保存，不列为已保存的数值依据。"))
                    continue
                try:
                    payload = self.source.read_followup_result(plan_id, row.entry_id)
                    frame = _extract(view, row, payload)
                    bindings[row.entry_id] = payload["binding"]
                except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError):
                    frame = Numbers(row.entry_id, "无法核实此条目的冻结数值或单位。")
                frames.append(frame)
            # Never use a human judgement's text, list order or response values to resolve the entry.
            links = tuple((r["id"], r["binding"]["entry_id"]) for r in ctx["reviews"]
                          if isinstance(r.get("binding"), dict) and
                          bindings.get(r["binding"].get("entry_id")) == r["binding"])
            return NumericView(**{f.name: getattr(view, f.name) for f in fields(view)},
                               numbers=tuple(frames), review_links=links)
