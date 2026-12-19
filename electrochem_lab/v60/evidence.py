"""Immutable, read-only projection of a freshly resolved 5.20.1 research question.

The adapter supplies resume520.context(service, exact_plan_id), not deserialized
project JSON. The existing service owns identity binding, freshness, comparison,
and scientific review gates. This module cannot authorize any operation.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class ComparisonEvidence:
    entry_id: str
    entry_digest: str
    snapshot_id: str
    snapshot_digest: str
    project_saved: bool
    whole_fit_state: str  # current | historical | unknown | pending_save
    target_state: str  # measured | not_met | not_specified | unknown, at snapshot time
    selected_target: float | None
    common_observed: bool | None


@dataclass(frozen=True)
class HumanJudgement:
    review_id: str
    entry_id: str
    decision: str  # verbatim manual decision, not an interpretation by the projector
    basis: str
    gap: str
    project_saved: bool
    evidence_state: str  # today's evidence state, never a revision of that decision


@dataclass(frozen=True)
class QuestionEvidence:
    project_id: str
    plan_id: str
    note_id: str
    task_id: str
    question: str
    stage: str
    reason: str
    execution_id: str | None
    execution_name: str
    reference_id: str
    reference_experiment_id: str
    origin_entry_id: str
    origin_entry_digest: str
    planned_target: float | None
    concentration_unit: str
    comparisons: tuple[ComparisonEvidence, ...]
    judgements: tuple[HumanJudgement, ...]


def _text(row, key, *, empty=False):
    value = row.get(key)
    if not isinstance(value, str) or (not empty and not value.strip()):
        raise ValueError(f"Missing resolved text or stable identity: {key}")
    return value


def _number(value):
    return value if type(value) in (int, float) and isfinite(value) else None


def _comparison(row, saved, planned, unit):
    if row.get("project_saved") is not saved:
        raise ValueError("Disagreement between comparison collection and formal save state")
    scope = row.get("target_scope")
    scope = scope if isinstance(scope, dict) else {}
    selected = _number(scope.get("selected"))
    observed = scope.get("common_observed")
    observed = observed if type(observed) is bool else None
    met = scope.get("planned_target_met")
    target = "unknown"
    if (unit and unit == scope.get("unit") and "planned" in scope
            and (scope["planned"] is None if planned is None else _number(scope["planned"]) == planned)):
        if planned is None and "planned_target_met" in scope and met is None:
            target = "not_specified"
        elif planned is not None and met is True and observed is True and selected == planned:
            target = "measured"
        elif planned is not None and met is False:
            target = "not_met"
    state = row.get("evidence_state")
    return ComparisonEvidence(
        *(_text(row, key) for key in ("entry_id", "entry_digest", "snapshot_id", "snapshot_digest")),
        saved, (state if state in ("current", "historical") else "unknown") if saved else "pending_save",
        target, selected, observed)


def project_context(ctx):
    """Describe one validated context, without sorting, selecting or persisting anything.

    'measured' describes the frozen comparison at its original question's exact
    concentration. Pair it with whole_fit_state for freshness. A saved comparison
    is not an export receipt; neither property is a scientific conclusion.
    """
    ref = ctx["reference"]
    unit = _text(ref, "x_unit", empty=True)
    if "target_x" not in ctx or (ctx["target_x"] is not None and _number(ctx["target_x"]) is None):
        raise ValueError("Missing or invalid planned concentration")
    planned = ctx["target_x"]
    comparisons = tuple(_comparison(row, saved, planned, unit)
                        for group, saved in (("formal_entries", True), ("pending_entries", False))
                        for row in ctx[group])
    by_entry = {row.entry_id: row for row in comparisons}
    if len(by_entry) != len(comparisons):
        raise ValueError("Duplicate comparison entry in resolved context")
    xp = ctx["experiment_id"]
    if xp is not None:
        xp = _text(ctx, "experiment_id")
    judgements = []
    for review in ctx["reviews"]:
        bound = review["binding"]
        eid = _text(bound, "entry_id")
        entry = by_entry.get(eid)
        # Bind the historical judgement to its frozen identities/digests, never
        # to another entry with the same target, title or numerical values.
        correct = (entry is not None
                   and tuple(bound.get(k) for k in ("entry_digest", "snapshot_id", "snapshot_digest"))
                   == (entry.entry_digest, entry.snapshot_id, entry.snapshot_digest)
                   and all(bound.get(k) == ctx[k] for k in
                           ("project_id", "plan_id", "experiment_id", "origin_entry_id", "origin_entry_digest")))
        judgements.append(HumanJudgement(
            _text(review, "id"), eid, _text(review, "decision"), _text(review, "basis", empty=True),
            _text(review, "gap", empty=True), review.get("project_saved") is True,
            entry.whole_fit_state if correct else "unknown"))
    return QuestionEvidence(
        *(_text(ctx, k) for k in ("project_id", "plan_id", "note_id", "task_id")),
        _text(ctx, "question", empty=True), _text(ctx, "state"), _text(ctx, "reason", empty=True),
        xp, _text(ctx, "execution_name", empty=True), _text(ref, "id"), _text(ref, "experiment_id"),
        _text(ctx, "origin_entry_id"), _text(ctx, "origin_entry_digest"),
        planned, unit, comparisons, tuple(judgements))
