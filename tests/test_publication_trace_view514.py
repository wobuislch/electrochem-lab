"""175% Qt controls for evidence lookup; no actual project or SVG parser."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6"), "Qt required")
class FigurePublicationReviewView514Tests(unittest.TestCase):
    def test_exact_read_only_svg_review_and_lab_history(self):
        repo = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl514-qt-") as temp:
            config = Path(temp) / "screen.json"
            config.write_text(json.dumps({"screens": [dict(name="SYN", x=0, y=0, width=1920,
                height=1080, logicalDpi=96, devicePixelRatio=1)]}), encoding="utf-8")
            roots = [str(repo), str(repo/"tests"), os.environ.get("PYTHONPATH","")]
            env = dict(os.environ, PYTHONUTF8="1", QT_SCALE_FACTOR="1.75",
                       PYTHONPATH=os.pathsep.join(filter(None, roots)),
                       QT_QPA_PLATFORM="offscreen:configfile=screen.json")
            task = subprocess.run([sys.executable, "-B", "-c", _SCENARIO], cwd=temp, env=env,
                                  capture_output=True, encoding="utf-8", errors="replace", timeout=95)
            self.assertEqual(task.returncode, 0, task.stdout + "\n" + task.stderr)


_SCENARIO = r"""
from copy import deepcopy
from hashlib import sha256
from math import isclose
from pathlib import Path
from unittest.mock import patch
import json, os, time
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QPlainTextEdit
from test_publication_trace514 import PublicationTrace514Tests
from electrochem_lab.workstation import comparison_figure_output513
from electrochem_lab.workstation.identity_rebind_view58 import (
    IdentityRebindHistory58, _figure_publication_impact_text,
)
from electrochem_lab.workstation.publication_trace_view514 import FigurePublicationReview514
from electrochem_lab.workstation.service5_14 import Workstation514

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

def click(btn):
    assert btn.isVisible() and btn.isEnabled(), btn.objectName()
    QTest.mouseClick(btn,left,pos=btn.rect().center())
    app.processEvents()

def open_review(s):
    view=FigurePublicationReview514(s)
    view.resize(960,530)
    view.show()
    QTest.qWait(50)
    assert view.outcome is None and view.choose_btn.isEnabled()
    for button in (view.choose_btn,view.close_btn):
        pos=button.mapTo(view,QPoint())
        assert pos.x()+button.width()<=view.width() and pos.y()+button.height()<=view.height()
    return view

def finish(q):
    until=time.monotonic()+12
    while q._job is not None and time.monotonic()<until:
        QTest.qWait(17)
    if q._job is not None:
        q.reject()   # ask only the owned worker to cancel and keep its window alive
        while q._job is not None:
            QTest.qWait(17)
        raise AssertionError("SVG review took longer than the control deadline")

def select(q, filename, *, wait_after=True):
    with patch.object(QFileDialog,"getOpenFileName",return_value=(str(filename),"SVG 文件 (*.svg)")) as pick:
        click(q.choose_btn)
        assert pick.called
        assert pick.call_args.kwargs["options"] & QFileDialog.Option.DontUseNativeDialog
    if wait_after:
        finish(q)
    if filename:
        visible=q.status.text()+q.authority.text()+q.details.toPlainText()
        assert str(filename) not in visible and Path(filename).name not in visible
    return q.outcome

def shot(widget, name):
    folder=os.environ.get("ECL5_14_VIEW_PROOF")
    if folder:
        target=Path(folder)/f"{name}.png"
        assert not target.exists() and widget.grab().save(str(target))

fixture=PublicationTrace514Tests
s=None
try:
    fixture.setUpClass()
    old=fixture.project
    old_bytes=old.read_bytes()
    s=Workstation514(fixture.root/"prefs-514")
    s.open(old)
    project=fixture.root/"SYN exact publication trace.ecl5_13"
    s.save(project)
    chosen,other=fixture.entries[:2]
    d1=fixture.drafts[0]
    first,alternate=fixture.files[:2]
    r1,r2=fixture.exports[:2]
    csv1,csv2=fixture.csv[:2]
    pending=fixture.root/"SYN unsaved publication receipt.svg"
    with patch.object(comparison_figure_output513,"_render",return_value=b"<svg>SYN pending</svg>"):
        s.write_figure_svg(s.prepare_figure_svg(fixture.pending_draft),pending)
    stable=s.generation
    v=open_review(s)
    assert select(v,pending)=={"status":"unmatched"}
    assert "本工程没有匹配" in v.status.text() and not v.details.toPlainText()
    assert s.generation==stable
    click(v.close_btn)
    s.open(project)   # discard the pending receipt without deleting its file
    renamed=fixture.root/("SYN 手头改名的稿件 " + "测"*21 + ".svg")
    renamed.write_bytes(first.read_bytes())
    mutant=fixture.root/"SYN one byte yet same embedded IDs.svg"
    data=renamed.read_bytes()
    mutant.write_bytes(b"X"+data[1:])
    assert mutant.stat().st_size==renamed.stat().st_size
    recorded=deepcopy(s.project)
    before=(s.generation,project.read_bytes(),renamed.read_bytes(),alternate.read_bytes())
    v=open_review(s)
    with patch.object(s,"review_saved_svg",wraps=s.review_saved_svg) as operation:
        assert select(v,"") is None and "已取消选择" in v.status.text()
        assert not operation.called
    result=select(v,renamed)
    assert result["receipt_id"]==r1["id"] and result["comparison"]["state"]=="current",v.details.toPlainText()
    assert result["entry_id"]==chosen and result["draft_id"]==d1
    assert [row["id"] for row in result["companion_csv"]]==[csv1["id"]]
    visible=v.details.toPlainText()
    assert csv1["id"] in visible and csv2["id"] not in visible and other not in visible
    assert "未选择或核验 CSV 实体" in visible and "浓度单位" in visible and "B − A" in visible
    assert v.details.isReadOnly()
    v.details.selectAll()
    assert r1["id"] in v.details.textCursor().selectedText()
    cursor=v.details.textCursor()
    cursor.setPosition(0)
    v.details.setTextCursor(cursor)
    shot(v,"svg-exact-current-companion")
    assert select(v,mutant)=={"status":"unmatched"} and not v.details.toPlainText()
    result=select(v,alternate)
    assert result["entry_id"]==other and result["receipt_id"]==r2["id"]
    assert [row["id"] for row in result["companion_csv"]]==[csv2["id"]]

    real=s.review_saved_svg(renamed)
    def delayed(path,*,cancelled):
        end=time.monotonic()+4
        while not cancelled() and time.monotonic()<end:
            time.sleep(.015)
        assert cancelled()
        return real  # simulate a late answer that must not reappear
    with patch.object(s,"review_saved_svg",side_effect=delayed):
        select(v,renamed,wait_after=False)
        click(v.cancel_btn)
        finish(v)
    assert v.outcome is None and "已取消回查" in v.status.text() and not v.details.toPlainText()
    click(v.close_btn)
    assert (s.generation,project.read_bytes(),renamed.read_bytes(),alternate.read_bytes())==before
    assert s.project==recorded and old.read_bytes()==old_bytes

    eid,did=fixture.eid,fixture.did
    before_aid,after_aid=fixture.aid,fixture.target
    proposal=s.preview_identity_rebind(eid,did,after_aid,actor="SYN reviewer",
                                     reason="SYN 真正采集的电极和原登记识别号不一致")
    impact=_figure_publication_impact_text(s,proposal["impact"])
    assert r1["id"] in impact and r2["id"] in impact and "已随工程保存" in impact
    assert fixture.exports[2]["id"] not in impact
    event=s.commit_identity_rebind(proposal)
    s.save()
    s.open(project)
    with patch.object(s,"figure_publication_impact",wraps=s.figure_publication_impact) as projection:
        lab_view=IdentityRebindHistory58(s,eid,did)
        lab_view.show()
        item=next(lab_view.events.item(i) for i in range(lab_view.events.count())
                  if lab_view.events.item(i).data(Qt.ItemDataRole.UserRole)==event["id"])
        QTest.mouseClick(lab_view.events.viewport(),left,pos=lab_view.events.visualItemRect(item).center())
        details=lab_view.findChild(QPlainTextEdit,"i58_history_details").toPlainText()
        assert event["id"] in details and r1["id"] in details and r2["id"] in details
        assert "登记顺序" in details and projection.call_args.kwargs["event_id"]==event["id"]
        lab_view.reject()
    # Missing optional feature must not change old screens; projection failure is explicit.
    assert _figure_publication_impact_text(object(),{})==""
    with patch.object(s,"figure_publication_impact",side_effect=ValueError("SYN fault")):
        assert "不能视作没有" in _figure_publication_impact_text(s,event["impact"],event_id=event["id"])
    v=open_review(s)
    before_history=deepcopy(s.project),s.generation,project.read_bytes()
    result=select(v,renamed)
    assert result["receipt_id"]==r1["id"] and result["comparison"]["state"]=="historical"
    assert [row["id"] for row in result["corrections"]]==[event["id"]]
    historical=v.details.toPlainText()
    assert all(x in historical for x in (event["id"],before_aid,after_aid,r1["id"],csv1["id"]))
    assert "当前需要重审" in v.authority.text() and "匹配原出件" in v.status.text()
    assert (s.project,s.generation,project.read_bytes())==before_history
    shot(v,"svg-historical-exact-correction")
    unchanged=select(v,fixture.files[2])
    assert unchanged["comparison"]["state"]=="current" and not unchanged["corrections"]
    def reopen(*args,**kwargs):
        same=s.project["id"]
        s.open(project)
        assert s.project["id"]==same
        return str(renamed),"SVG 文件 (*.svg)"
    with patch.object(s,"review_saved_svg",wraps=s.review_saved_svg) as forbidden, \
            patch.object(QFileDialog,"getOpenFileName",side_effect=reopen):
        click(v.choose_btn)
        assert not forbidden.called and v._job is None
    assert v.outcome is None and not v.details.toPlainText() and "已变化" in v.status.text()
    assert not v.choose_btn.isEnabled()
    click(v.close_btn)
    assert old.read_bytes()==old_bytes and sha256(renamed.read_bytes()).hexdigest()==r1["sha256"]
    if os.getenv("ECL5_14_VIEW_PROOF"):
        target=Path(os.environ["ECL5_14_VIEW_PROOF"])/"publication-trace-view.json"
        with target.open("x",encoding="utf8") as h:
            json.dump(dict(qt=app.platformName(),dpr=dpr,real_widgets=True,
                      injected_file_choice_path=True,synthetic_opaque_export_bytes=True,
                      exact_formally_saved_receipt=True, identical_science_other_entry_distinguished=True,
                      same_entry_csv_metadata_only=True,same_size_edit_rejected=True,
                      cancel_late_match_not_shown=True,same_project_reopen_no_file_read=True,
                      exact_correction_preview_and_history=True,unchanged_protected_outputs=True),
                      h,ensure_ascii=False,indent=2)
finally:
    if s:
        s.release_drafts()
    fixture.doClassCleanups()
"""
