"""Exercise the exact durable-receipt selector and file chooser boundary on Qt."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("PySide6") and find_spec("matplotlib"), "Qt and plotting required")
class ComparisonCsvCheckView5121Tests(unittest.TestCase):
    def test_csv_check_exact_receipt_privacy_and_stale_selection(self):
        repo = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix="ecl5121-qt-") as temp:
            config = Path(temp) / "screen.json"
            config.write_text(json.dumps({"screens": [dict(name="SYN", x=0, y=0, width=1920,
                height=1080, logicalDpi=96, devicePixelRatio=1)]}), encoding="utf-8")
            roots = [str(repo), str(repo/"tests"), os.environ.get("PYTHONPATH","")]
            env = dict(os.environ, PYTHONUTF8="1", QT_SCALE_FACTOR="1.75",
                       PYTHONPATH=os.pathsep.join(filter(None, roots)),
                       QT_QPA_PLATFORM="offscreen:configfile=screen.json")
            p = subprocess.run([sys.executable, "-B", "-c", _SCENARIO], cwd=temp, env=env,
                               capture_output=True, encoding="utf-8", errors="replace", timeout=75)
            self.assertEqual(p.returncode, 0, p.stdout + "\n" + p.stderr)


_SCENARIO = r"""
from copy import deepcopy
from hashlib import sha256
from math import isclose
from pathlib import Path
from unittest.mock import patch
import json, os, time, traceback
from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog
from test_comparison_export_receipt512 import ComparisonExportReceipt512Tests
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.comparison_export_receipt_view512 import ComparisonCsvReceiptList512
from electrochem_lab.workstation.shell5_12 import CompareDialog512

QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
app = QApplication([])
app.setQuitOnLastWindowClosed(False)
font = Path(os.environ.get("SystemRoot","C:/Windows"))/"Fonts/msyh.ttc"
if font.is_file():
    assert QFontDatabase.addApplicationFont(str(font))>=0
    app.setFont(QFont("Microsoft YaHei UI",9))
assert isclose(app.primaryScreen().devicePixelRatio(),1.75,abs_tol=.001)
left = Qt.MouseButton.LeftButton

def click(btn):
    assert btn.isVisible() and btn.isEnabled(),btn.objectName()
    QTest.mouseClick(btn,left,pos=btn.rect().center())
    app.processEvents()

def wait(q):
    deadline=time.monotonic()+6
    while q._check_job is not None and time.monotonic()<deadline:
        QTest.qWait(15)
    assert q._check_job is None

def choose(q, identifier, *, keyboard=False):
    item=next(q.rows.item(i) for i in range(q.rows.count())
              if q.rows.item(i).data(Qt.ItemDataRole.UserRole)["id"]==identifier)
    if keyboard:
        q.rows.setCurrentItem(item)
        q.rows.setFocus()
        QTest.keyClick(q.rows,Qt.Key.Key_Return)
    else:
        q.rows.scrollToItem(item)
        app.processEvents()
        QTest.mouseClick(q.rows.viewport(),left,pos=q.rows.visualItemRect(item).center())
    app.processEvents()
    assert q.rows.currentItem().data(Qt.ItemDataRole.UserRole)["id"]==identifier

def outcome(q, filename, *, wait_after=True):
    with patch.object(QFileDialog,"getOpenFileName",return_value=(str(filename),"CSV 文件 (*.csv)")):
        click(q.check_btn)
    if wait_after:
        wait(q)
    if filename:
        text = q.details.toPlainText()+q.check_status.text()+q.check_status.toolTip()
        assert str(filename) not in text and Path(filename).name not in text
    return q.check_status.text()

def modal(w, callback):
    timer=QTimer()
    timer.setInterval(23)
    seen=[]
    errors=[]
    def on_open():
        q=app.activeModalWidget()
        if not isinstance(q,ComparisonCsvReceiptList512):
            return
        timer.stop()
        try:
            seen.append(True)
            callback(q)
        except BaseException:
            errors.append(traceback.format_exc())
            q.reject()
    timer.timeout.connect(on_open)
    timer.start()
    try:
        click(w.csv_receipt_list)
    finally:
        timer.stop()
    assert seen and not errors,errors

def photo(q, name):
    key=os.environ.get("ECL5_12_1_VIEW_QA")
    if key:
        target=Path(key)/f"{name}.png"
        assert not target.exists() and q.grab().save(str(target))

fixture=ComparisonExportReceipt512Tests()
try:
    fixture.setUp()
    s=fixture.s
    root=fixture.root
    entries=fixture.entry
    assert fixture.s.research_comparisons()[0]["snapshot"]==fixture.s.research_comparisons()[1]["snapshot"]
    a,b,c=(root/("合成机内另存_不能显示到故事或路径栏_"+n+".csv") for n in ("甲"*35,"乙"*35,"丙"*35))
    put=lambda entry,p:s.write_csv_receipt(s.prepare_csv_receipt(entry,fixture.snap["digest"]),p)["receipt"]
    first=put(entries[0],a)
    other=put(entries[1],b)
    saved=root/"SYN 确认后保存.ecl5_12"
    s.save(saved)
    pending=put(entries[0],c)
    changed=root/"SYN 同尺寸差一字节.csv"
    raw=a.read_bytes()
    changed.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
    moved=root/("SYN_改名后保留原样_"+"壹"*46+".csv")
    a.rename(moved)
    before=(deepcopy(s.project),s.generation,s.dirty,saved.read_bytes())
    files={p.name:sha256(p.read_bytes()).hexdigest() for p in (b,c,changed,moved,saved)}
    w=CompareDialog512(CompareSource(s),history=s.research_comparisons(),save=s.save_comparison)
    w.resize(1031,548)
    w.show()
    idx=next(i for i,r in enumerate(w._records) if r["entry_id"]==entries[0])
    w.history.setCurrentIndex(w.history.findData(idx))
    w.tabs.setCurrentWidget(w.csv_receipt_list.parentWidget())
    app.processEvents()
    assert w._entry()==entries[0] and not w.export_btn.isEnabled() and not w.csv_receipt_export.isEnabled()

    def check_main(q):
        assert q.rows.count()==2 and not q.check_btn.isEnabled()
        choose(q,pending["id"])
        assert not q.check_btn.isEnabled() and "尚未随工程保存" in q.check_status.text()
        # Set focused current row and activate by Enter, not click. Merely
        # changing current row never arms the operation.
        q.rows.setCurrentRow(1)
        assert not q.check_btn.isEnabled()
        choose(q,first["id"],keyboard=True)
        assert q.check_btn.isEnabled()
        for button in (q.check_btn,q.close_btn):
            pos=button.mapTo(q,QPoint())
            assert pos.x()+button.width()<=q.width() and pos.y()+button.height()<=q.height()
        with patch.object(s,"verify_saved_csv_file",wraps=s.verify_saved_csv_file) as read:
            assert "已取消选择" in outcome(q,"") and not read.called
            assert "与登记的导出字节一致" in outcome(q,moved)
            assert first["id"]==read.call_args.args[1] and entries[0]==read.call_args.args[0]
        assert first["sha256"] in q.details.toPlainText() and "不表示科研有效" in q.check_status.text()
        photo(q,"exact-match-no-file-location")
        assert "与登记的导出字节不一致" in outcome(q,changed)
        assert "字节数相同，但 SHA-256 不同" in q.check_status.text()
        photo(q,"same-size-different-bytes")
        assert "与登记的导出字节不一致" in outcome(q,b)  # another entry, same snapshot
        assert "无法核对" in outcome(q,a)  # old pathname no longer exists
        assert "所选文件 SHA-256" not in q.details.toPlainText()

        def delayed(eid,rid,target,*,cancelled):
            limit=time.monotonic()+4
            while not cancelled() and time.monotonic()<limit:
                time.sleep(.012)
            assert cancelled()
            # A successful late reply must not draw after UI cancellation.
            return dict(status="match",receipt_id=rid,actual_size=len(raw),actual_sha256=first["sha256"])
        with patch.object(s,"verify_saved_csv_file",side_effect=delayed):
            outcome(q,moved,wait_after=False)
            click(q.cancel_check_btn)
            wait(q)
            assert "已取消核对" in q.check_status.text()
            assert "所选文件 SHA-256" not in q.details.toPlainText()
        choose(q,pending["id"])
        assert not q.check_btn.isEnabled() and "所选文件 SHA-256" not in q.details.toPlainText()
        click(q.close_btn)
    modal(w,check_main)
    assert before==(s.project,s.generation,s.dirty,saved.read_bytes())
    assert files=={p.name:sha256(p.read_bytes()).hexdigest() for p in (b,c,changed,moved,saved)}
    assert set(root.glob("*.csv"))=={b,c,changed,moved}

    def leave_in_picker(q):
        choose(q,first["id"])
        def closed(*args,**kwargs):
            q.reject()  # Continuation returning to a closed state cannot start I/O.
            return str(moved),"CSV 文件 (*.csv)"
        with patch.object(QFileDialog,"getOpenFileName",side_effect=closed), \
                patch.object(s,"verify_saved_csv_file",wraps=s.verify_saved_csv_file) as read:
            click(q.check_btn)
            assert not read.called and q._check_job is None
    modal(w,leave_in_picker)

    def change_in_picker(q):
        choose(q,first["id"])
        def reopen(*args,**kwargs):
            old=s.project["id"]
            s.open(saved)
            assert s.project["id"]==old  # same project and receipt ID, different loaded session.
            return str(moved),"CSV 文件 (*.csv)"
        with patch.object(QFileDialog,"getOpenFileName",side_effect=reopen), \
                patch.object(s,"verify_saved_csv_file",wraps=s.verify_saved_csv_file) as read:
            click(q.check_btn)
            assert not read.called and q._check_job is None
        assert "已变化" in q.check_status.text() and not q.check_btn.isEnabled()
        assert "与登记的导出字节一致" not in q.check_status.text()
        click(q.close_btn)
    modal(w,change_in_picker)
    assert not w.export_btn.isEnabled() and not w.csv_receipt_export.isEnabled()
    w.reject()
    if os.environ.get("ECL5_12_1_VIEW_QA"):
        path=Path(os.environ["ECL5_12_1_VIEW_QA"])/"receipt-check-view.json"
        with path.open("x",encoding="utf8") as h:
            json.dump(dict(qt=app.platformName(),dpr=app.primaryScreen().devicePixelRatio(),
                      default_unarmed=True,durable_exact_keyboard=True,match_rename=True,
                      same_size_mismatch=True,wrong_entry=True,pending_disabled=True,
                      late_worker_cancellation=True,in_picker_same_project_switch_no_read=True,
                      in_picker_closed_scope_no_read=True,
                      no_selected_file_details=True,inherited_export_unchanged=True,
                      protected_files_and_generation_unchanged_during_check=True,
                      injected_chooser_paths=True),h,ensure_ascii=False,indent=2)
finally:
    fixture.doCleanups()
"""
