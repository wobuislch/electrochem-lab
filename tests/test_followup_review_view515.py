"""Actual Qt evidence/judgment review over a synthetic formally saved C execution."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6"), "Qt required")
class FollowupReviewDialog515Test(unittest.TestCase):
    def test_exact_evidence_manual_revision_and_historical_readback(self):
        repo = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl515-qt-") as temp:
            config = Path(temp) / "screen.json"
            config.write_text(json.dumps({"screens":[dict(name="SYN", x=0, y=0, width=1920,
                height=1080, logicalDpi=96, devicePixelRatio=1)]}), encoding="utf-8")
            roots = [str(repo), str(repo/"tests"), os.environ.get("PYTHONPATH","")]
            env = dict(os.environ, PYTHONUTF8="1", QT_SCALE_FACTOR="1.75",
                PYTHONPATH=os.pathsep.join(filter(None, roots)),
                QT_QPA_PLATFORM="offscreen:configfile=screen.json")
            run = subprocess.run([sys.executable,"-B","-c",_SCENARIO],cwd=temp,env=env,
                                 capture_output=True,encoding="utf-8",errors="replace",timeout=125)
            self.assertEqual(run.returncode,0,run.stdout+"\n"+run.stderr)


_SCENARIO = r"""
from copy import deepcopy
from hashlib import sha256
from math import isclose
from pathlib import Path
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_publication_trace514 import PublicationTrace514Tests
from electrochem_lab.workstation.followup_review_view515 import FollowupReviewDialog515
from electrochem_lab.workstation.service5_15 import Workstation515
import json,os,time

QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
app=QApplication([])
app.setQuitOnLastWindowClosed(False)
font=Path(os.environ.get("SystemRoot","C:/Windows"))/"Fonts/msyh.ttc"
if font.is_file():
    assert QFontDatabase.addApplicationFont(str(font))>=0
    app.setFont(QFont("Microsoft YaHei UI",9))
dpr=app.primaryScreen().devicePixelRatio()
assert isclose(dpr,1.75,abs_tol=.001)
left=Qt.MouseButton.LeftButton

def click(w):
    assert w.isVisible() and w.isEnabled(), w.objectName()
    QTest.mouseClick(w,left,pos=w.rect().center())
    app.processEvents()

def settle(d):
    until=time.monotonic()+15
    while d._job is not None and time.monotonic()<until:
        QTest.qWait(18)
    if d._job is not None:
        detail=d.status.text()
        d.reject()
        while d._job is not None:
            QTest.qWait(18)
        raise AssertionError("control deadline: "+detail)

def select(d,widget,uid,keyboard=False):
    row=next(widget.item(i) for i in range(widget.count()) if
             widget.item(i).data(Qt.ItemDataRole.UserRole)==uid)
    widget.scrollToItem(row)
    if keyboard:
        widget.setCurrentItem(row)
        widget.setFocus()
        QTest.keyClick(widget,Qt.Key.Key_Return)
    else:
        app.processEvents()
        QTest.mouseClick(widget.viewport(),left,pos=widget.visualItemRect(row).center())
    app.processEvents()
    settle(d)

def show(s,plan_id):
    d=FollowupReviewDialog515(s,plan_id)
    d.resize(1005,535)
    d.show()
    settle(d)
    QTest.qWait(75)
    for button in (d.preview_btn,d.confirm_btn,d.close_btn):
        p=button.mapTo(d,QPoint())
        assert p.x()+button.width()<=d.width() and p.y()+button.height()<=d.height(),button.objectName()
    assert d._entry_id is None and d.judgment.currentData()=="" and not d.preview_btn.isEnabled()
    return d

def form(d,decision="unresolved",basis="SYN 观察有描述性变化；暂不作因果判断。"):
    d.judgment.setCurrentIndex(d.judgment.findData(decision))
    d.reviewer.setText("SYN 核对人")
    d.basis.setPlainText(basis)
    d.gap.setPlainText("SYN 补足跨批独立电极的对照。")
    assert d.preview_btn.isEnabled(),d.status.text()

def picture(d,name):
    if os.getenv("ECL5_15_VIEW_PROOF"):
        p=Path(os.environ["ECL5_15_VIEW_PROOF"])/f"{name}.png"
        assert not p.exists() and d.grab().save(str(p))

fixture=PublicationTrace514Tests
s=None
try:
    fixture.setUpClass()
    old=fixture.project
    old_bytes=old.read_bytes()
    old_outputs=[sha256(p.read_bytes()).hexdigest() for p in fixture.files]
    s=Workstation515(fixture.root/"prefs-515")
    s.open_legacy_copy(old)
    eid=fixture.eid
    pid=s.project["lab52"]["records"][eid]["plan_id"]
    one,two,unrelated=fixture.entries
    raw=show(s,pid)
    assert raw.candidates.count()==0 and not raw.preview_btn.isEnabled()
    assert pid in raw.context_text.toPlainText() and eid in raw.context_text.toPlainText()
    click(raw.close_btn)
    target=fixture.root/"SYN C question review.ecl5_15"
    s.save(target)
    formal_before=target.read_bytes()
    scientific=lambda:deepcopy({k:s.project[k] for k in
        ("extra53","extra55","extra56","extra513","results","datasets")})
    baseline=scientific()
    epoch=s.generation
    d=show(s,pid)
    offered={d.candidates.item(i).data(Qt.ItemDataRole.UserRole) for i in range(d.candidates.count())}
    assert {one,two}==offered and unrelated not in offered
    d.candidates.setCurrentRow(0)
    assert not d.preview_btn.isEnabled() and d._entry_id is None
    select(d,d.candidates,two,keyboard=True)
    text=d.evidence.toPlainText()
    assert two in text and one not in text and "观测响应" in text and "模型估计" in text
    assert "C − A" in text and "当前可核" in d.today.text()
    form(d)
    d.gap.clear()
    assert not d.preview_btn.isEnabled()  # an unresolved judgment needs a real gap
    form(d)
    click(d.preview_btn)
    settle(d)
    assert d._proposal["binding"]["entry_id"]==two and not d.attest.isChecked()
    assert not d.confirm_btn.isEnabled() and s.generation==epoch
    d.basis.insertPlainText("还需保留初始不确定性。")
    assert d._proposal is None and not d.confirm_btn.isEnabled() and d.preview_btn.isEnabled()
    click(d.preview_btn)
    settle(d)
    assert d._proposal and not d.confirm_btn.isEnabled()
    click(d.close_btn)
    assert s.generation==epoch and target.read_bytes()==formal_before and scientific()==baseline

    d=show(s,pid)
    select(d,d.candidates,two)
    form(d)
    click(d.preview_btn)
    settle(d)
    assert d._proposal and not d.confirm_btn.isEnabled()
    QTest.mouseClick(d.attest,left,pos=QPoint(8,d.attest.height()//2))
    assert d.confirm_btn.isEnabled()
    picture(d,"human-preview-and-attestation")
    click(d.confirm_btn)
    settle(d)
    first=d.outcome
    assert first["binding"]["entry_id"]==two and first["decision"]=="unresolved"
    assert not first["project_saved"] and "待保存" in d.status.text()
    assert not d.confirm_btn.isEnabled() and not d.preview_btn.isEnabled()
    assert target.read_bytes()==formal_before and scientific()==baseline
    click(d.close_btn)
    s.save()
    s.open(target)
    d=show(s,pid)
    d.tabs.setCurrentIndex(2)
    select(d,d.history,first["id"])
    assert all(x in d.history_text.toPlainText() for x in (first["id"], two,"仍缺证据","当前可核", "已随工程保存"))
    d.tabs.setCurrentIndex(0)
    select(d,d.candidates,one)
    form(d,"tentative_support","SYN 继续检视 C 与参照的描述性变化，并保留补证。")
    click(d.preview_btn)
    settle(d)
    assert first["id"] in d.evidence.toPlainText() and d._proposal["previous_id"]==first["id"]
    QTest.mouseClick(d.attest,left,pos=QPoint(8,d.attest.height()//2))
    click(d.confirm_btn)
    settle(d)
    second=d.outcome
    assert second["binding"]["entry_id"]==one and second["previous_id"]==first["id"]
    assert second["id"]!=first["id"] and scientific()==baseline
    click(d.close_btn)
    s.save()
    actual=s.preview_identity_rebind(eid,fixture.did,fixture.target,actor="SYN",
                    reason="SYN 核对实验执行记录后更正确切采集身份")
    s.commit_identity_rebind(actual)
    s.save()
    s.open(target)
    d=show(s,pid)
    select(d,d.candidates,two)
    assert not d.preview_btn.isEnabled() and not d.judgment.isEnabled() and "历史" in d.today.text()
    d.tabs.setCurrentIndex(2)
    select(d,d.history,first["id"])
    hist=d.history_text.toPlainText()
    assert all(x in hist for x in (first["id"],two,"仍缺证据","历史或失效","不修改旧判断"))
    assert not d.preview_btn.isEnabled() and not d.confirm_btn.isEnabled()
    picture(d,"historical-evidence-with-frozen-human-judgment")
    click(d.close_btn)
    assert old.read_bytes()==old_bytes and [sha256(p.read_bytes()).hexdigest() for p in fixture.files]==old_outputs
    if os.getenv("ECL5_15_VIEW_PROOF"):
        p=Path(os.environ["ECL5_15_VIEW_PROOF"])/"followup-review-view.json"
        with p.open("x",encoding="utf-8") as h:
            json.dump(dict(qt=app.platformName(),dpr=dpr,no_implicit_candidates=True,
                explicit_same_snapshot_twin=True,observed_and_model_distinct=True,
                unresolved_gap_required=True,stale_edit_and_cancel_no_write=True,
                confirm_pending_until_save=True,append_exact_previous_no_overwrite=True,
                historical_current_health_separate=True,old_project_svg_untouched=True),h,ensure_ascii=False,indent=2)
finally:
    if s:
        s.release_drafts()
    fixture.doClassCleanups()
"""
