"""Walk the real 5.9 Qt history controls using a disposable SYN-only service."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6"), "Qt required")
class IdentityReanalysisViewTest(unittest.TestCase):
    def test_selected_correction_and_fit_cancel_stale_reopen_two_viewports(self):
        repo = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl59-qt-view-", dir=repo) as tmp:
            cfg = Path(tmp) / "screen.json"
            for scale, width, height in (("1.50", 1920, 986), ("1.75", 1366, 768)):
                with self.subTest(scale=scale, physical=(width, height)):
                    cfg.write_text(json.dumps({"screens": [dict(name="SYN", x=0, y=0, width=width,
                        height=height, logicalDpi=96, devicePixelRatio=1)]}), encoding="utf-8")
                    env = dict(os.environ, QT_SCALE_FACTOR=scale, PYTHONUTF8="1",
                               QT_QPA_PLATFORM=f"offscreen:configfile={cfg.relative_to(repo).as_posix()}")
                    run = subprocess.run([sys.executable, "-B", "-c", _SCENARIO, scale], env=env,
                                         cwd=repo, timeout=70, capture_output=True, encoding="utf-8",
                                         errors="replace")
                    self.assertEqual(run.returncode, 0, run.stdout + "\n" + run.stderr)


_SCENARIO = r"""
from copy import deepcopy
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
import json, os, sys, time, traceback
from unittest.mock import patch
from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox
sys.path.insert(0, "tests")
from test_continuation56 import Continuation56Tests
from test_compare_adapter53 import PARAMS


def acquisition(s, eid, batch, tag):
    sample = s.lab.save("sample", dict(code=f"SYN-CS{tag}", name="SYN 同名样品", batch_id=batch))
    electrode = s.lab.save("electrode", dict(code=f"SYN-CE{tag}", name="SYN 同名电极",
                                              batch_id=batch, sample_id=sample))
    return s.lab.save("acquisition", dict(code=f"SYN-CQ{tag}", name="SYN 同名采集",
                      experiment_id=eid, electrode_id=electrode, sample_id=sample,
                      batch_id=batch, method="i-t", repeat_type="技术重复",
                      replicate_id=f"SYN-C-{tag}", status="已确认"))


def generated_c(s, eid, out):
    s.lab.save("record", dict(code="SYN-ELN-C", status="已完成", method="i-t", analyte="X",
                              concentration_unit="uM"), eid)
    s.confirm_conditions(eid, mode="actual", values=dict(conditions="25 °C", protocol="i-t · SYN 统一方法",
                         parameters=[dict(name="温度",value=25,unit="°C")]),
                         actor="SYN 操作者", reason="合成记录提供实际条件和方法")
    batch = s.lab.save("batch", dict(code="SYN-PREP-C", name="合成制备 C", status="已完成",
                                     conditions="25 °C", method="SYN 固定制备"))
    curves, paths, sources = [], [], []
    for i, error in enumerate((.125,-.125,-.125,.125),1):
        aq = acquisition(s, eid, batch, str(i))
        sources.append(aq)
        folder = out/f"C{i}"
        folder.mkdir()
        p = folder/"same.csv"
        p.write_text("Time (s),Current (uA)\n"+"".join(
            f"{t},{-2*i+2+error+(t-4)/8:.7f}\n" for t in range(9)), encoding="utf8")
        paths.append(p)
        curves.append(s.import_many([p],eid,{"method":"i-t"},per_file=[
                      dict(analyte="X", concentration=i,concentration_unit="uM")],acquisition_refs=[aq])[0])
    return curves, paths, sources, acquisition(s,eid,batch,"替代")


from electrochem_lab.workstation.service59 import Workstation59
from electrochem_lab.workstation.identity_reanalysis_view59 import (
    ExecutionReviewDialog59, IdentityReanalysisDialog59, IdentityRebindHistory59)

QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
app = QApplication([])
app.setQuitOnLastWindowClosed(False)
fontfile = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts/msyh.ttc"
if fontfile.is_file():
    assert QFontDatabase.addApplicationFont(str(fontfile)) >= 0
    app.setFont(QFont("Microsoft YaHei UI", 9))
screen = app.primaryScreen()
dpr = screen.devicePixelRatio()
viewport = screen.geometry().width(), screen.geometry().height()
assert isclose(dpr, float(sys.argv[1]), abs_tol=.001)
left = Qt.MouseButton.LeftButton

def click(widget):
    assert widget.isVisible() and widget.isEnabled(), widget.objectName()
    assert widget.width() and widget.height()
    pos = QPoint(8, widget.height()//2) if isinstance(widget, QCheckBox) else widget.rect().center()
    QTest.mouseClick(widget, left, pos=pos)
    app.processEvents()

def chosen(widget, predicate):
    item = next(widget.item(i) for i in range(widget.count())
                if predicate(widget.item(i).data(Qt.ItemDataRole.UserRole)))
    widget.scrollToItem(item)
    app.processEvents()
    QTest.mouseClick(widget.viewport(), left, pos=widget.visualItemRect(item).center())
    app.processEvents()
    assert widget.currentItem() is item

def wait_finished(d):
    end = time.monotonic() + 7
    while d._job is not None and time.monotonic() < end:
        QTest.qWait(15)
    assert d._job is None, d.message.text()

def modal(button, type_, drive):
    done, errors = [], []
    watch = QTimer()
    watch.setInterval(22)
    def drive_modal():
        dialog = app.activeModalWidget()
        if not isinstance(dialog, type_):
            return
        watch.stop()
        done.append(True)
        try:
            drive(dialog)
        except BaseException:
            errors.append(traceback.format_exc())
            dialog.reject()
            if getattr(dialog, "_job", None) is not None:
                wait_finished(dialog)
                dialog.reject()
    watch.timeout.connect(drive_modal)
    watch.start()
    try:
        click(button)
    finally:
        watch.stop()
    assert done and not errors, errors

def screenshot(widget, kind):
    proof = os.environ.get("ECL59_VIEW_PROOF")
    if proof:
        name = Path(proof) / f"{kind}-{sys.argv[1]}.png"
        assert not name.exists()
        assert widget.grab().save(str(name))

with TemporaryDirectory(prefix="SYN UI 59 ") as temp:
    root = Path(temp)
    s = Workstation59(root/"state")
    try:
        _, _, plan = Continuation56Tests._preconditions(s, root)
        eid = s.start_continuation(s.preview_continuation(plan))["experiment_id"]
        curves, originals, old_acqs, new_acq = generated_c(s, eid, root)
        did = curves[0]
        s.analyze(curves, PARAMS)
        subset = s.fit(curves[:3])
        old = s.fit(curves)
        event = s.commit_identity_rebind(
            s.preview_identity_rebind(eid, did, new_acq, actor="SYN 核对员", reason="合成采集编号已核对"))
        assert len(event["impact"]["fits"]) == 2
        old_fit_key = (old["run_id"], old["fit_id"])
        frozen_runs = deepcopy(s.project["lab52"]["run_links"])
        frozen_comparisons = deepcopy(s.project["extra53"])
        frozen_settings = deepcopy(s.project["settings"])
        before = deepcopy(s.project)
        # External files are intentionally unavailable to the real rerun.
        for path in originals:
            assert path.is_file()
            path.rename(path.with_suffix(".saved"))
        receipts = []
        w = ExecutionReviewDialog59(s, eid, on_reanalysis=receipts.append)
        w.show()
        app.processEvents()
        w.tabs.setCurrentIndex(2)
        chosen(w.datasets, lambda value: value == did)
        def show_fit(d):
            assert d.fits.count() == 2
            assert d.fits.currentItem() is None
            assert not d.preview_btn.isEnabled()
            chosen(d.fits, lambda key: tuple(key) == old_fit_key)
        def preview(d):
            show_fit(d)
            click(d.preview_btn)
            assert d.stack.currentIndex() == 1, d.message.text()
            assert d._proposal["dataset_ids"] == curves
            assert old["fit_id"] in d.recipe.toPlainText()
            assert not d.apply_btn.isEnabled() and not d.approve.isEnabled()
            t = d.tabs.tabBar()
            QTest.mouseClick(t, left, pos=t.tabRect(1).center())
            app.processEvents()
            evidence = d.inputs.toPlainText()
            assert all(term in evidence for term in (old_acqs[0], new_acq, *curves))
            assert d.approve.isEnabled() and not d.apply_btn.isEnabled()
            for widget in (d.approve, d.apply_btn, d.close_btn):
                pos = widget.mapTo(d, QPoint())
                assert pos.x() >= 0 and pos.y() >= 0
                assert pos.x() + widget.width() <= d.width() and pos.y() + widget.height() <= d.height()
        def visit_hist(h, drive):
            assert h.events.currentItem() is None and not h._rerun.isEnabled()
            chosen(h.events, lambda value: value == event["id"])
            modal(h._rerun, IdentityReanalysisDialog59, drive)
            h.reject()
        def go(drive):
            modal(w.history_btn, IdentityRebindHistory59, lambda h: visit_hist(h, drive))
        def cancel_before(d):
            preview(d)
            click(d.close_btn)
        go(cancel_before)
        assert s.project == before and not receipts
        apply_real = s.apply_identity_reanalysis
        def controlled(proposal, *, on_progress=None, should_cancel=None):
            # Delay only test scheduling; actual service performs cancellation and no-write check.
            until = time.monotonic() + 2
            while not should_cancel() and time.monotonic() < until:
                time.sleep(.008)
            return apply_real(proposal, on_progress=on_progress, should_cancel=should_cancel)
        def cancel_running(d):
            preview(d)
            click(d.approve)
            click(d.apply_btn)
            assert d._job is not None and not d.apply_btn.isEnabled()
            click(d.close_btn)
            wait_finished(d)
            assert "未追加" in d.message.text()
            assert d.outcome is None
            click(d.close_btn)
        with patch.object(s, "apply_identity_reanalysis", controlled):
            go(cancel_running)
        assert s.project == before and not receipts
        def stale(d):
            preview(d)
            s.lab.save("plan", dict(name="SYN 新增拟定计划", code="SYN-STALE"))
            after_edit = deepcopy(s.project)
            click(d.approve)
            click(d.apply_btn)
            wait_finished(d)
            assert "过期" in d.message.text() and not d.apply_btn.isEnabled()
            assert s.project == after_edit and d.outcome is None
            click(d.close_btn)
        go(stale)
        assert not receipts
        def confirm(d):
            preview(d)
            screenshot(d, "exact-inputs")
            click(d.approve)
            click(d.apply_btn)
            wait_finished(d)
            assert d.outcome and d.stack.currentIndex() == 2, d.message.text()
            assert old["fit_id"] in d.receipt.toPlainText() and d.outcome["fit_id"] in d.receipt.toPlainText()
            screenshot(d, "new-receipt")
            click(d.close_btn)
        go(confirm)
        assert len(receipts) == 1 and receipts == s.identity_reanalysis_history(event["id"])
        receipt = receipts[0]
        assert receipt["dataset_ids"] == curves and receipt["source_fit_id"] == old["fit_id"]
        assert receipt["source_fit_id"] != subset["fit_id"] and receipt["fit_id"] != old["fit_id"]
        assert frozen_settings == s.project["settings"] and frozen_comparisons == s.project["extra53"]
        assert all(s.project["lab52"]["run_links"][k] == v for k, v in frozen_runs.items())
        assert w.datasets.currentItem().data(Qt.ItemDataRole.UserRole) == did
        w.close()
        saved = root/"SYN 另存 5.9.ecl59"
        s.save(saved)
        s.open(saved)
        w = ExecutionReviewDialog59(s, eid, on_reanalysis=receipts.append)
        w.show()
        app.processEvents()
        w.tabs.setCurrentIndex(2)
        chosen(w.datasets, lambda value: value == did)
        def reopened(d):
            show_fit(d)
            assert "查看" in d.preview_btn.text()
            click(d.preview_btn)
            assert d.stack.currentIndex() == 2 and d.outcome is None
            assert receipt["fit_id"] in d.receipt.toPlainText() and receipt["id"] in d.receipt.toPlainText()
            assert not d.apply_btn.isVisible()
            screenshot(d, "reopened-receipt")
            click(d.close_btn)
        go(reopened)
        assert len(receipts) == 1 and len(s.identity_reanalysis_history()) == 1
        w.close()
        if os.environ.get("ECL59_VIEW_PROOF"):
            out = Path(os.environ["ECL59_VIEW_PROOF"]) / f"viewport-{sys.argv[1]}.json"
            with out.open("x", encoding="utf-8") as file:
                json.dump(dict(platform="Qt offscreen on " + sys.platform,dpr=dpr,viewport=viewport,
                               cancel_before_no_write=True,cancel_running_no_write=True,
                               stale_guard=True,only_one_fit=True,reopened_receipt=True), file, indent=2)
    finally:
        s.release_drafts()
"""
