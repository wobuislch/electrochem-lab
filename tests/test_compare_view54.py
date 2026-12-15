"""Native Qt widget checks on the same synthetic 5.3.1 baseline and 5.4 pane."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6") and find_spec("matplotlib"), "Qt and Matplotlib required")
class EvidenceReader54(unittest.TestCase):
    def test_at_analysis_vs_current_on_two_scaled_layouts(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl54-qt-proof-", dir=root) as tmp:
            config = Path(tmp)/"screen.json"
            config.write_text(json.dumps({"screens": [dict(name="SYN", x=0, y=0, width=1920,
                                height=986, logicalDpi=96, devicePixelRatio=1)]}), encoding="utf-8")
            for scale in ("1.50", "1.75"):
                with self.subTest(scale=scale):
                    env = dict(os.environ, PYTHONUTF8="1", QT_SCALE_FACTOR=scale,
                               QT_QPA_PLATFORM=f"offscreen:configfile={config.relative_to(root).as_posix()}")
                    subprocess.run([sys.executable, "-B", "-c", _SCENARIO, scale],
                                   cwd=root, env=env, timeout=55, check=True)

    def test_shell_opens_exact_saved_record_with_live_evidence(self):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, PYTHONUTF8="1", QT_QPA_PLATFORM="offscreen")
        subprocess.run([sys.executable, "-B", "-c", _SHELL_SCENARIO],
                       cwd=root, env=env, timeout=60, check=True)


_SCENARIO = r"""
import json, math, os, sys
from copy import deepcopy
from pathlib import Path
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, "tests")
from test_compare_presentation531 import strict_service, build
from electrochem_lab.workstation.compare_view53 import CompareDialog
from electrochem_lab.workstation.compare_view54 import CompareDialog54

QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
app = QApplication([])
# Windows' offscreen plugin has no platform font fallback. Register the existing
# OS Chinese UI font in this disposable test process, not in the product.
if sys.platform=="win32":
    font_path = Path(os.environ.get("SystemRoot", "C:/Windows"))/"Fonts/msyh.ttc"
    if font_path.is_file():
        fid = QFontDatabase.addApplicationFont(str(font_path))
        assert fid >= 0
        app.setFont(QFont("Microsoft YaHei UI", 9))
left = Qt.MouseButton.LeftButton
scale = float(sys.argv[1])
assert app.platformName()=="offscreen"
assert math.isclose(app.primaryScreen().devicePixelRatio(),scale,abs_tol=.001)
svc = strict_service()
prior = build(svc)
full_id = "SYN-CORRECTION-38cbd1677b3e40a9a8d52b2958024eaa"

def current(snap, source):
    # This inspects explicit IDs only; the snapshot belongs to the caller.
    assert snap["project_id"] == svc.project_id
    key=source["dataset_id"]
    if key=="B2":
        now=deepcopy(source)
        now["condition_evidence"]["values"].update(
            conditions="27 °C · 合成确认更正", protocol="i-t · pH 7.4 · 已核方法")
        now["condition_evidence"]["values"]["parameters"][0]["value"]="27"
        now.update(actual_protocol="i-t · pH 7.4 · 已核方法", sample_code="SYN 新号",
                   raw_referenced_name="B2.csv", source_status="当前登记 · 未读取外部文件")
        # Changing a received dict cannot mutate the historical source.
        source["condition_evidence"]["values"]["conditions"] = "不应出现在历史"
        return dict(current_source_found=True, current=now,
                    changed_fields=["conditions","sample_code","actual_protocol"],
                    corrections=[dict(id=full_id, at="2026-12-15T00:00:00+00:00", reason="合成更正")])
    if key=="B1":
        now=deepcopy(source)
        values=now["condition_evidence"]["values"]
        del values["protocol"]
        now["condition_evidence"]["mode"]="partial"
        now["actual_protocol"]=""
        return dict(current_source_found=True, current=now, changed_fields=["conditions"])
    return dict(current_source_found=False, current=source)  # no fallback, even if a provider returns both

def open_dialog(clazz, **kwargs):
    w=clazz(svc, save=lambda *_: None, **kwargs)
    w.show()
    app.processEvents()
    w.a.setCurrentIndex(1)
    w.b.setCurrentIndex(2)
    w.target.setText("2")
    QTest.mouseClick(w.build_btn,left)
    app.processEvents()
    assert w.export_btn.isEnabled()
    assert w.summary.item(3,4).text()=="+0.5"
    return w

def select_b2(w):
    x,y,*_=next(h for h in w.plot.hits if h[2:]==(1,1))
    pix=w.plot.pixmap()
    pos=QPoint(round((w.plot.width()-pix.width())/2+x*pix.width()/w.plot.image.width()),
               round((w.plot.height()-pix.height())/2+y*pix.height()/w.plot.image.height()))
    QTest.mouseClick(w.plot,left,pos=pos)
    app.processEvents()
    assert w.tabs.currentIndex()==1 and w.points.currentRow()==5

proof_path=os.environ.get("ECL54_VIEW_PROOF")
def snapshot(w,tag):
    if not proof_path:
        return
    p=Path(proof_path)/f"{tag}-{sys.argv[1]}.png"
    assert not p.exists()
    assert w.grab().save(str(p))

archived=[{"snapshot":prior,"notes":{}}]
baseline=open_dialog(CompareDialog, history=archived)
baseline.history.setCurrentIndex(1)
app.processEvents()
select_b2(baseline)
def old_line_visible(marker):
    d=baseline.detail
    position=d.toPlainText().index(marker)
    p=QTextCursor(d.document())
    p.setPosition(position)
    r=d.cursorRect(p)
    return 0 <= r.top() and r.bottom() < d.viewport().height()
baseline_visibility=[old_line_visible(x) for x in ("已确认实际：26 °C", "实际实验方法原文")]
baseline_size=(baseline.width(),baseline.height())
snapshot(baseline,"baseline")
baseline.close()

w=open_dialog(CompareDialog54, current_evidence=current, history=archived)
frozen_digest=w.snapshot["digest"]
assert w.export_btn.isEnabled()
assert w.snapshot["digest"]==frozen_digest
w.history.setCurrentIndex(1)
app.processEvents()
select_b2(w)
assert w.snapshot["digest"]==prior["digest"]
assert not w.export_btn.isEnabled() and not w.save_btn.isEnabled()
assert "不应出现在历史" not in w.detail.toPlainText()
assert "观测 -2.625 µA" in w._reading.text() and "模型 -2.5 µA" in w._reading.text()
assert "26 °C" in w._at_analysis.labels["conditions"].text()
assert "pH 4.5" in w._at_analysis.labels["protocol"].text()
assert "27 °C" in w._now.labels["conditions"].text()
assert "pH 7.4" in w._now.labels["protocol"].text()
assert "更正" in w._change.text() and "SYN 新号" in w._now.labels["identity"].text()
assert not w.detail.isVisible() and w._facts_scroll.verticalScrollBar().value()==0

def on_first_screen(label):
    clip=w._facts_scroll.viewport()
    y=label.mapTo(clip,QPoint(0,0)).y()
    return label.isVisible() and 0<=y and y+label.height()<=clip.height()

visible=[on_first_screen(side.labels[field]) for side in (w._at_analysis,w._now)
         for field in ("conditions","protocol","identity","provenance")]
assert all(visible), (baseline_visibility,visible,w.size(),w._facts_scroll.viewport().size())
snapshot(w,"science-first")
if proof_path:
    p=Path(proof_path)/f"visibility-{sys.argv[1]}.json"
    with p.open("x",encoding="utf8") as f:
        json.dump(dict(dpr=scale, platform=app.platformName(), viewport=app.primaryScreen().size().toTuple(),
                       baseline_window=baseline_size,new_window=(w.width(),w.height()),
                       baseline_first_screen_conditions_and_method=baseline_visibility,
                       candidate_first_screen_conditions_method_identity_source=visible,
                       scroll_position=w._facts_scroll.verticalScrollBar().value()),f,indent=2)
QTest.mouseClick(w._toggle,left)
assert w.detail.isVisible() and full_id in w.detail.toPlainText()
snapshot(w,"technical")
QTest.mouseClick(w._copy,left)
assert full_id in QGuiApplication.clipboard().text()
QTest.mouseClick(w._toggle,left)
assert not w.detail.isVisible()
w.points.setCurrentCell(4,0)
assert "部分确认" in w._now.labels["state"].text()
assert "无已确认实验方法" in w._now.labels["protocol"].text()
w.points.setCurrentCell(0,0)
assert "无法核对" in w._now.labels["state"].text()
assert not w._now.labels["conditions"].text()
assert not w.export_btn.isEnabled() and not w.save_btn.isEnabled()
assert w.snapshot["digest"]==prior["digest"]
w.close()
"""


_SHELL_SCENARIO = r"""
import sys
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

sys.path.insert(0,"tests")
from test_compare_adapter53 import PARAMS, register_synthetic
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.compare53 import build_comparison, list_candidates
from electrochem_lab.workstation.compare_view54 import CompareDialog54
from electrochem_lab.workstation.shell54 import MainWindow54

app=QApplication([])
app.setQuitOnLastWindowClosed(False)
with TemporaryDirectory() as tmp:
    root=Path(tmp)
    w=MainWindow54(state_dir=root/"state",prompt_recovery=False)
    w.show()
    s=w.service
    s.new("SYN 5.4 科研回查")
    records={}
    for tag, offset in (("A",1),("B",1.5)):
        exp, ids=register_synthetic(s,root,tag,offset)
        records[tag]=exp
        batch=next(r for r in s.lab.list("batch") if r["code"]=="B-"+tag)
        s.lab.save("batch",{"status":"已完成"},batch["id"])
        s.confirm_conditions(exp,mode="actual",values={"conditions":"25 °C","protocol":"i-t"},
                             actor="SYN officer",reason="合成冻结原始条件")
        s.analyze(ids,PARAMS)
        s.fit(ids)
    provider=CompareSource(s)
    ids=[r["id"] for r in list_candidates(provider)]
    snaps=[build_comparison(provider,ids,target_x=2,title=f"SYN snapshot {i}") for i in (1,2)]
    for snap in snaps:
        s.save_comparison(snap,{"observation":"合成演示","interpretation":"","next_step":""})
    correction=s.commit_condition_correction(s.preview_condition_correction(
        records["B"],mode="actual",values={"conditions":"26 °C","protocol":"i-t"},
        actor="SYN officer",reason="合成更正后登记"))
    s.save(root/"SYN 已更正.ecl54")
    w._loaded("仅合成，验证回查入口")
    app.processEvents()
    evidence_ids=[r["entry_id"] for r in s.project["extra53"]["comparisons"]]
    expected_digest=snaps[0]["digest"]
    errors=[]
    observed=[]
    def read_dialog():
        dlg=app.activeModalWidget()
        if dlg is None:
            QTimer.singleShot(30,read_dialog)
            return
        try:
            assert isinstance(dlg,CompareDialog54)
            assert dlg.snapshot["digest"]==expected_digest, "saved record route points to wrong history"
            assert not dlg.export_btn.isEnabled() and not dlg.save_btn.isEnabled()
            dlg.tabs.setCurrentIndex(1)
            for i, tag, n in ((0,"A",1),(5,"B",2),(6,"B",3)):
                dlg.points.setCurrentCell(i,0)
                app.processEvents()
                f=dlg._at_analysis.labels["conditions"].text()
                c=dlg._now.labels["conditions"].text()
                assert "25 °C" in f and ("26 °C" if tag=="B" else "25 °C") in c, (f,c)
                for pane in (dlg._at_analysis,dlg._now):
                    assert f"S-{tag}-{n}" in pane.labels["identity"].text()
                    assert f"E-{tag}-{n}" in pane.labels["identity"].text()
                    assert f"曲线 {n}.csv" in pane.labels["provenance"].text()
                if tag=="B":
                    assert "已登记更正" in dlg._change.text()
                    assert correction["id"] in dlg.detail.toPlainText()
                observed.append((tag,n))
        except BaseException:
            errors.append(traceback.format_exc())
        finally:
            dlg.reject()
    QTimer.singleShot(30,read_dialog)
    assert w.open_compare(entry_id=evidence_ids[0])
    assert not errors and observed==[("A",1),("B",2),("B",3)],errors
    assert s.project["extra53"]["comparisons"][0]["snapshot"]["digest"]==expected_digest
    w.close()
"""
