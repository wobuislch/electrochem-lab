"""Exercise Qt rebind controls on fresh SYN data only, including high DPI."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6"), "Qt required")
class IdentityRebindPresentation58(unittest.TestCase):
    def test_exact_cancel_review_confirm_and_history_in_two_viewports(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl58-qt-proof-", dir=root) as tmp:
            cfg = Path(tmp) / "screen.json"
            for scale, width, height in (("1.50", 1920, 986), ("1.75", 1366, 768)):
                with self.subTest(scale=scale, screen=(width, height)):
                    cfg.write_text(json.dumps({"screens":[dict(name="SYN",x=0,y=0,width=width,
                         height=height,logicalDpi=96,devicePixelRatio=1)]}), encoding="utf-8")
                    env = dict(os.environ, PYTHONUTF8="1", QT_SCALE_FACTOR=scale,
                               QT_QPA_PLATFORM=f'offscreen:configfile={cfg.relative_to(root).as_posix()}')
                    subprocess.run([sys.executable,"-B","-c",_SCENARIO,scale],cwd=root,env=env,
                                   timeout=80,check=True)


_SCENARIO = r"""
from copy import deepcopy
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
import json, os, sys, traceback
from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox
sys.path.insert(0,"tests")
from test_continuation56 import Continuation56Tests
from test_compare_adapter53 import PARAMS
from electrochem_lab.workstation.compare53 import build_comparison, comparison_status, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.identity_rebind_view58 import (
    ExecutionReviewDialog58, IdentityRebindDialog58, IdentityRebindHistory58)
from electrochem_lab.workstation.service58 import Workstation58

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
    if isinstance(w,QCheckBox):
        QTest.mouseClick(w,left,pos=QPoint(8,w.height()//2))
    else:
        QTest.mouseClick(w,left)
    app.processEvents()

def choose(w, stable_id):
    target=next(w.item(i) for i in range(w.count()) if w.item(i).data(Qt.ItemDataRole.UserRole)==stable_id)
    w.scrollToItem(target)
    app.processEvents()
    QTest.mouseClick(w.viewport(),left,pos=w.visualItemRect(target).center())
    app.processEvents()
    assert w.currentItem().data(Qt.ItemDataRole.UserRole)==stable_id

def grab(w,name):
    folder=os.environ.get("ECL58_VIEW_PROOF")
    if folder:
        p=Path(folder)/f"{name}-{sys.argv[1]}.png"
        assert not p.exists()
        assert w.grab().save(str(p))

def modal(action, visit):
    errors,seen=[],[]
    timer=QTimer()
    timer.setInterval(35)
    def drive():
        d=app.activeModalWidget()
        if d is None:
            return
        timer.stop()
        seen.append(type(d).__name__)
        try: visit(d)
        except BaseException:
            errors.append(traceback.format_exc())
            d.reject()
    timer.timeout.connect(drive)
    timer.start()
    try: action()
    finally: timer.stop()
    assert len(seen)==1 and not errors,(seen,errors)

with TemporaryDirectory() as tmp:
    root=Path(tmp)
    s=Workstation58(root/"state")
    try:
        _,old_entry,plan=Continuation56Tests._preconditions(s,root)
        eid=s.start_continuation(s.preview_continuation(plan))["experiment_id"]
        s.confirm_conditions(eid,mode="actual",values={"conditions":"26 °C","protocol":"i-t",
             "parameters":[dict(name="温度",value="26",unit="°C")]},actor="SYN",reason="合成实际证据")
        lab=s.lab
        batch=lab.save("batch",{"name":"SYN C 制备","code":"B-C","status":"已完成"})
        def acquisition(code):
            sample=lab.save("sample",{"name":"SYN 样品 "+code,"code":"S-"+code,"batch_id":batch})
            electrode=lab.save("electrode",{"name":"SYN 电极 "+code,"code":"E-"+code,
                                           "batch_id":batch,"sample_id":sample})
            return lab.save("acquisition",{"code":"Q-"+code,"name":"相同采集名称","experiment_id":eid,
                    "sample_id":sample,"electrode_id":electrode,"batch_id":batch,"method":"i-t",
                    "repeat_type":"技术重复","replicate_id":"TECH-"+code,"status":"已确认"})
        old=acquisition("C-1")
        target=acquisition("C-NEW")
        ds=[]
        for i,err in enumerate((.125,-.125,-.125,.125),1):
            aid=old if i==1 else acquisition(f"C-{i}")
            folder=root/f"SYN C {i}"
            folder.mkdir()
            src=folder/"相同名字.csv"
            body="Time (s),Current (uA)\n"+ "".join(f"{t},{2-2*i+err+(t-4)/8}\n" for t in range(9))
            src.write_text(body,encoding="utf8")
            ds.append(s.import_many([src],eid,{"method":"i-t"},acquisition_refs=[aid],
                                    per_file=[{"concentration":i,"concentration_unit":"uM"}])[0])
        s.update_experiment(eid,method="i-t",concentration_unit="uM",analyte="X",batch_id="B-C")
        run=s.analyze(ds,PARAMS)
        fit=s.fit(ds)
        provider=CompareSource(s)
        by_fit={r["fit_id"]:r["id"] for r in list_candidates(provider)}
        source=s.research_comparisons()[0]["snapshot"]
        fit_a=source["series"][0]["fit_id"]
        target_snapshot=build_comparison(provider,[by_fit[fit_a],by_fit[fit["fit_id"]]],
                                         target_x=2,confirmation="合成有意比较")
        affected_entry=s.save_comparison(target_snapshot,{"observation":"SYN","interpretation":"仅观察","next_step":"核身份"})
        out=root/"SYN 经登记原始表.csv"
        s.export_table(out,[ds[0]],"raw")
        out_bytes=out.read_bytes()
        did=ds[0]
        versions=[]
        prev=deepcopy(s.project)
        gen=s.generation

        w=ExecutionReviewDialog58(s,eid,on_change=versions.append)
        w.show()
        app.processEvents()
        w.tabs.setCurrentIndex(2)
        assert not w.rebind_btn.isEnabled()
        choose(w.datasets,did)
        assert w.rebind_btn.isEnabled()
        def drive(d,should_save):
            assert isinstance(d,IdentityRebindDialog58) and d.dataset_id==did
            assert d.target.currentIndex()==0 and d.target.currentData() is None
            assert not d.preview_btn.isEnabled()
            assert "原关联" in d.target.itemText(d.target.findData(old))
            assert not d.target.model().item(d.target.findData(old)).isEnabled()
            d.target.setCurrentIndex(d.target.findData(target))
            d.actor.setText("SYN 复核员")
            d.reason.setPlainText("合成仪器记录编号与样品台账复核后更正")
            click(d.preview_btn)
            assert d.stack.currentIndex()==1,d.message.text()
            assert old in d.before.toPlainText() and target in d.after.toPlainText()
            assert not d.approve.isEnabled() and not d.commit_btn.isEnabled()
            assert fit["fit_id"] in d.effects.toPlainText()
            assert affected_entry in d.effects.toPlainText() and "SYN 经登记原始表.csv" in d.effects.toPlainText()
            assert s.project==prev and s.generation==gen
            if not should_save:
                click(d.cancel_btn)
                return
            tabs=d.review_tabs.tabBar()
            QTest.mouseClick(tabs,left,pos=tabs.tabRect(1).center())
            app.processEvents()
            assert d.approve.isEnabled() and not d.approve.isChecked()
            assert not d.commit_btn.isEnabled()
            click(d.approve)
            for btn in (d.approve,d.commit_btn,d.cancel_btn):
                pos=btn.mapTo(d,QPoint())
                assert pos.x()>=0 and pos.y()>=0 and pos.x()+btn.width()<=d.width() and pos.y()+btn.height()<=d.height()
            grab(d,"preview-impacts")
            click(d.commit_btn)
            assert d.outcome,d.message.text()
        modal(lambda:click(w.rebind_btn),lambda d:drive(d,False))
        assert s.project==prev and not versions
        modal(lambda:click(w.rebind_btn),lambda d:drive(d,True))
        assert len(versions)==1 and s.project["lab52"]["dataset_links"][did]["acquisition_id"]==target
        assert s.project["lab52"]["run_links"]==prev["lab52"]["run_links"]
        assert s.project["extra53"]==prev["extra53"] and out.read_bytes()==out_bytes
        assert not comparison_status(CompareSource(s),target_snapshot)["publishable"]
        assert comparison_status(CompareSource(s),source)["publishable"]
        assert s.identity_rebind_history(eid,did)[0]["id"]==versions[0]["id"]
        assert w.datasets.currentItem().data(Qt.ItemDataRole.UserRole)==did
        assert target in w.dataset_detail.toPlainText()
        w.close()
        p=root/"SYN C 身份已更正.ecl58"
        s.save(p)
        s.open(p)
        w=ExecutionReviewDialog58(s,eid)
        w.show()
        app.processEvents()
        w.tabs.setCurrentIndex(2)
        choose(w.datasets,did)
        def history(d):
            assert isinstance(d,IdentityRebindHistory58)
            assert d.events.currentItem() is None
            choose(d.events,versions[0]["id"])
            text=d.details.toPlainText()
            assert all(term in text for term in (old,target,affected_entry,"合成仪器记录"))
            grab(d,"reopened-history")
            d.reject()
        modal(lambda:click(w.history_btn),history)
        w.close()
        if os.environ.get("ECL58_VIEW_PROOF"):
            path=Path(os.environ["ECL58_VIEW_PROOF"])/f"viewport-{sys.argv[1]}.json"
            with path.open("x",encoding="utf-8") as f:
                json.dump(dict(platform=app.platformName(),dpr=scale,viewport=size,
                               cancel_wrote_nothing=True,exact_history=True,commits=len(versions)),f,indent=2)
    finally:
        s.release_drafts()
"""
