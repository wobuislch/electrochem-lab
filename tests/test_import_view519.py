"""Offscreen integration tests for real 5.19 controls, context and scientific import."""
from importlib.util import find_spec
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6"), "Qt required")
class ImportReview519Tests(unittest.TestCase):
    def run_case(self, case):
        root=Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl519-view-") as tmp:
            env=dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR="1.75",
                     PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
                     PYTHONPATH=os.pathsep.join((str(root),os.environ.get("PYTHONPATH",""))))
            r=subprocess.run([sys.executable,"-B","-c",COMMON+case],cwd=tmp,env=env,timeout=70,
                             capture_output=True,encoding="utf8",errors="replace")
            self.assertEqual(r.returncode,0,r.stdout+"\n"+r.stderr)

    def test_stale_preview_same_headers_and_reopen(self):
        self.run_case(SHEETS)

    def test_batch_metadata_stale_authority_and_replacement(self):
        self.run_case(BATCH)


COMMON=r"""
from pathlib import Path
import time
from threading import Event
from unittest.mock import patch
from zipfile import ZipFile
from PySide6.QtWidgets import QApplication,QWidget
from electrochem_lab.workstation.service5_19 import Workstation519
from electrochem_lab.workstation.dialogs519 import ImportReview519,_identity
from electrochem_lab.workstation.shell5_19 import source_details
from electrochem_lab.workstation import import519
app=QApplication([])
host=QWidget()
svc=host.service=Workstation519(Path.cwd()/'profile')
svc.new('SYN review UI')
eid=svc.add_experiment('SYN first')
eid2=svc.add_experiment('SYN second')
def wait(fn):
    start=time.monotonic()
    while not fn():
        app.processEvents()
        if time.monotonic()-start>12:raise AssertionError('timed out')
        time.sleep(.006)
def bare(p):
    return ImportReview519(host,p,eid)
def file(path):
    with ZipFile(path,'w') as z:
        root='<workbook xmlns="urn:m" xmlns:r="urn:r"><sheets>'
        sheets=['memo','before','after']
        z.writestr('xl/workbook.xml',root+''.join('<sheet name="%s" r:id="r%d"/>'%(v,n) for n,v in enumerate(sheets))+'</sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels','<Relationships>'+''.join('<Relationship Id="r%d" Type="a/worksheet" Target="worksheets/s%d.xml"/>'%(n,n) for n in range(3))+'</Relationships>')
        for n in range(3):
            head='<row><c t="inlineStr"><is><t>Time/s</t></is></c><c t="inlineStr"><is><t>Current/uA</t></is></c></row>'
            data=''.join('<row><c><v>%d</v></c><c><v>%.3f</v></c></row>'%(j,-2.75+.5*(n==1)) for j in range(3))
            z.writestr('xl/worksheets/s%d.xml'%n,'<worksheet><sheetData>'+('<row><c t="inlineStr"><is><t>memo</t></is></c></row>' if n==0 else head+data)+'</sheetData></worksheet>')
def choose(box,val): 
    i=box.findData(val)
    assert i>=0,(val,box.count())
    box.setCurrentIndex(i)
"""

SHEETS=r"""
f=Path('workbook.xlsx');file(f)
d=bare([f]);d.show();e=d.entries[0]
wait(lambda:e.cat is not None)
assert e.preview is None and d.sheet.currentData() is None and not d.commit_button.isEnabled()
choose(d.sheet,'memo')
wait(lambda:bool(e.error))
assert not d.commit_button.isEnabled()
real=import519.preview;blocked=Event();release=Event()
def slow(cat,mapping):
    p=real(cat,mapping)
    if mapping.get('sheet')=='before':
        blocked.set();assert release.wait(5)
    return p
with patch.object(import519,'preview',slow):
    choose(d.sheet,'before')
    wait(blocked.is_set)
    choose(d.sheet,'after')
    wait(lambda:e.preview is not None)
    assert e.preview['sheet']=='after' and tuple(e.preview['first_pair'])==(0,-2.75)
    release.set()
    for _ in range(35):app.processEvents();time.sleep(.004)
    assert d.sheet.currentData()=='after' and e.preview['sheet']=='after'
    assert d.sample.item(0,1).text()=='-2.750'
    d.review_button.click();assert e.token and d.commit_button.isEnabled()
    choose(d.sheet,'before');assert e.token is None and not d.commit_button.isEnabled()
    wait(lambda:e.preview is not None)
    assert tuple(e.preview['last_pair'])==(2,-2.25)
d.review_button.click();d.commit_button.click()
wait(lambda:bool(d.result_ids))
assert len(svc.datasets)==1 and svc.datasets[0]['y']==[-2.25]*3
saved=Path('out.ecl5_17').resolve();svc.save(saved);f.unlink()
svc.open(saved);m=source_details(svc.datasets[0],svc)
assert 'before' in m[0] and 'Time/s' in m[1] and 'Current/uA' in m[2]
old=dict(svc.datasets[0]);old['mapping']={}
assert '原映射未记录' in source_details(old,svc)[0]
"""

BATCH=r"""
paths=[]
for dirname in ('b','a'):
    f=Path(dirname)/'syn.csv'; f.parent.mkdir()
    f.write_text('Time/s,Current/uA\n0,-2\n1,-3\n',encoding='utf8');paths.append(f.resolve())
d=bare(paths);d.show()
wait(lambda:all(e.preview for e in d.entries))
for i in (1,0):
    d.table.setCurrentCell(i,0);d.review_button.click()
assert d.commit_button.isEnabled()
d.apply_shared_metadata([0],'concentration','2')
assert d.entries[0].token is None and d.entries[1].token is not None and not d.commit_button.isEnabled()
d.review_button.click();assert d.commit_button.isEnabled()
choose(d.experiment,eid2)
wait(lambda:all(e.preview for e in d.entries))
assert all(e.token is None and e.aid is None and not e.metadata for e in d.entries)
for i in (0,1):d.table.setCurrentCell(i,0);d.review_button.click()
paths[1].write_text('Time/s,Current/uA\n0,-1\n1,-3\n',encoding='utf8')
d.commit_button.click()
wait(lambda:not d.committing)
assert not svc.datasets and not d.result_ids and str(paths[1]) in d.batch_status.text()
assert d.active_row==1 and d.entries[1].cat is None and d.entries[0].cat is not None and not d.review_button.isEnabled()
assert "重读本文件" in d.entries[1].error
d.reread();wait(lambda:d.entries[1].preview is not None)
for i in (1,0):d.table.setCurrentCell(i,0);d.review_button.click()
d.commit_button.click();wait(lambda:len(d.result_ids)==2)
assert svc.datasets[1]['y'][0]==-1 and all(q['experiment_id']==eid2 for q in svc.datasets)
a={'name':'repeat','id':'1'*29+'222'};b={'name':'repeat','id':'1'*29+'223'}
assert _identity(a,[a,b])!=_identity(b,[a,b])
"""
