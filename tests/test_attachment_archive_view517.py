"""Actual 175%-Qt attachment controls against fresh synthetic project copies."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6"), "Qt required")
class AttachmentArchiveView517Test(unittest.TestCase):
    def test_exact_row_separate_external_state_confirmed_archive_and_copy(self):
        repo=Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl517-qt-") as temp:
            root=Path(temp)
            (root/"screen.json").write_text(json.dumps({"screens":[dict(
                name="SYN",x=0,y=0,width=1920,height=1080,logicalDpi=96,devicePixelRatio=1
            )]}),encoding="utf-8")
            roots=[str(repo),str(repo/"tests"),os.environ.get("PYTHONPATH","")]
            env=dict(os.environ,PYTHONUTF8="1",QT_SCALE_FACTOR="1.75",
                     PYTHONPATH=os.pathsep.join(filter(None,roots)),
                     QT_QPA_PLATFORM="offscreen:configfile=screen.json")
            run=subprocess.run([sys.executable,"-B","-c",_SCENARIO],cwd=root,env=env,
                               capture_output=True,encoding="utf-8",errors="replace",timeout=120)
            self.assertEqual(run.returncode,0,run.stdout+"\n"+run.stderr)


_SCENARIO=r"""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from unittest.mock import patch
from PySide6.QtCore import QPoint,Qt
from PySide6.QtGui import QFont,QFontDatabase,QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QFileDialog
from electrochem_lab.workstation.attachment_archive_view517 import TraceDialog517
from electrochem_lab.workstation.lab_trace import LabTrace
from electrochem_lab.workstation.service5_17 import Workstation517
import faulthandler,json,os,time

ev=os.getenv("ECL5_17_VIEW_PROOF")
trace=(Path(ev)/"stages.log").open("w",encoding="utf-8",buffering=1) if ev else None
if trace:
    faulthandler.enable(file=trace)
    faulthandler.dump_traceback_later(28,repeat=True,file=trace)


def log(x):
    if trace:
        print(f"{time.monotonic():.3f} {x}",file=trace,flush=True)


QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
app=QApplication([])
app.setQuitOnLastWindowClosed(False)
font=Path(os.environ["SystemRoot"])/"Fonts/msyh.ttc" if "SystemRoot" in os.environ else None
if font is not None and font.is_file():
    assert QFontDatabase.addApplicationFont(str(font))>=0
    app.setFont(QFont("Microsoft YaHei UI",9))
assert abs(app.primaryScreen().devicePixelRatio()-1.75)<0.005
LEFT=Qt.MouseButton.LeftButton


def click(w,indicator=False):
    assert w.isVisible() and w.isEnabled(), (w.objectName(), w.isVisible(),w.isEnabled())
    pos=QPoint(8,w.height()//2) if indicator else w.rect().center()
    QTest.mouseClick(w,LEFT,pos=pos)
    app.processEvents()


def settle(d):
    until=time.monotonic()+15
    while d.job is not None and time.monotonic()<until:
        QTest.qWait(17)
    assert d.job is None,d.feedback.text()


def geometry(d,preview=False):
    widgets=[d.embed,d.recover,d.remove_archive,d.close_btn]
    if preview:
        widgets.extend([d.ack,d.confirm,d.cancel])
    for w in widgets:
        p=w.mapTo(d,QPoint())
        assert p.x()>=0 and p.y()>=0 and p.x()+w.width()<=d.width() and p.y()+w.height()<=d.height(),w.objectName()


def show(s):
    d=TraceDialog517(s,kind="record",target_id=eid)
    d.resize(925,505)
    d.show()
    QTest.mouseClick(d.tabs.tabBar(),LEFT,pos=d.tabs.tabBar().tabRect(2).center())
    QTest.qWait(35)
    assert d.tabs.currentIndex()==2 and d._armed is None
    assert not d.embed.isEnabled() and not d.recover.isEnabled() and not d.remove_archive.isEnabled()
    geometry(d)
    return d


def row_for(d,aid):
    return next(i for i in range(d.files.rowCount()) if
                d.files.item(i,5).data(Qt.ItemDataRole.UserRole)==aid)


def select(d,aid,keyboard=False):
    index=row_for(d,aid)
    d.files.scrollToItem(d.files.item(index,0))
    if keyboard:
        d.files.setCurrentCell(index,0)
        d.files.setFocus()
        assert d._armed != aid
        QTest.keyClick(d.files,Qt.Key.Key_Return)
    else:
        app.processEvents()
        QTest.mouseClick(d.files.viewport(),LEFT,pos=d.files.visualItemRect(d.files.item(index,0)).center())
    app.processEvents()
    assert d._armed==aid,(d._armed,aid)


def choose(d,path=None,*,effect=None):
    kwargs={"side_effect":effect} if effect else {"return_value":(str(path) if path else "","")}
    with patch.object(QFileDialog,"getOpenFileName",**kwargs) as picker:
        click(d.embed)
        assert picker.call_args is not None
    settle(d)
    log("source picker settled")


def output(d,path):
    with patch.object(QFileDialog,"getSaveFileName",return_value=(str(path) if path else "","")) as picker:
        click(d.confirm)
        assert picker.call_args.args[2]=="attachment-copy.txt"
    settle(d)
    log("copy picker settled")


def picture(d,name):
    if ev:
        assert d.grab().save(str(Path(ev)/f"{name}.png"))


base=Path.cwd()
a_dir,b_dir=base/"原位 A",base/"原位 B"
a_dir.mkdir()
b_dir.mkdir()
a,b=a_dir/"同名附件.txt",b_dir/"同名附件.txt"
raw_a=b"\xef\xbb\xbfSYN A data\r\nexact own case\r\n"
raw_b=raw_a.replace(b"SYN A",b"SYN B")
assert len(raw_a)==len(raw_b) and raw_a!=raw_b
a.write_bytes(raw_a)
b.write_bytes(raw_b)
s=Workstation517(base/"producer profile")
s.new("SYN attested workbench")
eid=s.lab.save("record",{"name":"SYN explicit one record","code":"SYN-17"})
old=LabTrace(s)
a_id,b_id=old.attach("record",eid,a),old.attach("record",eid,b)
location=base/"SYN 旧位置.ecl5_17"
s.save(location)
initial=location.read_bytes()
old_metadata=old.attachments("record",eid)
old_science={k:deepcopy(s.project[k]) for k in ("settings","results","datasets","workflows")}
log("formal two attachment source defined")

d=show(s)
assert d.files.item(row_for(d,a_id),0).text()==d.files.item(row_for(d,b_id),0).text()
assert d.files.item(row_for(d,a_id),5).toolTip()!=d.files.item(row_for(d,b_id),5).toolTip()
select(d,a_id,keyboard=True)
assert d.embed.isEnabled() and not d.recover.isEnabled()
choose(d,b)
assert "SHA-256" in d.feedback.text() and not d._proposal and not s.dirty,d.feedback.text()
assert not d.last_archive and location.read_bytes()==initial
choose(d,a)
geometry(d,preview=True)
assert d._proposal and a_id in d.file_detail.toPlainText()
assert str(a) not in d.file_detail.toPlainText()
assert not d.confirm.isEnabled()
picture(d,"selected-attachment-bytes-preview-175")
click(d.cancel)
assert not d._proposal and not s.dirty and location.read_bytes()==initial

choose(d,a)
select(d,b_id)
assert not d._proposal and not d.ack.isVisible()
select(d,a_id)
with patch.object(s,"prepare_attachment_archive",wraps=s.prepare_attachment_archive) as reading:
    def stale(*_args,**_kwargs):
        s.open(location)
        return str(a),""
    choose(d,effect=stale)
    assert not reading.called and not d._proposal and d._armed is None,d.feedback.text()
select(d,a_id)
choose(d,a)
click(d.ack,True)
click(d.confirm)
settle(d)
assert d.last_archive["state"]=="pending" and s.dirty
assert not d.recover.isEnabled() and not d.remove.isEnabled() and d.remove_archive.isEnabled()
assert location.read_bytes()==initial and old_metadata==old.attachments("record",eid)
picture(d,"pending-save-no-recovery-175")
click(d.close_btn)
s.save(location)
archived_source=location.read_bytes()
assert archived_source!=initial
assert s.attachment_archive_state(a_id)["state"]=="saved"
assert s.attachment_archive_state(b_id)["state"]=="external_only"
assert sha256(a.read_bytes()).hexdigest()==sha256(raw_a).hexdigest()
assert sha256(b.read_bytes()).hexdigest()==sha256(raw_b).hexdigest()
assert all(s.project[k]==v for k,v in old_science.items())

isolated=base/"陌生 路径"
isolated.mkdir()
copied=isolated/"只搬工程.ecl5_17"
copyfile(location,copied)
a.rename(a_dir/"原件已隔离 A.txt")
b.rename(b_dir/"原件已隔离 B.txt")
assert not a.exists() and not b.exists()
cold=Workstation517(base/"cold different profile")
cold.open(copied)
d=show(cold)
assert not d.checks
select(d,b_id)
assert not d.recover.isEnabled()
select(d,a_id)
assert d.recover.isEnabled() and not d.remove.isEnabled()
click(d.verify)
settle(d)
assert d.checks[a_id]=="missing" and d.recover.isEnabled(),d.feedback.text()
assert "缺失" in d.feedback.text() and "已随工程保存" in d.archive_status.text()
picture(d,"missing-external-and-saved-archive-175")

click(d.recover)
settle(d)
assert not d.confirm.isEnabled()
click(d.ack,True)
output(d,None)
assert d._proposal and not d.ack.isChecked() and not d.last_copy
existing=isolated/"占用.txt"
existing.write_bytes(b"SYN occupied")
click(d.ack,True)
output(d,existing)
assert existing.read_bytes()==b"SYN occupied" and not d.last_copy
out=isolated/"明确副本.txt"
click(d.ack,True)
output(d,out)
assert out.read_bytes()==raw_a and d.last_copy["sha256"]==sha256(raw_a).hexdigest()
assert copied.read_bytes()==archived_source and not cold.dirty
assert LabTrace(cold).attachments("record",eid)==old_metadata

click(d.remove_archive)
settle(d)
geometry(d,preview=True)
assert "唯一副本" in d.ack.text() and not d.confirm.isEnabled()
picture(d,"destructive-removal-needs-separate-consent-175")
click(d.cancel)
assert copied.read_bytes()==archived_source and not cold.dirty and d.recover.isEnabled()
click(d.remove_archive)
settle(d)
click(d.ack,True)
click(d.confirm)
settle(d)
assert d.last_removal["removal_pending"] and not d.recover.isEnabled() and not d.remove.isEnabled()
assert copied.read_bytes()==archived_source and location.read_bytes()==archived_source
click(d.close_btn)
cold.save(copied)
cold.open(copied)
assert cold.attachment_archive_state(a_id)["state"]=="external_only"
assert not cold.attachment_archive_state(a_id)["removal_pending"]
assert location.read_bytes()==archived_source and out.read_bytes()==raw_a
assert LabTrace(cold).attachments("record",eid)==old_metadata
for svc in (s,cold):
    svc.release_drafts()
if trace:
    faulthandler.cancel_dump_traceback_later()
    log("completed")
    trace.close()
if ev:
    report=dict(passed=True,dpr=1.75,logical_geometry=[925,505],picker_injected=True,
                wrong_same_name_same_size_refused=True,default_highlight_disarmed=True,
                same_id_reopen_picker_triggers_no_read=True,cold_profile_missing_external_separate=True,
                atomic_no_overwrite_and_exact_bom_crlf=True,pending_not_recoverable=True,
                explicit_remove_external_and_old_version_preserved=True,scope="synthetic local Qt")
    (Path(ev)/"attachment-archive-view.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
"""
