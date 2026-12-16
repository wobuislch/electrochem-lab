"""Exact mixed-run dependence and 5.8 presentation-only digest compatibility."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from electrochem_lab.workstation.compare53 import (build_comparison, comparison_status,
                                                   list_candidates, require_publishable, validate_snapshot)
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.identity_impact58 import (identity_binding_impact, identity_snapshot,
                                                           identity_review_needed)
from electrochem_lab.workstation.service57 import Workstation57
from test_compare_adapter53 import PARAMS, register_synthetic

NOTES=dict(observation="SYN",interpretation="描述性",next_step="复核")


class ExactBindingImpactTest(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.s=Workstation57(self.root/"state")
        self.addCleanup(self.s.release_drafts)
        self.groups={}
        self.fits={}
        for i,g in enumerate("ABC"):
            e,d=register_synthetic(self.s,self.root,g,1+i*.5)
            self.groups[g]=e,d
            bid=next(x["id"] for x in self.s.lab.list("batch") if x["code"]==f"B-{g}")
            self.s.lab.save("batch",{"status":"已完成"},bid)
            self.s.confirm_conditions(e,mode="actual",values=dict(conditions="SYN 25 °C",protocol="i-t"),
                                      actor="SYN",reason="合成原始设定")
        self.s.analyze(self.groups["C"][1],PARAMS)
        self.fits["C"]=self.s.fit(self.groups["C"][1])
        self.s.analyze(self.groups["A"][1]+self.groups["B"][1],PARAMS)
        for key in "BA":
            self.fits[key]=self.s.fit(self.groups[key][1])
        self.source=CompareSource(self.s)
        self.ac=self.snapshot("A","C")
        self.bc=self.snapshot("B","C")
        self.acid=self.s.save_comparison(self.ac,NOTES)
        self.bcid=self.s.save_comparison(self.bc,NOTES)
        self.did=self.groups["B"][1][0]

    def snapshot(self, a,b):
        cands={x["fit_id"]:x["id"] for x in list_candidates(self.source)}
        return build_comparison(self.source,[cands[self.fits[i]["fit_id"]] for i in (a,b)],target_x=2)

    def retarget_with_existing_57_methods(self):
        before=identity_snapshot(self.s.project,self.did)
        target=self.s.lab.save("acquisition",dict(code="Q-new-same-ELN",name="SYN 持有依据的新采集标签",
                   experiment_id=before["experiment_id"],sample_id=before["sample_id"],
                   electrode_id=before["electrode_id"],batch_id=before["batch_id"],
                   status="已确认",method="i-t",repeat_type=before["repeat_type"],replicate_id="NEW-1"))
        self.s.lab.link_dataset(self.did,"")
        self.s.update_dataset(self.did,acquisition_id="Q-new-same-ELN",replicate_id="NEW-1")
        self.s.lab.link_dataset(self.did,target)
        return before,identity_snapshot(self.s.project,self.did)

    def test_mixed_run_exact_subsets_and_known_export_only(self):
        self.s.export_table(self.root/"SYN A calibration.csv", self.groups["A"][1],"calibration")
        self.s.export_table(self.root/"SYN affected B raw.csv",[self.did],"raw")
        other=self.root/"unregistered SYN output.csv"
        other.write_text("not a registered export",encoding="utf8")
        before=deepcopy(self.s.project)
        edge = identity_binding_impact(self.s.project,self.did)
        self.assertEqual(self.s.project,before)
        self.assertEqual(edge["experiment_id"],self.groups["B"][0])
        self.assertEqual(len(edge["results"]),1)
        self.assertEqual(edge["runs"][0]["id"],self.fits["B"]["run_id"])
        self.assertEqual(edge["runs"][0]["total_inputs"],8)
        self.assertEqual(edge["fits"][0]["id"],self.fits["B"]["fit_id"])
        self.assertEqual(edge["fits"][0]["dataset_ids"],[self.did])
        self.assertEqual(edge["unaffected_fits"][0]["id"],self.fits["A"]["fit_id"])
        self.assertEqual([r["id"] for r in edge["comparisons"]],[self.bcid])
        self.assertEqual([r["name"] for r in edge["tracked_exports"]],["SYN affected B raw.csv"])
        self.assertIn("未登记或外部文件的影响未知"," ".join(edge["limitations"]))

    def test_history_not_rewritten_and_old_workstations_keep_guard(self):
        lab=deepcopy(self.s.project["lab52"]["run_links"])
        results=deepcopy(self.s.project["results"])
        journals=deepcopy(self.s.project["extra53"])
        before,after=self.retarget_with_existing_57_methods()
        self.assertNotEqual(before["acquisition_id"],after["acquisition_id"])
        self.assertEqual(before["sha256"],after["sha256"])
        self.assertEqual(before["trace_sha256"],after["trace_sha256"])
        self.assertEqual(self.s.project["lab52"]["run_links"],lab)
        self.assertEqual(self.s.project["results"],results)
        self.assertEqual(self.s.project["extra53"],journals)
        self.assertFalse(comparison_status(self.source,self.ac)["publishable"])
        self.assertFalse(comparison_status(self.source,self.bc)["publishable"])
        edge=identity_binding_impact(self.s.project,self.did)
        self.assertTrue(edge["runs"][0]["already_history"])
        self.assertEqual(edge["runs"][0]["frozen_source"]["acquisition_id"],before["acquisition_id"])
        validate_snapshot(self.ac); validate_snapshot(self.bc)

    def test_opt_in_ignores_only_slot_transition_not_changed_science(self):
        self.s.comparison_display_independent=True
        before,after=self.retarget_with_existing_57_methods()
        self.assertNotIn("fit",self.s.project["settings"])
        self.assertTrue(comparison_status(self.source,self.ac)["publishable"])
        self.assertTrue(require_publishable(self.source,self.ac)["publishable"])
        self.assertFalse(comparison_status(self.source,self.bc)["publishable"])
        with self.assertRaises(ValueError):
            require_publishable(self.source,self.bc)
        attachment=self.root/"SYN reopened.ecl57"
        self.s.save(attachment); self.s.open(attachment)
        self.assertTrue(require_publishable(self.source,self.ac)["publishable"])
        self.assertFalse(comparison_status(self.source,self.bc)["publishable"])
        e=self.groups["A"][0]
        p=self.s.preview_condition_correction(e,mode="actual",
                  values=dict(conditions="SYN 29 °C",protocol="i-t"),actor="SYN",reason="更正 A 条件")
        self.s.commit_condition_correction(p)
        self.assertFalse(comparison_status(self.source,self.ac)["publishable"])

    def test_unchanged_slot_is_not_proof_if_archive_damaged(self):
        self.s.comparison_display_independent=True
        self.retarget_with_existing_57_methods()
        did=self.groups["A"][1][0]
        ds=next(d for d in self.s.project["datasets"] if d["id"] == did)
        self.assertTrue(require_publishable(self.source,self.ac)["publishable"])
        original=ds["source"]["archive_b64"]
        ds["source"]["archive_b64"]="YQ=="
        with self.assertRaises(ValueError):
            require_publishable(self.source,self.ac)
        ds["source"]["archive_b64"]=original
        ds["y"][0]+=1
        with self.assertRaises(ValueError):
            require_publishable(self.source,self.ac)

    def test_no_identity_guess_by_filename_or_other_run(self):
        for bad in ("曲线 1.csv",self.fits["B"]["run_id"],"unknown"):
            with self.assertRaises(ValueError):
                identity_binding_impact(self.s.project,bad)
        original=identity_snapshot(self.s.project,self.did)
        self.assertNotIn("path",original)
        # Corrupt the intended link in a detached fixture and reject an unsafe preview.
        p=deepcopy(self.s.project)
        p["lab52"]["dataset_links"][self.did]["experiment_id"]=self.groups["A"][0]
        with self.assertRaises(ValueError):
            identity_snapshot(p,self.did)


    def test_native_58_c_correction_scopes_mixed_run_and_preserves_original(self):
        from electrochem_lab.workstation.service58 import Workstation58

        # Produce a governed C execution using the genuine 5.7 follow-up route.
        note=self.s.add_research_note(self.acid,observation="SYN",tasks=["人工复做 C"],author="SYN")
        plan=self.s.commit_plan_draft(self.s.preview_plan_draft(note["tasks"][0]["id"],question="核对重复变化"))["plan_id"]
        eid=self.s.start_continuation(self.s.preview_continuation(plan))["experiment_id"]
        old=self.root/"SYN follow-up old.ecl57"
        self.s.save(old)
        original=old.read_bytes()
        v=Workstation58(self.root/"state58")
        self.addCleanup(v.release_drafts)
        v.open_legacy_copy(old)
        v.confirm_conditions(eid,mode="actual",values=dict(conditions="SYN 25 °C",protocol="i-t"),
                             actor="SYN",reason="合成 C 原条件")
        bid=v.lab.save("batch",dict(code="B-F",name="SYN C 制备",status="已完成"))
        v.update_experiment(eid,method="i-t",analyte="X",batch_id="B-F",concentration_unit="uM")
        ids=[]
        identity={}
        for j,error in enumerate((.125,-.125,-.125,.125),1):
            n=str(j)
            sid=v.lab.save("sample",dict(code="S-F"+n,name="SYN F 样品"+n,batch_id=bid))
            q=v.lab.save("electrode",dict(code="E-F"+n,name="SYN F 电极"+n,sample_id=sid,batch_id=bid))
            aid=v.lab.save("acquisition",dict(code="Q-F"+n,experiment_id=eid,sample_id=sid,electrode_id=q,
                        batch_id=bid,method="i-t",repeat_type="技术重复",replicate_id="REP-F"+n,status="已确认"))
            raw=self.root/f"F {n}.csv"
            text=["Time (s),Current (uA)"]+[f"{t},{2.5-2*j+error+(t-4)/8}" for t in range(9)]
            raw.write_text("\n".join(text)+"\n",encoding="utf8")
            did=v.import_many([raw],eid,{"method":"i-t"},per_file=[dict(concentration=j,concentration_unit="uM")],
                               acquisition_refs=[aid])[0]
            ids.append(did)
            identity[did]=(aid,sid,q)
        a=self.groups["A"][1]
        v.analyze(a+ids,PARAMS)
        fitf=v.fit(ids)
        fita=v.fit(a)
        source=CompareSource(v)
        lookup={r["fit_id"]:r["id"] for r in list_candidates(source)}
        def pick(fit):
            return build_comparison(source,[lookup[fit],lookup[self.fits["C"]["fit_id"]]],target_x=2)
        unaffected,affected=pick(fita["fit_id"]),pick(fitf["fit_id"])
        ukey,akey=[v.save_comparison(i,NOTES) for i in (unaffected,affected)]
        fid=ids[0]
        _,sid,qe=identity[fid]
        aq=v.lab.save("acquisition",dict(code="Q-F-renumbered",experiment_id=eid,sample_id=sid,electrode_id=qe,
                  batch_id=bid,method="i-t",repeat_type="技术重复",replicate_id="REP-F-CORRECT",status="已确认"))
        archived=deepcopy(v.project["lab52"]["run_links"])
        curve=deepcopy(next(d for d in v.project["datasets"] if d["id"]==fid))
        facts=deepcopy(v.project["extra531"])
        p=v.preview_identity_rebind(eid,fid,aq,reason="对照仪器记录更正误绑定",actor="SYN")
        self.assertEqual([r["id"] for r in p["impact"]["comparisons"]],[akey])
        self.assertIn(fita["fit_id"],[r["id"] for r in p["impact"]["unaffected_fits"]])
        v.commit_identity_rebind(p)
        self.assertEqual(identity_snapshot(v.project,fid)["acquisition_id"],aq)
        self.assertTrue(require_publishable(source,unaffected)["publishable"])
        self.assertFalse(comparison_status(source,affected)["publishable"])
        self.assertEqual(v.project["lab52"]["run_links"],archived)
        self.assertEqual(v.project["extra531"],facts)
        modified=next(d for d in v.project["datasets"] if d["id"]==fid)
        for key in ("source","mapping","x","y","trace_sha256","x_unit","y_unit","experiment_id"):
            self.assertEqual(modified[key],curve[key])
        self.assertEqual(old.read_bytes(),original)
        out=self.root/"SYN rebind.ecl58"
        v.save(out); v.open(out)
        self.assertEqual(v.identity_rebind_history(eid,fid)[0]["dataset_id"],fid)
        self.assertTrue(require_publishable(source,unaffected)["publishable"])
        self.assertFalse(comparison_status(source,affected)["publishable"])


        # Restoring the original label is also a correction, not retransmission
        # to a past run. Nothing silently promotes the original frozen C fit.
        first_id=identity[fid][0]
        p=v.preview_identity_rebind(eid,fid,first_id,reason="经人工复核再更正，恢复原编号",actor="SYN")
        v.commit_identity_rebind(p)
        self.assertEqual(identity_snapshot(v.project,fid)["acquisition_id"],first_id)
        self.assertTrue(identity_review_needed(v.project,fitf["run_id"],ids))
        self.assertFalse(identity_review_needed(v.project,fita["run_id"],a))
        with self.assertRaisesRegex(ValueError,"身份已更正"):
            v._current_proof(v.project,fitf["run_id"],ids)
        v._current_proof(v.project,fita["run_id"],a)
        rebuilt=identity_binding_impact(v.project,fid)
        self.assertTrue(next(r for r in rebuilt["runs"] if r["id"]==fitf["run_id"])["already_history"])
        self.assertTrue(require_publishable(source,unaffected)["publishable"])
        self.assertFalse(comparison_status(source,affected)["publishable"])
        # A genuinely new explicitly requested analysis is supported.
        v.analyze(ids,PARAMS)
        fresh=v.fit(ids)
        self.assertNotEqual(fresh["run_id"],fitf["run_id"])
        self.assertFalse(identity_review_needed(v.project,fresh["run_id"],ids))
        now={r["fit_id"]:r["id"] for r in list_candidates(source)}
        restored=build_comparison(source,[now[fresh["fit_id"]],now[self.fits["C"]["fit_id"]]],target_x=2)
        self.assertTrue(require_publishable(source,restored)["publishable"])
        self.assertFalse(comparison_status(source,affected)["publishable"])
