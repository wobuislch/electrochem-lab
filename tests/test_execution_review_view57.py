"""Real service and Windows Qt controls; only newly generated SYN data."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6"), "Qt required")
class ExecutionReviewPresentation57(unittest.TestCase):
    def test_read_only_handoff_and_exact_archive_action_in_two_viewports(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl57-qt-proof-", dir=root) as tmp:
            cfg = Path(tmp) / "screen.json"
            for scale, width, height in (("1.50", 1920, 986), ("1.75", 1366, 768)):
                with self.subTest(scale=scale, screen=(width, height)):
                    cfg.write_text(json.dumps({"screens":[dict(name="SYN", x=0, y=0, width=width,
                         height=height, logicalDpi=96, devicePixelRatio=1)]}), encoding="utf-8")
                    env = dict(os.environ, PYTHONUTF8="1", QT_SCALE_FACTOR=scale,
                               QT_QPA_PLATFORM=f'offscreen:configfile={cfg.relative_to(root).as_posix()}')
                    subprocess.run([sys.executable, "-B", "-c", _SCENARIO, scale], cwd=root, env=env,
                                   timeout=70, check=True)


_SCENARIO = r"""
from copy import deepcopy
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json, os, sys
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
sys.path.insert(0,"tests")
from test_continuation56 import Continuation56Tests
from electrochem_lab.workstation.execution_review_view57 import ExecutionReviewDialog57
from electrochem_lab.workstation.service57 import Workstation57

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
size=(screen.geometry().width(),screen.geometry().height())
assert isclose(scale,float(sys.argv[1]),abs_tol=.001)
left=Qt.MouseButton.LeftButton

def click(w):
    assert w.isVisible() and w.isEnabled(),w.objectName()
    QTest.mouseClick(w,left)
    app.processEvents()

def choose(w, stable_id):
    target=next(w.item(i) for i in range(w.count()) if w.item(i).data(Qt.ItemDataRole.UserRole)==stable_id)
    w.scrollToItem(target)
    app.processEvents()
    QTest.mouseClick(w.viewport(),left,pos=w.visualItemRect(target).center())
    app.processEvents()
    assert w.currentItem().data(Qt.ItemDataRole.UserRole)==stable_id

def snapshot(w,name):
    out=os.environ.get("ECL57_VIEW_PROOF")
    if out:
        p=Path(out)/f"{name}-{sys.argv[1]}.png"
        assert not p.exists()
        assert w.grab().save(str(p))

with TemporaryDirectory() as tmp:
    root=Path(tmp)
    s=Workstation57(root/"state")
    try:
        _,entry,plan=Continuation56Tests._preconditions(s,root)
        eid=s.start_continuation(s.preview_continuation(plan))["experiment_id"]
        s.confirm_conditions(eid,mode="partial",values={"conditions":"SYN 实测 21 °C"},
                             actor="SYN operator",reason="合成条件只确认温度；方法待核")
        s.lab.save("record",{"conditions":"旧文字 55 °C"},eid)
        lab=s.lab
        batch=lab.save("batch",{"name":"SYN C 制备","code":"B-C","status":"已完成"})
        sample=lab.save("sample",{"name":"SYN C 样品","code":"S-C","batch_id":batch})
        electrode=lab.save("electrode",{"name":"SYN C 电极","code":"E-C","batch_id":batch,"sample_id":sample})
        acq=lab.save("acquisition",{"code":"Q-C","experiment_id":eid,"sample_id":sample,
             "electrode_id":electrode,"batch_id":batch,"method":"i-t","repeat_type":"技术重复",
             "replicate_id":"SYN-C-1","status":"已确认"})
        paths=[]
        for j in (1,2):
            folder=root/f"SYN 仪器副本 {j}"
            folder.mkdir()
            path=folder/"相同名字.csv"
            path.write_text(f"Time (s),Current (uA)\n0,{j}\n1,{j+1}\n2,{j+2}\n",encoding="utf8")
            paths.append(path)
        d1=s.import_many([paths[0]],eid,{"method":"i-t"},acquisition_refs=[acq])[0]
        d2=s.import_many([paths[1]],eid,{"method":"i-t"})[0]
        p=root/"SYN C 执行交接.ecl57"
        s.save(p);s.open(p)
        baseline=deepcopy(s.project)
        generation=s.generation
        called=[]
        hits=[]
        real_verify=s.verify_execution_archive
        def checked(experiment,dataset,*,key):
            hits.append((experiment,dataset))
            assert key[1:4]==[experiment,"verify",dataset]
            return real_verify(experiment,dataset,key=key)
        s.verify_execution_archive=checked
        def show():
            w=ExecutionReviewDialog57(s,eid,navigate=called.append)
            w.show()
            app.processEvents()
            return w
        w=show()
        assert not hits and s.project==baseline
        assert "只读来路" in w.summary.toPlainText()
        assert "缓冲体系是否影响已有差异" in w.summary.toPlainText()
        assert "仅部分" in w.actual.toPlainText() and "已确认实际条件：SYN 实测 21 °C" in w.actual.toPlainText()
        assert "已确认实际方法：未确认" in w.actual.toPlainText()
        assert "已确认实际条件：旧文字" not in w.actual.toPlainText()
        assert "已确认实际条件：计划 23 °C" not in w.actual.toPlainText()
        snapshot(w,"handoff-facts")
        click(w.actual_btn)
        assert called[-1]["kind"]=="actual" and called[-1]["object_id"]==eid
        assert called[-1]["focus_field"]=="parameters"
        w=show()
        click(w.orig_btn)
        assert called[-1]["kind"]=="orig" and called[-1]["object_id"]==entry
        w=show()
        w.tabs.setCurrentIndex(1)
        assert w.acquisitions.currentItem() is None and not w.acq_btn.isEnabled()
        choose(w.acquisitions,acq)
        assert acq in w.acq_detail.toPlainText()
        click(w.acq_btn)
        assert called[-1]["kind"]=="acquisition" and called[-1]["object_id"]==acq
        w=show()
        w.tabs.setCurrentIndex(2)
        assert w.datasets.currentItem() is None and not w.verify_btn.isEnabled() and not w.dataset_btn.isEnabled()
        assert w.datasets.count()==2
        choose(w.datasets,d1)
        assert "本次尚未核内部存档" in w.dataset_detail.toPlainText() and not hits
        assert acq in w.dataset_detail.toPlainText()
        # This check concerns packaged/archive bytes only, not the original path.
        with patch.object(Path,"read_bytes",side_effect=AssertionError("unexpected external read")):
            click(w.verify_btn)
        assert hits==[(eid,d1)]
        assert "内部保存副本摘要一致" in w.dataset_detail.toPlainText()
        assert "曲线摘要：一致" in w.dataset_detail.toPlainText()
        assert "仍不证明" in w.status.text()
        for button in (w.verify_btn,w.dataset_btn):
            pos=button.mapTo(w,QPoint())
            assert pos.x()>=0 and pos.y()>=0 and pos.x()+button.width()<=w.width()
            assert pos.y()+button.height()<=w.height()
        snapshot(w,"archive-reviewed")
        choose(w.datasets,d2)
        assert "登记采集 ID：无" in w.dataset_detail.toPlainText()
        assert "本次尚未核内部存档" in w.dataset_detail.toPlainText()
        assert d1 not in w.dataset_detail.toPlainText()
        prior=len(called)
        with patch.object(s,"resolve_review_action",return_value=None):
            click(w.dataset_btn)
        assert len(called)==prior and w.isVisible() and "已变化" in w.status.text()
        click(w.dataset_btn)
        assert called[-1]["kind"]=="dataset" and called[-1]["object_id"]==d2
        assert s.project==baseline and s.generation==generation and s.condition_evidence(eid)["mode"]=="partial"
        if os.environ.get("ECL57_VIEW_PROOF"):
            path=Path(os.environ["ECL57_VIEW_PROOF"])/f"viewport-{sys.argv[1]}.json"
            with path.open("x",encoding="utf-8") as f:
                json.dump(dict(platform=app.platformName(),dpr=scale,viewport=size,project_unchanged=True,
                               explicitly_verified=len(hits),exact_routes=len(called)),f,indent=2)
    finally:
        s.release_drafts()
"""
