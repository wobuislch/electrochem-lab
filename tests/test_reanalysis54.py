"""Phase 5.4: use real 5.4 service, real CSV parser, unchanged numerical core."""
from concurrent.futures import CancelledError
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation.compare53 import build_comparison, comparison_status, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.compare_output53 import export_comparison
from electrochem_lab.workstation.reanalysis54 import (apply_reanalysis, preview_reanalysis,
                                                      reanalysis_candidates, validate_reanalysis, _seal)
from electrochem_lab.workstation.service54 import Workstation54
from test_compare_adapter53 import PARAMS, register_synthetic

NOTES=dict(observation="合成", interpretation="描述性比较", next_step="重复核验")


class TargetedReanalysisTest(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.service=Workstation54(self.root/"state")
        self.addCleanup(self.service.release_drafts)
        self.group={}
        self.fits={}
        for j, tag in enumerate("AB"):
            eid, ids=register_synthetic(self.service,self.root,tag,1+.5*j)
            self.group[tag]=(eid,ids)
            lab=self.service.lab
            bid=next(x["id"] for x in lab.list("batch") if x["code"]=="B-"+tag)
            lab.save("batch",{"status":"已完成"},bid)
            self.service.confirm_conditions(eid,mode="actual",values=dict(conditions="25 °C",protocol="i-t"),
                                            actor="合成核对者",reason="合成原始条件")
            self.service.analyze(ids,PARAMS)
            self.fits[tag]=self.service.fit(ids)
        self.original=self.combine(self.fits["A"]["fit_id"],self.fits["B"]["fit_id"])
        self.service.save_comparison(self.original,NOTES)

    def combine(self,a,b,confirmation=""):
        provider=CompareSource(self.service)
        choices={r["fit_id"]:r["id"] for r in list_candidates(provider)}
        return build_comparison(provider,[choices[a],choices[b]],target_x=2,confirmation=confirmation)

    def correction(self, mode="actual"):
        eid,_=self.group["B"]
        preview=self.service.preview_condition_correction(eid,mode=mode,
            values=dict(conditions="26 °C",protocol="i-t"),actor="合成核对者",reason="复读原仪器记录")
        return self.service.commit_condition_correction(preview)

    def target(self, item, tag="B"):
        fit=self.fits[tag]
        return preview_reanalysis(self.service,item["id"],fit["run_id"],fit["fit_id"])

    def test_preserve_A_and_B_old_but_bind_new_B_after_confirm(self):
        a,b=self.fits["A"],self.fits["B"]
        old=deepcopy(self.service.project["lab52"]["run_links"])
        e=self.correction()
        listing=reanalysis_candidates(self.service,e["id"])
        self.assertEqual(len(listing),1)
        self.assertTrue(listing[0]["can_apply"],listing[0]["blockers"])
        self.assertNotIn(a["fit_id"],[p["fit_id"] for p in listing])
        self.assertFalse(self.target(e,"A")["can_apply"])
        self.assertFalse(comparison_status(CompareSource(self.service),self.original)["publishable"])
        with self.assertRaises(ValueError):
            self.service.fit(self.group["B"][1])
        d=apply_reanalysis(self.service,listing[0])
        self.assertEqual(d["dataset_ids"],self.group["B"][1])
        self.assertNotEqual(d["run_id"],b["run_id"])
        self.assertNotEqual(d["fit_id"],b["fit_id"])
        self.assertEqual(d["source_fit_id"],b["fit_id"])
        self.assertEqual(d["new_evidence_id"],e["new"]["evidence_id"])
        self.assertEqual(frozenset(d["previous_evidence_ids"]),{e["previous"]["evidence_id"]})
        for rid,v in old.items():
            self.assertEqual(self.service.project["lab52"]["run_links"][rid],v)
        old_hit=self.original["series"][1]["sources"][0]
        view=self.service.source_current_evidence(self.original,old_hit)
        self.assertEqual(view["at_analysis"],old_hit)
        self.assertEqual(view["current"]["condition_evidence"],e["new"])
        self.assertTrue(view["current_source_found"])
        self.assertIn("condition_evidence",view["changed_fields"])
        self.assertEqual(view["corrections"][0]["id"],e["id"])
        new=self.combine(a["fit_id"],d["fit_id"],confirmation="按更正后的实际条件作有意对照")
        self.assertTrue(new["publishable"])
        self.assertEqual(new["deltas"][0]["observed"],.5)
        self.assertAlmostEqual(new["deltas"][0]["slope"],0,delta=2e-12)
        self.assertEqual(new["series"][0]["sources"][0]["condition_evidence"],
                         self.original["series"][0]["sources"][0]["condition_evidence"])
        self.assertIn("26 °C",new["series"][1]["sources"][0]["conditions"])
        self.service.save_comparison(new,NOTES)
        destination=self.root/"新工程.ecl54"
        self.service.save(destination)
        self.service.open(destination)
        self.assertEqual(self.service.project["extra54"]["reanalysis"],[d])
        self.assertEqual(self.service.project["extra53"]["comparisons"][0]["snapshot"],self.original)
        self.assertTrue(comparison_status(CompareSource(self.service),new)["publishable"])
        self.assertFalse(comparison_status(CompareSource(self.service),self.original)["publishable"])

    def test_partial_correction_cannot_create_a_new_result(self):
        event=self.correction(mode="partial")
        snapshot=deepcopy(self.service.project)
        p=self.target(event)
        self.assertFalse(p["can_apply"])
        self.assertTrue(any("完整实际条件" in why for why in p["blockers"]))
        with self.assertRaises(ValueError):
            apply_reanalysis(self.service,p)
        self.assertEqual(snapshot,self.service.project)

    def test_stale_and_forged_previews_make_no_writes(self):
        event=self.correction()
        p=self.target(event)
        altered={**p,"params":{"start":0,"end":8}}
        with self.assertRaisesRegex(ValueError,"预览"):
            apply_reanalysis(self.service,altered)
        self.service.lab.save("record",{"notes":"newer"},self.group["A"][0])
        snapshot=deepcopy(self.service.project)
        with self.assertRaisesRegex(ValueError,"预览"):
            apply_reanalysis(self.service,p)
        self.assertEqual(snapshot,self.service.project)

    def test_error_in_fit_does_not_publish_run_or_retire_previous_result(self):
        p=self.target(self.correction())
        snapshot=deepcopy(self.service.project)
        with patch("electrochem_lab.workstation.reanalysis54.analysis.calibrate",side_effect=ValueError("模拟拟合失败")):
            with self.assertRaisesRegex(ValueError,"模拟拟合失败"):
                apply_reanalysis(self.service,p)
        self.assertEqual(snapshot,self.service.project)

    def test_cancel_after_first_curve_has_no_watchdog_side_effect(self):
        p=self.target(self.correction())
        snapshot=deepcopy(self.service.project)
        observed=[]
        with self.assertRaises(CancelledError):
            apply_reanalysis(self.service,p,on_progress=lambda n,total:observed.append(n),
                             should_cancel=lambda:bool(observed))
        self.assertEqual(observed,[1])
        self.assertEqual(snapshot,self.service.project)

    def test_source_and_concentration_changes_require_manual_analysis(self):
        p=self.target(self.correction())
        did=p["dataset_ids"][0]
        self.service.update_dataset(did,concentration=42)
        p=self.target(self.service.condition_corrections()[0])
        before=deepcopy(self.service.project)
        with self.assertRaisesRegex(ValueError,"浓度"):
            apply_reanalysis(self.service,p)
        self.assertEqual(self.service.project,before)

    def test_resealed_lineage_cannot_point_to_A(self):
        d=apply_reanalysis(self.service,self.target(self.correction()))
        wrong={**d,"source_fit_id":self.fits["A"]["fit_id"],"source_run_id":self.fits["A"]["run_id"]}
        wrong.pop("digest")
        self.service.project["extra54"]["reanalysis"][0]=_seal(wrong)
        with self.assertRaises(ValueError):
            validate_reanalysis(self.service.project)

    def test_scope_can_select_B_fit_from_run_with_unrelated_A_curves(self):
        both=self.group["A"][1]+self.group["B"][1]
        self.service.analyze(both,PARAMS)
        fit=self.service.fit(self.group["B"][1])
        self.fits["B"]=fit
        event=self.correction()
        p=self.target(event)
        self.assertTrue(p["can_apply"],p)
        d=apply_reanalysis(self.service,p)
        self.assertEqual(d["dataset_ids"],self.group["B"][1])
        self.assertEqual(len(self.service.project["lab52"]["run_links"][d["run_id"]]["inputs"]),4)

    def test_same_correction_and_parent_fit_do_not_create_duplicate_work(self):
        event=self.correction()
        apply_reanalysis(self.service,self.target(event))
        again=self.target(event)
        self.assertFalse(again["can_apply"])
        self.assertIn("已从这一原拟合重算","".join(again["blockers"]))
        with self.assertRaises(ValueError):
            apply_reanalysis(self.service,again)
        self.assertEqual(len(self.service.project["extra54"]["reanalysis"]),1)

    def test_display_rename_does_not_make_science_stale(self):
        source=self.original["series"][0]["sources"][0]
        self.service.lab.save("sample",{"name":"合成 改显示名"},source["sample_id"])
        now=self.service.source_current_evidence(self.original,source)
        self.assertIn("sample",now["changed_fields"])
        self.assertEqual(now["current"]["sample_id"],source["sample_id"])
        self.assertTrue(comparison_status(CompareSource(self.service),self.original)["publishable"])

    def test_expired_snapshot_cannot_export_by_any_normal_format(self):
        self.correction()
        for ext in ("csv","xlsx","svg","png","pdf"):
            out=self.root/f"旧结果.{ext}"
            with self.assertRaises(ValueError):
                export_comparison(out,self.original,service=CompareSource(self.service),notes=NOTES)
            self.assertFalse(out.exists())

    def test_concurrent_edit_survives_but_does_not_publish_reanalysis(self):
        p=self.target(self.correction())
        runs=set(self.service.project["lab52"]["run_links"])
        def on_progress(n,total):
            if n==1:
                aid=self.group["A"][0]
                self.service.lab.save("record",{"notes":"保留并发写入"},aid)
        with self.assertRaisesRegex(ValueError,"任务期间"):
            apply_reanalysis(self.service,p,on_progress=on_progress)
        self.assertEqual(self.service.lab.get("record",self.group["A"][0])["notes"],"保留并发写入")
        self.assertEqual(set(self.service.project["lab52"]["run_links"]),runs)
        self.assertEqual(self.service.project["extra54"]["reanalysis"],[])

