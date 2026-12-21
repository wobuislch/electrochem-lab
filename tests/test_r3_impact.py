"""Synthetic orchestration tests only; no user projects, no optional Qt import."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.desktop import project as core
from electrochem_lab.v60.r3_impact import CorrectionReader
from electrochem_lab.workstation import compare53, comparison_figure_output513 as svg
from electrochem_lab.workstation import reanalysis54
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.comparison_figure_drafts513 import DEFAULT_STYLE
from electrochem_lab.workstation.service5_20 import Workstation520
import test_compare_revision_policy510 as comparison_fixture
import test_comparison_export_impact512 as receipts_fixture
import test_resume520 as resume_fixture


class CorrectionImpact(TestCase):
    make_curve = comparison_fixture.RevisionScience510.make_curve
    fit = comparison_fixture.RevisionScience510.fit
    save_old = comparison_fixture.RevisionScience510.save_old

    def setUp(self):
        with patch.object(comparison_fixture, "Workstation59", Workstation520):
            comparison_fixture.RevisionScience510.setUp(self)
        self.doc = self.root / "SYN R3.ecl5_17"
        self.s.save(self.doc)
        self.reader = CorrectionReader(self.s)

    def preview_identity(self, target=None):
        return self.reader.preview_identity(self.c_eid, self.did, target or self.target,
                                            actor="SYN researcher", reason="核对合成执行和采集原台账")

    def preview_conditions(self):
        return self.reader.preview_conditions(self.c_eid, mode="actual",
                               values=dict(conditions="SYN clarified 31 °C", protocol="i-t", parameters=[dict(name="温度", value=31, unit="°C")]),
                               actor="SYN researcher", reason="复核合成台账的实测温度")

    def state(self):
        return deepcopy(self.s.project), self.s.generation, self.s.dirty, self.doc.read_bytes()

    def test_c01_read_only_cancel_and_exact_mixed_scope(self):
        self.c_fit = self.fit(self.cids)
        reused = self.s.fit(self.cids[1:])
        self.assertEqual(reused["run_id"], self.c_fit["run_id"])
        state = self.state()
        with patch.object(core, "archived_bytes", side_effect=AssertionError("preview opened raw archive")):
            preview = self.preview_identity()
            report = preview.report
            report2 = self.preview_conditions().report
        self.assertEqual(report["dataset_ids"], [self.did])
        self.assertIn(self.c_fit["fit_id"], {r["id"] for r in report["fits"]})
        self.assertIn(reused["fit_id"], {r["id"] for r in report["unaffected_fits"]})
        self.assertNotIn(reused["fit_id"], {r["id"] for r in report["fits"]})
        # A condition change is correctly execution-wide, not merely a
        # single-curve acquisition correction.
        self.assertIn(reused["fit_id"], {r["id"] for r in report2["fits"]})
        self.assertEqual(state, self.state())  # cancel = discard preview

    def test_c02_inverse_change_preserves_history_and_exact_impact(self):
        dc = self.save_old("DC", target=2)
        cd = self.save_old("CD", target=2)
        self.s.save()
        frozen = deepcopy(self.s.project["extra53"])
        p = self.preview_identity()
        self.assertEqual({r["id"]: r["roles"] for r in p.report["comparisons"]},
                         {dc["entry_id"]: ["candidate"], cd["entry_id"]: ["reference"]})
        first = self.reader.commit(p)
        self.assertIs(self.reader.read_history("identity", first["id"])["event_saved"], False)
        with self.assertRaises(ValueError):
            self.reader.commit(p)
        second = self.reader.commit(self.preview_identity(self.aq_old))
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(second["previous_id"], first["id"])
        self.assertEqual(frozen, self.s.project["extra53"])
        self.s.save()
        self.s.open(self.doc)
        self.assertEqual(self.reader.read_history("identity", first["id"])["event_id"], first["id"])
        self.assertIs(self.reader.read_history("identity", first["id"])["event_saved"], True)
        self.assertEqual(self.reader.read_history("identity", second["id"])["after"]["acquisition_id"], self.aq_old)
        status = compare53.comparison_status(CompareSource(self.s), dc["snapshot"])
        self.assertFalse(status["publishable"])  # exact inverse never promotes history

    def test_c03_saved_output_before_after_and_actual_bytes_are_separate(self):
        s = self.s
        entry = self.save_old("DC", target=2)
        eid, snap = entry["entry_id"], entry["snapshot"]
        s.save()
        target = self.root / "SYN old.csv"
        csv = s.write_csv_receipt(s.prepare_csv_receipt(eid, snap["digest"]), target)["receipt"]
        draft = s.save_figure_draft(eid, DEFAULT_STYLE)["id"]
        s.save()
        svg_path = self.root / "SYN old.svg"
        with patch.object(svg, "_render", return_value=b'<svg xmlns="http://www.w3.org/2000/svg"><title>SYN</title></svg>'):
            image = s.write_figure_svg(s.prepare_figure_svg(draft), svg_path)["receipt"]
        s.save()
        preview = self.preview_conditions()
        out = {r["id"]: r for r in preview.report["outputs"]}
        self.assertEqual(set(out), {csv["id"], image["id"]})
        self.assertTrue(all(r["registered_order"] == "as_of_preview" for r in out.values()))
        event = self.reader.commit(preview)
        self.assertEqual(self.reader.read_history("conditions", event["id"])["unknown"], [])
        # Structural oracle only: attach a fixture showing a late receipt
        # timestamped exactly like (or earlier than) the change. Its journal
        # ordinal, not timestamp or any raw CSV I/O, decides the view.
        fixture = receipts_fixture.registered(s.project, entry, event["at"])
        s.project["extra512"]["comparison_csv_receipts"].append(fixture)
        s._change("登记比较 CSV 导出回执", csv_receipt_id=fixture["id"], csv_receipt_digest=fixture["digest"])
        s.save()
        historical = self.reader.read_history("conditions", event["id"])
        self.assertEqual({r["id"] for r in historical["outputs"]}, {csv["id"], image["id"]})
        self.assertTrue(all(r["registered_order"] == "before" and r["file_status"] == "not_checked"
                            for r in historical["outputs"]))
        self.assertEqual([(r["id"], r["registered_order"]) for r in historical["later_outputs"]],
                         [(fixture["id"], "after")])
        renamed = target.rename(self.root / "SYN renamed.csv")
        self.assertEqual(s.verify_saved_csv_file(eid, csv["id"], renamed)["status"], "match")
        self.assertEqual(s.verify_saved_csv_file(eid, csv["id"], target)["status"], "unavailable")
        original = renamed.read_bytes()
        renamed.write_bytes(bytes([original[0] ^ 1]) + original[1:])
        self.assertEqual(s.verify_saved_csv_file(eid, csv["id"], renamed)["status"], "mismatch")
        self.assertFalse(compare53.comparison_status(CompareSource(s), snap)["publishable"])
        self.assertEqual(self.reader.read_history("conditions", event["id"]), historical)

    def test_guard_and_condition_rollback_on_native_failure(self):
        s = self.s
        before = self.state()
        preview = self.preview_conditions()
        self.assertFalse(CorrectionReader(s).is_current(preview))
        changed = replace(preview, _native=preview._native + b" ")
        with self.assertRaises(ValueError):
            self.reader.commit(changed)
        native = s._change
        def fail(*args, **kwargs):
            native(*args, **kwargs)
            raise RuntimeError("synthetic publication failure")
        with patch.object(s, "_change", side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, "synthetic"):
                self.reader.commit(preview)
        self.assertEqual(self.state(), before)
        self.assertTrue(self.reader.is_current(preview))
        self.doc.write_bytes(self.doc.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            self.reader.commit(preview)
        self.assertEqual(self.s.project, before[0])

    def test_reanalysis_registration_failure_is_not_a_partial_commit(self):
        s = self.s
        event = self.reader.commit(self.preview_conditions())
        s.save()
        p = reanalysis54.preview_reanalysis(s, event["id"], self.c_fit["run_id"], self.c_fit["fit_id"])
        self.assertTrue(p["can_apply"], p["blockers"])
        initial = self.state()
        original_change = s._change
        def fail(*args, **kw):
            original_change(*args, **kw)
            raise RuntimeError("SYN failure after final reanalysis registration")
        with patch.object(s, "_change", side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, "SYN failure after final"):
                reanalysis54.apply_reanalysis(s, p)
        # Fail with counts, not a giant dump of the test archive.
        sizes = lambda p: (len(p["extra54"]["reanalysis"]), len(p["results"]), len(p["history"]))
        self.assertEqual(sizes(s.project), sizes(initial[0]))
        self.assertEqual(s.generation, initial[1])
        self.assertEqual(s.dirty, initial[2])
        self.assertEqual(self.doc.read_bytes(), initial[3])
        self.assertTrue(s.project == initial[0])
        # The same narrow preview is reusable and only now appends its child.
        entry = reanalysis54.apply_reanalysis(s, p)
        self.assertEqual([r["id"] for r in s.project["extra54"]["reanalysis"]], [entry["id"]])


    def test_history_persistence_exact_before_after_reopen_and_path_replacement(self):
        s = self.s
        reader = self.reader
        first = reader.commit(self.preview_conditions())
        p = reader.read_history("conditions", first["id"])
        self.assertIs(p["event_saved"], False)
        self.assertEqual(p["event_save_status"], "session_only")
        s.save()
        p = reader.read_history("conditions", first["id"])
        self.assertIs(p["event_saved"], True)
        self.assertEqual(p["event_save_status"], "saved")
        next_preview = reader.preview_conditions(self.c_eid, mode="actual",
                    values=dict(conditions="SYN next corrected case", protocol="i-t",
                                parameters=[dict(name="温度", value=32, unit="°C")]),
                    actor="SYN researcher", reason="补充合成实际温度记录")
        second = reader.commit(next_preview)
        self.assertTrue(s.dirty)
        self.assertIs(reader.read_history("conditions", first["id"])["event_saved"], True)
        self.assertIs(reader.read_history("conditions", second["id"])["event_saved"], False)
        s.save()
        s.open(self.doc)
        self.assertIs(reader.read_history("conditions", second["id"])["event_saved"], True)
        second_store = Workstation520(self.root / "standalone-state")
        self.addCleanup(second_store.release_drafts)
        other = self.root / "other.ecl5_17"
        second_store.new("SYN actual another project")
        second_store.save(other)
        self.doc.write_bytes(other.read_bytes())
        p = reader.read_history("conditions", second["id"])
        self.assertIsNone(p["event_saved"])
        self.assertEqual(p["event_save_status"], "unknown")
        self.assertIn("正式工程", p["event_save_reason"])


    def test_unknown_audit_is_not_a_zero_impact(self):
        self.save_old("DC", target=2)
        self.s.save()
        event = self.reader.commit(self.preview_conditions())
        p = self.s.project
        p["history"] = [row for row in p["history"] if row.get("correction_id") != event["id"]]
        h = self.reader.read_history("conditions", event["id"])
        self.assertIn("无法证明输出登记先后", "".join(h["unknown"]))
        self.assertTrue(h["comparisons"])


class CorrectionResume(TestCase):
    setUpClass = classmethod(resume_fixture.Resume520Tests.setUpClass.__func__)
    setUp = resume_fixture.Resume520Tests.setUp
    start = resume_fixture.Resume520Tests.start
    propose = resume_fixture.Resume520Tests.propose

    def review(self, entry, previous=None, basis="SYN 原人工判断，只依据确切历史比较"):
        s = self.s
        return s.commit_followup_review(s.preview_followup_review(
            self.pid, entry, decision="unresolved", author="SYN researcher", basis=basis,
            gap="SYN 仍需确认对照组实测证据", expected_previous_id=previous))

    def test_c02_only_old_b_then_original_a_flags_exact_links(self):
        s = self.s
        reader = CorrectionReader(s)
        original = s.commit_ac(self.propose(), resume_fixture.NOTES)
        s.save()
        judgement = self.review(original)
        s.save()
        reference = s.resume_context(self.pid)["reference"]["id"]
        def condition(experiment, val):
            return reader.preview_conditions(experiment, mode="actual",
                values=dict(conditions=f"SYN actual {val}", protocol="i-t"),
                actor="SYN researcher", reason="核对合成记录，实际条件更正")
        oldb = condition(self.eids[1], "B")
        self.assertNotIn(original, {r["id"] for r in oldb.report["comparisons"]})
        self.assertEqual(next(r["status"] for r in oldb.report["judgments"] if r["id"] == judgement["id"]),
                         "origin_only")
        reader.commit(oldb)
        exact_before = s.read_followup_review(self.pid, judgement["id"])
        self.assertEqual(exact_before["evidence"]["state"], "current")
        olda = condition(self.eids[0], "A")
        self.assertIn(original, {r["id"] for r in olda.report["comparisons"]})
        self.assertEqual(next(r["status"] for r in olda.report["judgments"] if r["id"] == judgement["id"]),
                         "affected_by_this_change")
        reader.commit(olda)
        ctx = s.resume_context(self.pid)
        self.assertEqual(ctx["state"], "blocked", ctx["reason"])
        self.assertEqual(ctx["reference"]["id"], reference)
        self.assertEqual(s.read_followup_review(self.pid, judgement["id"])["evidence"]["state"], "historical")


    def test_c04_explicit_new_c_and_save_retry_keep_original_review(self):
        s = self.s
        reader = CorrectionReader(s)
        original = s.commit_ac(self.propose(), resume_fixture.NOTES)
        s.save()
        judgement = self.review(original)
        s.save()
        before = s.resume_context(self.pid)
        old_id = before["reference"]["id"]
        old_fit = next(r for r in s.project["extra53"]["comparisons"] if r["entry_id"] == original)["snapshot"]["series"][1]
        pre = reader.preview_conditions(before["experiment_id"], mode="actual",
              values=dict(conditions="SYN corrected 30 °C", protocol="i-t", parameters=[dict(name="温度", value=30, unit="°C")]),
              actor="SYN researcher", reason="合成人工复核后更正温度台账")
        self.assertIn(judgement["id"], {r["id"] for r in pre.report["judgments"]})
        event = reader.commit(pre)
        s.save()
        rr = reanalysis54.preview_reanalysis(s, event["id"], old_fit["run_id"], old_fit["fit_id"])
        self.assertTrue(rr["can_apply"], rr["blockers"])
        rerun = reanalysis54.apply_reanalysis(s, rr)
        ctx = s.resume_context(self.pid)
        self.assertEqual(ctx["state"], "prepare", ctx["reason"])
        self.assertEqual(ctx["reference"]["id"], old_id)
        fit, = [r for r in ctx["candidates"] if r["fit_id"] == rerun["fit_id"] and r["eligible"]]
        pc = s.preview_ac(self.pid, ctx["token"], fit["id"], target_x=2.0, confirmation=resume_fixture.WHY)
        new_id = s.commit_ac(pc, resume_fixture.NOTES)
        with self.assertRaises(ValueError):
            s.commit_ac(pc, resume_fixture.NOTES)
        old_file = self.doc.read_bytes()
        with patch.object(s, "_prepare_file", side_effect=OSError("SYN save failure")):
            with self.assertRaises(OSError):
                s.save()
        self.assertEqual(self.doc.read_bytes(), old_file)
        self.assertEqual(s.resume_context(self.pid)["state"], "pending")
        s.save()
        newer = self.review(new_id, previous=judgement["id"], basis="SYN 新人工判断，未覆盖旧文字")
        self.assertNotEqual(newer["id"], judgement["id"])
        s.save()
        s.open(self.doc)
        old = s.read_followup_review(self.pid, judgement["id"])
        self.assertEqual(old["review"]["basis"], judgement["basis"])
        self.assertEqual(old["evidence"]["state"], "historical")
        self.assertEqual(s.read_followup_review(self.pid, newer["id"])["review"]["previous_id"], judgement["id"])

