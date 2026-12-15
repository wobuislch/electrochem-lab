"""Windows Qt widgets, synthetic acquired data, no old or live user project."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6") and find_spec("matplotlib"), "Qt plotting dependencies required")
class ResearchWorkflow55(unittest.TestCase):
    def test_research_to_explicit_empty_plan_and_exact_reverse_link_two_dpi(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl55-qt-proof-", dir=root) as tmp:
            c = Path(tmp)/"screen.json"
            c.write_text(json.dumps({"screens": [dict(name="SYN", x=0, y=0, width=1920,
                               height=986, logicalDpi=96, devicePixelRatio=1)]}), encoding="utf-8")
            for scale in ("1.50", "1.75"):
                with self.subTest(scale=scale):
                    env = dict(os.environ, QT_SCALE_FACTOR=scale, PYTHONUTF8="1",
                               QT_QPA_PLATFORM=f"offscreen:configfile={c.relative_to(root).as_posix()}")
                    subprocess.run([sys.executable, "-B", "-c", _SCENARIO, scale], cwd=root,
                                   env=env, timeout=55, check=True)


_SCENARIO = r"""
from copy import deepcopy
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
import os, sys, traceback
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QTableWidgetItem
sys.path.insert(0,"tests")
from test_compare_adapter53 import PARAMS, register_synthetic
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.compare53 import build_comparison, list_candidates
from electrochem_lab.workstation.research_view55 import CompareDialog55, PlanDraftDialog55, PlanSourceDialog55, ResearchDialog55
from electrochem_lab.workstation.service55 import Workstation55

QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
app=QApplication([])
app.setQuitOnLastWindowClosed(False)
if sys.platform=="win32":
    f=Path(os.environ.get("SystemRoot","C:/Windows"))/"Fonts/msyh.ttc"
    if f.is_file():
        assert QFontDatabase.addApplicationFont(str(f))>=0
        app.setFont(QFont("Microsoft YaHei UI",9))
assert app.platformName()=="offscreen"
assert isclose(app.primaryScreen().devicePixelRatio(),float(sys.argv[1]),abs_tol=.001)
left=Qt.MouseButton.LeftButton

def click(widget):
    assert widget.isEnabled() and widget.isVisible(), widget.objectName()
    QTest.mouseClick(widget,left)
    app.processEvents()

def picture(w,name):
    folder=os.environ.get("ECL55_RESEARCH_PROOF")
    if folder:
        p=Path(folder)/f"{name}-{sys.argv[1]}.png"
        assert not p.exists()
        assert w.grab().save(str(p))

def modal(action, visit):
    errors, seen = [], []
    timer=QTimer()
    timer.setInterval(40)
    def drive():
        w=app.activeModalWidget()
        if w is None:
            return
        timer.stop()
        seen.append(type(w).__name__)
        try:
            visit(w)
        except BaseException:
            errors.append(traceback.format_exc())
            w.reject()
    timer.timeout.connect(drive)
    timer.start()
    try: action()
    finally: timer.stop()
    assert len(seen)==1 and not errors,(seen,errors)

with TemporaryDirectory() as tmp:
    root=Path(tmp)
    s=Workstation55(root/"state")
    s.new("SYN 第三轮")
    try:
        records={}
        for tag,v in (("A",1),("B",1.5)):
            record,ids=register_synthetic(s,root,tag,v)
            records[tag]=record
            b=next(row for row in s.lab.list("batch") if row["code"]=="B-"+tag)
            s.lab.save("batch",{"status":"已完成"},b["id"])
            s.confirm_conditions(record,mode="actual",values={"conditions":"25 °C","protocol":"i-t"},
                                 actor="SYN scientist",reason="合成记录读回")
            s.analyze(ids,PARAMS)
            s.fit(ids)
        provider=CompareSource(s)
        ids=[r["id"] for r in list_candidates(provider)]
        frozen=build_comparison(provider,ids,target_x=2)
        assert frozen["deltas"][0]["observed"]==.5
        notes={"observation":"SYN +0.5 µA","interpretation":"未证明机理","next_step":"补对照"}
        first=s.save_comparison(frozen,notes)
        second=s.save_comparison(frozen,{**notes,"next_step":"不同一条待办"})
        selected=[]
        cmp=CompareDialog55(provider,history=s.research_comparisons(),save=s.save_comparison,
                            open_research=selected.append)
        cmp.show()
        cmp.a.setCurrentIndex(1)
        cmp.b.setCurrentIndex(2)
        cmp.target.setText("2")
        click(cmp.build_btn)
        cmp.tabs.setCurrentIndex(2)
        assert not cmp.research_btn.isEnabled()
        click(cmp.save_btn)
        assert cmp.research_btn.isEnabled()
        newest=s.research_comparisons()[-1]["entry_id"]
        click(cmp.research_btn)
        assert selected==[newest]
        cmp.history.setCurrentIndex(cmp.history.findData(0))
        cmp.tabs.setCurrentIndex(2)
        assert not cmp.export_btn.isEnabled()
        click(cmp.research_btn)
        assert selected==[newest,first] and first!=second
        picture(cmp,"exact-comparison")
        cmp.close()

        origin_before=deepcopy(s.research_comparisons())
        stable_before={kind:deepcopy(s.lab.list(kind)) for kind in
                       ("sample","electrode","batch","record","acquisition")}
        r=ResearchDialog55(s,comparison_id=first)
        r.show()
        app.processEvents()
        r.author.setText("SYN researcher")
        r.observation.setPlainText("2 µM 观察偏移 +0.5 µA，斜率无差。")
        r.hypotheses.setPlainText("候选解释：基线偏移，不是已证实机理。")
        r.evidence_gaps.setPlainText("缺独立新批次与空白对照。")
        r.task_text.setPlainText("验证空白偏移\n独立新批次复测")
        click(r.save_note_btn)
        assert r.task_list.count()==2
        r.task_list.setCurrentRow(0)
        app.processEvents()
        task=s.research_notes(first)[0]["tasks"][0]
        assert s.research_task(task["id"])["state"]=="open"
        assert r.prepare_btn.isEnabled()
        baseline=s.generation
        plan_count=len(s.lab.list("plan"))
        picture(r,"research-todos")

        def drive_plan(w, submit):
            assert isinstance(w,PlanDraftDialog55) and w.task_id==task["id"]
            assert not any((w.name.text(),w.question.toPlainText(),w.conditions.toPlainText(),
                            w.method.text(),w.method_version.text()))
            click(w.preview_btn)
            assert w.error.isVisible() and s.generation==baseline
            click(w.use_task)
            assert w.question.toPlainText()=="验证空白偏移" and not w.use_task.isEnabled()
            assert not any((w.name.text(),w.conditions.toPlainText(),w.method.text(),w.method_version.text()))
            w.name.setText("SYN C 空白对照")
            w.question.setPlainText("新批次空白是否仍有偏移？")
            w.conditions.setPlainText("仅计划复测，条件待研究者另行确定")
            w.method.setText("SYN 人工选择方法")
            w.method_version.setText("v3")
            for col,txt in enumerate(("计划时间","20","s")):
                w.parameters.setItem(0,col,QTableWidgetItem(txt))
            click(w.preview_btn)
            assert w.commit_btn.isVisible() and not w.commit_btn.isEnabled(),w.error.toPlainText()
            assert w.commit_btn.geometry().bottom() <= w.commit_btn.parentWidget().height()
            assert "计划时间 = 20 s" in w.receipt.toPlainText() and "v3" in w.receipt.toPlainText()
            assert "25 °C" not in w.receipt.toPlainText()
            assert len(s.lab.list("plan"))==plan_count and s.generation==baseline
            if not submit:
                click(w.cancel_btn)
                return
            w.approve.setChecked(True)
            picture(w,"plan-review")
            click(w.commit_btn)

        modal(lambda:click(r.prepare_btn),lambda w:drive_plan(w,False))
        assert s.generation==baseline and len(s.lab.list("plan"))==plan_count
        modal(lambda:click(r.prepare_btn),lambda w:drive_plan(w,True))
        assert len(s.lab.list("plan"))==plan_count+1 and r.outcome, r.message.text()
        pid=r.outcome["plan_id"]
        assert s.research_task(task["id"])["state"]=="converted" and not r.prepare_btn.isEnabled()
        assert s.research_task(s.research_notes(first)[0]["tasks"][1]["id"])["state"]=="open"
        assert all(s.lab.list(k)==v for k,v in stable_before.items())
        assert s.research_comparisons()==origin_before
        assert s.source_for_plan(pid)["source_anchor"]["entry_id"]==first
        r.close()
        saved=root/"SYN 新计划.ecl55"
        s.save(saved)
        s.open(saved)
        seen=[]
        w=PlanSourceDialog55(s,pid,open_comparison=seen.append)
        w.show()
        app.processEvents()
        assert first in w.source_doc.toPlainText() and "验证空白偏移" in w.source_doc.toPlainText()
        picture(w,"plan-origin")
        click(w.findChild(QPushButton,"r55_source_open"))
        assert seen==[first]

        correction=s.preview_condition_correction(
            records["B"],mode="actual",values={"conditions":"26 °C","protocol":"i-t"},
            actor="SYN scientist",reason="复核条件后追加")
        s.commit_condition_correction(correction)
        stale=ResearchDialog55(s,comparison_id=first)
        stale.show()
        stale.tabs.setCurrentIndex(1)
        stale.task_list.setCurrentRow(1)
        app.processEvents()
        assert not stale.prepare_btn.isEnabled() and "待核" in stale.source_state.text()
        stale.close()
    finally:
        s.release_drafts()
"""
