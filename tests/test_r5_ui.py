"""Actual Windows Qt R5 controls; local synthetic sources and ordinary service fixture."""
from copy import deepcopy
import os
import tempfile
from pathlib import Path
from threading import Event
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from shiboken6 import isValid
except ImportError:
    QApplication=None


def fixture(root):
    from electrochem_lab.workstation.service5_20 import Workstation520
    s=Workstation520(root/"seed-prefs")
    s.new("SYN 批次方法验收")
    files=[]
    def group(label):
        batch=s.lab.save("batch",{"name":"同名批次","code":"B-"+label,"status":"已完成"})
        eid=s.lab.save("record",{"name":"同名执行","code":"E-"+label,"status":"已完成","method":"i-t"})
        s.confirm_conditions(eid,mode="actual",values={"conditions":"合成 25 °C","protocol":"i-t"},
                             actor="SYN",reason="合成台账，不代表真实实验")
        return batch,eid

    def curve(tag,identity,add,*,native=False,last=32,result_y="uA"):
        batch,eid=identity
        sample=s.lab.save("sample",{"name":"合成样品 "+tag,"batch_id":batch})
        electrode=s.lab.save("electrode",{"name":"合成电极 "+tag,"sample_id":sample,"batch_id":batch})
        aid=s.lab.save("acquisition",{"name":"合成采集 "+tag,"status":"已确认","experiment_id":eid,
                       "sample_id":sample,"electrode_id":electrode,"batch_id":batch,
                       "repeat_type":"独立采集","replicate_id":tag,"method":"i-t"})
        path=root/(tag+".csv")
        if native:
            lines="T/s,Current/uA\n"+"".join(f"{i},{add-2*i}\n" for i in range(9))
        else:
            lines="T/ms,Current/nA\n"+"".join(f"{250*i},{1000*add-500*i}\n" for i in range(last+1))
        path.write_bytes(lines.encode("utf-8"))
        files.append(path)
        did,=s.import_many([path],eid,{"x":0,"y":1,"header_row":0,"method":"i-t",
                                     "x_unit":"s","y_unit":result_y},acquisition_refs=[aid])
        return did

    original=curve("原A",group("A"),1,native=True)
    c=group("C")
    x=curve("符合X",c,3)
    y=curve("符合Y",c,4)
    z=curve("短窗Z",c,6,last=23)
    u=curve("单位不符U",c,8,result_y="nA")
    name=s.save_workflow("SYN 固定两端闭窗",[original],
                         dict(start=2,end=6,closed="both",smooth="none",read_time=2.25))
    workflow_id=s.project["lab52"]["workflow_ids"][name]
    doc=root/"合成跨批基线.ecl5_17"
    s.save(doc)
    s.release_drafts()
    return doc,workflow_id,c[0],(x,y,z,u),files


@unittest.skipIf(QApplication is None,"PySide6 unavailable")
class R5UI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication(["R5 synthetic Qt"])

    def wait(self,pred):
        end=time.monotonic()+50
        while not pred():
            if time.monotonic()>end:
                self.fail("Timed out waiting for exact batch GUI state")
            QTest.qWait(15)

    def setUp(self):
        from electrochem_lab.v60.r5_ui import install_r5
        from electrochem_lab.v60.rounds_shell import make_window_r4
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.doc,self.wid,self.bid,self.ids,self.sources=fixture(self.root)
        self.original=self.doc.read_bytes()
        self.input_bytes={f:f.read_bytes() for f in self.sources}
        self.w=make_window_r4(self.root/"ui-prefs",prompt_recovery=False)
        self.c=install_r5(self.w)
        self.w.show()
        self.assertTrue(self.w.open_project(self.doc))
        self.wait(lambda:self.w.service.path==self.doc and not self.w.busy and not self.w._jobs)
        self.w.navigate("workflow")
        self.addCleanup(self.finish)

    def finish(self):
        d=getattr(self.w,"r5_batch_dialog",None)
        if d is not None and isValid(d) and d.isVisible():
            d.reject()
        self.wait(lambda:not self.w.busy and not self.w._jobs)
        with patch.object(self.w,"_confirm_leave",return_value=True):
            self.w.close()
        self.app.processEvents()
        self.assertEqual(self.doc.read_bytes(),self.original)
        self.assertEqual({p:p.read_bytes() for p in self.sources},self.input_bytes)

    def preview(self,ids):
        self.c.button.click()
        d=self.w.r5_batch_dialog
        self.wait(lambda:d._task is None and d.method.findData(self.wid)>0)
        self.assertIsNone(d.method.currentData())
        self.assertIsNone(d.batch.currentData())
        d.method.setCurrentIndex(d.method.findData(self.wid))
        d.batch.setCurrentIndex(d.batch.findData(self.bid))
        self.assertEqual(d._checked_ids(d.targets),())
        for ident in ids:
            self.assertTrue(d.check_target(ident))
        self.assertTrue(d.preview_button.isEnabled())
        d.preview_button.click()
        self.wait(lambda:d._task is None and (d._preview is not None or
                         d.message.text().startswith(("未取得","回应的身份"))))
        self.assertIsNotNone(d._preview,d.message.text())
        self.assertEqual(d._checked_ids(d.rows),())
        self.assertFalse(d.run_button.isEnabled())
        return d

    def test_explicit_unit_mapping_short_window_save_reopen_and_no_duplicate(self):
        x,y,z,u=self.ids
        old_choice=tuple(self.w.analysis.selected_ids())
        d=self.preview(self.ids)
        rows={r.target.dataset_id:r for r in d._preview.rows}
        self.assertEqual((rows[x].status,rows[x].n,rows[x].mean,rows[x].point),("eligible",17,-5,-1.5))
        self.assertEqual((rows[x].target.source_x_unit,rows[x].target.source_y_unit,
                          rows[x].target.x_unit,rows[x].target.y_unit),("ms","nA","s","uA"))
        self.assertEqual(rows[y].status,"eligible")
        self.assertEqual(rows[z].status,"failed")
        self.assertEqual(rows[u].status,"failed")
        self.assertFalse(d.approve_target(z))
        self.assertTrue(d.approve_target(x))
        self.assertFalse(d.run_button.isEnabled())
        d.approve.setChecked(True)
        self.assertTrue(d.run_button.isEnabled())
        d.run_button.click()
        d.run_button.click()
        self.wait(lambda:d._task is None and not self.w.busy and not self.w._jobs)
        self.assertIsNotNone(d.outcome,d.message.text())
        run_id=d.outcome.run_id
        self.assertEqual(d.outcome.dataset_ids,(x,))
        self.assertEqual(tuple(self.w.analysis.selected_ids()),old_choice)
        self.assertIn("当前会话",d.receipt_info.toPlainText())
        self.assertEqual(self.w.space,"workflow")
        d.close_button.click()
        copy=self.root/"另存合成跑批.ecl5_17"
        self.assertTrue(self.w.save_project(copy,as_copy=True))
        self.wait(lambda:not self.w.busy and not self.w._jobs and self.w.service.path==copy)
        previous_obj=self.w.service.project
        self.assertTrue(self.w.open_project(copy))
        self.wait(lambda:not self.w.busy and not self.w._jobs and self.w.service.project is not previous_obj)
        self.w.navigate("workflow")
        d=self.preview((x,y))
        rows={r.target.dataset_id:r for r in d._preview.rows}
        self.assertEqual((rows[x].status,rows[x].run_id),("formal",run_id))
        self.assertEqual(rows[y].status,"eligible")
        self.assertFalse(d.approve_target(x))
        d.receipt_pick.setCurrentIndex(d.receipt_pick.findData(run_id))
        d.receipt_button.click()
        self.wait(lambda:d._task is None and not self.w._jobs)
        self.assertIn("确切正式运行",d.receipt_info.toPlainText())

    def test_cancel_after_first_worker_result_does_not_commit_or_navigate(self):
        d=self.preview(self.ids[:2])
        s=self.w.service
        before=deepcopy(s.project)
        old_generation=s.generation
        self.assertTrue(all(d.approve_target(i) for i in self.ids[:2]))
        d.approve.setChecked(True)
        arrived,release=Event(),Event()
        real=d.api.execute
        def staged(*args,on_progress=None,**kw):
            def report(n,total):
                if on_progress:
                    on_progress(n,total)
                if n==1 and not arrived.is_set():
                    arrived.set()
                    if not release.wait(15):
                        raise AssertionError("test worker did not reach cancellation boundary")
            return real(*args,on_progress=report,**kw)
        with patch.object(d.api,"execute",side_effect=staged):
            try:
                d.run_button.click()
                self.wait(arrived.is_set)
                d.stop_button.click()
            finally:
                release.set()
            self.wait(lambda:not self.w.busy and not self.w._jobs and d._task is None)
        self.assertIn("此次运行未登记",d.message.text())
        self.assertIsNone(d.outcome)
        self.assertEqual(s.project,before)
        self.assertEqual(s.generation,old_generation)
        self.assertEqual(self.w.space,"workflow")
        self.assertFalse(d.run_button.isEnabled())
