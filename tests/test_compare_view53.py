"""A real offscreen Qt dialog in a separate process, using synthetic records."""
from importlib.util import find_spec
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(find_spec("PySide6") and find_spec("matplotlib"), "Qt + plotting required")
class ComparisonViews(unittest.TestCase):
    def test_controls_and_fail_closed_states(self):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1")
        subprocess.run([sys.executable, "-B", "-c", _SCENARIOS],
                       cwd=Path(__file__).resolve().parents[1], env=env, timeout=75, check=True)


_SCENARIOS = r"""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
sys.path.insert(0, "tests")
from test_compare53 import SyntheticService
from PySide6.QtWidgets import QApplication, QMessageBox, QFileDialog
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from electrochem_lab.workstation.compare_view53 import CompareDialog

app = QApplication.instance() or QApplication([])
left = Qt.MouseButton.LeftButton
def run(service, save=lambda *args:None):
    dialog = CompareDialog(service, save=save)
    dialog.resize(1120,670)
    dialog.show()
    app.processEvents()
    assert dialog.a.currentData() is None and dialog.b.currentData() is None
    dialog.a.setCurrentIndex(1)
    dialog.b.setCurrentIndex(1)
    assert not dialog.build_btn.isEnabled()
    dialog.b.setCurrentIndex(2)
    dialog.target.setText("2")
    QTest.mouseClick(dialog.build_btn, left)
    app.processEvents()
    return dialog

s = SyntheticService()
s.records[1]["sources"][1].update(filename="SYN02.csv", deviation="合成偏差", replacement_reason="合成替换")
saved = []
w = run(s, lambda snap, notes:saved.append((snap,notes)))
assert w.summary.item(3,4).text() == "+0.5"
assert w.points.rowCount()==8 and w.export_btn.isEnabled()
# Click B, x=2 µM in rendered point coordinates; do not call the detail handler directly.
x,y,*_ = next(hit for hit in w.plot.hits if hit[2:]==(1,1))
pix = w.plot.pixmap()
pos = QPoint(round((w.plot.width()-pix.width())/2+x*pix.width()/w.plot.image.width()),
             round((w.plot.height()-pix.height())/2+y*pix.height()/w.plot.image.height()))
QTest.mouseClick(w.plot, left, pos=pos)
app.processEvents()
assert w.tabs.currentIndex()==1 and w.points.currentRow()==5
assert all(k in w.detail.toPlainText() for k in ["ACQ-B2", "SYN02.csv", "合成偏差", "合成替换"])
w.points.setCurrentCell(1,0)
assert "ACQ-A2" in w.detail.toPlainText() and "ACQ-B2" not in w.detail.toPlainText()
w.tabs.setCurrentIndex(2)
w.notes["observation"].setPlainText("B 高 0.5")
with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
    w.a.setCurrentIndex(2)
    assert w.a.currentIndex() == 1 and w.snapshot and w.save_btn.isEnabled()
    w.target.setText("3")
    assert w.target.text()=="2" and w._dirty
w.save_btn.click()
w.notes["observation"].setPlainText("B 高 0.5 µA")
w.save_btn.click()
assert len(saved)==2 and saved[0][1]["observation"]=="B 高 0.5"
assert w.history.itemText(1) != w.history.itemText(2)
with TemporaryDirectory() as folder:
    target = str(Path(folder) / "合成比较.csv")
    with patch.object(QFileDialog, "getSaveFileName", return_value=(target,"CSV (*.csv)")):
        w.export_btn.click()
        assert Path(target).exists()
s.records[0]["sources"][1]["sample_id"]="not original"
w.history.setCurrentIndex(2)
assert w.notes["observation"].isReadOnly() and not w.export_btn.isEnabled()
assert w.notes["observation"].toPlainText()=="B 高 0.5"
w.points.setCurrentCell(1,0)
assert "SP-A2" in w.detail.toPlainText() and "not original" not in w.detail.toPlainText()
w.history.setCurrentIndex(0)
assert w.snapshot is None and w.summary.rowCount()==0 and not w.export_btn.isEnabled()
w.close()

s = SyntheticService()
s.records[1]["sources"][1]["conditions"] = "28 °C"
w = run(s)
assert w.rationale.isVisible() and not w.export_btn.isEnabled() and not w.plot.hits
assert "28 °C" in w.info.toPlainText()
w.rationale.setText("计划比较不同温度下的两批数据")
s.records[1]["sources"][1]["conditions"] = "29 °C"
w.build_btn.click()
assert not w.export_btn.isEnabled() and not w.rationale.text() and "29 °C" in w.info.toPlainText()
w.rationale.setText("已确认：不同温度是设计因素")
w.build_btn.click()
assert w.export_btn.isEnabled()
s.records[1]["current"]=False
w.save_btn.click()
assert not w.save_btn.isEnabled() and not w.export_btn.isEnabled()
w.close()

s = SyntheticService()
s.records[1]["settings"]["window"]=[2,5]
w = run(s)
assert not w.rationale.isVisible() and not w.export_btn.isEnabled()
assert not w.plot.hits and "窗口" in w.info.toPlainText()
assert w.summary.item(0,4).text()=="—"
w.close()

s = SyntheticService()
w = run(s)
w.target.setText("nan")
assert w.snapshot is None and w.points.rowCount()==0
w.build_btn.click()
assert not w.save_btn.isEnabled() and not w.export_btn.isEnabled()
assert not w.plot.hits and w.summary.rowCount()==0
w.close()
"""


if __name__ == "__main__":
    unittest.main()
