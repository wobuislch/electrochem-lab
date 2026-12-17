"""Compare summary geometry and values with synthetic, reproducible controls."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6") and find_spec("matplotlib"), "Qt + plotting required")
class ComparisonSummary5112Test(unittest.TestCase):
    def test_five_columns_and_rows_at_reproduced_width_and_scientific_edge_cases(self):
        repo = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl5_11_2-summary-", dir=repo) as temp:
            cfg = Path(temp) / "screen.json"
            cfg.write_text(json.dumps({"screens": [dict(name="SYN", x=0, y=0, width=2100,
                height=1200, logicalDpi=96, devicePixelRatio=1)]}), encoding="utf-8")
            env = dict(os.environ, PYTHONUTF8="1", QT_SCALE_FACTOR="1.75",
                       QT_QPA_PLATFORM=f"offscreen:configfile={cfg.relative_to(repo).as_posix()}")
            run = subprocess.run([sys.executable, "-B", "-c", _SCENARIO], cwd=repo,
                                 env=env, timeout=100, capture_output=True, encoding="utf-8",
                                 errors="replace")
            self.assertEqual(run.returncode, 0, run.stdout + "\n" + run.stderr)


_SCENARIO = r"""
from copy import deepcopy
from math import isclose
from pathlib import Path
import json, os, sys
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QAbstractItemView

sys.path.insert(0,"tests")
from test_compare_presentation531 import deliberate_ph_change, strict_service
from electrochem_lab.workstation.compare_view53 import CompareDialog
from electrochem_lab.workstation.journal53 import append_entry

QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
app = QApplication([])
app.setQuitOnLastWindowClosed(False)
fontfile = Path(os.environ.get("SystemRoot","C:/Windows"))/"Fonts/msyh.ttc"
if fontfile.is_file():
    assert QFontDatabase.addApplicationFont(str(fontfile)) >= 0
    app.setFont(QFont("Microsoft YaHei UI",9))
dpr = app.primaryScreen().devicePixelRatio()
assert isclose(dpr,1.75,abs_tol=.001)
left = Qt.MouseButton.LeftButton

def make(*, invert=False, scale=1.0):
    service = strict_service()
    # All fit parameters are known analytically. Inversion preserves summed
    # residual and x-weighted residual (both zero), sum of squares and R².
    service.records[1]["intercept"] += .5
    for i, raw in enumerate(service.records):
        raw["slope"] *= scale
        raw["intercept"] *= scale
        for pt in raw["points"]:
            r = -pt["residual"] if i==1 and invert else pt["residual"]
            pt["predicted"] = raw["intercept"] + raw["slope"] * pt["x"]
            pt["residual"] = r * scale
            pt["y"] = pt["predicted"] + pt["residual"]
    return service

def start(svc, *, target="2", reverse=False):
    w=CompareDialog(svc,save=lambda *args:None)
    w.resize(1031,548)
    w.show()
    app.processEvents()
    ai,bi=(2,1) if reverse else (1,2)
    w.a.setCurrentIndex(ai)
    w.b.setCurrentIndex(bi)
    w.target.setText(target)
    assert w.build_btn.isEnabled()
    QTest.mouseClick(w.build_btn,left,pos=w.build_btn.rect().center())
    app.processEvents()
    assert w.snapshot is not None, w.message.text()
    return w

def rows(table):
    assert tuple(table.horizontalHeaderItem(i).text() for i in range(table.columnCount())) == (
        "指标","单位","A","B","B−A")
    return [tuple(table.item(i,j).text() for j in range(5)) for i in range(table.rowCount())]

def image(w,tag):
    if os.environ.get("ECL5_11_2_UI_PROOF"):
        path=Path(os.environ["ECL5_11_2_UI_PROOF"])/f"{tag}.png"
        assert not path.exists() and w.grab().save(str(path))

def geometry(w, dims, *, require_all_rows):
    w.resize(*dims)
    app.processEvents()
    QTest.qWait(20)
    size=(w.width(),w.height())
    if dims[0]==781:
        # The host may impose a taller minimum. Check the actual 781-wide
        # table and report the effective height instead of claiming 438 fit.
        assert size[0]==781, (size,dims)
    else:
        assert size==dims, (size,dims)
    table=w.summary
    header=table.horizontalHeader()
    vp=table.viewport().rect()
    assert table.isVisible() and w.info.isVisible() and w.plot.isVisible()
    assert w.info.viewport().height()>10 and w.plot.contentsRect().height()>25
    assert "合成" in w.info.toPlainText() and ("警告" in w.info.toPlainText() or "需确认" in w.info.toPlainText())
    assert table.horizontalScrollBar().value()==0
    assert table.horizontalScrollBar().maximum()==0, (dims,vp.width(),header.length())
    cells=[]
    for j in range(5):
        x=header.sectionViewportPosition(j)
        col=header.sectionSize(j)
        assert x>=0 and x+col<=vp.width(), (dims,j,x,col,vp.width())
        for i in range(table.rowCount()):
            cell=table.visualItemRect(table.item(i,j))
            face=table.item(i,j)
            assert face.toolTip()==face.text()
            assert table.fontMetrics().horizontalAdvance(face.text()) + 2 <= col, (dims,i,j,face.text(),col)
            if require_all_rows:
                assert cell.isValid() and vp.contains(cell), (dims,i,j,cell,vp)
            if j==4:
                cells.append((cell.top(),cell.bottom()))
    if not require_all_rows:
        # With very little height the last row can scroll, but its unit
        # and difference must still be reachable together without horizontal scroll.
        table.scrollToItem(table.item(table.rowCount()-1,4),QAbstractItemView.ScrollHint.EnsureVisible)
        app.processEvents()
        assert all(vp.contains(table.visualItemRect(table.item(table.rowCount()-1,j))) for j in range(5))
    return dict(requested_logical=dims,logical=size,viewport=(vp.width(),vp.height()),all_rows=require_all_rows,
                default_column_end=header.sectionViewportPosition(4)+header.sectionSize(4),
                default_difference_rows=cells)

proof={}
svc=make()
old=deepcopy(svc.records)
original=start(svc)
copy=deepcopy(original.snapshot)
expected=[
    ("斜率","µA/µM","-2","-2","0"),
    ("截距","µA","1","2","+1"),
    ("R²","1","0.996884735","0.996884735","0"),
    ("观测响应 · 2 µM","µA","-3.125","-2.125","+1"),
    ("模型估计 · 2 µM","µA","-3","-2","+1"),
]
assert rows(original.summary)==expected
assert original.save_btn.isEnabled() and original.export_btn.isEnabled()
for dims in ((1031,548),(1030,548),(1029,548),(1120,585),(781,438)):
    proof[str(dims)]=geometry(original,dims,require_all_rows=dims[0]>=1030)
    assert rows(original.summary)==expected and original.snapshot==copy
    if dims in ((1031,548),(781,438)):
        image(original,f"same-input-{dims[0]}x{dims[1]}")
assert svc.records==old
original.reject()

svc=make(invert=True)
for reverse in (False,True):
    w=start(svc,reverse=reverse)
    table=rows(w.summary)
    if reverse:
        assert table[3][2:]==("-1.875","-3.125","-1.25")
        assert table[4][2:]==("-2","-3","-1")
    else:
        assert table[3][2:]==("-3.125","-1.875","+1.25")
        assert table[4][2:]==("-3","-2","+1")
    assert table[0][-1]=="0" and table[3][1]==table[4][1]=="µA"
    geometry(w,(1031,548),require_all_rows=True)
    if reverse:
        image(w,"reversed-different-observed-and-model")
    w.reject()

missing=start(make(),target="2.5")
mt=rows(missing.summary)
assert mt[0][-1]=="0" and mt[3][2:]==mt[4][2:]==("—","—","—")
assert "2.5 µM" in mt[3][0] and "2.5 µM" in mt[4][0]
geometry(missing,(1031,548),require_all_rows=True)
missing.reject()

stressed=start(make(scale=1e110),target="1.23456789e+99")
lt=rows(stressed.summary)
assert lt[0][2:]==("-2e+110","-2e+110","0") and lt[1][-1]=="+1e+110"
assert lt[3][0].endswith("1.23456789e+99 µM") and lt[3][-1]=="—"
stressed.resize(781,438)
app.processEvents()
for i,j in ((0,2),(1,4),(3,0)):
    table=stressed.summary
    item=table.item(i,j)
    assert item.toolTip()==item.text()
    assert table.fontMetrics().horizontalAdvance(item.text())+2 <= table.columnWidth(j)
    table.scrollToItem(item,QAbstractItemView.ScrollHint.EnsureVisible)
    app.processEvents()
    assert table.viewport().rect().contains(table.visualItemRect(item)), (item.text(),table.visualItemRect(item))
stressed.reject()

svc=make()
deliberate_ph_change(svc)
waiting=start(svc)
assert "待说明" in waiting.banner.text()
assert len(rows(waiting.summary))==3 and all(r[-1]=="—" for r in rows(waiting.summary))
assert not waiting.plot.hits and not waiting.save_btn.isEnabled() and not waiting.export_btn.isEnabled()
waiting.reject()

svc=make()
svc.records[1]["settings"]["window"]=[2,5]
blocked=start(svc)
assert not blocked.snapshot["compatible"] and not blocked.plot.hits
assert all(r[-1]=="—" for r in rows(blocked.summary))
assert not blocked.save_btn.isEnabled() and not blocked.export_btn.isEnabled()
blocked.reject()

svc=make()
initial=start(svc)
log=append_entry(svc,[],initial.snapshot,dict(observation="",interpretation="",next_step=""))
initial.reject()
frozen=CompareDialog(svc,history=log,save=lambda *args:None)
frozen.resize(1031,548)
frozen.show()
frozen.history.setCurrentIndex(frozen.history.findData(0))
app.processEvents()
assert rows(frozen.summary)==expected and "历史记录" in frozen.banner.text()
assert not frozen.save_btn.isEnabled() and not frozen.export_btn.isEnabled()
geometry(frozen,(1031,548),require_all_rows=True)
frozen.reject()
if os.environ.get("ECL5_11_2_UI_PROOF"):
    path=Path(os.environ["ECL5_11_2_UI_PROOF"])/"source-geometry.json"
    with path.open("x",encoding="utf-8") as handle:
        json.dump(dict(platform=app.platformName(),dpr=dpr,widths=proof,signed_distinct_deltas=True,
                       exact_zero_missing_units=True,long_numeric_reachable=True,history_read_only=True),
                  handle,ensure_ascii=False,indent=2)
"""
