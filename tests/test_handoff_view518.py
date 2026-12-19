"""Real offscreen Qt controls: no initial row authority, scoped roll-up and exact row IDs."""
from importlib.util import find_spec
from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6"), "Qt required")
class HandoffView518Tests(unittest.TestCase):
    def test_matrix_and_authorization(self):
        self.run_offscreen(CASE)

    def test_shell_read_only_trace_does_not_schedule_autosave(self):
        self.run_offscreen(SHELL_CASE)

    def run_offscreen(self, case):
        repo=Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl518-ui-") as tmp:
            env=dict(os.environ, PYTHONPATH=os.pathsep.join((str(repo),os.environ.get("PYTHONPATH",""))),
                     PYTHONDONTWRITEBYTECODE="1",QT_QPA_PLATFORM="offscreen",QT_SCALE_FACTOR="1.75",PYTHONUTF8="1")
            run=subprocess.run([sys.executable,"-B","-c",case],cwd=tmp,env=env,
                               capture_output=True,encoding="utf8",errors="replace",timeout=75)
            self.assertEqual(run.returncode,0,run.stdout+"\n"+run.stderr)


CASE=r"""
from pathlib import Path
from hashlib import sha256
from unittest.mock import patch
from PySide6.QtWidgets import QApplication, QFileDialog
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from electrochem_lab.workstation.service5_18 import Workstation518
from electrochem_lab.workstation.handoff_view518 import TraceDialog518
from electrochem_lab.workstation.lab_trace import LabTrace
import time

app=QApplication([])
base=Path.cwd()
svc=Workstation518(base/'profile')
svc.new('SYN blank project')
record=svc.add_experiment('SYN X')
other=svc.add_experiment('SYN Y')
aids=[]
paths=[]
trace=LabTrace(svc)
for k,e in [('A',record),('B',record),('C',other)]:
    p=base/k/'note.txt'
    p.parent.mkdir()
    p.write_bytes((k+' SYN file\r\n').encode())
    aids.append(trace.attach('record',e,p))
    paths.append(p)
a,b,c=aids
for i in (0,2):
    svc.confirm_attachment_archive(svc.prepare_attachment_archive(aids[i],paths[i]))
old=base/'AC.ecl5_17'
svc.save(old)
originalhash=sha256(old.read_bytes()).hexdigest()
generation=svc.generation
d=TraceDialog518(svc)
d.resize(1000,549)
d.show()
d.tabs.setCurrentIndex(2)
app.processEvents()

def count_summary():
    return d.handoff_summary.text()
def ix(aid):
    return next(i for i in range(d.files.rowCount()) if d.files.item(i,0).data(Qt.ItemDataRole.UserRole)==aid)
def status(aid):
    return d.files.item(ix(aid),2).text()
def choose(aid):
    i=ix(aid)
    d.files.setCurrentCell(i,0)
    d.files.setFocus()
    QTest.keyClick(d.files,Qt.Key.Key_Return)
    app.processEvents()
    assert d._armed==aid,(aid,d._armed)
def filter_(code):
    d.handoff_filter.setCurrentIndex(d.handoff_filter.findData(code))
    app.processEvents()
def wait():
    until=time.monotonic()+15
    while d.job and time.monotonic()<until: QTest.qWait(15)
    assert not d.job

assert d.files.rowCount()==3 and '全工程' in d.handoff_scope.text()
assert all(d.files.item(ix(x),0).text()=='note.txt' for x in aids)
assert status(a)=='已随工程保存' and status(b)=='仅外链' and status(c)=='已随工程保存'
assert d._armed is None and not any(w.isEnabled() for w in [d.embed,d.remove,d.remove_archive,d.recover,d.verify,d.locate])
with patch.object(svc,'attachment_handoff',side_effect=AssertionError('rebuilt while idle')):
    for _ in range(20): d._watch()
filter_('external')
assert d.files.rowCount()==1 and status(b)=='仅外链' and '本范围 3' in count_summary()
choose(b)
assert d.embed.isEnabled() and not d.recover.isEnabled() and d.remove.isEnabled()
filter_('all')
assert not d.embed.isEnabled() and d._armed is None
choose(a)
assert d.recover.isEnabled()
d._preview_removal()
wait()
assert d._proposal and not d.confirm.isEnabled()
old_warning=d.feedback.text()
assert '外部原件可能已缺失' in old_warning and '#9e393a' in d.feedback.styleSheet()
choose(a)
assert d.feedback.text()==old_warning and d._proposal
choose(b)
assert not d._proposal and '列表只显示' in d.feedback.text() and '#9e393a' not in d.feedback.styleSheet()
with patch.object(QFileDialog,'getOpenFileName',return_value=(str(paths[0]),'')):
    d.embed.click()
wait()
assert 'SHA-256 不一致' in d.feedback.text() and '#9e393a' in d.feedback.styleSheet()
d._watch()
assert 'SHA-256 不一致' in d.feedback.text()
choose(a)
d._preview_removal()
wait()
assert '外部原件可能已缺失' in d.feedback.text()
filter_('external')
assert not d._proposal and not d.confirm.isEnabled() and d._armed is None
assert '列表只显示' in d.feedback.text() and '#9e393a' not in d.feedback.styleSheet()
assert svc.generation==generation and originalhash==sha256(old.read_bytes()).hexdigest()
filter_('all')
choose(a)
d._preview_removal()
wait()
d.ack.setChecked(True)
assert d.confirm.isEnabled()
d.confirm.click()
wait()
assert status(a)=='待移除' and not d.recover.isEnabled()
assert '已移除工程内副本，尚未正式保存' in d.feedback.text()
svc.confirm_attachment_archive(svc.prepare_attachment_archive(b,paths[1]))
d._watch()
assert status(b)=='待存入' and d._armed is None
assert '列表只显示' in d.feedback.text()
assert all(x in count_summary() for x in ['上次正式保存 2','本次若保存成功 2','待存入 1','待移除 1']),count_summary()
filter_('pending')
assert d.files.rowCount()==2 and '本范围 3' in count_summary()
d._scope('record',record)
d.tabs.setCurrentIndex(2)
assert 'SYN X' in d.handoff_scope.text() and d.files.rowCount()==2 and '本范围 2' in count_summary()
choose(a)
assert not d.recover.isEnabled() and not d.remove.isEnabled()
new=base/'BC.ecl5_17'
svc.save(new)
d._watch()
assert not d._armed and not d.files.rowCount()
filter_('all')
assert status(a)=='仅外链' and status(b)=='已随工程保存'
choose(b)
d._preview_recovery()
wait()
d.ack.setChecked(True)
assert d.confirm.isEnabled()
svc.open(old)
d._confirm_intent()
assert not d._proposal and not d.confirm.isEnabled()
assert '旧预览未用' in d.feedback.text() and '#9e393a' in d.feedback.styleSheet()
assert status(a)=='已随工程保存' and status(b)=='仅外链'
assert originalhash==sha256(old.read_bytes()).hexdigest()
d.close()
svc.release_drafts()
"""


SHELL_CASE=r"""
from pathlib import Path
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from electrochem_lab.workstation.handoff_view518 import TraceDialog518
from electrochem_lab.workstation.lab_trace import LabTrace
from electrochem_lab.workstation.shell5_18 import MainWindow518

app=QApplication([])
base=Path.cwd()
w=MainWindow518(state_dir=base/'profile',prompt_recovery=False)
svc=w.service
try:
    svc.new('SYN independent readiness')
    rid=svc.add_experiment('SYN shell watch')
    src=base/'note.txt'
    src.write_bytes(b'SYN archival witness\r\n')
    aid=LabTrace(svc).attach('record',rid,src)
    old=base/'formal.ecl5_17'
    svc.save(old)
    original=old.read_bytes()
    svc.add_experiment('SYN unrelated unsaved experiment')
    assert svc.dirty
    assert svc.draft_path.is_file() is False
    w.autosave_timer.stop()
    before=svc.attachment_handoff_token()

    def visit(d):
        assert d.service is svc
        d.tabs.setCurrentIndex(2)
        assert '本范围 1' in d.handoff_summary.text()
        assert d.files.item(0,2).text()=='仅外链'
        return 0

    def edit(d):
        visit(d)
        svc.confirm_attachment_archive(svc.prepare_attachment_archive(aid,src))
        d._watch()
        assert d.files.item(0,2).text()=='待存入'
        return 0

    with patch.object(w,'changed',wraps=w.changed) as observed:
        with patch.object(TraceDialog518,'exec',visit):
            assert w.show_trace('record',rid)
        observed.assert_not_called()
        assert not w.autosave_timer.isActive()
        assert svc.attachment_handoff_token()==before
        assert svc.dirty and old.read_bytes()==original and not svc.draft_path.exists()

        with patch.object(TraceDialog518,'exec',edit):
            assert w.show_trace('record',rid)
        observed.assert_called_once_with()
        assert w.autosave_timer.isActive()
        assert svc.attachment_handoff_token()!=before
        assert svc.dirty and old.read_bytes()==original
finally:
    w.autosave_timer.stop()
    svc.release_drafts()
"""
