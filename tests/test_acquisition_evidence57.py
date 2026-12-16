"""Exact execution data edges and independent internal hash checks, using only SYN files."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation.acquisition_evidence57 import inspect_acquisitions, verify_archive
from electrochem_lab.workstation.service56 import Workstation56
from electrochem_lab.workstation.service57 import Workstation57
from electrochem_lab.workstation.compare53 import build_comparison, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from test_compare_adapter53 import PARAMS, register_synthetic


class AcquisitionEvidence57(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.s=Workstation56(self.root/"state")
        self.addCleanup(self.s.release_drafts)
        self.a,self.da=register_synthetic(self.s,self.root,"A",1)
        self.b,self.db=register_synthetic(self.s,self.root,"B",1.5)
        for batch in self.s.lab.list("batch"):
            self.s.lab.save("batch",{"status":"已完成"},batch["id"])

    def summary(self):
        return inspect_acquisitions(self.s,self.a)

    def test_registered_curves_and_same_basenames_are_not_same_identity(self):
        before=deepcopy(self.s.project)
        rev=self.s.generation
        with patch("electrochem_lab.workstation.acquisition_evidence57.core.archived_bytes",
                   side_effect=AssertionError("initial view must not decode")), patch(
               "electrochem_lab.workstation.acquisition_evidence57.core.trace_digest",
               side_effect=AssertionError("initial view must not hash curves")):
            row=self.summary()
        self.assertTrue(row["minimum_ready"])
        self.assertEqual(row["unbound_dataset_ids"],[])
        self.assertEqual(row["conflicted_dataset_ids"],[])
        self.assertEqual(row["counts"]["linked_datasets"],4)
        self.assertEqual(row["counts"]["acquisition_records"],4)
        self.assertIsNone(row["counts"]["independent_n"])
        self.assertEqual({d for a in row["items"] for d in a["dataset_ids"]},set(self.da))
        for acq in row["items"]:
            self.assertEqual(acq["status"],"已确认")
            self.assertTrue(acq["identity_complete"])
            self.assertTrue(acq["sample_id"] and acq["electrode_id"] and acq["batch_id"])
            self.assertEqual(acq["datasets"][0]["archive_state"],"unverified")
            self.assertEqual(acq["datasets"][0]["duplicate_source_count"],0)
            self.assertEqual(acq["datasets"][0]["duplicate_trace_count"],0)
            self.assertNotIn("path",acq["datasets"][0])
        self.assertEqual(before,self.s.project)
        self.assertEqual(rev,self.s.generation)

    def test_unbound_curve_remains_separate_after_explicit_internal_verification(self):
        self.s.lab.link_dataset(self.da[0],"")
        a=self.summary()
        self.assertFalse(a["minimum_ready"])
        self.assertIn(self.da[0],a["unbound_dataset_ids"])
        self.assertNotIn(self.da[0],[did for r in a["items"] for did in r["dataset_ids"]])
        v=verify_archive(self.s,self.a,self.da[0])
        self.assertTrue(v["verified"])
        self.assertFalse(v["external_access"])
        self.assertFalse(v["reparsed"])
        self.assertEqual(self.summary()["unbound_dataset_ids"],[self.da[0]])

    def test_distinct_files_linking_same_acquisition_do_not_add_acquisition(self):
        old=self.summary()["items"][0]
        dst=self.root/"another SYN export.csv"
        src=self.root/"A"/"曲线 1.csv"
        dst.write_bytes(src.read_bytes())
        separate=self.s.import_many([dst],self.a,{"method":"i-t"},
                per_file=[dict(concentration=1,concentration_unit="uM")],acquisition_refs=[old["acquisition_id"]])[0]
        r=self.summary()
        self.assertEqual(r["counts"]["acquisition_records"],4)
        self.assertEqual(r["counts"]["linked_datasets"],5)
        r=next(x for x in r["items"] if x["id"]==old["id"])
        self.assertEqual(set(r["dataset_ids"]),{self.da[0],separate})
        self.assertEqual({c["duplicate_source_count"] for c in r["datasets"]},{1})
        self.assertTrue(any("多个" in msg for msg in r["issues"]))
        data=next(d for d in self.s.project["datasets"] if d["id"]==separate)
        del data["trace_sha256"]
        held=self.summary()
        self.assertFalse(held["minimum_ready"])
        rr=next(q for q in held["items"] if q["id"]==old["id"])
        self.assertFalse(rr["minimum_ready"])
        self.assertTrue(any("映射数据摘要" in msg for msg in rr["issues"]))


    def test_public_bind_rejects_cross_record_and_reader_does_not_guess(self):
        acq=self.summary()["items"][0]["acquisition_id"]
        with self.assertRaises(ValueError):
            self.s.lab.link_dataset(self.db[0],acq)
        links=self.s.project["lab52"]["dataset_links"]
        links[self.da[0]]={**links[self.db[0]],"id":self.da[0],"dataset_id":self.da[0]}
        links[self.db[1]]["acquisition_id"]=acq
        r=self.summary()
        self.assertFalse(r["minimum_ready"])
        self.assertEqual(r["conflicted_dataset_ids"],[self.da[0]])
        self.assertEqual(r["counts"]["cross_scope_conflicts"],1)
        self.assertEqual(r["counts"]["linked_datasets"],3)
        self.assertNotIn(self.db[1],str(r))
        with patch("electrochem_lab.workstation.acquisition_evidence57.core.archived_bytes",
                   side_effect=AssertionError("conflict before hash")), self.assertRaises(ValueError):
            verify_archive(self.s,self.a,self.da[0])


    def test_unknown_repeat_or_failed_preparation_does_not_clear_minimum(self):
        lab=self.s.lab
        for aid,did in zip([r["id"] for r in self.summary()["items"]],self.da,strict=True):
            lab.link_dataset(did,"")
            lab.save("acquisition",{"repeat_type":"待确认"},aid)
            self.s.update_dataset(did,replicate_type="待确认")
            lab.link_dataset(did,aid)
        row=self.summary()
        self.assertFalse(row["minimum_ready"])
        self.assertEqual(row["counts"]["confirmed_acquisition_records"],4)
        self.assertTrue(all(any("重复类别" in x for x in r["issues"]) for r in row["items"]))
        bid=row["items"][0]["batch_id"]
        lab.save("batch",{"status":"失败"},bid)
        self.assertTrue(all(r["batch_status"]=="失败" for r in self.summary()["items"]))

    def test_precise_internal_archives_and_mapped_digest_are_independent(self):
        # Alter only the temp test instrument file, not the frozen archive.
        outside=self.root/"A"/"曲线 1.csv"
        outside.write_text("SYN external file is no longer identical",encoding="utf8")
        rev=self.s.generation
        with patch.object(Path,"open",side_effect=AssertionError("verification cannot open external files")):
            status=verify_archive(self.s,self.a,self.da[0])
        self.assertTrue(status["verified"])
        self.assertIn("不重解析",status["scope"])
        self.assertEqual(self.s.generation,rev)
        data=self.s.project["datasets"][0]
        data["y"][0] += 1
        status=verify_archive(self.s,self.a,self.da[0])
        self.assertEqual((status["archive_state"],status["trace_state"]),("verified","mismatch"))
        self.assertFalse(status["verified"])
        data["source"]["archive_b64"]="YQ=="
        status=verify_archive(self.s,self.a,self.da[0])
        self.assertEqual((status["archive_state"],status["trace_state"]),("mismatch","mismatch"))
        self.assertFalse(status["verified"])
        del data["trace_sha256"]
        self.assertEqual(verify_archive(self.s,self.a,self.da[0])["trace_state"],"missing")

    def test_exact_id_ownership_for_verify(self):
        d=self.da[0]
        for e,target in ((self.a,self.db[0]),(self.b,d),(self.a,"曲线 1.csv"),("fixture unknown",d)):
            with self.assertRaises(ValueError):
                verify_archive(self.s,e,target)
        with self.assertRaises(ValueError):
            inspect_acquisitions(self.s,"合成实验 A")

    def test_save_reopen_keeps_no_unpersisted_check_claim(self):
        did=self.da[0]
        self.assertTrue(verify_archive(self.s,self.a,did)["verified"])
        p=self.root/"SYN 质量凭证.ecl56"
        self.s.save(p); self.s.open(p)
        row=self.summary()
        hit=next(d for acq in row["items"] for d in acq["datasets"] if d["id"]==did)
        self.assertEqual(hit["archive_state"],"unverified")
        self.assertTrue(verify_archive(self.s,self.a,did)["verified"])


    def test_real_57_c_handoff_reads_first_then_keeps_operator_actions_explicit(self):
        s=self.s
        for eid,ids in ((self.a,self.da),(self.b,self.db)):
            s.confirm_conditions(eid,mode="actual",values=dict(conditions="SYN 25 °C",protocol="i-t"),
                                 actor="SYN",reason="单独核验")
            s.analyze(ids,PARAMS)
            s.fit(ids)
        adapter=CompareSource(s)
        snap=build_comparison(adapter,[r["id"] for r in list_candidates(adapter)],target_x=2)
        prior=s.save_comparison(snap,dict(observation="SYN",interpretation="仅描述性",next_step="补独立验证"))
        note=s.add_research_note(prior,observation="SYN",tasks=["SYN 再核 C 批"],author="SYN")
        cplan=s.commit_plan_draft(s.preview_plan_draft(note["tasks"][0]["id"],question="该偏移是否复现"))["plan_id"]
        ce=s.start_continuation(s.preview_continuation(cplan))["experiment_id"]
        old=self.root/"SYN 已开始 C.ecl56"
        s.save(old)
        original=old.read_bytes()
        c=Workstation57(self.root/"state57")
        self.addCleanup(c.release_drafts)
        c.open_legacy_copy(old)
        self.assertFalse(c.inspect_execution_review(ce)["minimum_ready"])
        c.confirm_conditions(ce,mode="actual",values=dict(conditions="SYN 26 °C",protocol="i-t"),
                             actor="SYN",reason="独立 C 条件")
        batch=c.lab.save("batch",dict(code="C-1",name="C 新制备",status="已完成"))
        sample=c.lab.save("sample",dict(code="S-C",name="仅 C 样品",batch_id=batch))
        electrode=c.lab.save("electrode",dict(code="E-C",name="仅 C 电极",sample_id=sample,batch_id=batch))
        acq=c.lab.save("acquisition",dict(code="Q-C",experiment_id=ce,sample_id=sample,electrode_id=electrode,
                       batch_id=batch,method="i-t",repeat_type="技术重复",replicate_id="SYN-C1",status="已确认"))
        raw=self.root/"C SYN file.csv"
        raw.write_text("\n".join(("Time (s),Current (uA)","0,-1","1,-2","2,-3","")),encoding="utf8")
        did=c.import_many([raw],ce,{"method":"i-t"},per_file=[dict(concentration=2,concentration_unit="uM")])[0]
        support=c.inspect_execution_review(ce)
        self.assertIn(did,support["acquisition"]["unbound_dataset_ids"])
        self.assertFalse(support["minimum_ready"])
        self.assertTrue(c.verify_execution_archive(ce,did)["verified"])
        self.assertFalse(c.inspect_execution_review(ce)["minimum_ready"])
        with self.assertRaises(ValueError):
            c.verify_execution_archive(ce,self.da[0])
        c.lab.link_dataset(did,acq)
        expected=deepcopy(c.project)
        row=c.inspect_execution_review(ce)
        self.assertTrue(row["minimum_ready"],row["blockers"])
        self.assertEqual(row["orig_id"],prior)
        self.assertEqual(row["acquisition"]["items"][0]["dataset_ids"],[did])
        self.assertIn("仍待单独核验",row["status_message"])
        self.assertTrue(c.verify_execution_archive(ce,did)["verified"])
        self.assertEqual(expected,c.project)
        self.assertEqual(old.read_bytes(),original)
