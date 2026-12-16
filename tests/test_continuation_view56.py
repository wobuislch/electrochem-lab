"""Exercise the real 5.6 service from Qt controls with disposable SYN inputs."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6"), "Qt required")
class ContinuationPresentation56(unittest.TestCase):
    def test_preview_cancel_stale_and_start_then_exact_reopen(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl56-qt-proof-", dir=root) as tmp:
            cfg = Path(tmp) / "screen.json"
            for scale, width, height in (("1.50", 1920, 986), ("1.75", 1366, 768)):
                with self.subTest(scale=scale, screen=(width, height)):
                    cfg.write_text(json.dumps({"screens":[dict(name="SYN", x=0, y=0, width=width,
                         height=height, logicalDpi=96, devicePixelRatio=1)]}), encoding="utf-8")
                    env = dict(os.environ, PYTHONUTF8="1", QT_SCALE_FACTOR=scale,
                               QT_QPA_PLATFORM=f'offscreen:configfile={cfg.relative_to(root).as_posix()}')
                    subprocess.run([sys.executable, "-B", "-c", _SCENARIO, scale], cwd=root, env=env,
                                   timeout=80, check=True)


_SCENARIO = r"""
from copy import deepcopy
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
import json, os, sys
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox
sys.path.insert(0,"tests")
from test_continuation56 import Continuation56Tests
from electrochem_lab.workstation.continuation_view56 import ContinuationDialog56
from electrochem_lab.workstation.service56 import Workstation56

QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
app=QApplication([])
app.setQuitOnLastWindowClosed(False)
if sys.platform=="win32":
    f=Path(os.environ.get("SystemRoot","C:/Windows"))/"Fonts/msyh.ttc"
    if f.is_file():
        assert QFontDatabase.addApplicationFont(str(f))>=0
        app.setFont(QFont("Microsoft YaHei UI",9))
screen=app.primaryScreen()
scale=screen.devicePixelRatio()
screen_size=(screen.geometry().width(),screen.geometry().height())
assert app.platformName()=="offscreen" and isclose(scale,float(sys.argv[1]),abs_tol=.001)
left=Qt.MouseButton.LeftButton

def hit(w):
    assert w.isEnabled() and w.isVisible(),w.objectName()
    if isinstance(w,QCheckBox):
        QTest.mouseClick(w,left,pos=QPoint(8,w.height()//2))
    else:
        QTest.mouseClick(w,left)
    app.processEvents()

def grab(w,name):
    folder=os.environ.get("ECL56_VIEW_PROOF")
    if folder:
        p=Path(folder)/f"{name}-{sys.argv[1]}.png"
        assert not p.exists()
        assert w.grab().save(str(p))

with TemporaryDirectory() as tmp:
    root=Path(tmp)
    s=Workstation56(root/"state")
    try:
        eids,entry,pid=Continuation56Tests._preconditions(s,root)
        plans,comparisons=deepcopy(s.lab.list("plan")),deepcopy(s.research_comparisons())
        old_entities={k:deepcopy(s.lab.list(k)) for k in ("sample","electrode","batch","acquisition","record")}
        s.lab.save("plan",{"conditions":"计划 24 °C"},pid)
        calls=[]
        def show():
            d=ContinuationDialog56(s,pid,open_plan=lambda p:calls.append(("plan",p)),
                                    open_comparison=lambda e:calls.append(("comparison",e)),
                                    open_record=lambda r:calls.append(("record",r)))
            d.show()
            app.processEvents()
            return d
        def preview(d):
            hit(d.preview_btn)
            assert d.stack.currentIndex()==1 and not d.approve.isChecked(),d.message.text()
            assert d.start_btn.isVisible() and not d.start_btn.isEnabled()
            assert "计划 24 °C" in d.review.toPlainText()
            assert "实际执行条件：未确认" in d.review.toPlainText()
            assert "计划 23 °C" not in d.review.toPlainText()
            for button in (d.approve,d.start_btn,d.close_btn):
                p=button.mapTo(d,QPoint())
                assert p.x()>=0 and p.y()>=0 and p.x()+button.width()<=d.width() and p.y()+button.height()<=d.height()

        start=deepcopy(s.project)
        g=s.generation
        d=show()
        assert "另外做固定条件对照" in d.summary.toPlainText()
        assert "计划 23 °C" in d.initial.toPlainText()
        assert "计划 24 °C" in d.current.toPlainText()
        assert "未登记" in d.current.toPlainText()  # do not infer a version for the edited method intent
        assert not d.start_btn.isVisible()
        grab(d,"continuation")
        preview(d)
        hit(d.close_btn)
        assert s.project==start and s.generation==g
        d=show()
        preview(d)
        s.lab.save("plan",{"purpose":"更正后的研究问题仍需当面审阅"},pid)
        checkpoint=deepcopy(s.project)
        hit(d.approve)
        hit(d.start_btn)
        assert s.project==checkpoint and d.outcome is None and "版本" in d.message.text()
        hit(d.back_btn)
        assert "更正后的研究问题仍需当面审阅" in d.current.toPlainText()
        preview(d)
        hit(d.approve)
        grab(d,"preview")
        hit(d.start_btn)
        assert d.outcome and d.outcome["plan_id"]==pid
        rid=d.outcome["experiment_id"]
        assert all(s.lab.list(k)==v for k,v in old_entities.items() if k!="record")
        assert len(s.lab.list("record"))==len(old_entities["record"])+1
        assert len(s.lab.list("plan"))==len(plans)
        assert s.research_comparisons()==comparisons
        record=s.lab.get("record",rid)
        assert not any(record.get(k) for k in ("conditions","parameters","protocol","sample_ids","batch_id"))
        assert record["planned_snapshot"]["conditions"]=="计划 24 °C"
        assert s.condition_evidence(rid) is None

        path=root/"SYN 开始后仍待实际确认.ecl56"
        s.save(path); s.open(path)
        d=show()
        assert not d.preview_btn.isEnabled()
        d.tabs.setCurrentIndex(2)
        assert d.executions.currentData() is None and not d.record_btn.isEnabled()
        d.executions.setCurrentIndex(d.executions.findData(rid))
        assert "未确认" in d.actual.toPlainText() and "24 °C" not in d.actual.toPlainText()
        grab(d,"actual-unconfirmed")
        hit(d.record_btn)
        assert calls==[("record",rid)]
        d=show()
        hit(d.source_btn)
        assert calls[-1]==("comparison",entry)
        d=show()
        hit(d.plan_btn)
        assert calls[-1]==("plan",pid)
        assert s.research_comparisons()==comparisons
        if os.environ.get("ECL56_VIEW_PROOF"):
            path=Path(os.environ["ECL56_VIEW_PROOF"])/f"viewport-{sys.argv[1]}.json"
            with path.open("x",encoding="utf-8") as f:
                json.dump(dict(platform=app.platformName(),dpr=scale,viewport=screen_size,
                     first_execution_exact=True,actual_unconfirmed=True),f,indent=2)
    finally:
        s.release_drafts()
"""
