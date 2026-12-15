"""Synthetic comparison presentation checks. No host settings or real projects."""
from copy import deepcopy
import csv
from hashlib import sha256
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from electrochem_lab.workstation.compare53 import build_comparison, list_candidates
from electrochem_lab.workstation.compare_output53 import export_comparison, source_facts
from test_compare53 import SyntheticService


def strict_service():
    service = SyntheticService()
    service.comparison_policy = 2
    for rec in service.records:
        for src in rec["sources"]:
            src.update(
                run_evidence_frozen=True,
                run_evidence_sha256=sha256(("SYN-RUN-" + src["dataset_id"]).encode()).hexdigest(),
                conditions="26 °C",
                planned_conditions="25 °C · 仅预填",
                condition_status="actual",
                condition_evidence={
                    "schema": 1, "evidence_id": evidence_id(src["dataset_id"]),
                    "record_id": src["experiment_id"], "mode": "actual",
                    "values": {"conditions": "26 °C", "protocol": "SYN i-t / pH 4.5", "parameters": [
                        {"name": "温度", "value": "26", "unit": "°C"}]},
                    "actor": "SYN recorder", "reason": "合成记录：读取仪器日志",
                    "confirmed_utc": "2026-12-15T00:00:00.000000+00:00",
                    "plan_id": "", "plan_fingerprint": "",
                },
                actual_protocol="SYN i-t / pH 4.5",
                method_evidence={"id": "SYN-METHOD", "version": 2, "status": "confirmed"},
                batch_status="已完成", record_status="已完成",
                acquisition_status="已确认", repeat_kind="技术重复",
            )
    return service


def evidence_id(key):
    return sha256(("SYN-EVID-" + key).encode()).hexdigest()[:32]


def deliberate_ph_change(service):
    for src in service.records[1]["sources"]:
        src["actual_protocol"] = src["condition_evidence"]["values"]["protocol"] = "SYN i-t / pH 7.4"


def build(svc, reason=""):
    return build_comparison(svc, [r["id"] for r in list_candidates(svc)],
                            target_x=2, confirmation=reason)


class EvidencePresentation(unittest.TestCase):
    def test_unverified_or_foreign_record_does_not_become_actual(self):
        good = strict_service().records[0]["sources"][0]
        self.assertEqual(source_facts(good)["actual"], "26 °C")
        for change in ("condition_status", "record_id", "run_evidence_frozen"):
            bad = deepcopy(good)
            if change == "record_id":
                bad["condition_evidence"][change] = "ANOTHER-EXPERIMENT"
            else:
                bad[change] = "pending"
            self.assertEqual(source_facts(bad)["actual"], "")
            self.assertEqual(source_facts(bad)["confirmed_utc"], "")
        self.assertEqual(source_facts(dict(conditions="25 °C"))["actual"], "")
        bad_method = dict(good, actual_protocol="SYN i-t / pH 7.4")
        self.assertEqual(source_facts(bad_method)["actual_protocol"], "")

    def test_method_contrast_export_preserves_evidence_and_raw_types(self):
        service = strict_service()
        deliberate_ph_change(service)
        absent = build(service)
        self.assertEqual(absent["eligibility"], "draft")
        reason = "有意比较 pH 4.5 和 pH 7.4，使用各自实际记录"
        good = build(service, reason)
        self.assertEqual(good["eligibility"], "publishable", good["blockers"])
        with TemporaryDirectory() as tmp:
            dest = Path(tmp)
            with self.assertRaises(ValueError):
                export_comparison(dest/"bad.csv", absent, service=service)
            self.assertFalse((dest/"bad.csv").exists())
            csv_file = export_comparison(dest/"evidence.csv", good, service=service)
            with csv_file.open(encoding="utf-8-sig", newline="") as f:
                table = list(csv.DictReader(f))
            evidence = [row for row in table if row["区段"] == "条件与方法证据"]
            self.assertEqual(len(evidence), 8)
            self.assertEqual(evidence[0]["条件证据状态"], "已确认实际值")
            self.assertEqual(evidence[0]["已确认条件原文"], "26 °C")
            self.assertEqual(evidence[0]["计划条件（非实际）"], "25 °C · 仅预填")
            self.assertEqual(json.loads(evidence[0]["已确认参数 JSON"])[0]["value"], "26")
            self.assertEqual(evidence[0]["条件证据编号"], evidence_id("A1"))
            self.assertEqual(evidence[0]["分析时证据 SHA-256"],
                             service.records[0]["sources"][0]["run_evidence_sha256"])
            self.assertEqual(evidence[4]["实际实验方法原文"], "SYN i-t / pH 7.4")
            self.assertTrue(any(row["字段"] == "确认理由" and row["内容"] == reason for row in table))
            xlsx = export_comparison(dest/"evidence.xlsx", good, service=service)
            with ZipFile(xlsx) as archive:
                book = ET.fromstring(archive.read("xl/workbook.xml"))
                sheet = next(s for s in book.findall(".//{*}sheet") if s.get("name") == "条件与方法证据")
                evidence = ET.fromstring(archive.read(f'xl/worksheets/sheet{sheet.get("sheetId")}.xml'))
                cells = {c.get("r"): "".join(c.itertext()) for c in evidence.findall(".//{*}c")}
                self.assertEqual(cells["F2"], "26 °C")
                self.assertEqual(cells["H2"], "25 °C · 仅预填")
                self.assertEqual(cells["M6"], "SYN i-t / pH 7.4")
            if find_spec("matplotlib"):
                svg = export_comparison(dest/"evidence.svg", good, service=service).read_text("utf-8")
                ET.fromstring(svg)
                for marker in ("pH 4.5", "pH 7.4", evidence_id("A1"), "26 °C", reason, good["digest"]):
                    self.assertIn(marker, svg)
                self.assertNotIn("25 °C · 仅预填", svg)
            service.records[1]["sources"][0]["acquisition_status"] = "待确认"
            with self.assertRaises(ValueError):
                export_comparison(dest/"stale.xlsx", good, service=service)
            self.assertFalse((dest/"stale.xlsx").exists())

    def test_diagnostic_and_legacy_cannot_export_in_strict_candidate(self):
        service = strict_service()
        for src in service.records[1]["sources"]:
            src["batch_status"] = "失败"
        diagnostic = build(service, "有意比较")
        self.assertEqual(diagnostic["eligibility"], "diagnostic")
        self.assertFalse(diagnostic["deltas"])
        legacy = build(SyntheticService())
        with TemporaryDirectory() as tmp:
            for i, candidate in enumerate((diagnostic, legacy)):
                path = Path(tmp)/f"{i}.csv"
                with self.assertRaises(ValueError):
                    export_comparison(path, candidate, service=service)
                self.assertFalse(path.exists())

    @unittest.skipUnless(find_spec("PySide6") and find_spec("matplotlib"), "Qt and Matplotlib required")
    def test_dialog_displays_locatable_blockers_and_never_enables_export(self):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1")
        subprocess.run([sys.executable, "-B", "-c", _QT],
                       cwd=Path(__file__).resolve().parents[1], env=env, timeout=55, check=True)


_QT = r"""
import sys
sys.path.insert(0, "tests")
from test_compare_presentation531 import strict_service, build, deliberate_ph_change
from test_compare53 import SyntheticService
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from electrochem_lab.workstation.compare_view53 import CompareDialog

app = QApplication([])
left = Qt.MouseButton.LeftButton

def dialog(service, *, history=()):
    w = CompareDialog(service, save=lambda *_: None, history=history)
    w.resize(752,690)
    w.show()
    app.processEvents()
    w.a.setCurrentIndex(1)
    w.b.setCurrentIndex(2)
    w.target.setText("2")
    QTest.mouseClick(w.build_btn,left)
    app.processEvents()
    return w

s = strict_service()
source = s.records[1]["sources"][0]
source.update(condition_status="unconfirmed", conditions="25 °C · 未核", condition_evidence={})
w = dialog(s)
assert w.snapshot["eligibility"] == "draft"
assert not w.export_btn.isEnabled() and not w.save_btn.isEnabled() and not w.plot.hits
assert w.tabs.isTabVisible(w._issues_tab)
w.tabs.setCurrentIndex(w._issues_tab)
app.processEvents()
item = w.issues.item(0,0)
where = w.issues.visualItemRect(item).center()
QTest.mouseClick(w.issues.viewport(),left,pos=where)
QTest.mouseDClick(w.issues.viewport(),left,pos=where)
app.processEvents()
assert w.tabs.currentIndex() == 1 and w.points.currentRow() == 4
detail = w.detail.toPlainText()
assert all(k in detail for k in ("ACQ-B1","实际未确认","实际条件原文：无已确认文字","计划条件：25 °C · 仅预填"))
assert "实际：25" not in detail and "待核：" in detail
w.close()

s = strict_service()
s.records[1]["sources"][0]["batch_status"] = "失败"
w = dialog(s)
assert "故障复盘" in w.banner.text() and not w.plot.hits and not w.export_btn.isEnabled()
w.close()

s = strict_service()
deliberate_ph_change(s)
w = dialog(s, history=[{"snapshot": build(SyntheticService()), "notes": {}}])
assert w.rationale.isVisible() and not w.export_btn.isEnabled()
assert all(v in w.info.toPlainText() for v in ("pH 4.5", "pH 7.4"))
w.rationale.setText("有意改变 pH 以考察响应偏移")
QTest.mouseClick(w.build_btn,left)
app.processEvents()
assert w.export_btn.isEnabled() and w.summary.item(3,4).text() == "+0.5"
w.history.setCurrentIndex(1)
assert "历史记录" in w.banner.text() and not w.export_btn.isEnabled()
w.points.setCurrentCell(0,0)
assert "旧版条件原文（不是确认实际值）" in w.detail.toPlainText()
w.close()
"""
