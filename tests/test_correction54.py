"""Scoped 5.4 correction safety and actual Qt review controls, synthetic only."""
from copy import deepcopy
from hashlib import sha256
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from electrochem_lab.desktop import project
from electrochem_lab.workstation.correction54 import validate_correction_journal, validate_preview
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.compare53 import build_comparison, comparison_status, list_candidates
from electrochem_lab.workstation.lab_trace import register_export
from electrochem_lab.workstation.service54 import Workstation54
from test_compare_adapter53 import PARAMS, register_synthetic


def filled(s, directory, group, shift):
    rec, ids = register_synthetic(s, directory, group, shift)
    batch = next(r for r in s.lab.list("batch") if r["code"] == "B-"+group)
    s.lab.save("batch", {"status": "已完成"}, batch["id"])
    s.confirm_conditions(rec, mode="actual", values={"conditions":"26 °C", "protocol":"i-t"},
                         actor="SYN 核对员", reason="合成台账 A")
    return rec, ids


def intent(temperature="27"):
    return dict(mode="actual", values={"conditions": temperature+" °C", "protocol": "i-t"},
                actor="SYN 复核员", reason="合成实验原记录与初记不同")


class Correction54(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.w = Workstation54(self.folder/"state")
        self.addCleanup(self.w.release_drafts)
        self.w.new("SYN 更正影响")
        self.a, self.A = filled(self.w, self.folder, "A", 1)
        self.b, self.B = filled(self.w, self.folder, "B", 1.5)
        self.w.analyze(self.A, PARAMS)
        self.fa = self.w.fit(self.A)
        self.w.analyze(self.B, PARAMS)
        self.fb = self.w.fit(self.B)

    def test_exact_impact_old_outputs_unmodified_and_reopen(self):
        p = self.w.project
        src = CompareSource(self.w)
        chosen = {r["fit_id"]:r["id"] for r in list_candidates(src)}
        snapshot = build_comparison(src,[chosen[self.fa["fit_id"]],chosen[self.fb["fit_id"]]],target_x=2)
        self.assertTrue(comparison_status(src,snapshot)["publishable"])
        self.w.save_comparison(snapshot,dict(observation="SYN",interpretation="合成",next_step="复核"))
        stored = deepcopy(p["extra53"]["comparisons"])
        old = deepcopy(self.w.condition_evidence(self.b))
        old_A = deepcopy(self.w.condition_evidence(self.a))
        raw = self.folder/"B 导出.csv"
        raw.write_text("SYN 旧文件",encoding="utf8")
        exp = register_export(p, raw, self.B, "calibration", self.fb["run_id"], self.fb)
        opened = raw.read_bytes()
        before = deepcopy(p["extra531"])
        rev = self.w.generation
        preview = self.w.preview_condition_correction(self.b, **intent())
        self.assertEqual(rev,self.w.generation)
        self.assertEqual(before,p["extra531"])
        self.assertNotIn("confirmed_utc",preview["new"])
        self.assertNotIn("evidence_id",preview["new"])
        impact = preview["impact"]
        self.assertEqual(impact["dataset_ids"],sorted(self.B))
        self.assertEqual([r["id"] for r in impact["runs"]],[self.fb["run_id"]])
        self.assertEqual([r["id"] for r in impact["fits"]],[self.fb["fit_id"]])
        self.assertEqual([r["id"] for r in impact["comparisons"]],[stored[0]["entry_id"]])
        self.assertEqual([r["id"] for r in impact["tracked_exports"]],[exp])
        with patch("electrochem_lab.workstation.actual_conditions531.core._now",
                   return_value="2030-05-01T07:00:00.000001+00:00"):
            committed = self.w.commit_condition_correction(preview)
        self.assertEqual(committed["previous"],old)
        self.assertEqual(committed["at"],"2030-05-01T07:00:00.000001+00:00")
        self.assertNotEqual(committed["new"]["evidence_id"],old["evidence_id"])
        self.assertEqual(self.w.condition_evidence(self.a),old_A)
        self.assertEqual(p["extra531"]["run"],before["run"])
        self.assertEqual(p["extra53"]["comparisons"],stored)
        self.assertFalse(comparison_status(src,snapshot)["publishable"])
        self.assertEqual(raw.read_bytes(),opened)
        with self.assertRaises(ValueError):
            self.w.commit_condition_correction(preview)
        dest = self.folder/"新工程.ecl54"
        self.w.save(dest);self.w.open(dest)
        self.assertEqual(self.w.condition_corrections(self.b),[committed])
        self.assertEqual(raw.read_bytes(),opened)

    def test_no_mixed_fit_or_unrelated_export_affected_by_guessing(self):
        self.w.analyze(self.A+self.B,PARAMS)
        fa = self.w.fit(self.A)
        fb = self.w.fit(self.B)
        p = self.w.project
        mixed = fa["run_id"]
        path = self.folder/"仅 A.csv"
        path.write_bytes(b"SYN A")
        eid = register_export(p,path,self.A,"calibration",mixed,fa)
        impact = self.w.preview_condition_correction(self.b, **intent())["impact"]
        self.assertIn(fb["fit_id"], {f["id"] for f in impact["fits"]})
        self.assertNotIn(fa["fit_id"], {f["id"] for f in impact["fits"]})
        self.assertNotIn(eid, {x["id"] for x in impact["tracked_exports"]})
        rows = {r["id"]:r for r in impact["runs"]}
        self.assertEqual(rows[mixed]["dataset_ids"],sorted(self.B))
        self.assertEqual(rows[mixed]["total_inputs"],len(self.A+self.B))

    def test_concurrency_double_submit_and_first_confirmation_not_bypass(self):
        before = deepcopy(self.w.condition_evidence(self.b))
        p = self.w.preview_condition_correction(self.b, **intent())
        self.w.analyze(self.B,PARAMS);self.w.fit(self.B)
        with self.assertRaisesRegex(ValueError,"重新预览"):
            self.w.commit_condition_correction(p)
        self.assertEqual(self.w.condition_evidence(self.b),before)
        self.assertEqual(self.w.condition_corrections(),[])
        with self.assertRaisesRegex(ValueError,"登记更正"):
            self.w.confirm_conditions(self.b, **intent())
        previous = self.w.preview_condition_correction(self.b, **intent())
        first = self.w.commit_condition_correction(previous)
        second = self.w.commit_condition_correction(self.w.preview_condition_correction(self.b, **intent("28")))
        self.assertEqual(second["previous"],first["new"])
        with self.assertRaises(ValueError):
            self.w.commit_condition_correction(previous)
        self.assertEqual(len(self.w.condition_corrections()),2)

    def test_forgery_and_original_phase_facts_not_silently_confirmed(self):
        cfg = self.w.preview_condition_correction(self.b, **intent())
        cfg["impact"]["dataset_ids"] = sorted(self.A+self.B)
        with self.assertRaisesRegex(ValueError,"重新预览"):
            validate_preview(self.w.project,cfg)
        rec = self.w.lab.save("record",{"name":"无实际证据","conditions":"25°C"})
        with self.assertRaisesRegex(ValueError,"尚无已确认"):
            self.w.preview_condition_correction(rec, **intent())
        self.w.commit_condition_correction(self.w.preview_condition_correction(self.b, **intent()))
        bad = deepcopy(self.w.project)
        entry = bad["extra54"]["corrections"][0]
        entry["impact"]["fits"][0]["dataset_ids"] = ["wrong-group"]
        entry["digest"] = sha256(project._dump({k:v for k,v in entry.items() if k!="digest"})).hexdigest()
        with self.assertRaisesRegex(ValueError,"未连接"):
            validate_correction_journal(bad)

    @unittest.skipUnless(importlib.util.find_spec("PySide6"),"requires optional PySide6")
    def test_qt_no_write_before_preview_confirmation_and_cancel(self):
        env = dict(os.environ,QT_QPA_PLATFORM="offscreen",PYTHONUTF8="1")
        subprocess.run([sys.executable,"-B","-c",UI,str(self.folder/"window")],check=True,
                       cwd=Path(__file__).resolve().parents[1],env=env,timeout=45)


UI = r"""
import sys
from PySide6 import QtWidgets as W
from electrochem_lab.workstation.correction_view54 import CorrectionDialog
from electrochem_lab.workstation.service54 import Workstation54
app=W.QApplication([])
s=Workstation54(sys.argv[1])
s.new("SYN")
e=s.lab.save("record",{"name":"无计划合成实验"})
s.confirm_conditions(e,mode="actual",values={"conditions":"26 °C"},actor="SYN",reason="合成旧凭证")
before=s.condition_evidence(e)
def readied():
    q=CorrectionDialog(s,e)
    q.show()
    app.processEvents()
    assert not q.confirm_review.isEnabled()
    q.mode.setCurrentIndex(q.mode.findData("actual"))
    q.free.setPlainText("27 °C")
    q.actor.setText("SYN")
    q.reason.setText("合成更正")
    q.attest.setChecked(True)
    q.commit.click()
    assert q.confirm_review.isEnabled()
    assert "26 °C" in q.previous.toPlainText()
    assert "27 °C" in q.proposed.toPlainText()
    assert s.condition_evidence(e)==before and s.condition_corrections()==[]
    return q
d=readied()
d.free.setPlainText("28 °C")
assert not d.confirm_review.isEnabled()
d.reject()
d=readied();d.reject()
assert s.condition_corrections()==[]
d=readied();d.confirm_review.click();d.confirm_review.click()
assert d.result()==W.QDialog.DialogCode.Accepted
assert d.outcome["previous"]==before
assert len(s.condition_corrections())==1
history=CorrectionDialog(s,e)
assert "合成更正" in history.history.toPlainText()
s.release_drafts()
"""
