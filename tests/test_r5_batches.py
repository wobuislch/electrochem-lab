"""R5 staged synthetic service E01/E02. Override ECL_R5_TEST_TMP for a custom temporary directory."""
from concurrent.futures import CancelledError
from fractions import Fraction as Q
from hashlib import sha256
import math
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from electrochem_lab.desktop import project
from electrochem_lab.v60.r5_batches import BatchWorkflows
from electrochem_lab.workstation.service5_20 import Workstation520


def csv(min_step=1, hi=8, intercept=3, *, ms=False, nano=False):
    ts = [Q(k)*min_step for k in range(int(hi/min_step)+1)]
    name = f"T/{'ms' if ms else 's'},Current/{'nA' if nano else 'uA'}\n"
    raw = "".join(f"{float(t*(1000 if ms else 1)):g},"
                  f"{float((intercept-2*t)*(1000 if nano else 1)):g}\n" for t in ts)
    return (name+raw).encode(),ts


class R5Tests(unittest.TestCase):
    def setUp(self):
        where=os.environ.get("ECL_R5_TEST_TMP")
        root=Path(where).resolve(strict=True) if where else None
        folder=TemporaryDirectory(prefix="r5-syn-",dir=root)
        self.addCleanup(folder.cleanup)
        self.t=Path(folder.name)
        self.s=self.make_service()
        source=self.s
        source.new("合成来源 A")
        old_id=source.project["id"]
        old_file=self.file("source-a.csv",csv(intercept=1)[0])
        old_experiment=source.lab.save("record",dict(name="OLD-EXPERIMENT",status="已完成"))
        old_dataset=source.import_file(old_file,old_experiment,dict(x=0,y=1,header_row=0,method="i-t"))
        source.update_dataset(old_dataset,sample_id="NEVER-COPY-A",electrode_id="NEVER-COPY-E",
                              batch_id="NEVER-COPY-B",acquisition_id="NEVER-COPY-Q")
        old_method=source.save_workflow("OLD-METHOD-DISPLAY",[old_dataset],dict(
            start=2,end=6,closed="both",read_time=2.25,max_abs_slope=2.01,max_noise_sd=.01,
            min_duration_s=4,limit_unit="uA",limit_time_unit="s"))
        doc=self.t/"source.a.ecl5_17"
        source.save(doc)
        old_project=doc.read_bytes()
        card=self.t/"portable.ecmethod"
        source.write_method_export(source.preview_method_export(old_method),card)
        self.assertEqual(doc.read_bytes(),old_project)
        self.assertNotIn(b"NEVER-COPY",card.read_bytes())
        self.assertNotIn(old_id.encode(),card.read_bytes())
        self.assertNotIn(old_file.name.encode(),card.read_bytes())
        self.s.new("合成目的批次 EP")
        self.pid=self.s.project["id"]
        self.info=self.s.commit_method_import(self.s.preview_method_import(card),"目的方法")
        self.wid=self.info["workflow_id"]
        self.batch=self.s.lab.save("batch",dict(name="目的批次",code="B-C",status="已完成"))
        self.eid=self.s.lab.save("record",dict(name="目标执行",status="已完成"))
        self.written=[]
        self.dpath=self.t/"destination.ecl5_17"
        self.a=BatchWorkflows(self.s)
        self.rawcard=card.read_bytes()

    def make_service(self):
        s=Workstation520(self.t/"profile")
        self.addCleanup(s.release_drafts)
        return s

    def file(self,name,raw):
        p=self.t/name
        p.write_bytes(raw)
        return p

    def target(self,tag,raw,*,eid=None,batch=None,xu="s",yu="uA"):
        e,b=eid or self.eid,batch or self.batch
        sample=self.s.lab.save("sample",dict(name=f"sample-{tag}",batch_id=b))
        electrode=self.s.lab.save("electrode",dict(name=f"electrode-{tag}",sample_id=sample,batch_id=b))
        acq=self.s.lab.save("acquisition",dict(name=f"acquisition-{tag}",code=f"Q-{tag}",
            experiment_id=e,batch_id=b,sample_id=sample,electrode_id=electrode,method="i-t",
            status="已确认",repeat_type="独立样品",replicate_id=f"R-{tag}"))
        f=self.file(f"{tag}.csv",raw)
        d=self.s.import_file(f,e,dict(x=0,y=1,header_row=0,method="i-t",x_unit=xu,y_unit=yu))
        self.s.lab.link_dataset(d,acq)
        self.written.append((f,raw))
        return d,acq,sample,electrode

    def save(self):
        self.s.save(self.dpath)

    def preview(self,*dids,api=None,**kwargs):
        return (api or self.a).preview(self.pid,self.wid,self.batch,dids,**kwargs)

    def assert_originals(self):
        for p,b in self.written:
            self.assertEqual(sha256(p.read_bytes()).digest(),sha256(b).digest())

    def test_e01_native_transfer_formula_unit_conversion_and_short_window(self):
        good_ts=csv(Q(1,4),intercept=3,ms=True,nano=True)
        c,ca,cs,ce=self.target("C",good_ts[0])
        short,*_=self.target("short",csv(Q(1,4),Q(23,4),ms=True,nano=True)[0])
        incompatible,*_=self.target("nA",csv(Q(1,4),intercept=7,ms=True,nano=True)[0],yu="nA")
        self.save()
        frozen=project._dump(self.s.project)
        preview=self.preview(c,short,incompatible)
        c_row,short_row,unit_row=preview.rows
        self.assertEqual([c_row.status,short_row.status,unit_row.status],["eligible","failed","failed"])
        self.assertEqual((c_row.target.x_unit,c_row.target.y_unit,c_row.target.source_x_unit,c_row.target.source_y_unit),
                         ("s","uA","ms","nA"))
        oracle=[Q(3)-2*t for t in good_ts[1] if 2<=t<=6]
        expected=sum(oracle)/len(oracle)
        expected_var=sum((y-expected)**2 for y in oracle)/(len(oracle)-1)
        self.assertEqual((c_row.n,c_row.sampling_s,c_row.mean,c_row.unit,c_row.point),
                         (len(oracle),.25,float(expected),"uA",-1.5))
        self.assertEqual(project._dump(self.s.project),frozen)
        self.assertEqual(self.s.project["results"],[])
        self.assertIn("模板区间",short_row.reason)
        self.assertIn("单位",unit_row.reason)
        with self.assertRaises(ValueError):
            self.a.execute(preview,[c])
        with self.assertRaises(ValueError):
            self.a.execute(preview,[c,short],confirmed=True)
        self.assertTrue(self.a.validate_current(preview))
        done=self.a.execute(preview,[c],confirmed=True)
        self.assertEqual((done.dataset_ids,done.state),((c,),"session"))
        receipt=self.a.receipt(self.pid,done.run_id)
        self.assertEqual((receipt.dataset_ids,receipt.state),((c,),"session"))
        row,=self.s.project["results"]
        self.assertTrue(math.isclose(row["raw_stats"]["sd"],math.sqrt(expected_var),rel_tol=1e-14))
        origin,=self.s.project["lab52"]["run_links"][done.run_id]["inputs"]
        self.assertEqual(tuple(origin[k]["id"] for k in ("record","batch","sample","electrode","acquisition")),
                         (self.eid,self.batch,cs,ce,ca))
        self.assertNotIn(b"NEVER-COPY",project._dump(self.s.project))
        self.assertEqual(self.s.project["extra53"]["comparisons"],[])
        self.assertEqual(self.s.project["extra515"]["followup_reviews"],[])
        self.s.save()
        self.assertEqual(self.a.receipt(self.pid,done.run_id).state,"formal")
        other=self.make_service();other.open(self.dpath)
        q=BatchWorkflows(other)
        self.assertEqual(q.receipt(self.pid,done.run_id).state,"formal")
        self.assertEqual(self.preview(c,api=q).rows[0].run_id,done.run_id)
        self.assertEqual(self.preview(c,api=q).rows[0].status,"formal")
        self.assert_originals()

    def test_e02_worker_cancel_is_zero_write_and_restart_skips_completed(self):
        x,*_=self.target("X",csv(intercept=4)[0])
        y,*_=self.target("Y",csv(intercept=5)[0])
        z,*_=self.target("Z",csv(intercept=6)[0])
        self.save()
        prev=self.preview(x,y)
        baseline=self.dpath.read_bytes(),project._dump(self.s.project),self.s.generation
        pulses=[]
        with self.assertRaises(CancelledError):
            self.a.execute(prev,[x,y],confirmed=True,
                           on_progress=lambda n,total:pulses.append((n,total)),should_cancel=lambda:bool(pulses))
        self.assertEqual(pulses,[(1,2)])
        self.assertEqual((self.dpath.read_bytes(),project._dump(self.s.project),self.s.generation),baseline)
        with self.assertRaises(ValueError):
            self.a.execute(prev,[x,y],confirmed=True)
        prev=self.preview(x,y)
        run=self.a.execute(prev,[x,y],confirmed=True)
        self.s.save()
        other=self.make_service();other.open(self.dpath)
        a=BatchWorkflows(other)
        resumed=self.preview(y,x,z,api=a)
        self.assertEqual([row.status for row in resumed.rows],["formal","formal","eligible"])
        self.assertEqual([row.run_id for row in resumed.rows[:2]],[run.run_id,run.run_id])
        self.assertEqual(a.receipt(self.pid,run.run_id).dataset_ids,(x,y))
        with self.assertRaises(ValueError):
            a.execute(resumed,[x,z],confirmed=True)
        newest=a.execute(resumed,[z],confirmed=True)
        another_scope=self.preview(x,y,z,api=a)
        self.assertEqual([row.status for row in another_scope.rows],["formal","formal","session"])
        self.assertEqual(len(other.project["lab52"]["run_links"]),2)
        self.assertNotEqual(run.run_id,newest.run_id)
        self.assert_originals()

    def test_e02_duplicate_bytes_same_mapping_need_explicit_representative(self):
        raw=csv(intercept=21)[0]
        d1,*_=self.target("same-01",raw)
        d2,*_=self.target("same-02",raw)
        self.save()
        p=self.preview(d1,d2)
        self.assertEqual([r.status for r in p.rows],["duplicate","duplicate"])
        with self.assertRaises(ValueError):
            self.preview(d1,d1)
        allowed=self.preview(d1)
        self.assertEqual(allowed.rows[0].status,"eligible")
        run=self.a.execute(allowed,[d1],confirmed=True)
        self.s.save()
        p=self.preview(d1,d2)
        self.assertEqual([r.status for r in p.rows],["formal","duplicate"])
        self.assertEqual(p.rows[0].run_id,run.run_id)
        self.assertIsNone(p.rows[1].run_id)
        self.assert_originals()

    def test_e02_after_autosave_and_recovery_only_explicit_save_makes_formal(self):
        d,*_=self.target("draft",csv()[0])
        self.save()
        r=self.a.execute(self.preview(d),[d],confirmed=True)
        self.assertEqual(self.a.receipt(self.pid,r.run_id).state,"session")
        self.s.autosave()
        path=self.s.draft_path
        self.assertEqual(self.a.receipt(self.pid,r.run_id).state,"draft")
        self.s.release_drafts()
        other=self.make_service();other.open(self.dpath)
        a=BatchWorkflows(other)
        self.assertEqual(a.receipt(self.pid,r.run_id).state,"unknown")
        self.assertEqual(self.preview(d,api=a).rows[0].status,"unknown")
        other.restore(path,claim=True)
        self.assertEqual(a.receipt(self.pid,r.run_id).state,"draft")
        self.assertEqual(self.preview(d,api=a).rows[0].status,"draft")
        separate=self.t/"explicit-recovered.ecl5_17"
        other.save(separate)
        self.assertEqual(a.receipt(self.pid,r.run_id).state,"formal")
        self.assert_originals()

    def test_changed_claimed_draft_cannot_supply_execution_receipt(self):
        d,*_=self.target("changed-draft",csv()[0])
        self.save()
        r=self.a.execute(self.preview(d),[d],confirmed=True)
        self.s.autosave()
        path=self.s.draft_path
        self.s.release_drafts()
        recovery=self.make_service()
        recovery.restore(path,claim=True)
        a=BatchWorkflows(recovery)
        self.assertEqual(a.receipt(self.pid,r.run_id).state,"draft")
        original=path.read_bytes()
        path.write_bytes(original+b" ")  # disposable test branch only, after the native claim
        self.assertEqual(a.receipt(self.pid,r.run_id).state,"unknown")
        with self.assertRaises(ValueError):
            self.preview(d,api=a)
        self.assertEqual(len(recovery.project["results"]),1)
        self.assert_originals()

    def test_preview_and_commit_respect_edit_epoch_and_replacement(self):
        d,*_=self.target("race",csv()[0])
        self.save()
        p=self.preview(d)
        self.s.lab.save("record",dict(notes="同步修改"),self.eid)
        self.assertFalse(self.a.validate_current(p))
        with self.assertRaises(ValueError):
            self.a.execute(p,[d],confirmed=True)
        p=self.preview(d)
        with self.assertRaises(ValueError):
            self.a.execute(p,[d],confirmed=True,
                on_progress=lambda *_:self.s.lab.save("record",dict(notes="进行任务时有修改"),self.eid))
        self.assertFalse(self.s.project["results"])
        p=self.preview(d)
        replacement=self.make_service(); replacement.new("替换工程")
        target=self.t/"replacement.ecl5_17";replacement.save(target)
        shutil.copyfile(target,self.dpath)
        with self.assertRaises(ValueError):
            self.a.execute(p,[d],confirmed=True)
        self.assertFalse(self.s.project["results"])
        self.assert_originals()

    def test_final_native_publication_exception_rolls_back_and_retry_is_exactly_one(self):
        c,*_=self.target("late_fault",csv()[0])
        self.save()
        s=self.s
        before=(project._dump(s.project),s.generation,s.dirty,self.dpath.read_bytes())
        original=s._change
        saw_actual_write=[]
        def fail_after_native(*args,**kwargs):
            original(*args,**kwargs)
            saw_actual_write.append((s.generation,s.dirty,len(s.project["results"]),
                                     s.project["settings"].get("active_run")))
            raise RuntimeError("synthetic failure after actual native project assignment")
        from unittest.mock import patch
        preview=self.preview(c)
        with patch.object(s,"_change",side_effect=fail_after_native):
            with self.assertRaisesRegex(RuntimeError,"after actual native"):
                self.a.execute(preview,[c],confirmed=True)
        self.assertEqual(len(saw_actual_write),1)
        self.assertEqual(saw_actual_write[0][:3],(before[1]+1,True,1))
        self.assertTrue(saw_actual_write[0][3])
        self.assertEqual((project._dump(s.project),s.generation,s.dirty,self.dpath.read_bytes()),before)
        self.assertFalse(s.project["lab52"]["run_links"])
        self.assertFalse(s.project["extra531"]["run"])
        self.assertIsNone(s.project["settings"].get("active_run"))
        p=self.preview(c)
        self.assertEqual(p.rows[0].status,"eligible")
        # A failure while projecting the new rows for return also cannot eat
        # the prior state. This is the final step of the native transaction.
        from electrochem_lab.workstation import service
        with patch.object(service.state,"rows",side_effect=RuntimeError("synthetic final projection")):
            with self.assertRaisesRegex(RuntimeError,"final projection"):
                self.a.execute(p,[c],confirmed=True)
        self.assertEqual((project._dump(s.project),s.generation,s.dirty,self.dpath.read_bytes()),before)
        r=self.a.execute(self.preview(c),[c],confirmed=True)
        s.save()
        other=self.make_service();other.open(self.dpath)
        self.assertEqual(list(other.project["lab52"]["run_links"]),[r.run_id])
        self.assertEqual(list(other.project["extra531"]["run"]),[r.run_id])
        self.assertEqual([row["dataset_id"] for row in other.project["results"]],[c])
        self.assertEqual(BatchWorkflows(other).receipt(self.pid,r.run_id).state,"formal")
        self.assert_originals()

    def test_no_automatic_cross_batch_or_lost_target_evidence(self):
        c,*_=self.target("right",csv()[0])
        b=self.s.lab.save("batch",dict(name="另批",code="B2",status="已完成"))
        wrong,*_=self.target("wrong",csv(intercept=12)[0],batch=b)
        self.save()
        p=self.preview(c,wrong)
        self.assertEqual([i.status for i in p.rows],["eligible","failed"])
        self.assertIn("批次",p.rows[1].reason)
        result=self.a.execute(p,[c],confirmed=True)
        self.s.save()
        self.assertEqual(self.a.receipt(self.pid,result.run_id).state,"formal")
        self.s.project["results"] = []  # isolated invalid-memory test; never saved
        self.assertEqual(self.a.receipt(self.pid,result.run_id).state,"unknown")
        self.assertEqual(self.preview(c).rows[0].status,"unknown")

