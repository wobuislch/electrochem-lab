"""Exercise the source preview via the real Home button using an ephemeral synthetic project."""
from hashlib import sha256
from importlib.util import find_spec
import os
from pathlib import Path
import tempfile
import time
import unittest

@unittest.skipUnless(find_spec("PySide6"), "PySide6 is required for the native window")
class SourcePreviewHome(unittest.TestCase):
    def test_select_exact_plan_and_read_comparison_without_changing_project(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QPushButton
        from PySide6.QtTest import QTest
        from electrochem_lab.v60.app import make_window
        from test_resume520 import Resume520Tests, NOTES
        from electrochem_lab.workstation import resume520

        app = QApplication.instance() or QApplication([])
        Resume520Tests.setUpClass()
        self.addCleanup(Resume520Tests.doClassCleanups)
        fixture = Resume520Tests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        snap = fixture.propose()
        # Use the same public service operations as the synthetic regression.
        resume520.commit(fixture.s, snap, NOTES)
        fixture.s.save()
        doc, plan = fixture.doc, fixture.pid
        file_before = sha256(doc.read_bytes()).digest()
        with tempfile.TemporaryDirectory() as tmp:
            win = make_window(Path(tmp)/"state", prompt_recovery=False)
            try:
                win.show()
                self.assertTrue(win.open_project(doc))
                def wait(predicate):
                    deadline=time.monotonic()+30
                    while not predicate() and time.monotonic()<deadline:
                        QTest.qWait(20)
                    self.assertTrue(predicate())
                wait(lambda: not win.busy and win.service.path == doc)
                before = (win.service.dirty, win.service.generation)
                win.home.findChild(QPushButton, "v60_home_question").click()
                view = win.explorer60
                self.assertTrue(view.isVisible())
                self.assertIsNone(view.pick.currentData())
                ix=view.pick.findData(plan)
                self.assertGreater(ix,0)
                view.pick.setCurrentIndex(ix)
                wait(lambda: view.shown is not None)
                self.assertEqual(view.shown.plan_id, plan)
                self.assertNotEqual(view.shown.reference_experiment_id,view.shown.execution_id)
                self.assertTrue(view.shown.comparisons)
                view.reject()
                wait(lambda: not win.busy and not win._jobs)
                self.assertEqual(before,(win.service.dirty,win.service.generation))
                self.assertEqual(file_before,sha256(doc.read_bytes()).digest())
            finally:
                win.close()
                app.processEvents()
