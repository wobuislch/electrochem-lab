"""5.15 exact continuation feedback, tested with fresh synthetic A/B and C portfolios."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation import followup_review515 as review
from electrochem_lab.workstation.service5_15 import Workstation515
import test_publication_trace514 as prior


FIELDS = dict(decision="unresolved", author="SYN reviewer",
              basis="现有同分析物的两组描述性对照不确定能否区分重复层级与制备效应。",
              gap="须在新合成制备批核对，不能把四条曲线视为独立电极。")


class FollowupReview515Tests(TestCase):
    @classmethod
    def setUpClass(cls):
        class Fixture(prior.PublicationTrace514Tests):
            pass
        Fixture.setUpClass()
        cls.addClassCleanup(Fixture.doClassCleanups)
        cls.fixture = Fixture

    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.folder = Path(t.name)
        self.s = Workstation515(self.folder / "state")
        self.addCleanup(self.s.release_drafts)
        self.s.open_legacy_copy(self.fixture.project)
        draft_line = self.s.project["extra55"]["plan_drafts"][0]
        self.pid, self.task_id = draft_line["plan_id"], draft_line["task_id"]
        self.old_a, self.second, self.orig = self.fixture.entries
        self.current_doc = self.folder / "SYN selected original fixture copy.ecl5_15"
        self.s.save(self.current_doc)

    def context(self, plan=None):
        return review.followup_review_context(self.s,self.pid if plan is None else plan)

    def state(self):
        return deepcopy(self.s.project), self.s.generation, self.s.dirty, self.s._durable_followup_review_ids

    def preview(self, entry=None, **kwargs):
        return review.preview_followup_review(self.s,self.pid,entry or self.old_a, **{**FIELDS,**kwargs})

    def confirm(self, entry=None, **kwargs):
        return review.commit_followup_review(self.s,self.preview(entry,**kwargs))

    def test_exact_original_question_same_snapshot_entries_and_cancel_no_write(self):
        before = self.state()
        report = self.context()
        self.assertEqual(report["task"]["id"],self.task_id)
        self.assertEqual(report["execution"]["id"],self.fixture.eid)
        self.assertEqual(report["origin"]["entry_id"],self.orig)
        self.assertEqual([r["entry_id"] for r in report["candidates"]], [self.old_a,self.second])
        self.assertEqual(report["candidates"][0]["snapshot_digest"], report["candidates"][1]["snapshot_digest"])
        self.assertNotEqual(report["candidates"][0]["entry_digest"], report["candidates"][1]["entry_digest"])
        source = review.read_followup_result(self.s,self.pid,self.second)
        self.assertEqual(source["evidence"]["state"], "current")
        self.assertEqual(source["binding"]["entry_id"], self.second)
        self.assertEqual(source["binding"]["experiment_id"], self.fixture.eid)
        self.assertEqual(self.preview(self.second)["binding"], source["binding"])
        self.assertEqual(self.state(),before)  # preview, then cancel; no append

    def test_explicit_revision_formal_save_reopen_and_no_task_state_change(self):
        untouched = self.state()[0]
        first = self.confirm(self.second)
        self.assertFalse(first["project_saved"])
        self.assertEqual(first["binding"]["entry_id"],self.second)
        self.assertEqual(self.s.research_task(self.task_id)["state"], "converted")
        for key in ("extra53","extra55","extra56","extra58","extra512","extra513","datasets","lab52","results"):
            self.assertEqual(self.s.project[key],untouched[key],key)
        self.s.autosave()
        self.assertFalse(self.context()["latest_review_saved"])
        with self.assertRaises(ValueError):
            self.preview(self.old_a, expected_previous_id=first["id"])
        self.s.save()
        self.s.open(self.current_doc)
        read = review.read_followup_review(self.s,self.pid,first["id"])
        self.assertTrue(read["review"]["project_saved"])
        self.assertEqual(read["review"]["basis"],FIELDS["basis"])
        self.assertEqual(read["entry"]["entry_id"],self.second)
        with self.assertRaises(ValueError):
            self.preview(self.old_a)
        with self.assertRaises(ValueError):
            self.preview(self.second,expected_previous_id=first["id"])
        new = self.confirm(self.old_a, expected_previous_id=first["id"],
                           decision="tentative_no_support",basis="独立的第二份人工观察，仅描述未见支持。")
        old, revised = self.context()["reviews"]
        self.assertEqual(old["id"],first["id"])
        self.assertEqual(revised["id"],new["id"])
        self.assertEqual(revised["previous_digest"],old["digest"])
        self.assertFalse(revised["project_saved"])

    def test_wrong_context_unsigned_comparison_invalid_fields_no_write(self):
        s = self.s
        aborted = s.save_comparison(self.fixture.snap, dict(observation="SYN not saved",
            interpretation="",next_step=""))
        before = self.state()
        self.assertNotIn(aborted, {r["entry_id"] for r in self.context()["candidates"]})
        for bad in (dict(decision="supported"),dict(author=""),dict(basis="无"),dict(gap="待补")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.preview(**bad)
        for wrong in (aborted, self.orig):
            with self.assertRaises(ValueError):
                self.preview(wrong)
        self.assertEqual(self.state(),before)

    def test_same_name_sibling_unstarted_never_imports_c_candidates(self):
        old = self.context()
        s = self.s
        note = s.add_research_note(self.orig, observation="SYN another explicit problem",tasks=["独立的同名计划"],
                                   author="SYN reviewer")
        new_plan = s.commit_plan_draft(s.preview_plan_draft(note["tasks"][0]["id"],
                    name=old["plan"]["name"],question="同名但不是这次 C",method="i-t",method_version="SYN-C"))["plan_id"]
        sibling = self.context(new_plan)
        self.assertEqual(sibling["plan"]["name"],old["plan"]["name"])
        self.assertIsNone(sibling["experiment_id"])
        self.assertEqual(sibling["candidates"],[])
        self.assertFalse(sibling["can_review"])
        with self.assertRaises(ValueError):
            review.preview_followup_review(s,new_plan,self.old_a,**FIELDS)

    def test_changed_old_b_does_not_retire_valid_same_a_and_c_evidence(self):
        s = self.s
        b = self.fixture.eids[1]
        proposal = s.preview_condition_correction(b,mode="actual",
            values={"conditions":"SYN 28 °C","protocol":"i-t"},actor="SYN",
            reason="Different B evidence, not C or the original A reference")
        s.commit_condition_correction(proposal)
        report = self.context()
        self.assertEqual(report["origin_status"]["state"],"historical")
        self.assertEqual(review.read_followup_result(s,self.pid,self.old_a)["evidence"]["state"],"current")
        self.assertEqual(self.confirm()["binding"]["entry_id"], self.old_a)

    def test_real_correction_keeps_old_review_readable_and_disallows_repromotion(self):
        s = self.s
        first = self.confirm()
        s.save()
        f = self.fixture
        event = s.commit_identity_rebind(s.preview_identity_rebind(f.eid,f.did,f.target,
            actor="SYN reviewer",reason="SYN notebook confirms exact original C acquisition"))
        before = self.state()
        old = review.read_followup_review(s,self.pid,first["id"])
        self.assertTrue(old["review"]["project_saved"])
        self.assertEqual(old["review"]["decision"], "unresolved")
        self.assertEqual(old["review"]["binding"], first["binding"])
        self.assertEqual(old["evidence"]["state"],"historical",old["evidence"])
        with self.assertRaises(ValueError):
            self.preview(self.second,expected_previous_id=first["id"])
        self.assertTrue(event["id"])
        self.assertEqual(self.state(),before)

    def test_tampered_preview_switched_window_and_stale_generation_no_append(self):
        p = self.preview()
        before = self.state()
        with self.assertRaises(ValueError):
            review.commit_followup_review(self.s,{**p,"basis":"changed after preview"})
        other = Workstation515(self.folder / "other state")
        self.addCleanup(other.release_drafts)
        other.open(self.current_doc)
        with self.assertRaises(ValueError):
            review.commit_followup_review(other,p)
        self.assertEqual(self.state(),before)
        self.s.open(self.current_doc)
        with self.assertRaises(ValueError):
            review.commit_followup_review(self.s,p)
        with self.assertRaises(ValueError):
            self.preview(expected_generation=p["generation"])
        self.assertEqual(self.context()["reviews"],[])

    def test_tampered_resealed_exact_sibling_binding_fails_audit_and_commit_rolls_back(self):
        s = self.s
        base = self.state()
        actual = s._change

        def failure(*args,**kwargs):
            actual(*args,**kwargs)
            raise OSError("SYN commit marker refused")

        proposal = self.preview()
        with patch.object(s,"_change",side_effect=failure),self.assertRaises(OSError):
            review.commit_followup_review(s,proposal)
        self.assertEqual(self.state(),base)
        first = review.commit_followup_review(s,proposal)
        shadow = deepcopy(s.project)
        substituted = {k:v for k,v in first.items() if k not in ("digest","project_saved")}
        substituted["binding"] = review.read_followup_result(s,self.pid,self.second)["binding"]
        substituted["digest"] = review._digest(substituted)
        shadow["extra515"]["followup_reviews"] = [substituted]
        with self.assertRaisesRegex(ValueError,"审计"):
            review.validate_followup_reviews(shadow)
