"""R4 real Qt controls against an arbitrary empty local synthetic project."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication,QComboBox,QDialog,QDialogButtonBox,QPushButton
    from shiboken6 import isValid
except ImportError:
    QApplication=None

@unittest.skipIf(QApplication is None,"PySide6 absent in selected environment")
class OrdinaryQt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication(["R4 ordinary Qt receipt"])

    def wait(self,fn):
        expiry=time.monotonic()+60
        while not fn():
            if time.monotonic()>expiry:
                self.fail("Timed out waiting for exact R4 Qt condition")
            QTest.qWait(15)

    def setUp(self):
        from electrochem_lab.v60.r4_ui import install_r4
        from electrochem_lab.v60.r2_ui import make_window_r2
        self.temp=tempfile.TemporaryDirectory(prefix="r4-isolated-")
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.doc=self.root/"arbitrary_project.ecl5_17"
        self.factory=make_window_r2
        self.install=install_r4
        self.w=self.factory(self.root/"preferences",prompt_recovery=False)
        self.c=self.install(self.w)
        self.assertIs(self.install(self.w),self.c)
        self.w.service.new(name="Arbitrary thin film trial",purpose="Day-by-day repeatability",plan="")
        self.w._loaded("fresh arbitrary empty project")
        self.w.show()
        self.w.abort_test_dialogs=False
        self.addCleanup(self.cleanup_window)
        self.wait(lambda:not self.w.busy and not self.w._jobs)

    def cleanup_window(self):
        d=self.c.desk
        if d is not None and isValid(d) and not d.closed:
            if hasattr(d,"creation") and isValid(d.creation):
                d.creation.reject()
            d.reject()
        self.wait(lambda:not self.w.busy and not self.w._jobs)
        # Avoid a test-failure cleanup deadlocking on a native unsaved prompt.
        with patch.object(self.w,"_confirm_leave",return_value=True):
            self.w.close()
        self.app.processEvents()

    def home(self):
        self.w.navigate("home")
        self.w.home.findChild(QPushButton,"r4_home_plans").click()
        d=self.c.desk
        self.assertIsNotNone(d)
        self.assertTrue(d.isVisible())
        return d

    def create(self,d,title,conditions):
        d.findChild(QPushButton,"r4_create_plan").click()
        d.creation.inputs["name"].setText(title)
        d.creation.inputs["purpose"].setText("Synthetic repeatability check")
        d.creation.inputs["hypothesis"].setText("Temperature shifts the outcome")
        d.creation.inputs["conditions"].setText(conditions)
        d.creation.inputs["method"].setText("planned scan")
        d.creation.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        self.wait(lambda:d.view is not None and not self.w._jobs)
        return d.view.summary.plan_id

    def save(self):
        self.w.save_project(self.doc)
        self.wait(lambda:self.w.service.path==self.doc and not self.w.busy and not self.w.service.dirty)

    def condition_dialog(self,eid):
        from electrochem_lab.workstation.actual_conditions_view531 import ConditionDialog
        seen=[]
        errors=[]
        def confirm():
            dialog=self.w.findChild(ConditionDialog)
            try:
                self.assertIsNotNone(dialog)
                self.assertTrue(dialog.isVisible())
                self.assertEqual(dialog.record_id,eid)
                self.assertEqual(dialog.free.toPlainText(),"")
                self.assertIn("25 °C",dialog.tabs.widget(1).toPlainText())
                self.assertFalse(dialog.commit.isEnabled())
                dialog.mode.setCurrentIndex(dialog.mode.findData("actual"))
                dialog.free.setPlainText("23 °C recorded")
                dialog.protocol.setText("actual scan")
                dialog.actor.setText("synthetic operator")
                dialog.reason.setText("synthetic bench note B-23")
                self.assertFalse(dialog.commit.isEnabled())
                dialog.attest.setChecked(True)
                self.assertTrue(dialog.commit.isEnabled())
                dialog.commit.click()
                self.assertIsNotNone(dialog.evidence)
                seen.append(dialog.evidence)
            except BaseException as exc:
                errors.append(exc)
                if dialog is not None:
                    dialog.reject()
        QTimer.singleShot(50,confirm)
        self.w.lab.verify_conditions.click()
        if errors:
            raise errors[0]
        self.assertEqual(len(seen),1)

    def test_first_day_cold_window_resume_actual_guard_and_no_same_name_guess(self):
        from electrochem_lab.v60 import r4_ui
        d=self.home()
        a=self.create(d,"Twin intent","25 °C planned")
        b=self.create(d,"Twin intent","40 °C planned")
        self.assertNotEqual(a,b)
        self.assertEqual(len(self.w.service.datasets),0)
        self.assertEqual(len(self.w.service.experiments),0)
        self.assertFalse(d.pin.isEnabled())
        d.reject()
        self.save()
        d=self.home()
        self.assertIsNone(d.pick.currentData())
        self.assertFalse(d.start.isEnabled())
        d.pick.setCurrentIndex(d.pick.findData(a))
        self.wait(d.pin.isEnabled)
        d.pin.click()
        self.wait(lambda:d.position and d.position.state=="ready" and d.position.plan_id==a)
        before=self.doc.read_bytes()
        with patch.object(r4_ui,"ask",return_value=False):
            d.start.click()
        self.assertEqual(len(self.w.service.experiments),0)
        self.assertEqual(self.doc.read_bytes(),before)
        with patch.object(r4_ui,"ask",return_value=True):
            d.start.click()
        self.assertEqual(self.w.lab.kind,"record")
        eid=self.w.lab.oid
        r=self.w.service.lab.get("record",eid)
        self.assertEqual(r["plan_id"],a)
        self.assertEqual(r["conditions"],"")
        self.assertEqual(r["protocol"],"")
        self.assertEqual(r["planned_snapshot"]["conditions"],"25 °C planned")
        self.assertIsNone(self.w.service.condition_evidence(eid))
        self.save()
        self.cleanup_window()
        self.w=self.factory(self.root/"preferences",prompt_recovery=False)
        self.c=self.install(self.w)
        self.w.show()
        self.w.open_project(self.doc)
        self.wait(lambda:self.w.service.path==self.doc and not self.w.busy and not self.w._jobs)
        exact=self.doc.read_bytes()
        self.c.resume.click()
        self.wait(lambda:self.c.desk is not None and isValid(self.c.desk) and self.c.desk.isVisible())
        d=self.c.desk
        self.assertEqual(d.pick.currentData(),a)
        self.assertIsNone(d.execution.currentData())
        self.assertIn("尚未登记采集"," ".join(t.text for t in d.view.todos))
        self.assertIn("未确认",d.details.toPlainText())
        self.assertEqual(self.doc.read_bytes(),exact)
        d.execution.setCurrentIndex(d.execution.findData(eid))
        d.open_exec.click()
        self.assertEqual((self.w.lab.kind,self.w.lab.oid),("record",eid))
        self.condition_dialog(eid)
        self.c.return_button.click()
        d=self.c.desk
        self.assertEqual(d.pick.currentData(),a)
        self.assertIn("23 °C recorded",d.details.toPlainText())
        self.assertIn("25 °C planned",d.details.toPlainText())
        self.assertEqual(self.doc.read_bytes(),exact)
        d.reject()
        self.save()
        self.assertEqual(self.w.service.lab.get("plan",b)["conditions"],"40 °C planned")
        self.assertEqual(len(self.w.service.experiments),1)

    def test_original_start_uses_guard_failure_retained_explicit_retry_and_invalid_form(self):
        from electrochem_lab.v60 import r4_ui
        d=self.home();a=self.create(d,"Interrupted test","25 °C planned")
        d.open_plan.click()
        self.assertEqual((self.w.lab.kind,self.w.lab.oid),("plan",a))
        self.save()
        with patch.object(r4_ui,"ask",return_value=True):
            self.w.lab.start.click()
        old=self.w.lab.oid
        self.assertEqual(self.w.lab.kind,"record")
        self.assertEqual(self.w.service.lab.get("record",old)["conditions"],"")
        self.w.service.lab.save("record",{"status":"失败","anomalies":"synthetic fixture failed",
                                      "change_reason":"lead detached"},old)
        self.w.changed()
        self.c.return_button.click()
        d=self.c.desk
        self.assertIn("失败",d.details.toPlainText())
        self.assertIn("synthetic fixture failed",d.details.toPlainText())
        self.assertFalse(d.start.isEnabled())
        self.assertFalse(d.retry.isEnabled())
        d.execution.setCurrentIndex(d.execution.findData(old))
        self.assertTrue(d.retry.isEnabled())
        with patch.object(r4_ui,"ask",return_value=False):
            d.retry.click()
        self.assertEqual(len(self.w.service.experiments),1)
        with patch.object(r4_ui,"ask",return_value=True):
            d.retry.click()
        new=self.w.lab.oid
        self.assertNotEqual(new,old)
        self.assertEqual(self.w.service.lab.get("record",new)["followup_of"],old)
        self.assertEqual(self.w.service.lab.get("record",old)["status"],"失败")
        self.assertEqual(self.w.service.lab.get("record",old)["anomalies"],"synthetic fixture failed")
        # The R4 Home route cannot escape an invalid unregistered form.
        self.w.lab.new_object("plan")
        self.w.lab.fields["name"].setText("")
        self.w.lab.fields["purpose"].setPlainText("unfinished exact field")
        self.assertTrue(self.w.lab._dirty)
        self.assertFalse(self.c.open_desk(exact_id=a))
        self.assertEqual(self.w.space,"lab")
        self.assertEqual(self.w.lab.fields["purpose"].toPlainText(),"unfinished exact field")
        with patch("electrochem_lab.v60.r4_ui.OrdinaryPlans.classify_plan",return_value="unknown"):
            self.w.lab._dirty=False
            self.w.lab.open_object("plan",a)
            with patch.object(self.c,"original_start") as legacy:
                self.w.lab.start.click()
                legacy.assert_not_called()
        self.assertEqual(len(self.w.service.experiments),2)


    def test_first_formal_save_keeps_local_return_but_save_as_never_inherits(self):
        from electrochem_lab.v60 import r4_ui
        d=self.home()
        pid=self.create(d,"SYN first-save return","25 °C")
        with patch.object(r4_ui,"ask",return_value=True):
            d.start.click()
        svc=self.w.service
        exact=svc.project
        eid=self.w.lab.oid
        self.assertIsNone(svc.path)
        self.assertTrue(self.c.return_button.isVisible())
        self.assertEqual((self.w.lab.kind,self.w.lab.oid),("record",eid))
        before_marker=set((svc.state_dir/"resume-60-ordinary").glob("*"))
        self.save()
        self.assertIs(svc.project,exact)
        sent=self.doc.read_bytes()
        self.c.return_button.click()
        d=self.c.desk
        self.assertTrue(isValid(d) and d.isVisible() and d.pick.currentData()==pid,
                        "First formal save must not break Return to exactly the in-session plan")
        self.assertIsNone(d.execution.currentData())
        self.assertEqual(self.doc.read_bytes(),sent)
        self.assertEqual(set((svc.state_dir/"resume-60-ordinary").glob("*")),before_marker)
        d.execution.setCurrentIndex(d.execution.findData(eid))
        d.open_exec.click()
        other=self.root/"same project saved as another target.ecl5_17"
        self.assertTrue(self.w.save_project(other,as_copy=True))
        self.wait(lambda:svc.path==other and not self.w.busy)
        self.assertIs(svc.project,exact)
        self.assertFalse(self.c.return_button.isVisible())
        self.assertFalse(self.c.return_to_desk())
        self.assertEqual(self.doc.read_bytes(),sent)
        self.assertEqual(set((svc.state_dir/"resume-60-ordinary").glob("*")),before_marker)
        # Even if the replacement comes from the same project ID and contains
        # a same-named plan, it is not authority for an earlier Return route.
        d=self.home()
        self.assertIsNone(d.pick.currentData())
        d.pick.setCurrentIndex(d.pick.findData(pid))
        d.execution.setCurrentIndex(d.execution.findData(eid));d.open_exec.click()
        self.assertTrue(self.c.return_button.isVisible())
        foreign=self.root/"external project replacement.ecl5_17"
        foreign.write_bytes(sent)
        foreign.replace(other)
        self.assertFalse(self.c.return_to_desk())
        self.assertFalse(self.c.return_button.isVisible())

    def test_recovered_first_save_never_inherits_the_return_or_any_marker(self):
        from electrochem_lab.v60 import r4_ui
        d=self.home()
        pid=self.create(d,"SYN recovered only","29 °C")
        d.reject()
        svc=self.w.service
        svc.autosave()
        draft=svc.draft_path
        old=draft.read_bytes()
        fresh=svc.project
        svc.restore(draft)
        self.assertIsNot(svc.project,fresh)
        self.assertIsNone(svc.path)
        self.w._loaded("explicit detached synthetic recovery")
        d=self.home()
        d.pick.setCurrentIndex(d.pick.findData(pid))
        with patch.object(r4_ui,"ask",return_value=True):
            d.start.click()
        self.assertTrue(self.c.return_button.isVisible())
        self.save()
        self.assertFalse(self.c.return_button.isVisible())
        self.assertFalse(self.c.return_to_desk())
        self.assertEqual(draft.read_bytes(),old)
        self.assertFalse(list((svc.state_dir/"resume-60-ordinary").glob("*")))

if __name__=="__main__":
    unittest.main(verbosity=2)
