"""Check the exact archived comparison and rerun using only generated data."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6"), "Qt required")
class ComparisonLineageViewTest(unittest.TestCase):
    def test_same_snapshot_parents_and_legacy_missing_relation_at_high_dpi(self):
        repo = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl5_11-qt-view-", dir=repo) as tmp:
            cfg = Path(tmp) / "screen.json"
            for scale, width, height in (("1.50", 1920, 986), ("1.75", 1366, 768)):
                with self.subTest(scale=scale, physical=(width, height)):
                    cfg.write_text(json.dumps({"screens": [dict(name="SYN", x=0, y=0, width=width,
                        height=height, logicalDpi=96, devicePixelRatio=1)]}), encoding="utf-8")
                    env = dict(os.environ, QT_SCALE_FACTOR=scale, PYTHONUTF8="1",
                               QT_QPA_PLATFORM=f"offscreen:configfile={cfg.relative_to(repo).as_posix()}")
                    run = subprocess.run([sys.executable, "-B", "-c", _SCENARIO, scale], env=env,
                                         cwd=repo, timeout=65, capture_output=True,
                                         encoding="utf-8", errors="replace")
                    self.assertEqual(run.returncode, 0, run.stdout + "\n" + run.stderr)


_SCENARIO = r"""
from copy import deepcopy
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
import json, os, sys, traceback
from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QPushButton

from hashlib import sha256
from electrochem_lab.workstation.matrix_adapter53 import prepare_context, commit_samples
from electrochem_lab.workstation.workflow521 import current, preview
from electrochem_lab.workstation.compare53 import build_comparison, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.service56 import Workstation56


def check(ok, message):
    if not ok:
        raise AssertionError(message)


PARAMS = dict(start=2, end=6, closed="both", smooth="none")


def seed(svc, directory, label, shift):
    directory.mkdir()
    lab=svc.lab
    b=lab.save("batch", dict(code="PREP-"+label, name="合成制备 "+label, status="已完成",
                             conditions="25 °C", method="SYN 固定制备"))
    p=lab.save("plan", dict(code="PLAN-"+label,name="合成计划 "+label,conditions="25 °C",
                            method="i-t · SYN 统一方法",
                            matrix=[dict(sample_code=f"S-{label}-{i}",status="已取消" if i==5 else "已计划")
                                    for i in range(1,6)]))
    e=lab.start(p, dict(name="合成执行 "+label,code="ELN-"+label, status="已完成"))
    svc.update_experiment(e, method="i-t", batch_id="PREP-"+label, concentration_unit="uM", analyte="X")
    c=prepare_context(svc,e,b)
    for i in range(1,5):
        check(c.rows[i-1]["planned_code"]==f"S-{label}-{i}", "wrong order")
    commit_samples(svc,e,b,preview(c,[dict(row_id=r["row_id"],action="new",code=r["planned_code"])
                                     for r in c.rows[:4]]))
    ctx=prepare_context(svc,e,b)
    samples=current(ctx)
    check(len(samples)==4 and all(x.get("confirmed_at") for x in samples.values()), "missing as-of events")
    check(ctx.rows[4]["status"]=="已取消" and ctx.rows[4]["row_id"] not in samples, "cancelled matrix row created")
    ids=[]
    files={}
    for i,err in enumerate((.125,-.125,-.125,.125),1):
        tag=label+str(i)
        sid=samples[ctx.rows[i-1]["row_id"]]["sample_id"]
        elect=lab.save("electrode",dict(code="E-"+tag,name="合成电极 "+tag,batch_id=b,sample_id=sid))
        acq=lab.save("acquisition",dict(code="Q-"+tag,experiment_id=e,electrode_id=elect,sample_id=sid,
                       batch_id=b,method="i-t",repeat_type="技术重复",replicate_id="T-"+tag,status="已确认"))
        fixture=directory/f"{i}.csv"
        with fixture.open("x",newline="",encoding="utf-8") as f:
            f.write("Time (s),Current (uA)\n")
            for t in range(9):
                y=-2*i+1+shift+err+(t-4)/8
                f.write(f"{t},{y:.7f}\n")
        files[str(fixture)]=sha256(fixture.read_bytes()).hexdigest()
        ids.append(svc.import_many([fixture],e,{"method":"i-t"},
                   per_file=[dict(concentration=i,concentration_unit="uM")],acquisition_refs=[acq])[0])
    return e,ids,files


def fit(s,ids):
    s.analyze(ids,PARAMS)
    return s.fit(ids,model="linear",params=PARAMS)


def make_old(out):
    s=Workstation56(state_dir=out/"old-fixture-state")
    s.new("SYN A/B 已保存；C 执行已登记，实际仍空")
    a=seed(s,out/"A","A",0)
    b=seed(s,out/"B","B",.5)
    for pair in (a,b):
        s.confirm_conditions(pair[0],mode="as_planned",values=None,
                  actor="SYN fixture operator",reason="只用于生成已知的合成 A/B 依据")
    folds=[fit(s,a[1]),fit(s,b[1])]
    src=CompareSource(s)
    selectable=list_candidates(src)
    keys=[next(c["id"] for c in selectable if c["fit_id"]==fold["fit_id"]) for fold in folds]
    saved=s.save_comparison(build_comparison(src,keys,target_x=2),
                            dict(observation="SYN 保留旧比较",interpretation="",next_step=""))
    n=s.add_research_note(saved,author="SYN fixture operator",
                            tasks=["SYN 目标执行，应另核实际","SYN 同名另一计划"])
    cc=[]
    for t in n["tasks"]:
        d=s.preview_plan_draft(t["id"],name="SYN 同名 C",question=t["text"],
                              conditions="27 °C 仅为拟定条件",
                              parameters=[dict(name="温度",value=27,unit="°C")],
                              method="SYN 拟定方法",method_version="SYN-v3")
        cc.append(s.commit_plan_draft(d)["plan_id"])
    record=s.start_continuation(s.preview_continuation(cc[0]))["experiment_id"]
    p=out/"SYN 56原件C执行已登记.ecl56"
    s.save(p)
    s.release_drafts()
    return p,record,saved


def acquisition(s, eid, batch, tag):
    sample = s.lab.save("sample", dict(code=f"SYN-CS{tag}", name="SYN 同名样品", batch_id=batch))
    electrode = s.lab.save("electrode", dict(code=f"SYN-CE{tag}", name="SYN 同名电极",
                                              batch_id=batch, sample_id=sample))
    return s.lab.save("acquisition", dict(code=f"SYN-CQ{tag}", name="SYN 同名采集",
                      experiment_id=eid, electrode_id=electrode, sample_id=sample,
                      batch_id=batch, method="i-t", repeat_type="技术重复",
                      replicate_id=f"SYN-C-{tag}", status="已确认"))


def generated_c(s, eid, out):
    s.lab.save("record", dict(code="SYN-ELN-C", status="已完成", method="i-t", analyte="X",
                              concentration_unit="uM"), eid)
    s.confirm_conditions(eid, mode="actual", values=dict(conditions="25 °C", protocol="i-t · SYN 统一方法",
                         parameters=[dict(name="温度",value=25,unit="°C")]),
                         actor="SYN 操作者", reason="合成记录提供实际条件和方法")
    batch = s.lab.save("batch", dict(code="SYN-PREP-C", name="合成制备 C", status="已完成",
                                     conditions="25 °C", method="SYN 固定制备"))
    curves, paths, sources = [], [], []
    for i, error in enumerate((.125,-.125,-.125,.125),1):
        aq = acquisition(s, eid, batch, str(i))
        sources.append(aq)
        folder = out/f"C{i}"
        folder.mkdir()
        p = folder/"same.csv"
        p.write_text("Time (s),Current (uA)\n"+"".join(
            f"{t},{-2*i+2+error+(t-4)/8:.7f}\n" for t in range(9)), encoding="utf8")
        paths.append(p)
        curves.append(s.import_many([p],eid,{"method":"i-t"},per_file=[
                      dict(analyte="X", concentration=i,concentration_unit="uM")],acquisition_refs=[aq])[0])
    return curves, paths, sources, acquisition(s,eid,batch,"替代")


from electrochem_lab.workstation.compare53 import build_comparison, comparison_status, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.compare_output53 import export_comparison
from electrochem_lab.workstation.comparison_lineage_view511 import (
    ComparisonLineageDialog511, ComparisonLineageMixin511, FrozenComparison511, FrozenRerunReceipt511)
from electrochem_lab.workstation.research_view55 import CompareDialog55
from electrochem_lab.workstation.service5_11 import Workstation511

QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
app = QApplication([])
app.setQuitOnLastWindowClosed(False)
fontfile = Path(os.environ.get("SystemRoot","C:/Windows")) / "Fonts/msyh.ttc"
if fontfile.is_file():
    assert QFontDatabase.addApplicationFont(str(fontfile)) >= 0
    app.setFont(QFont("Microsoft YaHei UI", 9))
screen = app.primaryScreen()
dpr = screen.devicePixelRatio()
viewport = screen.geometry().width(), screen.geometry().height()
assert isclose(dpr, float(sys.argv[1]), abs_tol=.001)
left = Qt.MouseButton.LeftButton

class Viewer(ComparisonLineageMixin511, CompareDialog55):
    pass

def click(button):
    assert button.isEnabled() and button.isVisible(),button.objectName()
    QTest.mouseClick(button,left,pos=button.rect().center())
    app.processEvents()

def modal(button, typ, drive):
    seen, errors = [], []
    timer = QTimer()
    timer.setInterval(26)
    def go():
        dialog = app.activeModalWidget()
        if not isinstance(dialog,typ):
            return
        timer.stop()
        seen.append(True)
        try: drive(dialog)
        except BaseException:
            errors.append(traceback.format_exc())
            dialog.reject()
    timer.timeout.connect(go)
    timer.start()
    try: click(button)
    finally: timer.stop()
    assert seen and not errors,errors

def image(widget,name):
    if os.environ.get("ECL5_11_VIEW_PROOF"):
        dest = Path(os.environ["ECL5_11_VIEW_PROOF"]) / f"{name}-{sys.argv[1]}.png"
        assert not dest.exists()
        assert widget.grab().save(str(dest))

def notes(obs):
    return dict(observation=obs,interpretation="仅合成观察",next_step="另行核对")

with TemporaryDirectory(prefix="SYN UI 5.11 ") as temp:
    root = Path(temp)
    s = Workstation511(root/"state5_11")
    try:
        orig56,eid,baseline_id = make_old(root)
        s.open_legacy_copy(orig56)
        base = next(row["snapshot"] for row in s.research_comparisons() if row["entry_id"]==baseline_id)
        aid = base["series"][0]["fit_id"]
        ainput = base["series"][0]["sources"][0]["dataset_id"]
        ds, _, _, target = generated_c(s,eid,root)
        s.analyze(ds,PARAMS)
        oldfit=s.fit(ds,"linear",PARAMS)
        provider = CompareSource(s)
        fit_ids = {x["fit_id"]:x["id"] for x in list_candidates(provider)}
        before_snap = build_comparison(provider,[fit_ids[aid],fit_ids[oldfit["fit_id"]]],target_x=2,
                                       confirmation="原合成比较的旧说明")
        decoy = s.save_comparison(before_snap,notes("SYN 同快照但未被选中"))
        chosen = s.save_comparison(before_snap,notes("SYN 必须找到确切父条目"))
        out = root/"合成旧导出.csv"
        export_comparison(out,before_snap,service=provider,notes=notes("SYN 导出"))
        old_bytes = out.read_bytes()
        event = s.commit_identity_rebind(s.preview_identity_rebind(
            eid,ds[0],target,actor="SYN",reason="已核对本次合成关联"))
        receipt = s.apply_identity_reanalysis(
            s.preview_identity_reanalysis(event["id"],oldfit["run_id"],oldfit["fit_id"]))
        seed = s.resolve_comparison_revision(s.preview_comparison_revision(receipt["id"],chosen))
        newer = build_comparison(provider,seed["ids"],reference_id=seed["reference_id"],
                                 target_x=seed["target_x"],confirmation="此次合成比较独立重填新说明")
        child = s.save_linked_comparison(seed,newer,notes("SYN 新比较自己的观察"))
        ordinary = s.save_comparison(newer,notes("SYN 普通同快照无来路"))
        s.update_dataset(ainput,concentration=2.125)
        assert not comparison_status(provider,newer)["publishable"]
        work = root / ("SYN 再开后的比较" + s.suffix)
        s.save(work)
        s.open(work)
        stable=deepcopy(s.project)
        assert s.comparison_lineage(ordinary)["status"]=="unrecorded"
        w = Viewer(CompareSource(s),history=s.research_comparisons())
        w.show()
        app.processEvents()
        def choose(entry_id):
            order = next(i for i,row in enumerate(w._records) if row["entry_id"]==entry_id)
            display = w.history.findData(order)
            assert display > 0
            w.history.setCurrentIndex(display)
            app.processEvents()
            assert w._entry()==entry_id, (w.history.currentText(),w._entry())
        assert not w.lineage_btn.isEnabled()
        choose(child)
        def linked(d):
            assert d._bundle["incoming"]["parent_entry_id"]==chosen
            text=d.summary.toPlainText()
            assert all(x in text for x in (chosen,child,receipt["id"],"B − A","2.0","只替换 B"))
            assert decoy not in text
            for w0 in (d.old_btn,d.receipt_btn,d.close_btn):
                pos=w0.mapTo(d,QPoint())
                assert pos.x()>=0 and pos.y()>=0 and pos.x()+w0.width()<=d.width() and pos.y()+w0.height()<=d.height()
            image(d,"one-recorded-origin")
            def old(q):
                assert not q.history.isEnabled() and q.snapshot["digest"]==before_snap["digest"]
                assert not q.save_btn.isVisible() and not q.export_btn.isVisible() and not q.build_btn.isVisible()
                assert all(x.isReadOnly() for x in q.notes.values())
                assert q.notes["observation"].toPlainText()=="SYN 必须找到确切父条目"
                assert chosen in q.findChild(type(d.status),"k511_parent_entry").text()
                image(q,"correct-frozen-parent")
                q.reject()
            modal(d.old_btn,FrozenComparison511,old)
            def rerun(q):
                assert q.receipt_id==receipt["id"]
                assert q.findChild(QPushButton,"i59_apply") is None
                text=q.findChild(QPlainTextEdit,"k511_receipt_text")
                assert text.isReadOnly()
                assert receipt["fit_id"] in text.toPlainText() and event["id"] in text.toPlainText()
                image(q,"exact-frozen-rerun")
                click(q.close_btn)
            modal(d.receipt_btn,FrozenRerunReceipt511,rerun)
            click(d.close_btn)
        modal(w.lineage_btn,ComparisonLineageDialog511,linked)
        assert w._entry()==child
        choose(ordinary)
        def unrecorded(d):
            assert "未登记" in d.summary.toPlainText()
            assert not d.old_btn.isVisible() and not d.receipt_btn.isVisible()
            image(d,"ordinary-no-inference")
            click(d.close_btn)
        modal(w.lineage_btn,ComparisonLineageDialog511,unrecorded)
        assert s.project==stable and old_bytes==out.read_bytes()
        w.reject()
        if os.environ.get("ECL5_11_VIEW_PROOF"):
            f=Path(os.environ["ECL5_11_VIEW_PROOF"])/f"viewport-{sys.argv[1]}.json"
            with f.open("x",encoding="utf-8") as h:
                json.dump(dict(platform="Qt offscreen on " + sys.platform,dpr=dpr,viewport=viewport,
                               exact_duplicate_parent=True, frozen_rerun=True, came_back_same_entry=True,
                               ordinary_unrecorded=True, later_science_change_still_readable=True,
                               no_write=True),h,indent=2)
    finally:
        s.release_drafts()
"""
