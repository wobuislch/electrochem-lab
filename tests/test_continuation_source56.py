"""5.6 read-only continuation provenance with generated SYN data."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from electrochem_lab.workstation.compare53 import build_comparison, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.continuation_source56 import inspect_continuation, plan_source_health
from electrochem_lab.workstation.service55 import Workstation55
from electrochem_lab.workstation.service56 import Workstation56
from test_compare_adapter53 import PARAMS, register_synthetic

NOTES=dict(observation="合成响应差异",interpretation="不能判为机理",next_step="待独立验证")


class ContinuationSourceTest(TestCase):
    def setUp(self):
        root=TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root=Path(root.name)
        self.s=Workstation55(self.root/"state")
        self.addCleanup(self.s.release_drafts)
        self.eids=[]
        for i,tag in enumerate("AB"):
            eid,ids=register_synthetic(self.s,self.root,tag,1+.5*i)
            self.eids.append(eid)
            bid=next(row["id"] for row in self.s.lab.list("batch") if row["code"]=="B-"+tag)
            self.s.lab.save("batch",{"status":"已完成"},bid)
            self.s.confirm_conditions(eid,mode="actual",values=dict(conditions="26 °C SYN",protocol="i-t"),
                                      actor="SYN",reason="SYN 合成源条件")
            self.s.analyze(ids,PARAMS)
            self.s.fit(ids)
        a=CompareSource(self.s)
        comparison=build_comparison(a,[x["id"] for x in list_candidates(a)],target_x=2)
        self.entry=self.s.save_comparison(comparison,NOTES)
        self.note=self.s.add_research_note(self.entry,observation="合成观测",hypotheses="低浓度变化待定",
                  evidence_gaps="缺跨批验证",tasks=["用 C 验证是否再现偏移"],author="SYN")
        self.task=self.note["tasks"][0]["id"]
        self.line=self.s.commit_plan_draft(self.s.preview_plan_draft(self.task,name="SYN 后续",question="区分暂时偏移与结构偏移",
                                conditions="C 拟定 31 °C",method="i-t SYN 拟定方案",method_version="SYN 方法 1"))
        self.plan=self.line["plan_id"]

    def read(self, verify=False):
        return inspect_continuation(self.s,self.plan,verify=verify)

    def test_exact_pinned_question_and_empty_execution_no_state_changes(self):
        baseline=deepcopy(self.s.project)
        rev=self.s.generation
        selected=self.read()
        self.assertTrue(selected["can_start"])
        self.assertFalse(selected["verified"])
        self.assertEqual(selected["source_task"],dict(id=self.task,text="用 C 验证是否再现偏移"))
        self.assertEqual(selected["lineage"]["initial"]["purpose"],"区分暂时偏移与结构偏移")
        self.assertEqual(selected["lineage"]["source_anchor"]["entry_id"],self.entry)
        self.assertEqual(selected["current_plan"]["conditions"],"C 拟定 31 °C")
        self.assertEqual(selected["current_plan"]["method_version"],"SYN 方法 1")
        self.assertEqual(selected["executions"],[])
        checked=self.read(verify=True)
        self.assertTrue(checked["can_start"])
        self.assertTrue(checked["verified"])
        self.assertNotIn("26 °C SYN",json.dumps(checked,ensure_ascii=False))
        self.assertEqual(self.s.generation,rev)
        self.assertEqual(self.s.project,baseline)

    def test_stable_id_not_current_name_duplicate_or_task_revision(self):
        same=self.s.lab.save("plan",dict(name="SYN 后续",code="decoy",status="已计划"))
        for bad in (same,self.task,self.entry,"SYN 后续"):
            with self.assertRaises(ValueError):
                inspect_continuation(self.s,bad)
        self.assertEqual(self.read()["current_plan"]["id"],self.plan)

    def test_current_edited_plan_does_not_rewrite_frozen_purpose_or_version(self):
        self.s.lab.save("plan",dict(conditions="C 改拟 40 °C",purpose="重新表述"),self.plan)
        report=self.read()
        self.assertTrue(report["lineage"]["current_edited"])
        self.assertEqual(report["lineage"]["initial"]["conditions"],"C 拟定 31 °C")
        self.assertEqual(report["lineage"]["initial"]["purpose"],"区分暂时偏移与结构偏移")
        self.assertEqual(report["lineage"]["method_version"],"SYN 方法 1")
        self.assertEqual(report["current_plan"]["conditions"],"C 改拟 40 °C")
        self.assertIsNone(report["current_plan"]["method_version"])
        self.assertEqual(report["executions"],[])

    def test_preserved_legacy_multiple_executions_not_implicitly_selected(self):
        ra=self.s.lab.start(self.plan,dict(code="EXEC-01",conditions="旧 ELN 无凭证文字"))
        rb=self.s.lab.start(self.plan,dict(code="EXEC-02"))
        self.s.confirm_conditions(rb,mode="partial",values=dict(conditions="C 可核 35 °C"),
                                  actor="SYN",reason="其余仍未核")
        report=self.read()
        self.assertFalse(report["can_start"])
        items={e["record_id"]:e for e in report["executions"]}
        self.assertEqual(set(items),{ra,rb})
        self.assertEqual(items[ra]["condition_status"],"unconfirmed")
        self.assertIsNone(items[ra]["actual_evidence"])
        self.assertTrue(items[ra]["needs_actual_confirmation"])
        self.assertEqual(items[rb]["condition_status"],"partial")
        self.assertFalse(items[rb]["has_confirmed_actual"])
        self.assertNotIn("selected_record_id",report)
        self.s.confirm_conditions(ra,mode="actual",values=dict(conditions="C 实测 33 °C",protocol="i-t"),
                                  actor="SYN",reason="模拟核对")
        self.assertTrue(next(x for x in self.read()["executions"] if x["id"]==ra)["has_confirmed_actual"])

    def test_source_becomes_historical_without_mutating_c_or_its_execution(self):
        rid=self.s.lab.start(self.plan)
        self.s.confirm_conditions(rid,mode="actual",values=dict(conditions="C 实测 32 °C",protocol="i-t"),
                                  actor="SYN",reason="独立模拟 C 凭证")
        original=self.read()["lineage"]
        change=self.s.preview_condition_correction(self.eids[1],mode="actual",
                  values=dict(conditions="28 °C SYN",protocol="i-t"),actor="SYN",reason="复查 B")
        self.s.commit_condition_correction(change)
        baseline=deepcopy(self.s.project)
        row=self.read(verify=True)
        self.assertEqual(row["source_status"]["status"],"historical")
        self.assertFalse(row["can_start"])
        self.assertFalse(row["verified"])
        self.assertEqual(row["lineage"],original)
        self.assertTrue(row["executions"][0]["has_confirmed_actual"])
        self.assertEqual(self.s.project,baseline)

    def test_archive_verification_uses_its_internal_bytes_only(self):
        old=self.root/"A"/"曲线 1.csv"
        old.write_text("SYN outside archive; shouldn't be opened",encoding="utf8")
        self.assertTrue(self.read(verify=True)["verified"])
        self.s.project["datasets"][0]["source"]["archive_b64"]="YQ=="
        self.assertTrue(self.read()["can_start"])
        bad=self.read(verify=True)
        self.assertEqual(bad["source_status"]["status"],"verification_failed")
        self.assertFalse(bad["can_start"])
        self.assertFalse(bad["verified"])
        self.assertEqual(bad["executions"],[])

    def test_cancelled_and_paused_plans_not_startable_kept_visible(self):
        for state in ("已暂停","已取消","待复核","已完成"):
            self.s.lab.save("plan",{"status":state},self.plan)
            live=self.read()
            self.assertFalse(live["can_start"])
            self.assertEqual(live["current_plan"]["status"],state)
            self.assertEqual(live["source_status"]["status"],"current")
            self.assertEqual(live["executions"],[])

    def test_save_reopen_and_read_only_source_health(self):
        report=self.read()
        out=self.root/"SYN C provenance.ecl55"
        self.s.save(out)
        self.s.open(out)
        self.assertEqual(self.read()["lineage"],report["lineage"])
        health=plan_source_health(self.s,self.plan)
        self.assertEqual((health["task_id"],health["note_id"],health["comparison_entry_id"]),
                         (self.task,self.note["id"],self.entry))
        self.assertTrue(health["current"])
        self.assertFalse(health["verified"])

    def test_tampered_draft_not_followed_even_if_name_matches(self):
        self.s.project["extra55"]["plan_drafts"][0]["initial"]["purpose"]="mutated"
        with self.assertRaises(ValueError):
            self.read()


    def _copy_to_56(self):
        old=self.root/"SYN old work.ecl55"
        self.s.save(old)
        preserved=old.read_bytes()
        c=Workstation56(self.root/"state56")
        self.addCleanup(c.release_drafts)
        c.open_legacy_copy(old)
        self.assertEqual(old.read_bytes(),preserved)
        return c,old,preserved

    def test_real_56_start_has_no_unapproved_conditions_and_reopens(self):
        c,old,preserved=self._copy_to_56()
        before=deepcopy(c.project)
        rev=c.generation
        p=c.preview_continuation(self.plan)
        self.assertEqual(c.project,before)
        self.assertEqual(c.generation,rev)
        out=c.start_continuation(p)
        new=out["experiment_id"]
        record=c.lab.get("record",new)
        self.assertEqual(record["planned_snapshot"]["conditions"],"C 拟定 31 °C")
        for key in ("conditions","parameters","protocol","batch_id","sample_ids"):
            self.assertFalse(record.get(key))
        report=c.inspect_continuation(self.plan)
        self.assertEqual([v["record_id"] for v in report["executions"]],[new])
        self.assertEqual(report["executions"][0]["condition_status"],"unconfirmed")
        self.assertFalse(report["can_start"])
        self.assertEqual(len(c.project["experiments"]),len(before["experiments"])+1)
        self.assertEqual(c.project["datasets"],before["datasets"])
        self.assertEqual(c.project["extra55"],before["extra55"])
        self.assertEqual(c.project["extra531"],before["extra531"])
        with self.assertRaises(ValueError):
            c.start_continuation(p)
        with self.assertRaises(ValueError):
            c.lab.start(self.plan)
        same=self.root/"SYN next session.ecl56"
        c.save(same); c.open(same)
        self.assertEqual(c.inspect_continuation(self.plan)["executions"],report["executions"])
        self.assertEqual(old.read_bytes(),preserved)

    def test_real_56_commit_rejects_source_corruption_and_stale_plan(self):
        c,_,_=self._copy_to_56()
        p=c.preview_continuation(self.plan)
        c.lab.save("plan",{"conditions":"C 修改拟定值"},self.plan)
        before=deepcopy(c.project)
        with self.assertRaises(ValueError):
            c.start_continuation(p)
        self.assertEqual(c.project,before)
        p=c.preview_continuation(self.plan)
        c.project["datasets"][0]["source"]["archive_b64"]="YQ=="
        before=deepcopy(c.project)
        with self.assertRaises(ValueError):
            c.start_continuation(p)
        self.assertEqual(c.project,before)
        self.assertEqual(c.project["extra56"]["continuations"],[])
