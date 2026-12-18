"""Independent Windows Qt controls for a real two-project method-card handoff."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6"), "Qt required")
class MethodTransferView516Test(unittest.TestCase):
    def test_explicit_recipe_file_and_blank_project_handoff(self):
        repo = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl516-qt-") as temp:
            root = Path(temp)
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
from unittest.mock import patch
from PySide6.QtCore import QPoint,Qt
from PySide6.QtGui import QFont,QFontDatabase,QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QFileDialog,QWidget
from electrochem_lab.workstation.method_transfer_view516 import MethodTransferDialog516
from electrochem_lab.workstation.service5_16 import Workstation516
from test_compare_adapter53 import register_synthetic
import faulthandler,json,os,time

proof_dir=os.getenv("ECL5_16_VIEW_PROOF")
trace=(Path(proof_dir)/"stages.log").open("w",encoding="utf-8",buffering=1) if proof_dir else None
if trace:
    faulthandler.enable(file=trace)
    faulthandler.dump_traceback_later(25,repeat=True,file=trace)

def log(label):
    if trace:
        print(f"{time.monotonic():.3f} {label}",file=trace,flush=True)

QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
app=QApplication([])
app.setQuitOnLastWindowClosed(False)
font=Path(os.environ["SystemRoot"])/"Fonts/msyh.ttc" if "SystemRoot" in os.environ else None
if font is not None and font.is_file():
    assert QFontDatabase.addApplicationFont(str(font))>=0
    app.setFont(QFont("Microsoft YaHei UI",9))
assert abs(app.primaryScreen().devicePixelRatio()-1.75)<0.005

def click(w,indicator=False):
    assert w.isVisible() and w.isEnabled(),(w.objectName(), w.isVisible(),w.isEnabled())
    pos=QPoint(8,w.height()//2) if indicator else w.rect().center()
    QTest.mouseClick(w,Qt.MouseButton.LeftButton,pos=pos)
    app.processEvents()

def settle(d):
    until=time.monotonic()+12
    while d._job is not None and time.monotonic()<until:
        QTest.qWait(15)
    assert d._job is None,d.status.text()

def show(s,tab):
    h=QWidget()
    h.service=s
    h.show()
    d=MethodTransferDialog516(h)
    d.resize(min(d.width(),800),min(d.height(),520))
    d.show()
    QTest.mouseClick(d.tabs.tabBar(),Qt.MouseButton.LeftButton,
                     pos=d.tabs.tabBar().tabRect(tab).center())
    QTest.qWait(30)
    assert d.tabs.currentIndex()==tab
    for w in ([d.prepare,d.ack_export,d.choose_export] if not tab else
              [d.choose_import,d.import_name,d.ack_import,d.commit_import])+[d.close_btn]:
        p=w.mapTo(d,QPoint())
        assert p.x()>=0 and p.y()>=0 and p.x()+w.width()<=d.width() and p.y()+w.height()<=d.height(), w.objectName()
    return h,d

def pick_export(d,path):
    log("before export picker")
    with patch.object(QFileDialog,"getSaveFileName",return_value=(str(path) if path else "","")) as picker:
        click(d.choose_export)
        assert picker.call_args.args[2]=="analysis-method.ecmethod"
    log("after export picker")
    settle(d)
    log("export settled")

def pick_import(d,path):
    log("before import picker")
    with patch.object(QFileDialog,"getOpenFileName",return_value=(str(path) if path else "","")):
        click(d.choose_import)
    log("after import picker")
    settle(d)
    log("import settled")

def picture(d,name):
    if os.getenv("ECL5_16_VIEW_PROOF"):
        assert d.grab().save(str(Path(os.environ["ECL5_16_VIEW_PROOF"])/f"{name}.png"))

r=Path.cwd()
s=Workstation516(r/"SYN-producer-profile")
s.new("SYN producer")
_,ids=register_synthetic(s,r,"A",1.0)
private="SYN confidential source name"
s.save_workflow(private, ids, {"start":2,"end":6,"closed":"right","smooth":"none"})
source_path=r/"SYN producer.ecl5_15"
s.save(source_path)
source_hash=sha256(source_path.read_bytes()).hexdigest()
source_before=deepcopy(dict(s.project))
h,d=show(s,0)
assert d.sources.count()==1 and d._source is None and not d.prepare.isEnabled()
d.sources.setCurrentRow(0)
assert not d.prepare.isEnabled(),"highlight is not a deliberate selection"
item=d.sources.currentItem()
QTest.mouseClick(d.sources.viewport(),Qt.MouseButton.LeftButton,
                 pos=d.sources.visualItemRect(item).center())
assert d.prepare.isEnabled()
click(d.prepare)
settle(d)
text=d.export_review.toPlainText()
assert "i-t" in text and "(2, 6]" in text and "第 1 列" in text and "SHA-256" in text,text
assert d.ack_export.isEnabled() and not d.choose_export.isEnabled()
picture(d,"export-frozen-recipe-175")
click(d.ack_export,True)
pick_export(d,None)
assert "已取消" in d.status.text() and not d.choose_export.isEnabled()
existing=r/"SYN same file.ecmethod"
existing.write_bytes(b"SYN evidence must not change")
click(d.ack_export,True)
pick_export(d,existing)
assert existing.read_bytes()==b"SYN evidence must not change"
assert not d.last_export and "未覆盖" in d.status.text(),d.status.text()
out=r/"SYN 文件名不能进入工程.ecmethod"
click(d.ack_export,True)
pick_export(d,out)
raw=out.read_bytes()
card=json.loads(raw)
assert set(card)=={"format","version","recipe","recipe_sha256"}
assert d.last_export["recipe_sha256"]==card["recipe_sha256"] and private not in raw.decode()
assert d.outcome is None and not d.choose_export.isEnabled()
assert source_before==dict(s.project) and sha256(source_path.read_bytes()).hexdigest()==source_hash
click(d.close_btn)
h.close()

t=Workstation516(r/"SYN-receiver-profile")
t.new("SYN separate fresh target")
target=r/"SYN recipient.ecl5_15"
t.save(target)
base=target.read_bytes()
h,d=show(t,1)
assert d.choose_import.isEnabled() and not d.import_name.isEnabled()
pick_import(d,None)
assert "已取消" in d.status.text() and not t.workflows

# A programmatic same-project reopen in the native dialog's nested event
# window must not start a read under the newly loaded generation.
with patch.object(t,"preview_method_import",wraps=t.preview_method_import) as read:
    def reopened(*_args,**_kw):
        t.open(target)
        return str(out),""
    with patch.object(QFileDialog,"getOpenFileName",side_effect=reopened):
        click(d.choose_import)
    settle(d)
    assert not read.called and not d.import_name.isEnabled(),d.status.text()
    assert "重新" in d.status.text(),d.status.text()
bad=r/"SYN 不可回显文件名.ecmethod"
bad.write_bytes(raw.replace(card["recipe_sha256"].encode(), b"0"*64))
pick_import(d,bad)
assert "摘要" in d.status.text() and bad.name not in d.status.text()
assert not t.workflows and not d.ack_import.isEnabled()

pick_import(d,out)
assert d.import_name.text()=="" and d.import_name.isEnabled()
assert not d.ack_import.isEnabled() and not d.commit_import.isEnabled()
assert out.name not in d.import_review.toPlainText() and private not in d.import_review.toPlainText()
assert d.import_review.toPlainText()==text
d.import_name.setText("SYN 本工程暂命名")
click(d.ack_import,True)
assert d.commit_import.isEnabled()
d.import_name.setText("SYN 本工程方法")
assert not d.ack_import.isChecked() and not d.commit_import.isEnabled()
picture(d,"import-preview-no-name-copy-175")
assert not t.workflows and target.read_bytes()==base
click(d.ack_import,True)
click(d.commit_import)
settle(d)
assert d.outcome["name"]=="SYN 本工程方法" and not d.outcome["project_saved"],d.status.text()
assert t.dirty and target.read_bytes()==base and not t.project["datasets"]
assert not t.project["results"] and not t.project["settings"].get("active_run")
assert len(t.workflows)==1 and d.outcome["recipe_sha256"]==card["recipe_sha256"]
assert "Ctrl+S" in d.status.text() and out.name not in d.status.text()
picture(d,"registered-separate-from-project-save-175")
click(d.close_btn)
h.close()
t.save(target)
c=Workstation516(r/"SYN-cold-profile")
c.open(target)
assert c.project["lab52"]["workflow_ids"]["SYN 本工程方法"]==d.outcome["workflow_id"]
assert not c.project["datasets"] and len(c.workflows)==1

h,d=show(c,1)
pick_import(d,out)
d.import_name.setText("SYN duplicate new name")
click(d.ack_import,True)
click(d.commit_import)
settle(d)
assert "已有相同方法" in d.status.text() and len(c.workflows)==1 and not c.dirty
click(d.close_btn)
h.close()

# Receiving into even a formally saved project with curves is disabled in UI,
# independent of the source eligibility.
h,d=show(s,1)
assert not d.choose_import.isEnabled() and not d.commit_import.isEnabled()
click(d.close_btn)
h.close()
for sv in (s,t,c):
    sv.release_drafts()
if trace:
    faulthandler.cancel_dump_traceback_later()
    log("finished")
    trace.close()
if os.getenv("ECL5_16_VIEW_PROOF"):
    proof=Path(os.environ["ECL5_16_VIEW_PROOF"])/"method-transfer-ui.json"
    proof.write_text(json.dumps(dict(passed=True,scale=1.75,case_scope="synthetic local Qt",
        source_readonly=True,exact_same_digest=True,collision_no_overwrite=True,dialog_stale_no_read=True,
        formal_save_then_cold_profile=True,no_execution=True,datasets_disable_import=True,
        user_path_not_displayed_or_registered=True),ensure_ascii=False,indent=2),encoding="utf-8")
"""
