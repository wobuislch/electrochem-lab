"""Windows Qt path from a saved rerun receipt to a read-only fresh comparison seed."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6"), "Qt required")
class CompareRevisionViewTest(unittest.TestCase):
    def test_receipt_cancel_then_exact_handoff_of_two_roles(self):
        repo = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl510-qt-view-", dir=repo) as tmp:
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
import json, os, sys, time, traceback
from unittest.mock import patch
from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from hashlib import sha256
from electrochem_lab.workstation.matrix_adapter53 import prepare_context, commit_samples
from electrochem_lab.workstation.workflow521 import current, preview
from electrochem_lab.workstation.compare53 import build_comparison, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.compare_output53 import export_comparison
from electrochem_lab.workstation.service56 import Workstation56
from electrochem_lab.workstation.service58 import Workstation58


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


NOTES = dict(observation="SYN 合成比较", interpretation="", next_step="")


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


def freeze58(out):
    original56, eid, orig_entry = make_old(out)
    s = Workstation58(out/"fixture58-state")
    s.open_legacy_copy(original56)
    original = deepcopy(s.project["extra53"]["comparisons"][0]["snapshot"])
    a_fit = original["series"][0]["fit_id"]
    orig_run = original["series"][0]["run_id"]
    a_group = list(s.project["lab52"]["run_links"][orig_run]["fits"][a_fit]["dataset_ids"])
    c_group, paths, acquisitions, target = generated_c(s,eid,out)
    # Two explicitly disjoint fits in one parent run. The unaffected A fit
    # must not appear in the rerun list or have its evidence changed.
    s.analyze(a_group+c_group,PARAMS)
    old_c = s.fit(c_group,"linear",PARAMS)
    mixed_a = s.fit(a_group,"linear",PARAMS)
    src = CompareSource(s)
    choices = {r["fit_id"]:r["id"] for r in list_candidates(src)}
    ac = build_comparison(src,[choices[a_fit],choices[old_c["fit_id"]]],target_x=2,
                          confirmation="SYN 合成对照所需的说明")
    entry = s.save_comparison(ac,NOTES)
    exported = out/"SYN 原比较导出.csv"
    export_comparison(exported,ac,service=src,notes=NOTES)
    proposal = s.preview_identity_rebind(eid,c_group[0],target,actor="SYN 操作者",
                reason="SYN 核对实际合成采集凭据后，选择该曲线正确的原有采集")
    event = s.commit_identity_rebind(proposal)
    check({r["id"] for r in event["impact"]["fits"]}=={old_c["fit_id"]}
          and mixed_a["fit_id"] in {r["id"] for r in event["impact"]["unaffected_fits"]},
          "did not prepare one impacted fit in the mixed parent")
    # Deliberately leave the live workspace on the separate A group and a
    # different window. This state must be left exactly as it was.
    changed_window = dict(PARAMS,start=1,end=7,closed="right")
    s.analyze(a_group,changed_window)
    current_a = s.fit(a_group,"linear",changed_window)
    old = out/"SYN 已更正待重算.ecl58"
    s.save(old)
    s.release_drafts()
    return dict(old=old, loc56=original56, exported=exported, frozen=old_c, mixed_a=mixed_a, active=current_a,
                evt=event,eid=eid,source_did=c_group[0],original=original,affected=ac,orig_entry=orig_entry,
                affected_entry=entry,paths=paths,alternate_form=changed_window,
                before_acquisition=acquisitions[0],after_acquisition=target)


from electrochem_lab.workstation.service510 import Workstation510
from electrochem_lab.workstation.compare_revision_view510 import (
    CompareRevisionDialog510, ExecutionReviewDialog510, IdentityReanalysisDialog510,
    IdentityRebindHistory510)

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

def click(button):
    assert button.isVisible() and button.isEnabled(), button.objectName()
    QTest.mouseClick(button, left, pos=button.rect().center())
    app.processEvents()

def select(widget, key):
    target = next(widget.item(i) for i in range(widget.count())
                  if widget.item(i).data(Qt.ItemDataRole.UserRole) == key)
    widget.scrollToItem(target)
    app.processEvents()
    QTest.mouseClick(widget.viewport(), left, pos=widget.visualItemRect(target).center())
    app.processEvents()
    assert widget.currentItem().data(Qt.ItemDataRole.UserRole) == key

def modal(button, typ, driver):
    seen, errors = [], []
    timer = QTimer()
    timer.setInterval(23)
    def drive():
        d = app.activeModalWidget()
        if not isinstance(d, typ):
            return
        timer.stop()
        seen.append(True)
        try:
            driver(d)
        except BaseException:
            errors.append(traceback.format_exc())
            d.reject()
    timer.timeout.connect(drive)
    timer.start()
    try:
        click(button)
    finally:
        timer.stop()
    assert seen and not errors, errors

def path_image(widget, name):
    if os.environ.get("ECL510_VIEW_PROOF"):
        dest = Path(os.environ["ECL510_VIEW_PROOF"]) / f"{name}-{sys.argv[1]}.png"
        assert not dest.exists() and widget.grab().save(str(dest))

def wait(d):
    end = time.monotonic() + 8
    while d._job is not None and time.monotonic()<end:
        QTest.qWait(15)
    assert d._job is None, d.status.text()

with TemporaryDirectory(prefix="SYN UI 510 ") as temp:
    root = Path(temp)
    f = freeze58(root)
    s = Workstation510(root/"state510")
    try:
        s.open_legacy_copy(f["old"])
        eid, did, cid = f["eid"], f["source_did"], f["evt"]["id"]
        oldfit = f["frozen"]
        pair = [oldfit["run_id"], oldfit["fit_id"]]
        old_entry = f["affected_entry"]
        receipt = s.apply_identity_reanalysis(s.preview_identity_reanalysis(cid,*pair))
        saved = root/"SYN 已重算 .ecl510"
        s.save(saved)
        s.open(saved)
        before = deepcopy(s.project)
        before_export = f["exported"].read_bytes()
        seeds, rerun_calls = [], []
        main = ExecutionReviewDialog510(
            s, eid, on_reanalysis=rerun_calls.append, open_revision=seeds.append)
        main.show()
        app.processEvents()
        main.tabs.setCurrentIndex(2)
        select(main.datasets,did)
        def preview(d):
            assert d.entries.currentItem() is None and d.entries.count() == 1
            assert not d.preview_btn.isEnabled()
            select(d.entries, old_entry)
            click(d.preview_btn)
            assert d.continue_btn.isEnabled(), (d.status.text(), d.findings.toPlainText())
            text = d.roles.toPlainText()
            assert all(x in text for x in ("B − A", "B 组", "只替换此侧", "原目标浓度：2"))
            assert all(x in d.ids.toPlainText() for x in (old_entry,*pair,receipt["fit_id"],receipt["id"]))
            assert "理由" in d.findings.toPlainText() and d.outcome is None
            for w in (d.continue_btn, d.close_btn, d.back_btn):
                p = w.mapTo(d,QPoint())
                assert p.x() >= 0 and p.y() >= 0
                assert p.x()+w.width() <= d.width() and p.y()+w.height() <= d.height()
        def drive_rerun(d):
            assert d.fits.currentItem() is None and not d.revision_btn.isVisible()
            select(d.fits, pair)
            click(d.preview_btn)
            assert receipt["fit_id"] in d.receipt.toPlainText()
            for w in (d.revision_btn,d.close_btn,d.back_btn):
                p = w.mapTo(d,QPoint())
                assert p.x() >= 0 and p.y() >= 0 and p.x()+w.width() <= d.width() and p.y()+w.height() <= d.height()
            def cancel(q):
                preview(q)
                path_image(q,"preview-role")
                click(q.close_btn)
            modal(d.revision_btn,CompareRevisionDialog510,cancel)
            assert d.isVisible() and d.stack.currentIndex() == 2 and s.project == before
            # Simulated slower read scheduling, but actual resolver and safety checks run.
            real = s.resolve_comparison_revision
            def delayed(p):
                time.sleep(.20)
                return real(p)
            def cancel_check(q):
                preview(q)
                click(q.continue_btn)
                assert q._job is not None and not q.continue_btn.isEnabled()
                click(q.close_btn)
                wait(q)
                assert not q.outcome
            with patch.object(s,"resolve_comparison_revision",delayed):
                modal(d.revision_btn,CompareRevisionDialog510,cancel_check)
            assert d.isVisible() and d.stack.currentIndex() == 2 and s.project == before
            def stale(q):
                preview(q)
                s.lab.save("plan",dict(code="SYN-CHANGE-510",name="SYN 另拟计划"))
                same = deepcopy(s.project)
                click(q.continue_btn)
                wait(q)
                assert "过期" in q.status.text() and not q.outcome, q.status.text()
                assert s.project == same and not q.continue_btn.isEnabled()
                click(q.close_btn)
            modal(d.revision_btn,CompareRevisionDialog510,stale)
            assert d.isVisible() and d.stack.currentIndex()==2 and not seeds
            path_image(d,"receipt-handoff")
            def proceed(q):
                preview(q)
                same = deepcopy(s.project)
                click(q.continue_btn)
                wait(q)
                assert q.outcome and s.project==same
            modal(d.revision_btn,CompareRevisionDialog510,proceed)
        def drive_history(h):
            assert h.events.currentItem() is None
            select(h.events,cid)
            modal(h._rerun,IdentityReanalysisDialog510,drive_rerun)
        modal(main.history_btn,IdentityRebindHistory510,drive_history)
        assert not main.isVisible() and not rerun_calls and len(seeds)==1
        seed = seeds[0]
        assert seed["reference_id"]==seed["ids"][0] and seed["target_x"]==2
        assert seed["fit_ids"] == [f["affected"]["series"][0]["fit_id"], receipt["fit_id"]]
        assert seed["source_entry_id"] == old_entry and seed["reanalysis_id"]==receipt["id"]
        assert not set(seed).intersection(("title","notes","confirmation","rationale","observation"))
        assert s.project["extra53"] == before["extra53"] and s.project["settings"] == before["settings"]
        assert f["exported"].read_bytes() == before_export and s.identity_reanalysis_history(cid)==[receipt]
        if os.environ.get("ECL510_VIEW_PROOF"):
            out = Path(os.environ["ECL510_VIEW_PROOF"]) / f"viewport-{sys.argv[1]}.json"
            with out.open("x",encoding="utf-8") as h:
                json.dump(dict(platform="Qt offscreen on " + sys.platform,dpr=dpr,viewport=viewport,
                               cancel_keeps_receipt=True,checking_cancelled=True,stale_guard=True,
                               exact_only=True,no_compare_written=True),h,indent=2)
    finally:
        s.release_drafts()
"""
