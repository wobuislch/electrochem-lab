"""Isolated 0.5.3.1 matrix regression. All project content is synthetic."""

from copy import deepcopy
from datetime import datetime, timezone
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from electrochem_lab.workstation.matrix_adapter53 import commit_samples, prepare_context
from electrochem_lab.workstation.matrix_adapter53 import validate_matrix
from electrochem_lab.workstation.service53 import Workstation53
from electrochem_lab.workstation import workflow521 as matrix


class FrozenPlanTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.service = Workstation53(state_dir=self.folder / "state")
        self.addCleanup(self.service.release_drafts)
        self.project = self.service.new("SYN / cancelled sample")
        lab = self.service.lab
        self.plan = lab.save("plan", {"name": "SYN plan", "matrix": [
            {"sample_code": "P-1", "status": "已计划"},
            {"sample_code": "P-2", "status": "已取消"},
        ]})
        self.experiment = lab.start(self.plan)
        self.batch = lab.save("batch", {"name": "SYN actual batch", "code": "SYN"})

    @property
    def args(self):
        return self.service, self.experiment, self.batch

    def context(self):
        return prepare_context(*self.args)

    def test_cancelled_row_in_frozen_snapshot_is_never_registerable(self):
        c = self.context()
        rid = c.rows[1]["row_id"]
        lab = self.service.lab
        sid = lab.save("sample", {"name": "SYN existing", "code": "P-99", "batch_id": self.batch})
        lab.save("plan", {"matrix": [{"sample_code": "P-2", "status": "已计划"}]}, self.plan)
        self.assertEqual(self.context().rows[1], c.rows[1])
        self.assertTrue(matrix.is_cancelled(c.rows[1]))
        before = deepcopy(self.project)
        for action in ("new", "replace", "link", "defer"):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, "已取消"):
                matrix.preview(self.context(), [
                    {"row_id": c.rows[0]["row_id"], "action": "new", "code": "P-1"},
                    {"row_id": rid, "action": action, "code": "P-2", "sample_id": sid},
                ])
            self.assertEqual(before, self.project)
        good = matrix.preview(self.context(), [{"row_id": c.rows[0]["row_id"],
                                                "action": "new", "code": "P-1"}])
        # Even a newly sealed proposal retaining the identical context cannot
        # change its target to a cancelled row and reach the transaction.
        invalid = matrix._proposal([dict(good.events[0], row_id=rid, planned_code="P-2")],
                                   good.created, good.source_hash)
        with self.assertRaisesRegex(ValueError, "已取消"):
            commit_samples(*self.args, invalid)
        self.assertEqual(before, self.project)
        committed = commit_samples(*self.args, good)
        self.assertEqual(set(matrix.current(committed)), {c.rows[0]["row_id"]})
        self.assertFalse(any(s["code"] == "P-2" for s in committed.samples))

    def test_observed_confirmation_is_not_preview_and_legacy_remains_readable(self):
        class HistoricalClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2020, 1, 1, tzinfo=timezone.utc)

        c = self.context()
        with patch.object(matrix, "datetime", HistoricalClock):
            p = matrix.preview(c, [{"row_id": c.rows[0]["row_id"], "action": "defer"}])
        self.assertNotIn("confirmed_at", p.events[0])
        self.assertFalse(self.context().history)
        done = commit_samples(*self.args, p)
        e = done.history[0]
        self.assertEqual(e["at"], p.events[0]["at"])
        self.assertGreater(datetime.fromisoformat(e["confirmed_at"]),
                           datetime.fromisoformat(e["at"]))
        self.assertEqual(e["confirmed_at"], self.project["history"][-1]["at"])
        self.assertEqual(e["confirmed_at"][-6:], "+00:00")
        first = deepcopy(e)
        makeup = matrix.preview(done, [{"row_id": c.rows[0]["row_id"],
                                       "action": "new", "code": "P-1"}])
        done2 = commit_samples(*self.args, makeup)
        self.assertEqual(done2.history[0], first)
        self.assertEqual(done2.history[1]["previous_id"], first["event_id"])
        with self.assertRaises(ValueError):
            commit_samples(*self.args, makeup)
        self.service.save(self.folder / "确认后.ecl53")
        self.service.open(self.folder / "确认后.ecl53")
        self.assertEqual(self.context().history, done2.history)
        old = deepcopy(self.service.project)
        for row in old["extra53"]["matrix"]["history"]:
            row.pop("confirmed_at")
        validate_matrix(old)
        missing_zone = deepcopy(self.service.project)
        missing_zone["extra53"]["matrix"]["history"][0]["confirmed_at"] = "2020-01-01"
        with self.assertRaisesRegex(ValueError, "时区"):
            validate_matrix(missing_zone)
        bad = deepcopy(self.service.project)
        bad["extra53"]["matrix"]["history"][0]["confirmed_at"] = "2019-01-01T00:00:00+00:00"
        with self.assertRaisesRegex(ValueError, "早于预览"):
            validate_matrix(bad)

    def test_preexisting_cancelled_row_registration_is_not_erased(self):
        c = self.context()
        p = matrix.preview(c, [{"row_id": c.rows[0]["row_id"],
                               "action": "new", "code": "HISTORICAL"}])
        commit_samples(*self.args, p)
        old = deepcopy(self.project)
        legacy = old["extra53"]["matrix"]["history"][0]
        legacy.update(row_id=c.rows[1]["row_id"], planned_code="P-2")
        # A pre-5.3.1 user could already have committed against a cancelled
        # row. Keep the documented mistake read-only; do not silently delete
        # the sample, rewrite the frozen plan, or invent its confirmation time.
        old_time = legacy.pop("confirmed_at")
        validate_matrix(old)
        legacy["confirmed_at"] = old_time
        with self.assertRaisesRegex(ValueError, "已取消"):
            validate_matrix(old)

    def test_rename_does_not_rewrite_history_or_reassign_old_code(self):
        lab = self.service.lab
        c = self.context()
        sid = lab.save("sample", {"name": "SYN original", "code": "S-OLD", "batch_id": self.batch})
        c = self.context()
        p = matrix.preview(c, [{"row_id": c.rows[0]["row_id"], "action": "replace",
                               "sample_id": sid, "reason": "SYN damaged planned sample"}])
        committed = commit_samples(*self.args, p)
        before = deepcopy(committed.history[0])
        lab.save("sample", {"code": "S-NOW"}, sid)
        other = lab.save("sample", {"name": "SYN another", "code": "S-OLD", "batch_id": self.batch})
        self.service.save(self.folder / "改号后.ecl53")
        self.service.open(self.folder / "改号后.ecl53")
        c = self.context()
        self.assertEqual(c.history[0], before)
        indexed = {s["sample_id"]: s["code"] for s in c.samples}
        self.assertEqual(indexed[sid], "S-NOW")
        self.assertEqual(indexed[other], "S-OLD")
        self.assertEqual(matrix.current(c)[c.rows[0]["row_id"]]["sample_id"], sid)


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "requires optional PySide6")
class Matrix531UI(unittest.TestCase):
    def test_cancelled_prefill_and_history_identity_in_actual_qt_controls(self):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1")
        subprocess.run([sys.executable, "-B", "-c", QT_TEST], cwd=root, env=env, check=True, timeout=35)


QT_TEST = r"""
from dataclasses import replace
from PySide6 import QtTest, QtWidgets as W, QtCore as C
from electrochem_lab.workstation.workflow521 import MatrixContext, commit
from electrochem_lab.workstation.workflow521_view import MatrixDialog

app = W.QApplication.instance() or W.QApplication([])
ctx = MatrixContext("P", "V", "H", "E", "B", rows=[
    {"row_id": "1", "planned_code": "A", "status": "已计划"},
    {"row_id": "2", "planned_code": "B", "status": "已取消"},
], samples=[])
stored = []
dialog = MatrixDialog(ctx, lambda p: stored.append(commit(ctx, p)))
dialog.show()
app.processEvents()
assert "已取消" in dialog.table.item(1, 2).text()
assert dialog.table.cellWidget(1, 3) is None
QtTest.QTest.mouseClick(dialog.fill_button, C.Qt.MouseButton.LeftButton)
assert dialog.table.cellWidget(0, 3).currentData() == "new"
assert not stored
QtTest.QTest.mouseClick(dialog.preview_button, C.Qt.MouseButton.LeftButton)
assert dialog.review.rowCount() == 1
assert dialog.review.item(0, 0).text() == "A"
assert "已取消 1 行不在本次登记内" in dialog.feedback.text()
QtTest.QTest.mouseClick(dialog.confirm_button, C.Qt.MouseButton.LeftButton)
assert len(stored) == 1
done = stored[0]
assert {s["code"] for s in done.samples} == {"A"}
sid = done.samples[0]["sample_id"]
renamed = replace(done, samples=[
    {"sample_id": sid, "code": "A-CORRECTED", "batch_id": "B"},
    {"sample_id": "DIFFERENT-ID", "code": "A", "batch_id": "B"},
])
dialog = MatrixDialog(renamed, lambda p: None)
dialog.show()
app.processEvents()
state = dialog.table.item(0, 2)
assert "登记时：A" in state.text()
assert "当前：A-CORRECTED" in state.text()
assert sid[-8:] in state.text()
assert f"样品 ID：{sid}" in state.toolTip()
assert "DIFFERENT-ID" not in state.toolTip()
dialog.pending.setChecked(True)
assert dialog.table.rowCount() == 0
assert not dialog.fill_button.isEnabled()
"""
