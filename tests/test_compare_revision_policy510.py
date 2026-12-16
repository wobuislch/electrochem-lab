"""Exact 5.10 handoff from authentic synthetic saved comparisons and 5.9 receipts."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.desktop import project as core
from electrochem_lab.workstation.compare53 import (
    build_comparison, comparison_status, list_candidates, require_publishable,
)
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.compare_revision_policy510 import build_revision_candidate
from electrochem_lab.workstation.service59 import Workstation59
import test_identity_rebind58 as fixture58

NOTES = dict(observation="SYN旧观察不得复制",interpretation="SYN旧解释不得复制",next_step="SYN旧待办不得复制")
OLD_CONFIRMATION = "SYN 旧说明：两次真实条件定义相同，只决定有意作描述性对照"
PARAMS = dict(start=2,end=6,closed="both",smooth="none")


class RevisionScience510(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.s = s = Workstation59(self.root/"state")
        self.addCleanup(s.release_drafts)
        self.before_eids,_,_,self.c_eid,old,_,self.did = fixture58.Rebind58Tests._fixture(s,self.root)
        s.update_experiment(self.c_eid,method="i-t",analyte="SYN X",concentration_unit="uM")
        self.aq_old = old
        attrs = {k: s.lab.get("acquisition",old)[k] for k in (
            "experiment_id","sample_id","electrode_id","batch_id","method","repeat_type","status")}
        self.target = s.lab.save("acquisition",{**attrs,"name":"SYN correct","replicate_id":"SYN fresh target"})
        self.cids = [self.did]
        c_dir = self.root/"C"
        c_dir.mkdir()
        for x in (1,3,4):
            self.cids.append(self.make_curve(c_dir,x,6.25,attrs))
        self.c_fit = self.fit(self.cids)

        plan = s.lab.save("plan",dict(name="SYN study",method="i-t"))
        self.d_eid = s.lab.start(plan,dict(name="SYN 对照端",status="已完成"))
        s.update_experiment(self.d_eid,method="i-t",analyte="SYN X",concentration_unit="uM")
        s.confirm_conditions(self.d_eid,mode="actual",values=dict(conditions="SYN 27 °C",protocol="i-t"),
                             actor="SYN",reason="明确的对照温度")
        lab = s.lab
        batch = lab.save("batch",dict(name="SYN D batch",status="已完成"))
        sample = lab.save("sample",dict(name="SYN D sample",batch_id=batch))
        electrode = lab.save("electrode",dict(name="SYN D electrode",sample_id=sample,batch_id=batch))
        attrs = dict(experiment_id=self.d_eid,sample_id=sample,electrode_id=electrode,batch_id=batch,
                     method="i-t",repeat_type="独立采集",status="已确认")
        d_dir = self.root/"D"
        d_dir.mkdir()
        self.dids = [self.make_curve(d_dir,x,5.75,attrs) for x in (1,2,3,4)]
        self.d_fit = self.fit(self.dids)

    def make_curve(self, directory, x, intercept, attrs):
        path = directory/f"same name {x}.csv"
        with path.open("x",encoding="utf8") as out:
            out.write("Time (s),Current (uA)\n")
            for t in range(9):
                out.write(f"{t},{-2*x + intercept +(t-4)/8}\n")
        acq = self.s.lab.save("acquisition",{**attrs,"name":f"SYN {x}","replicate_id":f"SYN replicate {x}"})
        did, = self.s.import_many([path],attrs["experiment_id"],{"method":"i-t"},
                                   per_file=[dict(concentration=x,concentration_unit="uM")],
                                   acquisition_refs=[acq])
        return did

    def fit(self, dids):
        self.s.analyze(dids,PARAMS)
        return self.s.fit(dids)

    def save_old(self, order, *, target):
        provider = CompareSource(self.s)
        by_fit = {c["fit_id"]:c["id"] for c in list_candidates(provider)}
        raw = [self.c_fit if tag=="C" else self.d_fit for tag in order]
        snap = build_comparison(provider,[by_fit[f["fit_id"]] for f in raw],
                                  target_x=target,confirmation=OLD_CONFIRMATION)
        self.assertTrue(snap["publishable"],snap["blockers"])
        eid = self.s.save_comparison(snap,NOTES)
        return next(e for e in self.s.project["extra53"]["comparisons"] if e["entry_id"]==eid)

    def rerun(self):
        s = self.s
        p = s.preview_identity_rebind(self.c_eid,self.did,self.target,
                                       actor="SYN",reason="明确复核该次采集编号，不猜文件名")
        e = s.commit_identity_rebind(p)
        preview = s.preview_identity_reanalysis(e["id"],self.c_fit["run_id"],self.c_fit["fit_id"])
        self.assertTrue(preview["can_apply"],preview["blockers"])
        return s.apply_identity_reanalysis(preview)

    def test_exact_reverse_and_forward_orientation_no_historical_notes_or_consent(self):
        # Both orientations intentionally saved under the same existing project.
        dc, cd = self.save_old("DC",target=2),self.save_old("CD",target=None)
        receipt = self.rerun()
        s = self.s
        original = deepcopy(s.project)
        for side, (past, expected_ids, expected_target, expected_delta) in enumerate((
                (cd,[receipt["fit_id"],self.d_fit["fit_id"]],None,-.5),
                (dc,[self.d_fit["fit_id"],receipt["fit_id"]],2.,.5))):
            with self.subTest(corrected_side=side):
                with patch.object(core,"archived_bytes",side_effect=AssertionError("preview did archive IO")):
                    light = build_revision_candidate(s,past,receipt)
                checked = build_revision_candidate(s,past,receipt,verify=True)
                self.assertTrue(checked["usable"],checked["blockers"])
                self.assertTrue(checked["verified"])
                self.assertEqual(light["spec"],checked["spec"])
                self.assertNotEqual(light["snapshot"]["id"],checked["snapshot"]["id"])
                seed = checked["snapshot"]
                self.assertEqual(checked["series_index"],side)
                self.assertEqual([r["fit_id"] for r in seed["series"]],expected_ids)
                self.assertEqual(seed["target_x"],expected_target)
                self.assertEqual(seed["reference_id"],seed["series"][0]["id"])
                self.assertEqual(seed["confirmation"],"")
                self.assertNotIn("notes",seed)
                self.assertNotIn(OLD_CONFIRMATION,str(checked))
                self.assertEqual(checked["historical_warnings"],past["snapshot"]["warnings"])
                self.assertFalse(seed["publishable"])
                self.assertTrue(seed["requires_confirmation"])
                self.assertEqual(seed["deltas"],[])
                with self.assertRaises(ValueError):
                    require_publishable(CompareSource(s),seed)
                # Only a fresh explicit explanation using ordinary Compare may
                # produce a publishable snapshot; no policy in this test saves it.
                published = build_comparison(CompareSource(s),checked["spec"]["ids"],
                                  reference_id=checked["spec"]["reference_id"],target_x=expected_target,
                                  confirmation="SYN 本次人工核对两组温度有差别，只作描述性比较")
                self.assertAlmostEqual(published["deltas"][0]["intercept"],expected_delta,delta=2e-12)
                self.assertAlmostEqual(published["deltas"][0]["slope"],0.,delta=2e-12)
                self.assertEqual([r["fit_id"] for r in published["series"]],expected_ids)
                self.assertTrue(require_publishable(CompareSource(s),published)["publishable"])
                self.assertFalse(comparison_status(CompareSource(s),past["snapshot"])["publishable"])
        self.assertEqual(s.project,original)

    def test_damaged_counterpart_archive_or_mapping_fails_only_authoritative_handoff(self):
        old = self.save_old("DC",target=2)
        receipt = self.rerun()
        s = self.s
        ds = next(d for d in s.project["datasets"] if d["id"] == self.dids[0])
        archive = ds["source"]["archive_b64"]
        ds["source"]["archive_b64"] = "YQ=="
        self.assertTrue(build_revision_candidate(s,old,receipt)["usable"])
        self.assertFalse(build_revision_candidate(s,old,receipt,verify=True)["usable"])
        ds["source"]["archive_b64"] = archive
        ds["y"][0] += 1
        self.assertFalse(build_revision_candidate(s,old,receipt,verify=True)["usable"])
        self.assertEqual(len(s.project["extra53"]["comparisons"]),2)

    def test_changed_exact_counterpart_cannot_fallback_to_newer_fit_of_equal_numbers(self):
        old = self.save_old("DC",target=2)
        receipt = self.rerun()
        s = self.s
        changed = s.preview_condition_correction(self.d_eid,mode="actual",
                         values=dict(conditions="SYN 28 °C",protocol="i-t"),
                         actor="SYN",reason="补核现有对照侧证据")
        s.commit_condition_correction(changed)
        fresh_unselected = self.fit(self.dids)
        self.assertEqual(fresh_unselected["y"],self.d_fit["y"])
        self.assertNotEqual(fresh_unselected["fit_id"],self.d_fit["fit_id"])
        report = build_revision_candidate(s,old,receipt,verify=True)
        self.assertFalse(report["usable"])
        self.assertIn("另一侧","；".join(report["blockers"]))

    def test_unrelated_or_nonmatching_receipt_is_never_reinterpreted(self):
        old = self.save_old("DC",target=2)
        receipt = self.rerun()
        s = self.s
        original_ab = s.project["extra53"]["comparisons"][0]
        self.assertFalse(build_revision_candidate(s,original_ab,receipt)["usable"])
        foreign = deepcopy(receipt)
        foreign["project_id"] = "other-project"
        self.assertFalse(build_revision_candidate(s,old,foreign)["usable"])
        forged = deepcopy(old)
        forged["notes"]["observation"] = "SYN forged"
        self.assertFalse(build_revision_candidate(s,forged,receipt)["usable"])
        extra = s.preview_identity_rebind(self.c_eid,self.did,self.aq_old,
                    actor="SYN",reason="独立人工复查又有一次新纠正")
        s.commit_identity_rebind(extra)
        self.assertIn("后续记录","；".join(build_revision_candidate(s,old,receipt)["blockers"]))
