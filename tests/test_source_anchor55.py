"""Saved comparison to plan provenance, using only newly generated SYN data."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from electrochem_lab.workstation.compare53 import build_comparison, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.service53 import Workstation53
from electrochem_lab.workstation.service54 import Workstation54
from electrochem_lab.workstation.service55 import Workstation55
from electrochem_lab.workstation.source_anchor55 import (capture_source, source_link_status,
                                                        validate_source_anchor, _current_methods, _method)
from test_compare_adapter53 import PARAMS, make_pair, register_synthetic

NOTES=dict(observation="SYN 人工观察",interpretation="SYN 人工解释",next_step="SYN 复测")
RECIPE="SYN 模板名称不得当作研究计划事实"


class SourceAnchorTest(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)
        self.s=Workstation54(self.path/"profile")
        self.addCleanup(self.s.release_drafts)
        self.records=[]
        self.datasets=[]
        for k,label in enumerate("AB"):
            eid, ids=register_synthetic(self.s,self.path,label,1+.5*k)
            self.records.append(eid)
            self.datasets.append(ids)
            batch=next(x["id"] for x in self.s.lab.list("batch") if x["code"]=="B-"+label)
            self.s.lab.save("batch",{"status":"已完成"},batch)
            self.s.confirm_conditions(eid,mode="actual",values={"conditions":"27 °C SYN 仅为执行","protocol":"i-t SYN 实际操作版本"},
                                      actor="SYN 独立测试员",reason="SYN 只登记本次实际")
        self.s.save_workflow(RECIPE,self.datasets[0],PARAMS)
        for ids in self.datasets:
            self.s.apply_workflow(RECIPE,ids)
            self.s.fit(ids,params=PARAMS)
        stream=CompareSource(self.s)
        self.snapshot=build_comparison(stream,[r["id"] for r in list_candidates(stream)],target_x=2)
        self.eid=self.s.save_comparison(self.snapshot,NOTES)

    def test_structured_handoff_is_reproducible_and_no_identity_leak(self):
        saved=self.s.project["extra53"]["comparisons"][0]
        before=self.s.generation
        live=capture_source(self.s,self.eid)
        self.assertEqual(self.s.generation,before)
        self.assertTrue(live["can_draft"],live)
        self.assertFalse(live["verified"])
        self.assertEqual(live["status"],"current")
        a=live["anchor"]
        self.assertEqual(a["entry_digest"],saved["digest"])
        self.assertEqual(a["snapshot_digest"],saved["snapshot"]["digest"])
        self.assertEqual(validate_source_anchor(self.s.project,a),a)
        self.assertEqual([x["role"] for x in a["series"]],["A","B"])
        self.assertEqual([x["fit_id"] for x in a["series"]],[x["fit_id"] for x in self.snapshot["series"]])
        self.assertEqual([x["status"] for x in live["current_methods"]],["same_settings"]*2)
        for record in a["series"]:
            recipe=record["frozen_method"]
            self.assertEqual((recipe["time_unit"],recipe["x_unit"],recipe["y_unit"]),("s","uM","uA"))
            self.assertEqual(recipe["analysis_version"],"desktop.window/2")
            self.assertEqual(recipe["fit_version"],"desktop.calibration/2")
            self.assertIsNone(recipe["experiment_method_version"])
            self.assertEqual([recipe["options"][k] for k in ("start","end","closed")],[2,6,"both"])
        dumped=json.dumps(live,ensure_ascii=False)
        for secret in ("27 °C SYN", "SYN 实际操作版本","SYN 人工观察","SYN 独立测试员",
                       RECIPE,"曲线 1.csv",self.records[0],self.datasets[0][0]):
            self.assertNotIn(secret,dumped)
        self.assertTrue(source_link_status(self.s,a,verify=True)["verified"])
        self.assertEqual(self.s.generation,before)

    def test_after_correction_history_readable_not_publishable(self):
        a=capture_source(self.s,self.eid)["anchor"]
        corrected=self.s.preview_condition_correction(self.records[1],mode="actual",
               values={"conditions":"28 °C","protocol":"i-t SYN 实际操作版本"},
               actor="SYN 独立测试员",reason="重新核对温度")
        self.s.commit_condition_correction(corrected)
        report=source_link_status(self.s,a,verify=True)
        self.assertEqual(report["status"],"historical")
        self.assertEqual(report["anchor"],a)
        self.assertFalse(report["can_draft"])
        self.assertFalse(report["verified"])
        self.assertFalse(report["current"])

    def test_archived_bytes_verified_without_opening_instrument_original(self):
        anchor=capture_source(self.s,self.eid)["anchor"]
        outside=self.path/"A"/"曲线 1.csv"
        outside.write_text("synthetic altered outside original snapshot",encoding="utf8")
        self.assertTrue(source_link_status(self.s,anchor,verify=True)["verified"])
        self.s.project["datasets"][0]["source"]["archive_b64"]="YQ=="
        self.assertTrue(source_link_status(self.s,anchor)["can_draft"])
        tested=source_link_status(self.s,anchor,verify=True)
        self.assertFalse(tested["verified"])
        self.assertFalse(tested["can_draft"])
        self.assertEqual(tested["status"],"verification_failed")
        self.assertEqual(tested["anchor"],anchor)

    def test_missing_stable_entry_cannot_fall_back_to_latest(self):
        with self.assertRaises(ValueError):
            capture_source(self.s,self.snapshot["id"])
        copy=self.s.save_comparison(self.snapshot,NOTES)
        self.assertNotEqual(copy,self.eid)
        self.assertEqual(capture_source(self.s,self.eid)["anchor"]["entry_id"],self.eid)

    def test_validate_rejects_relinked_fits_parameters_and_bool_schema(self):
        anchor=capture_source(self.s,self.eid)["anchor"]
        trials=[{**anchor,"schema":True},{**anchor,"entry_id":self.snapshot["id"]},
                {**anchor,"project_id":"another"},{"ordinary_file":"SYN path"}]
        for key,val in (("run_id",anchor["series"][1]["run_id"]),("fit_id","some other fit"),
                        ("fit_time","2026-01-01")):
            bad=deepcopy(anchor)
            bad["series"][0][key]=val
            trials.append(bad)
        bad=deepcopy(anchor)
        bad["series"][0]["frozen_method"]["options"]["start"]=1.0
        trials.append(bad)
        for invalid in trials:
            with self.assertRaises(ValueError):
                validate_source_anchor(self.s.project,invalid)
        same=self.path/"重开副本.ecl54"
        self.s.save(same)
        self.s.open(same)
        self.assertEqual(source_link_status(self.s,anchor)["anchor"],anchor)

    def test_current_workflow_is_separate_not_an_automatic_replacement(self):
        report=capture_source(self.s,self.eid)
        old=deepcopy(self.s.project)
        anchor=report["anchor"]
        old["workflows"][RECIPE]["analysis"]["start"]=3
        now=_current_methods(old,anchor)
        self.assertEqual(now[0]["status"],"changed_settings")
        self.assertEqual(now[0]["recipe"]["options"]["start"],3)
        self.assertEqual(anchor["series"][0]["frozen_method"]["options"]["start"],2)
        # Even a display-name reuse cannot resolve the same reference.
        old["lab52"]["workflow_ids"][RECIPE]="f"*32
        self.assertEqual(_current_methods(old,anchor)[0]["status"],"unavailable")

    def test_unsupported_method_unit_or_version_is_not_guessed(self):
        original=self.snapshot["series"][0]
        native=self.snapshot["native_records"][0]
        for key,value in (("analysis_algorithm","unknown"),("fit_algorithm","2"),("window_unit","ms"),
                          ("fit_method","wls"),("weighted",True),("parameters",{"sample_id":"SYN"})):
            x=deepcopy(original)
            x["settings"][key]=value
            self.assertIsNone(_method(x,native))
        self.assertIsNone(_method({**original,"method":"EIS"},native))
        self.assertIsNone(_method({**original,"native_y_unit":"V"},native))
        self.assertIsNone(_method(original,{**native,"workflow_id":"A recorded filename"}))


    def test_legacy_comparison_is_readable_as_a_clue_but_cannot_create_a_plan(self):
        path=self.path/"legacy"
        path.mkdir()
        old=Workstation53(path/"state")
        self.addCleanup(old.release_drafts)
        make_pair(old,path)
        source=CompareSource(old)
        snap=build_comparison(source,[r["id"] for r in list_candidates(source)],target_x=2)
        self.assertEqual(snap["schema"],"ecl.compare.1")
        key=old.save_comparison(snap,NOTES)
        original=path/"SYN old.ecl53"
        old.save(original)
        baseline=original.read_bytes()
        self.s.open_legacy_copy(original)
        report=capture_source(self.s,key,verify=True)
        self.assertEqual(report["status"],"historical")
        self.assertFalse(report["can_draft"])
        self.assertFalse(report["verified"])
        self.assertEqual(validate_source_anchor(self.s.project,report["anchor"]),report["anchor"])
        self.assertEqual(original.read_bytes(),baseline)

    def test_actual_55_plan_commit_rechecks_archive_and_preserves_old_source(self):
        infile=self.path/"SYN copied from 5.4.ecl54"
        self.s.save(infile)
        baseline=infile.read_bytes()
        candidate=Workstation55(self.path/"55 state")
        self.addCleanup(candidate.release_drafts)
        candidate.open_legacy_copy(infile)
        note=candidate.add_research_note(self.eid,observation="合成观察，B 偏移",hypotheses="有两种解释",
                evidence_gaps="尚缺跨制备验证",tasks=["另做 C 批"],author="SYN")
        tid=note["tasks"][0]["id"]
        proposal=candidate.preview_plan_draft(tid,question="拟用新电极验证是否存在偏移")
        self.assertEqual(proposal["initial"]["conditions"],"")
        self.assertEqual(proposal["initial"]["parameters"],[])
        source=candidate.project["datasets"][0]["source"]
        archived=source["archive_b64"]
        source["archive_b64"]="YQ=="
        before=deepcopy(candidate.project)
        with self.assertRaises(ValueError):
            candidate.commit_plan_draft(proposal)
        self.assertEqual(candidate.project,before)
        self.assertEqual(candidate.research_task(tid)["state"],"open")
        source["archive_b64"]=archived
        result=candidate.commit_plan_draft(proposal)
        self.assertEqual(result["source_anchor"],note["source_anchor"])
        self.assertEqual(result["task_state"],"converted")
        self.assertEqual(len(candidate.project["experiments"]),2)
        self.assertEqual(len(candidate.project["datasets"]),8)
        self.assertEqual(infile.read_bytes(),baseline)
        out=self.path/"C 原始回链.ecl55"
        candidate.save(out)
        candidate.open(out)
        self.assertEqual(candidate.source_for_plan(result["plan_id"])["source_anchor"],note["source_anchor"])
