from copy import deepcopy
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from electrochem_lab.workstation.actual_conditions531 import build_evidence, validate_evidence
from electrochem_lab.workstation.service531 import Workstation531
from electrochem_lab.workstation.service53 import Workstation53


def fixture(service):
    service.new("SYN 实际条件")
    plan = service.lab.save("plan", dict(name="合成计划", method="i-t，pH 7.4",
                                        conditions="25 °C",
                                        parameters=[dict(name="温度", value=25, unit="°C")]))
    return plan, service.lab.start(plan, dict(name="合成执行"))


class TestActual531(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.svc = Workstation531(self.folder/"531")
        self.addCleanup(self.svc.release_drafts)
        self.plan, self.record = fixture(self.svc)

    def register(self, mode, values=None, **kw):
        return self.svc.confirm_conditions(
            self.record, mode=mode, values=values,
            actor=kw.get("actor", "SYN-操作者"), reason=kw.get("reason", "合成配套实验记录 001"))

    def test_plan_draft_and_manual_legacy_text_are_not_evidence(self):
        self.assertEqual(self.svc.lab.get("record", self.record)["conditions"], "25 °C")
        self.svc.lab.save("record", {"conditions":"26 °C", "change_reason":"合成偏离"}, self.record)
        self.assertEqual(self.svc.project["extra531"]["facts"], {})
        self.assertIsNone(validate_evidence(None))
        self.svc.save(self.folder/"保存后核对.ecl531")
        self.svc.open(self.folder/"保存后核对.ecl531")
        self.assertEqual(self.svc.project["extra531"]["facts"], {})
        self.assertEqual(self.svc.lab.get("record", self.record)["conditions"], "26 °C")

    def test_as_planned_binds_start_plan_not_current_plan(self):
        self.svc.lab.save("plan", {"conditions":"91 °C","method":"不应随计划改稿变更"}, self.plan)
        with self.assertRaisesRegex(ValueError, "不接收"):
            self.register("as_planned", {"conditions": "91 °C"})
        result = self.register("as_planned")
        self.assertEqual(result["plan_id"], self.plan)
        self.assertEqual(result["values"]["conditions"], "25 °C")
        self.assertEqual(result["values"]["protocol"], "i-t，pH 7.4")
        self.assertEqual(result["values"]["parameters"], [{"name":"温度","value":"25","unit":"°C"}])
        self.assertTrue(result["confirmed_utc"].endswith("+00:00"))
        for field, value in (("plan_fingerprint", "a"*64), ("record_id", "另一次"), ("plan_id", "其他计划")):
            tampered = dict(result, **{field: value})
            with self.assertRaises(ValueError):
                validate_evidence(tampered, self.svc.lab.get("record", self.record))

    def test_as_planned_cannot_hide_conflicting_written_conditions_or_method(self):
        for fields, label in (
            ({"protocol": "i-t，pH 4.5"}, "原执行方法"),
            ({"conditions": "26 °C"}, "原执行条件"),
            ({"parameters": [{"name": "温度", "value": 26, "unit": "°C"}]}, "原执行参数"),
        ):
            with self.subTest(fields=fields):
                eid = self.svc.lab.start(self.plan, fields)
                with self.assertRaisesRegex(ValueError, label):
                    build_evidence(self.svc.project, eid, "as_planned", None, actor="SYN", reason="原记录")
                item = build_evidence(self.svc.project, eid, "actual", {
                    "conditions": "26 °C", "protocol": "i-t，pH 4.5",
                    "parameters": [{"name": "温度", "value": 26, "unit": "°C"}],
                }, actor="SYN", reason="明确核对纸质记录")
                self.assertEqual(item["values"]["protocol"], "i-t，pH 4.5")
        # An older attestation does not render the entire engineering file
        # unreadable after a manual edit to the unconfirmed prose.
        evidence = self.register("as_planned")
        self.svc.lab.save("record", {"protocol": "i-t，pH 4.5"}, self.record)
        self.assertIs(evidence, validate_evidence(evidence, self.svc.lab.get("record", self.record)))

    def test_actual_deviation_and_partial_do_not_change_plan_or_legacy(self):
        partial = self.register("partial", {"conditions": "26 °C"})
        with self.assertRaisesRegex(ValueError, "计划参数"):
            self.register("actual", {"conditions": "26 °C"})
        old = self.svc.lab.get("record", self.record)
        result = self.register("actual", {"conditions": "26 °C",
                      "parameters":[dict(name="温度",value=26,unit="°C")],
                      "protocol":"i-t，pH 4.5"})
        self.assertEqual(old, self.svc.lab.get("record", self.record))
        self.assertEqual(result["values"]["protocol"], "i-t，pH 4.5")
        self.assertEqual(self.svc.project["history"][-1]["previous_evidence"], partial)
        file = self.folder/"实际偏离.ecl531"
        self.svc.save(file)
        self.svc.open(file)
        self.assertEqual(self.svc.project["extra531"]["facts"][self.record], result)

    def test_unknown_and_placeholder_pair_never_promoted(self):
        for values in (
            {}, {"protocol":"i-t"}, {"conditions":"未知", "parameters":[dict(name="温度", value="待核")]},
            {"conditions":"25 °C，pH 未记录"}, {"conditions":"实际 25 °C", "parameters":[dict(name="pH", value="TBD")]},
            {"parameters":[dict(name="响应", value=True)]},
            {"parameters":[dict(name="响应", value=float("nan"))]},
            {"parameters":[dict(name="温度", value="25"), dict(name="温度", value="26")]},
            {"conditions": "25 °C", "record_id": self.record},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.register("partial", values)
        self.assertEqual(self.svc.project["extra531"]["facts"], {})
        other = self.svc.lab.save("plan", dict(name="占位",conditions="未知",parameters=[dict(name="温度",value="待核")]))
        second = self.svc.lab.start(other)
        with self.assertRaises(ValueError):
            build_evidence(self.svc.project, second, "as_planned", None, actor="SYN", reason="合成记录")

    def test_nonplan_actual_zero_and_scientific_spellings_are_valid(self):
        second = self.svc.lab.save("record", {"name":"独立实验"})
        with self.assertRaisesRegex(ValueError, "没有冻结计划"):
            build_evidence(self.svc.project, second, "as_planned", None, actor="SYN", reason="记 1")
        evidence = build_evidence(self.svc.project, second, "actual", {"parameters":[
            dict(name="Na", value=0, unit="mM"), dict(name="响应", value="2e-3", unit="nA"),
            dict(name="t", value="3", unit="s"), dict(name="T", value="25", unit="°C"),
        ]}, actor="SYN", reason="合成仪器记录 2")
        self.assertEqual(evidence["values"]["parameters"][0]["value"], "0")
        self.assertEqual(evidence["plan_id"], "")
        self.assertEqual(evidence["plan_fingerprint"], "")

    def test_corrupted_shapes_and_missing_actor_or_reason_are_rejected(self):
        for kw in ({"actor": ""}, {"actor": "待确认"}, {"reason": ""}):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.register("as_planned", **kw)
        snapshot = self.register("as_planned")
        edits = [("schema", True), ("mode", "未确认"), ("confirmed_utc", "2026-12-15T00:00:00+08:00"),
                 ("confirmed_utc", "other"), ("evidence_id", "f"*31+"1 "), ("values", {})]
        for k, val in edits:
            with self.subTest(k=k), self.assertRaises(ValueError):
                validate_evidence(dict(snapshot, **{k:val}))
        shot = deepcopy(snapshot)
        shot["values"]["conditions"] = "26 °C"
        self.assertIs(shot, validate_evidence(shot))  # shape check only for history without record
        with self.assertRaises(ValueError):
            validate_evidence(shot, self.svc.lab.get("record", self.record))

    def test_control_chars_rejected_but_multiline_prose_preserved(self):
        for bogus in ("SYN\x00", "SYN\n换行", "SYN\u202e", "SYN\u200b"):
            with self.subTest(actor=repr(bogus)), self.assertRaisesRegex(ValueError, "控制字符"):
                self.register("as_planned", actor=bogus)
        for values in ({"conditions":"26 °C\x00", "protocol":"i-t"},
                       {"conditions":"26 °C", "parameters":[dict(name="温度",value="2\u200b6",unit="°C")]}):
            with self.assertRaisesRegex(ValueError, "控制字符"):
                self.register("partial", values)
        with self.assertRaisesRegex(ValueError, "控制字符"):
            self.register("as_planned", reason="合成记录\x07")
        with self.assertRaisesRegex(ValueError, "明确填写"):
            self.register("as_planned", reason="待核")
        result = self.register("partial", {"conditions":"26 °C\n缓冲液：原配方"},
                              reason="合成记录 1\n\t核对项")
        self.assertEqual(result["values"]["conditions"], "26 °C\n缓冲液：原配方")
        self.assertEqual(result["reason"],"合成记录 1\n\t核对项")

    def test_explicit_old_copy_keeps_all_conditions_unconfirmed(self):
        source = Workstation53(self.folder/"53")
        self.addCleanup(source.release_drafts)
        _, record = fixture(source)
        source.lab.save("record", {"conditions":"26 °C", "change_reason":"合成偏离"}, record)
        old = self.folder/"旧版 合成工程.ecl53"
        source.save(old)
        original = old.read_bytes()
        self.svc.open_legacy_copy(old)
        self.assertEqual(old.read_bytes(), original)
        self.assertEqual(self.svc.lab.get("record", record)["conditions"], "26 °C")
        self.assertEqual(self.svc.project["extra531"]["facts"], {})

    @unittest.skipUnless(importlib.util.find_spec("PySide6"), "requires optional PySide6")
    def test_qt_confirmation_controls_and_stale_dialog(self):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1")
        subprocess.run([sys.executable, "-B", "-c", UI, str(self.folder/"qt")], check=True,
                       cwd=Path(__file__).resolve().parents[1], env=env, timeout=45)


UI = r"""
from pathlib import Path
import sys
from PySide6 import QtWidgets as W
from electrochem_lab.workstation.actual_conditions_view531 import ConditionDialog
from electrochem_lab.workstation.service531 import Workstation531
app = W.QApplication([])
service = Workstation531(Path(sys.argv[1]))
service.new("SYN")
plan = service.lab.save("plan", {"name":"计划", "conditions":"25 °C", "method":"i-t"})
eid = service.lab.start(plan)
bits = service.project["extra531"]["facts"]
def dialog():
    d = ConditionDialog(service, eid)
    d.show()
    app.processEvents()
    return d
d = dialog()
assert d.free.toPlainText() == "" and d.protocol.text() == ""
assert not d.commit.isEnabled() and not bits
d.mode.setCurrentIndex(d.mode.findData("as_planned"))
assert d.tabs.currentIndex() == 1
d.actor.setText("SYN")
d.reason.setText("合成台账 1")
assert not d.commit.isEnabled()
d.attest.setChecked(True)
assert d.commit.isEnabled() and not bits
d.reject()  # cancellation with all controls filled
assert not bits

d = dialog()
d.mode.setCurrentIndex(d.mode.findData("actual"))
assert d.tabs.currentIndex() == 2
d.actor.setText("SYN")
d.reason.setText("合成台账 2")
d.free.setPlainText("未知")
d.attest.setChecked(True)
d.commit.click()
app.processEvents()
assert not bits and d.isVisible() and "不是明确事实" in d.feedback.text()
d.free.setPlainText("26 °C")
d.protocol.setText("i-t")
assert not d.commit.isEnabled()
d.attest.setChecked(True)
d.commit.click()
app.processEvents()
assert bits[eid]["values"]["conditions"] == "26 °C" and not d.isVisible()

d = dialog()
d.mode.setCurrentIndex(d.mode.findData("as_planned"))
d.actor.setText("SYN")
d.reason.setText("合成台账 3")
d.attest.setChecked(True)
new = service.confirm_conditions(eid, mode="partial", values={"conditions":"27 °C"},
                                 actor="SYN", reason="模拟另一动作")
d.commit.click()
app.processEvents()
assert bits[eid] == new and d.isVisible() and "已变化" in d.feedback.text()
d.reject()
# Explicit all-plan action succeeds independently from the legacy text.
d = dialog()
d.mode.setCurrentIndex(d.mode.findData("as_planned"))
d.actor.setText("SYN"); d.reason.setText("合成台账 4"); d.attest.setChecked(True)
d.commit.click()
assert d.result() == W.QDialog.DialogCode.Accepted
assert bits[eid]["values"]["conditions"] == "25 °C"
service.lab.save("record", {"protocol": "i-t，pH 4.5"}, eid)
d = dialog()
d.mode.setCurrentIndex(d.mode.findData("as_planned"))
d.actor.setText("SYN"); d.reason.setText("合成台账 5"); d.attest.setChecked(True)
assert not d.commit.isEnabled() and "原执行方法" in d.feedback.text()
d.reject()
service.release_drafts()
"""
