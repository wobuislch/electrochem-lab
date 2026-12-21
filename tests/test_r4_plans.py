"""D01/D02 component and native-service checks, using only disposable synthetic data."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from electrochem_lab.desktop import project as core
from electrochem_lab.v60.r4_plans import OrdinaryPlans
from electrochem_lab.workstation.lab_trace import LabTrace
from electrochem_lab.workstation.service5_20 import Workstation520
from electrochem_lab.workstation import resume520


class R4PlanTests(unittest.TestCase):
    def setUp(self):
        requested = os.environ.get("ECL_R4_TEST_TMP")
        root = Path(requested).resolve(strict=True) if requested else None
        t=TemporaryDirectory(prefix="r4-syn-",dir=root)
        self.addCleanup(t.cleanup)
        self.t=Path(t.name)
        self.f=self.t/"blank.ecl5_17"
        self.s=self._service()
        self.s.new("离线科研题目-水凝胶",purpose="核对任意课题的起始空白流程")
        self.a=OrdinaryPlans(self.s)
        self.pid=self.s.project["id"]

    def _service(self):
        s=Workstation520(self.t/"profile")
        self.addCleanup(s.release_drafts)
        return s

    def _plan(self,name="先核对材料批次",**opts):
        return self.a.create_plan(self.pid,name=name,purpose="验证按确切计划恢复",**opts)

    def _start(self,pid,**opts):
        return self.a.start(self.a.read_plan(self.pid,pid),confirmed=True,**opts)

    def _open(self,path=None):
        s=self._service()
        s.open(path or self.f)
        return s,OrdinaryPlans(s)

    def _save(self):
        self.s.save(self.f)

    def _assert_no_science(self,s):
        self.assertEqual(s.project["extra53"]["comparisons"],[])
        self.assertEqual(s.project["extra515"]["followup_reviews"],[])
        self.assertEqual(s.project["extra56"]["continuations"],[])

    def test_d01_blank_day_one_same_name_precise_cold_continue_and_day_two(self):
        self.a.set_question(self.pid,question="湿度是否影响合成电流？",hypothesis="可能受湿度影响")
        a=self._plan(name="首日同名计划",conditions="计划 25 °C",method="i-t")
        b=self._plan(name="首日同名计划",conditions="另案 40 °C",method="OCP")
        self.assertNotEqual(a,b)
        self.assertEqual(self.a.position().state,"unsaved")
        self.assertEqual([v.plan_id for v in self.a.list_plans(self.pid)],[a,b])
        view=self.a.read_plan(self.pid,a)
        self.assertEqual(view.project_question,"湿度是否影响合成电流？")
        self.assertTrue(view.can_start)
        with self.assertRaises(ValueError):
            self.a.start(view)
        self.assertEqual(self.s.experiments,[])
        eid=self.a.start(view,confirmed=True)
        actual=self.s.lab.get("record",eid)
        self.assertEqual((actual["plan_id"],actual["planned_snapshot"]["conditions"]),(a,"计划 25 °C"))
        for k,value in (("conditions",""),("steps",""),("protocol",""),("parameters",[])):
            self.assertEqual(actual[k],value)
        self.assertIsNone(self.s.condition_evidence(eid))
        self.assertEqual(self.a.read_plan(self.pid,b).executions,())
        self._save()
        old=self.f.read_bytes()
        self.assertEqual(self.a.pin(a,self.a.position()).plan_id,a)
        self.assertEqual(old,self.f.read_bytes())
        self._assert_no_science(self.s)
        s,session=self._open()
        pos=session.position()
        self.assertEqual((pos.state,pos.plan_id),("ready",a))
        self.assertEqual(s.project["id"],self.pid)
        day2=session.read_plan(self.pid,pos.plan_id)
        self.assertEqual([e.execution_id for e in day2.executions],[eid])
        self.assertEqual(day2.executions[0].actual_state,"unconfirmed")
        self.assertIsNone(day2.executions[0].actual_conditions)
        s.lab.save("record",dict(change_reason="合成例：实际室温 23°C"),eid)
        result=s.confirm_conditions(eid,mode="actual",values=dict(conditions="实际 23 °C",protocol="i-t"),
                                     actor="Synthetic",reason="Check real confirmation in an isolated fixture")
        batch=s.lab.save("batch",dict(name="合成批次",code="SYN-B"))
        sample=s.lab.save("sample",dict(name="合成样品",code="SYN-S",batch_id=batch))
        electrode=s.lab.save("electrode",dict(name="合成电极",code="SYN-E",sample_id=sample,batch_id=batch))
        acquisition=s.lab.save("acquisition",dict(name="合成采集",code="SYN-Q",experiment_id=eid,
               sample_id=sample,batch_id=batch,electrode_id=electrode,method="i-t",
               status="已确认",repeat_type="独立样品",replicate_id="SYN-R1"))
        raw=self.t/"native-synthetic.csv";raw.write_text("t/s,i/uA\n0,1\n1,2\n2,3\n",encoding="utf-8")
        orig=sha256(raw.read_bytes()).hexdigest()
        did=s.import_file(raw,eid,dict(x=0,y=1,header_row=0,method="i-t"))
        s.lab.link_dataset(did,acquisition)
        s.save()
        s3,session3=self._open()
        self.assertEqual(session3.position().plan_id,a)
        after=session3.read_plan(self.pid,a)
        e,=after.executions
        self.assertEqual((e.planned_conditions,e.actual_conditions,e.actual_protocol,e.actual_id),
                         ("计划 25 °C","实际 23 °C","i-t",result["evidence_id"]))
        self.assertEqual((e.dataset_ids,e.acquisition_ids),((did,),(acquisition,)))
        self.assertEqual(session3.read_plan(self.pid,b).executions,())
        saved=s3.project["lab52"]["dataset_links"][did]
        self.assertEqual((saved["sample_id"],saved["electrode_id"],saved["batch_id"]),
                         (sample,electrode,batch))
        self.assertEqual(session3.inspect_source(after,eid,did).external_state,"ok")
        self.assertEqual((orig,sha256(raw.read_bytes()).hexdigest(),s3.datasets[0]["source"]["sha256"]),
                         (orig,orig,orig))
        self._assert_no_science(s3)

    def test_d02_failure_pause_unconfirmed_source_and_retry(self):
        pid=self._plan(conditions="计划 25 °C",method="i-t")
        pause=self._plan(status="已暂停")
        self.assertEqual(self.a.read_plan(self.pid,pause).todos[0].code,"deferred_plan")
        with self.assertRaises(ValueError):
            self._start(pause)
        eid=self._start(pid)
        self.s.lab.save("record",dict(status="失败",change_reason="合成：电子读数中止",
                         anomalies="仪器离线",next_step="补做独立实验"),eid)
        file=self.t/"failed-syn.txt";file.write_text("disposable log",encoding="utf-8")
        aid=LabTrace(self.s).attach("record",eid,file)
        no_data=self.a.read_plan(self.pid,pid)
        self.assertEqual({t.code for t in no_data.todos},{"failed","actual_pending","not_acquired"})
        e,=no_data.executions
        self.assertEqual(e.attachment_ids,(aid,))
        aid2=self.s.lab.save("acquisition",dict(name="尚未补录电极",code="SYN-Q2",
                              experiment_id=eid,method="i-t",status="待确认"))
        no_import=self.a.read_plan(self.pid,pid)
        self.assertEqual({t.code for t in no_import.todos},
                         {"failed","actual_pending","not_imported","electrode_unknown","acquisition_unconfirmed"})
        raw=self.t/"missing-syn.csv";raw.write_text("t/s,i/uA\n0,1\n1,2\n2,3\n",encoding="utf-8")
        did=self.s.import_file(raw,eid,dict(x=0,y=1,header_row=0,method="i-t"))
        before=self.a.read_plan(self.pid,pid)
        self.assertTrue(any(i.code=="source_unchecked" and i.object_id==did for i in before.todos))
        raw.rename(self.t/"moved-syn.csv")  # synthetic temp fixture only
        with patch("electrochem_lab.v60.r4_plans._check_digest",side_effect=AssertionError("no Home path reads")):
            self.a.read_plan(self.pid,pid)
        self.assertEqual(self.a.inspect_source(before,eid,did).external_state,"missing")
        self.assertEqual(self.a.inspect_source(before,eid,did).archive_state,"recorded")
        exp_before=self.s.lab.get("record",eid)
        s2id=self._start(pid,retry_of=eid)
        self.assertNotEqual(s2id,eid)
        self.assertEqual(self.s.lab.get("record",s2id)["followup_of"],eid)
        self.assertEqual(self.s.lab.get("record",eid),exp_before)
        self.assertEqual(self.a.read_plan(self.pid,pid).executions[0].attachment_ids,(aid,))
        self.assertEqual(self.s.lab.get("acquisition",aid2).get("electrode_id",""),"")
        self._save()
        loaded,reader=self._open()
        self.assertEqual({e.execution_id for e in reader.read_plan(self.pid,pid).executions},{eid,s2id})
        self._assert_no_science(loaded)

    def test_ordinary_pin_is_formal_and_independent_cas(self):
        p=self._plan()
        self._save()
        same_base=self.a.position()
        unsaved=self._plan()
        with self.assertRaises(ValueError):
            self.a.pin(unsaved,self.a.position())
        self.assertEqual(self.a.position().revision,same_base.revision)
        with self.assertRaises(ValueError):
            self.a.pin(p,same_base)
        self.s.save()
        oldest=self.a.position()
        s2,v2=self._open()
        observed=v2.position()
        new=self.a.pin(p,self.a.position())
        self.assertFalse(v2.delivery_current(observed))
        with self.assertRaises(ValueError):
            v2.clear(observed)
        with self.assertRaises(ValueError):
            self.a.pin(p,oldest)
        self.assertEqual(v2.clear(v2.position()).state,"none")
        self.assertEqual(self.a.position().state,"none")
        self.assertNotEqual(new.revision,self.a.position().revision)

    def test_same_path_replacement_save_as_and_recovery_do_not_inherit_marker(self):
        p=self._plan()
        self._save()
        self.a.pin(p,self.a.position())
        old_pos=self.a.position()
        copy=self.t/"save-as.ecl5_17"
        self.s.save(copy)
        self.assertEqual(self.a.position().state,"none")
        s_old,v_old=self._open()
        observed=v_old.position()
        self.assertEqual(observed.plan_id,p)
        s_old.lab.save("plan",dict(name="未正式保存改名"),p)
        s_old.autosave()
        draft=s_old.draft_path
        detached=self._service()
        detached.restore(draft)
        self.assertEqual(OrdinaryPlans(detached).position().state,"unsaved")
        gone=self._service()
        gone.new("同路径替换另一个课题")
        new=self.t/"replacement.ecl5_17";gone.save(new)
        shutil.copyfile(new,self.f)
        self.assertFalse(v_old.delivery_current(observed))
        with self.assertRaises(ValueError):
            v_old.clear(observed)
        self.assertEqual(v_old.position().state,"unavailable")
        self.assertFalse(self.a.delivery_current(old_pos))
        _,new_window=self._open()
        self.assertEqual(new_window.position().state,"stale")


    def test_partial_evidence_does_not_inherit_planned_or_unreviewed_actual_text(self):
        p=self._plan(conditions="计划温度 25 °C",method="i-t")
        e=self._start(p)
        self.s.lab.save("record",dict(status="已完成",conditions="暂写文字，不是确认依据"),e)
        initial=self.a.read_plan(self.pid,p)
        self.assertEqual((initial.executions[0].actual_state,initial.executions[0].actual_conditions),
                         ("unconfirmed",None))
        confirmation=self.s.confirm_conditions(e,mode="partial",
            values=dict(parameters=[dict(name="只核温度",value="22",unit="°C")]),
            actor="Synthetic",reason="Only one known condition can be confirmed")
        actual=self.a.read_plan(self.pid,p)
        r,=actual.executions
        self.assertEqual((r.actual_state,r.planned_conditions,r.actual_conditions,r.actual_id),
                         ("partial","计划温度 25 °C",None,confirmation["evidence_id"]))
        self.assertEqual(r.actual_parameters,(("只核温度","22","°C"),))
        self.assertIn("actual_pending",{i.code for i in actual.todos})
        self._save()
        _,reopen=self._open()
        self.assertIsNone(reopen.read_plan(self.pid,p).executions[0].actual_conditions)

    def test_formal_identity_cache_uses_no_reparse_on_clean_open_but_dirty_cold_is_checked(self):
        p=self._plan()
        self._save()
        self.a.pin(p,self.a.position())
        s,reader=self._open()
        with patch("electrochem_lab.v60.r4_plans._exact_formal",side_effect=AssertionError("no clean reparse")):
            self.assertEqual(reader.position().plan_id,p)
            self.assertEqual(reader.position().plan_id,p)
        unsaved=reader.create_plan(self.pid,name="尚未保存的计划")
        cold=OrdinaryPlans(s)  # no previous snapshot to certify this dirty copy
        self.assertEqual(cold.position().plan_id,p)
        with self.assertRaises(ValueError):
            cold.pin(unsaved,cold.position())
        self.assertEqual(cold.position().plan_id,p)

    def test_saved_rename_location_stable_but_unrelated_id_never_substituted(self):
        p=self._plan()
        self._save()
        self.a.pin(p,self.a.position())
        self.s.lab.save("plan",dict(name="保存过的同计划新名称"),p)
        self.s.save()
        ss,other=self._open()
        self.assertEqual(other.position().plan_id,p)
        self.assertEqual(other.read_plan(ss.project["id"],p).summary.name,"保存过的同计划新名称")
        with self.assertRaises(ValueError):
            other.read_plan(self.pid,"f"*32)
        self.assertLess(len(core.load_project(self.f)["history"]),20)

