"""Synthetic characterization of the pure 6.0 projection; no instrument data or GUI."""
import copy
from dataclasses import FrozenInstanceError
import unittest

from electrochem_lab.v60.evidence import project_context


def source():
    return dict(project_id="project", plan_id="plan", note_id="note", task_id="task",
                question="Is there a shift?", state="formal", reason="Synthetic fixture",
                experiment_id="C", execution_name="same label", origin_entry_id="origin",
                origin_entry_digest="original digest", target_x=0, reference={"id": "A-fit",
                "experiment_id": "A", "x_unit": "uM"}, formal_entries=[], pending_entries=[], reviews=[])


def entry(saved=True):
    return dict(entry_id="entry", entry_digest="entry digest", snapshot_id="snapshot",
                snapshot_digest="snapshot digest", project_saved=saved, evidence_state="current",
                target_scope=dict(planned=0, selected=0, unit="uM", common_observed=True,
                                  planned_target_met=True))


class EvidenceProjection(unittest.TestCase):
    def test_zero_concentration_is_not_missing(self):
        ctx = source()
        ctx["formal_entries"] = [entry()]
        before = copy.deepcopy(ctx)
        result = project_context(ctx)
        self.assertEqual(result.comparisons[0].target_state, "measured")
        self.assertEqual(result.comparisons[0].selected_target, 0)
        self.assertEqual(result.judgements, ())
        self.assertEqual(ctx, before)
        with self.assertRaises(FrozenInstanceError):
            result.comparisons[0].target_state = "fake"

    def test_current_full_fit_does_not_prove_target(self):
        ctx, e = source(), entry()
        ctx["formal_entries"] = [e]
        e["target_scope"].update(selected=None, common_observed=False, planned_target_met=False)
        p = project_context(ctx).comparisons[0]
        self.assertEqual((p.whole_fit_state, p.target_state), ("current", "not_met"))

    def test_observation_of_other_concentration_does_not_meet_plan(self):
        ctx, e = source(), entry()
        ctx["formal_entries"] = [e]
        e["target_scope"].update(selected=3, common_observed=True, planned_target_met=False)
        self.assertEqual(project_context(ctx).comparisons[0].target_state, "not_met")

    def test_history_does_not_erase_original_observation_or_manual_decision(self):
        ctx, e = source(), entry()
        ctx["formal_entries"] = [e]
        e["evidence_state"] = "historical"
        bind = {k: ctx[k] for k in ("project_id", "plan_id", "experiment_id", "origin_entry_id", "origin_entry_digest")}
        bind.update({k:e[k] for k in ("entry_id","entry_digest","snapshot_id","snapshot_digest")})
        ctx["reviews"] = [dict(id="judge", binding=bind, decision="tentative_support",
                               basis="Recorded finding", gap="Independent repeat", project_saved=True)]
        p = project_context(ctx)
        self.assertEqual((p.comparisons[0].whole_fit_state, p.comparisons[0].target_state),
                         ("historical", "measured"))
        self.assertEqual((p.judgements[0].decision, p.judgements[0].evidence_state),
                         ("tentative_support", "historical"))
        bind["entry_digest"] = "other bytes"
        self.assertEqual(project_context(ctx).judgements[0].evidence_state, "unknown")

    def test_pending_does_not_become_current(self):
        ctx = source()
        ctx["pending_entries"] = [entry(False)]
        item = project_context(ctx).comparisons[0]
        self.assertFalse(item.project_saved)
        self.assertEqual(item.whole_fit_state, "pending_save")

    def test_unspecified_target_and_unverified_scope_remain_distinct(self):
        ctx, e = source(), entry()
        ctx["formal_entries"] = [e]
        ctx["target_x"] = None
        e["target_scope"].update(planned=None, planned_target_met=None)
        self.assertEqual(project_context(ctx).comparisons[0].target_state, "not_specified")
        e["target_scope"]["unit"] = "mM"
        self.assertEqual(project_context(ctx).comparisons[0].target_state, "unknown")

    def test_future_evidence_states_and_nonfinite_values_do_not_gain_authority(self):
        ctx, e = source(), entry()
        ctx["formal_entries"] = [e]
        e.update(evidence_state="legacy")
        e["target_scope"].update(selected=float("nan"))
        row = project_context(ctx).comparisons[0]
        self.assertEqual((row.whole_fit_state, row.target_state, row.selected_target),
                         ("unknown", "unknown", None))

    def test_refuse_duplicate_identity_or_conflicting_save_state(self):
        ctx = source()
        ctx["formal_entries"] = [entry(),entry()]
        with self.assertRaises(ValueError):
            project_context(ctx)
        ctx["formal_entries"] = [entry(False)]
        with self.assertRaises(ValueError):
            project_context(ctx)

    def test_plan_without_execution_is_not_an_experiment(self):
        ctx = source()
        ctx.update(experiment_id=None, execution_name="", state="plan")
        p = project_context(ctx)
        self.assertIsNone(p.execution_id)
        self.assertEqual((p.comparisons, p.judgements), ((), ()))
