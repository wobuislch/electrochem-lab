"""High-DPI actual Qt controls for the exact, revisioned comparison figure."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6") and find_spec("matplotlib"), "Qt and plotting required")
class ComparisonFigureView513Test(unittest.TestCase):
    def test_choose_exact_source_reopen_and_reuse_only_style(self):
        repo = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl513-qt-") as temp:
            cfg = Path(temp) / "screen.json"
            cfg.write_text(json.dumps({"screens": [dict(name="SYN", x=0, y=0, width=1920,
                height=1080, logicalDpi=96, devicePixelRatio=1)]}), encoding="utf-8")
            env = dict(os.environ, PYTHONUTF8="1", QT_SCALE_FACTOR="1.75",
                       QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                       PYTHONPATH=os.pathsep.join(filter(None, (str(repo),str(repo/"tests"),
                                                               os.environ.get("PYTHONPATH","")))))
            p = subprocess.run([sys.executable, "-B", "-c", _SCENARIO], cwd=temp, env=env,
                               capture_output=True, encoding="utf-8", errors="replace", timeout=270)
            self.assertEqual(p.returncode, 0, p.stdout + "\n" + p.stderr)


_SCENARIO = r"""
from copy import deepcopy
from math import isclose
from pathlib import Path
from threading import get_ident
from unittest.mock import patch
import faulthandler, json, os, time, traceback
from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QPlainTextEdit, QPushButton
from test_comparison_export_receipt512 import ComparisonExportReceipt512Tests
from electrochem_lab.workstation.comparison_figure_view513 import ComparisonFigureStudio513
from electrochem_lab.workstation.service5_13 import Workstation513

# Cold loose-file imports from Windows E can exceed a single control deadline;
# this is a UI correctness test, not a benchmark of first library import.
from matplotlib import font_manager
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
assert font_manager.fontManager.ttflist and FigureCanvasAgg and Figure

QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
app = QApplication([])
app.setQuitOnLastWindowClosed(False)
font = Path(os.environ.get("SystemRoot", "C:/Windows"))/"Fonts/msyh.ttc"
if font.is_file():
    assert QFontDatabase.addApplicationFont(str(font)) >= 0
    app.setFont(QFont("Microsoft YaHei UI", 9))
dpr = app.primaryScreen().devicePixelRatio()
assert isclose(dpr, 1.75, abs_tol=.001)
left = Qt.MouseButton.LeftButton

def click(button):
    assert button.isVisible() and button.isEnabled(), button.objectName()
    QTest.mouseClick(button, left, pos=button.rect().center())
    app.processEvents()

def open_studio(s):
    view = ComparisonFigureStudio513(s)
    view.resize(1005, 522)
    view.show()
    QTest.qWait(60)
    for b in (view.preview_btn,view.save_btn,view.svg_btn,view.close_btn):
        pt=b.mapTo(view,QPoint())
        assert pt.x()+b.width()<=view.width() and pt.y()+b.height()<=view.height()
    assert not view.preview_btn.isEnabled() and not view.save_btn.isEnabled() and not view.svg_btn.isEnabled()
    assert view.source_details_btn.isVisible() and not view.source_details_btn.isEnabled()
    return view

def point(list_widget, ident, *, keyboard=False):
    role=Qt.ItemDataRole.UserRole
    item=next(list_widget.item(i) for i in range(list_widget.count()) if list_widget.item(i).data(role)==ident)
    if keyboard:
        list_widget.setCurrentItem(item)
        list_widget.setFocus()
        QTest.keyClick(list_widget,Qt.Key.Key_Return)
    else:
        list_widget.scrollToItem(item)
        app.processEvents()
        QTest.mouseClick(list_widget.viewport(),left,pos=list_widget.visualItemRect(item).center())
    app.processEvents()
    assert list_widget.currentItem().data(role)==ident
    settle(list_widget.window())

def run(view, button):
    click(button)
    settle(view)

def settle(view):
    until = time.monotonic() + 55
    faulthandler.dump_traceback_later(33, exit=False)
    try:
        while view._job is not None and time.monotonic() < until:
            QTest.qWait(20)
    finally:
        faulthandler.cancel_dump_traceback_later()
    if view._job is not None:
        # Keep its QObject owner alive until the read finishes (the outer
        # subprocess timeout still bounds a true hang).
        detail = view.status.text()
        view.reject()
        while view._job is not None:
            QTest.qWait(20)
        raise AssertionError("control deadline: " + detail)

def image(view, name):
    if os.getenv("ECL5_13_VIEW_PROOF"):
        target=Path(os.environ["ECL5_13_VIEW_PROOF"])/f"{name}.png"
        assert not target.exists() and view.grab().save(str(target))

def check_detail(view, ident, *, history=False):
    seen, errors = [], []
    timer = QTimer()
    timer.setInterval(23)
    def check():
        dialog = app.activeModalWidget()
        if dialog is None or dialog.objectName() != "fig513_source_detail_dialog":
            return
        timer.stop()
        try:
            edit=dialog.findChild(QPlainTextEdit,"fig513_source_detail_text")
            value=edit.toPlainText()
            frozen=view._source["entry"]["snapshot"]
            assert edit.isReadOnly() and ident in value and frozen["digest"] in value
            assert "当时的冻结警告" in value and "当前来源核验警告" in value
            assert "当时确认的实际条件" in value and "合成 26 °C" in value
            for warning in [*frozen["warnings"], *frozen["requires_confirmation"],
                            *view._source["status"]["warnings"]]:
                assert warning in value
            assert ("历史或失效，仅供回看" in value)==history
            edit.selectAll()
            assert ident in edit.textCursor().selectedText()
            seen.append(True)
            click(dialog.findChild(QPushButton,"fig513_source_detail_close"))
        except BaseException:
            errors.append(traceback.format_exc())
            dialog.reject()
    timer.timeout.connect(check)
    timer.start()
    try:
        click(view.source_details_btn)
    finally:
        timer.stop()
    assert seen and not errors, errors

fixture=ComparisonExportReceipt512Tests()
s=None
try:
    fixture.setUp()
    old = fixture.root/"SYN protected 5.12.ecl5_12"
    fixture.s.save(old)
    old_bytes = old.read_bytes()
    s = Workstation513(fixture.root/"fig-workspace")
    s.open_legacy_copy(old)
    first, second = fixture.entry
    assert first != second
    project = fixture.root/"SYN tracked figures.ecl5_13"
    # Copied old source must be formally saved in the new engineering file.
    v = open_studio(s)
    point(v.sources, first)
    assert not v.preview_btn.isEnabled() and v._source is None
    v.reject()
    s.save(project)
    frozen = s.research_comparisons()
    assert frozen[0]["notes"]==frozen[1]["notes"] and frozen[0]["snapshot"]==frozen[1]["snapshot"]
    old_project_bytes = project.read_bytes()

    v=open_studio(s)
    v.sources.setCurrentRow(0)  # programmatic highlight is not an explicit source choice
    assert not v.preview_btn.isEnabled()
    point(v.sources,first,keyboard=True)
    assert v._source["entry"]["entry_id"]==first
    check_detail(v,first)
    assert v.paper.source is None and not v.svg_btn.isEnabled()
    v.palette_box.setCurrentIndex(v.palette_box.findData("teal_plum"))
    v.width_box.setCurrentIndex(v.width_box.findData(126))
    chosen=deepcopy(v._style())
    main_ident=get_ident()
    worker_render=s.render_figure_preview
    painting=[]
    def observe_dispatch(*args, render_on_ui, **kwargs):
        assert get_ident()!=main_ident
        def routed(draw):
            def chart_only():
                assert get_ident()==main_ident
                # Reproducible proof the data preparation worker releases its
                # edit lock before handing only the prepared chart to Qt.
                assert s._lock.acquire(blocking=False)
                s._lock.release()
                painting.append("main-only")
                return draw()
            return render_on_ui(chart_only)
        return worker_render(*args, render_on_ui=routed, **kwargs)
    with patch.object(s,"render_figure_preview",side_effect=observe_dispatch):
        run(v,v.preview_btn)
    assert painting==["main-only"]
    assert v.paper.source is not None and v.save_btn.isEnabled()
    aspect = v.paper.source.width()/v.paper.source.height()
    painted = v.paper.pixmap().width()
    assert aspect >= .80 and painted >= 360, (aspect, painted)
    image(v,"source-preview-exact-first-entry")
    run(v,v.save_btn)
    donor=v.outcome
    assert donor["entry_id"]==first and donor["project_saved"] is False and donor["style"]==chosen
    assert not v.svg_btn.isEnabled() and "待保存工程" in v.status.text()
    assert project.read_bytes()==old_project_bytes and old.read_bytes()==old_bytes
    v.reject()

    s.save()
    s.open(project)
    v=open_studio(s)
    point(v.drafts,donor["id"])
    assert v._draft["id"]==donor["id"] and v._style()==chosen
    # Edit held draft style but prove preview no longer advertises its old draft ID.
    v.font_box.setCurrentIndex(v.font_box.findData(11))
    with patch.object(s,"render_figure_preview",wraps=s.render_figure_preview) as reader:
        run(v,v.preview_btn)
        assert reader.call_args.kwargs["draft_id"] is None
    assert v.paper.source is not None and v.save_btn.isEnabled() and not v.svg_btn.isEnabled()
    point(v.drafts,donor["id"])  # restore old immutable version before using it
    assert v._style()==chosen
    click(v.reuse_btn)
    assert v._source is None and not v.preview_btn.isEnabled()
    point(v.sources,first)
    assert v._source is None and not v.preview_btn.isEnabled()
    point(v.sources,second)
    assert v._source["entry"]["entry_id"]==second and v._style()==chosen and not v.width_box.isEnabled()
    run(v,v.preview_btn)
    assert v.paper.source is not None and v.save_btn.isEnabled()
    run(v,v.save_btn)
    derivative=v.outcome
    assert derivative["entry_id"]==second and derivative["entry_digest"]!=donor["entry_digest"]
    assert derivative["id"]!=donor["id"] and derivative["style"]==donor["style"]
    assert derivative["derived_from"]==donor["id"]
    assert s.research_comparisons()==frozen and not v.svg_btn.isEnabled()
    v.reject()
    s.save()
    s.open(project)

    v=open_studio(s)
    point(v.drafts,derivative["id"])
    run(v,v.preview_btn)
    assert v.svg_btn.isEnabled() and not v.svg_choose.isVisible()
    run(v,v.svg_btn)
    assert not v.svg_confirm.isChecked() and not v.svg_choose.isEnabled()
    QTest.mouseClick(v.svg_confirm,left,pos=QPoint(10,v.svg_confirm.height()//2))
    assert v.svg_choose.isEnabled()
    before=(deepcopy(s.project),s.generation,project.read_bytes())
    with patch.object(QFileDialog,"getSaveFileName",return_value=("","")), \
            patch.object(s,"write_figure_svg",side_effect=AssertionError("cancelled chooser must not write")) as write:
        click(v.svg_choose)
        assert not write.called and "已取消" in v.status.text()
    assert (s.project,s.generation,project.read_bytes())==before
    v.reject()

    s.update_experiment(fixture.eids[0],analyte="SYN invalidated data")
    v=open_studio(s)
    point(v.drafts,donor["id"])
    assert not v.width_box.isEnabled()
    run(v,v.preview_btn)
    assert v.paper.source is not None and "历史" in v.status.text()
    assert not v.save_btn.isEnabled() and not v.svg_btn.isEnabled()
    check_detail(v,first,history=True)
    assert old.read_bytes()==old_bytes
    image(v,"historical-only-no-export")
    v.reject()
    if os.getenv("ECL5_13_VIEW_PROOF"):
        target=Path(os.environ["ECL5_13_VIEW_PROOF"])/"figure-view.json"
        with target.open("x",encoding="utf8") as h:
            json.dump(dict(qt=app.platformName(),dpr=dpr,no_default=True,exact_same_snapshot_distinct_entry=True,
                           draft_waits_disk_save=True, exact_saved_draft_reopen=True, cosmetic_preview_no_old_id=True,
                           explicit_other_style_reuse_only=True, explicit_svg_confirm_and_cancel_no_write=True,
                           historical_only_plot=True, untouched_legacy_project=True,
                           chart_only_main_without_service_lock=True,
                           full_source_details_before_preview_and_in_history=True,
                           preview_126mm_source_ratio=aspect, preview_126mm_display_px=painted),
                      h,ensure_ascii=False,indent=2)
finally:
    if s:
        s.release_drafts()
    fixture.doCleanups()
"""
