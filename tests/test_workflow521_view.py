"""Isolated Qt checks for controls beyond the four-row synthetic acceptance run."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "requires optional PySide6")
class RegisterUI(unittest.TestCase):
    def test_pages_filter_and_retry_do_not_mix_identities(self):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1")
        # Keep QApplication, stale dialogs and platform state out of all host tests.
        subprocess.run([sys.executable, "-B", "-c", UI], check=True,
                       cwd=Path(__file__).resolve().parents[1], env=env, timeout=45)


UI = r"""
from PySide6.QtWidgets import QApplication
from electrochem_lab.workstation.workflow521 import MatrixContext, commit
from electrochem_lab.workstation.workflow521_view import MatrixDialog
app = QApplication.instance() or QApplication([])
ctx = MatrixContext("P", "PLAN", "ver-1", "E", "B",
                    [dict(row_id=str(i), planned_code=f"拟{i}") for i in range(52)],
                    [dict(sample_id=j, code="同名", batch_id="B") for j in ("S1", "S2")])

calls = []
def save(p):
    if not calls:
        calls.append("synthetic conflict")
        raise ValueError("合成冲突")
    calls.append(commit(ctx, p))

dlg = MatrixDialog(ctx, save)
dlg.show()
app.processEvents()
dlg.table.cellWidget(0,3).setCurrentIndex(2)
combo = dlg.table.cellWidget(0,5)
combo.setCurrentIndex(combo.findData("S2"))
dlg.next.click()
dlg.table.cellWidget(1,3).setCurrentIndex(4)
dlg.table.cellWidget(1,4).setText("替代52")
dlg.table.cellWidget(1,6).setText("原样破损")
dlg.prev.click()
dlg.pending.click()
assert dlg.table.cellWidget(0,5).currentData() == "S2"
dlg.preview_button.click()
assert dlg.review.rowCount() == 2
dlg.back_button.click()
dlg.next.click()
assert dlg.table.cellWidget(1,4).text() == "替代52"
assert dlg.table.cellWidget(1,6).text() == "原样破损"
dlg.preview_button.click()
dlg.confirm_button.click()
assert dlg.isVisible() and not ctx.history and "合成冲突" in dlg.feedback.text()
dlg.preview_button.click()
dlg.confirm_button.click()
dlg.confirm_button.click()
assert len(calls) == 2 and not dlg.isVisible()
assert [e["row_id"] for e in calls[1].history] == ["0","51"]
assert calls[1].history[0]["sample_id"] == "S2"
assert calls[1].history[1]["reason"] == "原样破损"
assert len(calls[1].samples) == 3
"""


if __name__ == "__main__":
    unittest.main()

