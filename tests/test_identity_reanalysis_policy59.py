"""5.9: independent synthetic numeric expectation and evidence-boundary negatives."""
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.desktop import analysis, project as core
from electrochem_lab.workstation.identity_reanalysis_policy59 import preflight_identity_inputs
from electrochem_lab.workstation.service59 import Workstation59
import test_identity_rebind58 as fixture58


class ReplayScience59(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = Path(tmp.name)
        self.s = s = Workstation59(root/"state")
        self.addCleanup(s.release_drafts)
        _, _, _, self.eid, original, self.distinct_batch, self.did = fixture58.Rebind58Tests._fixture(s, root)
        q = s.lab.get("acquisition", original)
        attrs = {k: q[k] for k in ("experiment_id", "sample_id", "electrode_id", "batch_id",
                                    "method", "status", "repeat_type")}
        self.target = s.lab.save("acquisition", {**attrs, "name": "SYN target", "replicate_id": "SYN-target"})
        self.ids = [self.did]
        self.source_files = [root/"C-synth.csv"]
        for j in (1, 3, 5):
            acq = s.lab.save("acquisition", {**attrs, "name": f"SYN stable {j}", "replicate_id": f"SYN-stable-{j}"})
            raw = root/f"SYN-test-{j}.csv"
            y = Fraction(25, 4) - 2*j
            with raw.open("x", encoding="utf8") as f:
                f.write("Time (s),Current (uA)\n")
                for t in range(9):
                    f.write(f"{t},{float(y + Fraction(t-4, 8))}\n")
            self.source_files.append(raw)
            did, = s.import_many([raw],self.eid,{"method":"i-t"},
                                 per_file=[dict(concentration=j,concentration_unit="uM")],
                                 acquisition_refs=[acq])
            self.ids.append(did)
        s.analyze(self.ids, dict(start=2,end=6,closed="both",smooth="none"))
        fit = s.fit(self.ids)
        self.rid, self.fid = fit["run_id"], fit["fit_id"]

    def correct(self, target=None):
        s = self.s
        proposal = s.preview_identity_rebind(self.eid,self.did,target or self.target,
                                              actor="SYN",reason="查合成日志确认曲线归属")
        return s.commit_identity_rebind(proposal)

    def preview(self, event):
        return self.s.preview_identity_reanalysis(event["id"],self.rid,self.fid)

    def test_independent_exact_mean_fit_and_clearly_frozen_history(self):
        event = self.correct()
        s = self.s
        saved = [p.read_bytes() for p in self.source_files]
        with patch.object(core, "archived_bytes", side_effect=AssertionError("预览不得读取归档")):
            choice = self.preview(event)
        self.assertTrue(choice["can_apply"], choice["blockers"])
        old = deepcopy(s.project["lab52"]["run_links"][self.rid])
        for p in self.source_files:
            # Demonstrate that no external-file access is needed for the
            # computation; only these temporary synthetic inputs are moved.
            p.rename(p.with_suffix(".moved"))
        new = s.apply_identity_reanalysis(choice)
        fit = s.project["lab52"]["run_links"][new["run_id"]]["fits"][new["fit_id"]]
        self.assertEqual(fit["dataset_ids"],self.ids)
        self.assertEqual(fit["x"], [2.,1.,3.,5.])
        # Independent window arithmetic in exact rational numbers. The c=2
        # fixture has polynomial samples while others have symmetric drift.
        expected = sum(Fraction(t*t,8) for t in range(2,7)) / 5
        self.assertEqual(fit["y"], [expected, Fraction(17,4), Fraction(1,4), Fraction(-15,4)])
        self.assertAlmostEqual(fit["slope"], -2., delta=2e-12)
        self.assertAlmostEqual(fit["intercept"], 6.25, delta=2e-12)
        self.assertAlmostEqual(fit["r2"], 1., delta=2e-12)
        self.assertTrue(all(abs(r) <= 2e-12 for r in fit["residuals"]))
        self.assertEqual(s.project["lab52"]["run_links"][self.rid], old)
        self.assertEqual([p.with_suffix(".moved").read_bytes() for p in self.source_files],saved)
        # Later facts may invalidate current use, not history/open access.
        q = s.preview_condition_correction(self.eid, mode="actual",
                         values={"conditions":"合成 27 °C","protocol":"i-t",
                                 "parameters":[dict(name="温度",value=27,unit="°C")]},
                         actor="SYN",reason="独立补核当前条件")
        s.commit_condition_correction(q)
        file = self.root/"SYN proof survives current edits.ecl59"
        s.save(file)
        s.open(file)
        self.assertEqual(s.identity_reanalysis_history(event["id"]),[new])
        self.assertEqual(s.project["lab52"]["run_links"][self.rid], old)

    def test_concentration_non_identity_metadata_and_unknown_condition_never_pass(self):
        event = self.correct()
        initial = self.s.project
        for change, expectation in (
            (lambda p,d: d["metadata"].update(concentration=9), "浓度"),
            (lambda p,d: d["metadata"].update(custom={"operator_override":"SYN incorrect"}), "元数据"),
            (lambda p,d: p["extra531"]["facts"].pop(self.eid), "完整确认"),
            (lambda p,d: p["extra531"]["run"][self.rid][self.did].update(digest="0"*64), "补录事实"),
            (lambda p,d: p["settings"].update(failed_fit_reference=self.fid), "失败"),
        ):
            with self.subTest(expectation=expectation, change=change):
                p = deepcopy(initial)
                # Drifting a curve other than the corrected one is also blocked.
                ds = next(r for r in p["datasets"] if r["id"] == self.ids[1])
                change(p, ds)
                verdict = preflight_identity_inputs(p,event,self.rid,self.fid)
                self.assertIn(expectation,"；".join(verdict["blockers"]))
        self.assertTrue(self.preview(event)["can_apply"])

    def test_coinciding_preparation_text_does_not_make_a_different_batch_safe(self):
        event = self.correct(self.distinct_batch)
        self.assertNotEqual(event["before"]["batch_id"],event["after"]["batch_id"])
        choice = self.preview(event)
        self.assertFalse(choice["can_apply"])
        self.assertIn("不同制备批次","；".join(choice["blockers"]))

    def test_another_preparation_or_technique_cannot_pass_as_identity_only(self):
        event = self.correct()
        p = deepcopy(self.s.project)
        p["lab52"]["electrodes"][event["after"]["electrode_id"]].update({"modification":"SYN other coating"})
        self.assertIn("制备条件", "；".join(preflight_identity_inputs(p,event,self.rid,self.fid)["blockers"]))
        p = deepcopy(self.s.project)
        wrong = p["lab52"]["acquisitions"][event["after"]["acquisition_id"]]
        wrong.update({"method":"OCP"})
        self.assertTrue(preflight_identity_inputs(p,event,self.rid,self.fid)["blockers"])
        # A harmless edit to the label is not a new scientific condition.
        self.s.lab.save("acquisition",{"name":"SYN display-only"},event["after"]["acquisition_id"])
        self.assertTrue(self.preview(event)["can_apply"])

    def test_archive_or_kernel_output_drift_fails_without_append(self):
        event = self.correct()
        s = self.s
        choice = self.preview(event)
        ds = next(d for d in s.project["datasets"] if d["id"] == self.did)
        archive = ds["source"]["archive_b64"]
        ds["source"]["archive_b64"] = "YWJj"
        before = deepcopy(s.project)
        with self.assertRaises(ValueError):
            s.apply_identity_reanalysis(choice)
        self.assertEqual(s.project,before)
        ds["source"]["archive_b64"] = archive

        def wrong_identity(*a, **k):
            return {**native(*a, **k),"acquisition_id":"SYN fabricated output label"}

        native = analysis.analyze
        before = deepcopy(s.project)
        with patch.object(analysis,"analyze",side_effect=wrong_identity), self.assertRaises(ValueError):
            s.apply_identity_reanalysis(choice)
        self.assertEqual(s.project,before)
        self.assertEqual(s.identity_reanalysis_history(event["id"]), [])
