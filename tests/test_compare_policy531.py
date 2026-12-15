"""Candidate 5.3.1 comparison, with deterministic generated raw CSV only."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.compare53 import (build_comparison, comparison_status, list_candidates,
                                                   require_publishable, validate_snapshot)
from electrochem_lab.workstation.compare_output53 import export_comparison
from electrochem_lab.workstation.service53 import Workstation53
from electrochem_lab.workstation.service531 import Workstation531
from test_compare_adapter53 import PARAMS, make_pair, register_synthetic

NOTES=dict(observation="合成观察", interpretation="仅描述性", next_step="独立重做")
REASON="两组设计有意使用不同缓冲体系"


class Comparison531(TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.w=Workstation531(self.root/"state")
        self.addCleanup(self.w.release_drafts)
        self.src=CompareSource(self.w)
        self.confirmed={}
        self.groups={}
        self.fits={}

    def setup_pair(self, *, modes=("as_planned", "as_planned"),
                   protocols=("i-t","i-t"), temperatures=("25 °C","25 °C"),
                   states=("已完成","已完成"), records=("已完成","已完成"),
                   repeat="技术重复", additional=None):
        for n,tag in enumerate("AB"):
            eid, ids=register_synthetic(self.w,self.root,tag,1+.5*n)
            self.groups[tag]=eid,ids
            lab=self.w.lab
            batch=next(x for x in lab.list("batch") if x["code"]=="B-"+tag)
            lab.save("batch",{"status":states[n]},batch["id"])
            lab.save("record",{"status":records[n]},eid)
            if modes[n]=="as_planned":
                lab.save("record",{"conditions":"25 °C","change_reason":""},eid)
            # This is the ELN legacy field. It is not an attestation.
            if modes[n]!="as_planned" and protocols[n] and protocols[n]!="i-t":
                lab.save("record",{"protocol":protocols[n]},eid)
            if modes[n]:
                values={} if modes[n]=="as_planned" else dict(conditions=temperatures[n])
                if modes[n]!="as_planned" and protocols[n]:
                    values["protocol"]=protocols[n]
                self.confirmed[tag]=self.w.confirm_conditions(
                    eid, mode=modes[n], values=values, actor="合成核对员", reason="合成条件证据")
            if tag=="B" and repeat!="技术重复":
                # Correct via explicitly unlink/rebind; never overwrite bound duplicate semantics.
                for did, acq in zip(ids, sorted((a for a in lab.list("acquisition")
                                      if a["experiment_id"]==eid), key=lambda a:a["code"]), strict=True):
                    lab.link_dataset(did,"")
                    lab.save("acquisition",{"repeat_type":repeat},acq["id"])
                    self.w.update_dataset(did,replicate_type=repeat)
                    lab.link_dataset(did,acq["id"])
        if additional:
            additional()
        self.refit()
        return self.comparison()

    def refit(self):
        for tag,(_,ids) in self.groups.items():
            self.w.analyze(ids,PARAMS)
            self.fits[tag] = self.w.fit(ids)

    def comparison(self, confirmation=""):
        labels={i["fit_id"]:i["id"] for i in list_candidates(self.src)}
        selected=[self.fits[tag]["fit_id"] for tag in "AB"]
        return build_comparison(self.src,[labels[i] for i in selected],target_x=2,confirmation=confirmation)

    def save_reopen(self):
        target=self.root/"科研测试 531.ecl531"
        self.w.save(target)
        self.w.open(target)

    def assert_blocked(self, snap, *, eligibility="draft", code):
        self.assertEqual(snap["schema"],"ecl.compare.2")
        self.assertEqual(snap["eligibility"],eligibility)
        self.assertIn(code,{d["code"] for d in snap["blocker_details"]})
        self.assertFalse(snap["compatible"])
        self.assertFalse(snap["publishable"])
        self.assertFalse(snap["deltas"])
        self.assertFalse(comparison_status(self.src,snap)["publishable"])
        with self.assertRaises(ValueError):
            self.w.save_comparison(snap,NOTES)
        for ext in ("csv", "xlsx", "svg", "pdf", "png"):
            dest=self.root/f"禁止.{ext}"
            with self.assertRaises(ValueError):
                export_comparison(dest,snap,service=self.src,notes=NOTES)
            self.assertFalse(dest.exists())

    def test_publish_reopen_and_frozen_attestation(self):
        snap=self.setup_pair()
        self.assertEqual(snap["eligibility"],"publishable")
        self.assertEqual((snap["series"][0]["observed"],snap["series"][1]["observed"]),
                         (-3.125,-2.625))
        self.assertEqual(snap["deltas"][0]["observed"],.5)
        self.assertAlmostEqual(snap["series"][0]["r2"],320/321,delta=2e-12)
        # The published record carries explicit evidence, not a guessed legacy condition.
        self.assertIn("25 °C",snap["series"][1]["sources"][0]["conditions"])
        self.assertNotIn("26 °C",snap["series"][1]["sources"][0]["conditions"])
        self.assertEqual(snap["series"][1]["sources"][0]["actual_protocol"],"i-t")
        self.assertEqual(snap["series"][1]["sources"][0]["condition_evidence"],self.confirmed["B"])
        self.w.save_comparison(snap,NOTES)
        self.save_reopen()
        item=self.w.project["extra53"]["comparisons"][0]
        self.assertEqual(item["snapshot"],snap)
        self.assertTrue(require_publishable(self.src,snap)["publishable"])

    def test_plan_unconfirmed_stays_out_of_actual_columns(self):
        snap=self.setup_pair(modes=("as_planned",None))
        self.assert_blocked(snap,code="condition_pending")
        b=snap["series"][1]["sources"][0]
        self.assertEqual(b["planned_conditions"],"25 °C")
        self.assertNotEqual(b["frozen_analysis_input"],{})
        self.assertEqual(b["conditions"],"")
        self.assertEqual(b["actual_protocol"],"")
        self.assertEqual(b["method_evidence"]["protocol_recorded"],"i-t")
        self.assertEqual(b["condition_status"],"unconfirmed")
        self.save_reopen()
        self.assert_blocked(self.comparison(),code="condition_pending")

    def test_partial_not_a_waiver_and_invalid_placeholder(self):
        self.assert_blocked(self.setup_pair(modes=("as_planned","partial")),code="condition_pending")
        eid=self.groups["B"][0]
        for missing in ("温度待核","未知","pH=待确认"):
            with self.assertRaises(ValueError):
                self.w.confirm_conditions(eid,mode="actual",
                    values={"conditions":missing,"protocol":"i-t"},actor="合成核对员",reason="合成")
        b=self.comparison(confirmation="不同方案仍不可用")
        self.assert_blocked(b,code="condition_pending")

    def test_failed_preparation_is_diagnostic_only(self):
        s=self.setup_pair(states=("已完成","失败"))
        self.assert_blocked(s,eligibility="diagnostic",code="batch_failed")
        self.assertTrue(all(r["batch_status"]=="失败" for r in s["series"][1]["sources"]))
        self.save_reopen()
        self.assert_blocked(self.comparison(),eligibility="diagnostic",code="batch_failed")

    def test_failed_experiment_is_diagnostic_not_new_valid_history(self):
        s=self.setup_pair(records=("已完成","失败"))
        self.assert_blocked(s,eligibility="diagnostic",code="experiment_failed")
        self.assertEqual(comparison_status(self.src,s)["eligibility"],"diagnostic")

    def test_failed_prepare_after_saved_fit_invalidates_without_rewriting_source(self):
        snap=self.setup_pair()
        self.w.save_comparison(snap,NOTES)
        lab=self.w.lab
        bid=snap["series"][1]["sources"][0]["batch_id"]
        lab.save("batch",{"status":"失败"},bid)
        self.assertEqual(comparison_status(self.src,snap)["eligibility"],"historical")
        self.assertFalse(comparison_status(self.src,snap)["publishable"])
        self.save_reopen()
        self.assertEqual(self.w.project["extra53"]["comparisons"][0]["snapshot"],snap)
        self.assertFalse(comparison_status(self.src,snap)["publishable"])

    def test_batch_pending_not_diagnostic(self):
        self.assert_blocked(self.setup_pair(states=("已完成","待复核")),code="batch_pending")

    def test_explicit_protocol_not_optional_for_ordinary_output(self):
        s=self.setup_pair(modes=("as_planned","actual"),protocols=("i-t",None))
        self.assert_blocked(s,code="method_pending")
        self.assertEqual(s["series"][1]["sources"][0]["method_evidence"]["protocol_recorded"],"i-t")

    def test_repeat_pending_fails_closed(self):
        snap=self.setup_pair(repeat="待确认")
        self.assert_blocked(snap,code="repeat_pending")

    def test_repeat_export_copy_fails_closed(self):
        self.assert_blocked(self.setup_pair(repeat="同一采集不同导出"),code="repeat_copy")

    def test_unconfirmed_acquisition_holds_the_group(self):
        def pending():
            lab=self.w.lab
            eid=self.groups["A"][0]
            row=next(a for a in lab.list("acquisition") if a["experiment_id"]==eid)
            lab.save("acquisition",{"status":"待复核"},row["id"])
        self.assert_blocked(self.setup_pair(additional=pending),code="acquisition_pending")

    def test_actual_protocol_difference_needs_nonplaceholder_reason(self):
        self.assertFalse(self.setup_pair(modes=("actual","actual"),
                         protocols=("i-t · acetate pH 4.5","i-t · PBS pH 7.4"))["publishable"])
        self.assertTrue(self.comparison()["requires_confirmation"])
        self.assertFalse(self.comparison(confirmation="待补")["publishable"])
        confirmed=self.comparison(confirmation=REASON)
        self.assertTrue(require_publishable(self.src,confirmed)["publishable"])
        self.assertEqual(confirmed["confirmation"],REASON)
        self.assertIn("pH 7.4",confirmed["series"][1]["sources"][0]["actual_protocol"])
        self.w.save_comparison(confirmed,NOTES)
        self.save_reopen()
        self.assertTrue(require_publishable(self.src,confirmed)["publishable"])


    def test_assumed_plan_method_cannot_erase_written_ph_change(self):
        def different_method():
            for tag, pH in zip("AB", ("4.5", "7.4"), strict=True):
                self.w.lab.save("record", {"protocol":f"i-t pH {pH}"}, self.groups[tag][0])
        s=self.setup_pair(additional=different_method)
        self.assert_blocked(s,code="method_conflict")
        self.assertEqual(s["series"][1]["sources"][0]["actual_protocol"],"")
        self.assertIn("pH 7.4",s["series"][1]["sources"][0]["method_evidence"]["protocol_recorded"])

    def test_explicit_actual_method_can_differ_from_untouched_prefill(self):
        s=self.setup_pair(modes=("as_planned","actual"),protocols=("i-t","i-t · PBS pH 7.4"),
                          additional=lambda:self.w.lab.save("record",{"protocol":"i-t"},self.groups["B"][0]))
        self.assertFalse(s["blockers"])
        self.assertTrue(self.comparison(confirmation=REASON)["publishable"])

    def test_same_preparation_batch_is_not_a_cross_batch_validation(self):
        self.setup_pair()
        records=deepcopy(self.src.comparison_records())
        common=records[0]["sources"][0]["batch_id"]
        for row in records[1]["sources"]:
            row["batch_id"]=common
        class SharedBatch:
            comparison_policy=2
            project_id=self.src.project_id

            def comparison_records(self):
                return records

        provider=SharedBatch()
        snap=build_comparison(provider,[x["id"] for x in list_candidates(provider)],target_x=2)
        self.assertTrue(snap["publishable"])
        self.assertEqual(snap["counts"]["batch"],1)
        self.assertEqual(snap["overlap"]["batch"],1)
        self.assertTrue(any("同一制备批次内" in w for w in snap["warnings"]))

    def test_actual_value_difference_needs_confirmation(self):
        before=self.setup_pair(modes=("as_planned","actual"),temperatures=("25 °C","26 °C"))
        self.assertFalse(before["publishable"]); self.assertTrue(before["requires_confirmation"])
        self.assertFalse(before["blockers"])
        self.assertTrue(self.comparison(confirmation="B 组实际高 1 °C")["publishable"])

    def test_late_confirmation_does_not_promote_an_old_run(self):
        before=self.setup_pair(modes=("as_planned",None))
        self.assert_blocked(before,code="condition_pending")
        eid=self.groups["B"][0]
        self.w.confirm_conditions(eid,mode="actual", values={"conditions":"25 °C","protocol":"i-t"},
                                  actor="合成核对员",reason="晚于计算")
        self.assert_blocked(self.comparison(),eligibility="historical",code="condition_pending")
        self.refit()
        self.assertTrue(self.comparison()["publishable"])

    def test_corrected_evidence_reopen_keeps_history_blocking_ordinary_output(self):
        before=self.setup_pair()
        self.w.save_comparison(before,NOTES)
        eid=self.groups["A"][0]
        self.w.confirm_conditions(eid,mode="actual",values={"conditions":"27 °C","protocol":"i-t"},
                                  actor="合成核对员",reason="按原始记录改正")
        self.save_reopen()
        self.assertEqual(comparison_status(self.src,before)["eligibility"],"historical")
        self.assertEqual(self.w.project["extra53"]["comparisons"][0]["snapshot"],before)
        for ext in ("csv","xlsx","svg","pdf","png"):
            file=self.root/f"stale.{ext}"
            with self.assertRaises(ValueError):
                export_comparison(file,before,service=self.src,notes=NOTES)
            self.assertFalse(file.exists())

    def test_late_matrix_event_not_retroactive(self):
        snap=self.setup_pair()
        did=snap["series"][1]["sources"][0]["dataset_id"]
        rid=snap["series"][1]["run_id"]
        capsule=self.w.project["extra531"]["run"][rid][did]
        self.assertIsNone(capsule["matrix"])
        # For safety never trust later mutable matrix entries here; the production
        # service's matrix mutation protocol is covered by the matrix integration.
        b=snap["series"][1]["sources"][0]
        later=dict(event_id="LATER", action="replace", project_id=self.src.project_id,
                   confirmed_at="2026-12-16T00:00:00+00:00", experiment_id=b["experiment_id"],
                   sample_id=b["sample_id"],batch_id=b["batch_id"],plan_id=b["plan_id"])
        history=self.w.project["extra53"]["matrix"].setdefault("history",[])
        history.append(later)
        try:
            now=self.comparison()
            self.assertNotIn("event_id",now["series"][1]["sources"][0])
            self.assertTrue(comparison_status(self.src,snap)["publishable"])
        finally:
            history.pop()

    def test_true_legacy_archive_is_still_readable_only(self):
        legacy=Workstation53(self.root/"old-state")
        self.addCleanup(legacy.release_drafts)
        eids, sets, fits=make_pair(legacy,self.root)
        src=CompareSource(legacy)
        old=build_comparison(src,[r["id"] for r in list_candidates(src)],target_x=2)
        self.assertTrue(old["publishable"])
        legacy.save_comparison(old,NOTES)
        side=self.root/"legacy.ecl53"
        legacy.save(side)
        old_bytes=side.read_bytes()
        self.w.open_legacy_copy(side)
        self.assertEqual(self.w.project["extra53"]["comparisons"][0]["snapshot"],old)
        validate_snapshot(old)
        self.assertEqual(comparison_status(self.src,old)["eligibility"],"historical")
        with self.assertRaises(ValueError):
            require_publishable(self.src,old)
        from_copy=build_comparison(self.src,[r["id"] for r in list_candidates(self.src)],target_x=2)
        self.assert_blocked(from_copy,eligibility="historical",code="historical_evidence")
        self.assertEqual(from_copy["series"][0]["sources"][0]["conditions"],"")
        self.assertEqual(side.read_bytes(),old_bytes)

