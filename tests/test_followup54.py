
"""5.4 Home follow-ups, using isolated synthetic projects and optional real Qt controls."""
from __future__ import annotations

from copy import deepcopy
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from electrochem_lab.workstation.followup54 import collect_followups, resolve_followup
from electrochem_lab.workstation.matrix_adapter53 import commit_samples, prepare_context
from electrochem_lab.workstation.service531 import Workstation531
from electrochem_lab.workstation.workflow521 import preview
from test_compare_adapter53 import PARAMS, register_synthetic
from test_compare_policy531 import NOTES
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.compare53 import build_comparison, list_candidates


class Followup54Tests(TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self._init("stateA")

    def _init(self, name):
        self.s = Workstation531(state_dir=self.root / name)
        self.addCleanup(self.s.release_drafts)
        self.lab = self.s.lab

    def _kind(self, kind):
        return tuple(x for x in collect_followups(self.s) if x.kind == kind)

    def test_next_day_exact_deferred_row_two_executions_share_plan(self):
        self.s.new("SYN · 同一计划后续运行")
        plan = self.lab.save("plan", dict(name="安排", matrix=[
            dict(sample_code="B3", status="已计划"),
            dict(sample_code="B4", status="已计划"),
            dict(sample_code="B5", status="已取消"),
            dict(sample_code="B6", status="已计划"),
        ]))
        e1 = self.lab.start(plan, dict(name="同名实验", status="已完成"))
        e2 = self.lab.start(plan, dict(name="同名实验", status="进行中"))
        a = self.lab.save("batch", dict(name="A", code="B-A", status="已完成"))
        b = self.lab.save("batch", dict(name="B", code="B-B", status="已完成"))
        for e, batch in [(e1, a), (e2, b)]:
            ctx = prepare_context(self.s, e, batch)
            decisions = [dict(row_id=ctx.rows[0]["row_id"], action="defer", reason="尚缺温控")]
            if e == e2:
                decisions.append(dict(row_id=ctx.rows[1]["row_id"], action="replace",
                                      code="B4-R", reason="原样破损"))
            commit_samples(self.s, e, batch, preview(ctx, decisions))
        self.lab.save("plan", dict(matrix=[dict(sample_code="调整顺序")]), plan)
        before = deepcopy(self.s.project)
        initial = self._kind("deferred_matrix")
        self.assertEqual(before, self.s.project)
        self.assertEqual(len(initial), 2)
        self.assertEqual(len({x.row_id for x in initial}), 1)
        self.assertEqual(len({x.semantic_key for x in initial}), 2)
        task = next(x for x in initial if x.experiment_id == e2)
        self.assertEqual(task.batch_id, b)
        self.assertIn("B3", task.title)
        self.assertIn("尚缺温控", task.detail)
        path = self.root / "隔天继续.ecl531"
        self.s.save(path)
        self.s.release_drafts()
        self._init("stateB")
        self.s.open(path)
        self.assertEqual(resolve_followup(self.s, task.semantic_key), task)
        ctx = prepare_context(self.s, e2, b)
        count = len(self.lab.list("sample"))
        original_replacement = deepcopy(ctx.history[-1])
        commit_samples(self.s, e2, b, preview(ctx, [
            dict(row_id=task.row_id, action="new", code="B3-实物")]))
        self.assertEqual(len(self.lab.list("sample")), count + 1)
        self.assertIsNone(resolve_followup(self.s, task.semantic_key))
        self.assertEqual(self._kind("deferred_matrix")[0].experiment_id, e1)
        ctx = prepare_context(self.s, e2, b)
        self.assertEqual(ctx.history[-2], original_replacement)
        self.assertTrue(ctx.history[-1]["makeup"])
        self.s.save()
        self.s.open(path)
        self.assertIsNone(resolve_followup(self.s, task.semantic_key))
        self.lab.save("record", dict(status="失败"), e1)
        self.assertFalse(self._kind("deferred_matrix"))
        self.s.new("SYN no old cross-project navigation")
        self.assertIsNone(resolve_followup(self.s, initial[0].semantic_key))

    def test_condition_followup_uses_explicit_values_and_field_targets(self):
        self.s.new("SYN · conditions")
        plan = self.lab.save("plan", dict(name="待验证", method="i-t", conditions="PBS 25 °C",
                                        parameters=[dict(name="温度", value=25, unit="°C")]))
        eid = self.lab.start(plan, dict(status="进行中"))
        t, = self._kind("pending_conditions")
        self.assertEqual(t.experiment_id, eid)
        self.assertEqual(t.focus_field, "conditions")
        self.assertIn("实际参数：温度", t.missing_fields)
        self.s.confirm_conditions(eid, mode="partial", values=dict(conditions="PBS"),
                                  actor="合成核验者", reason="温度仍需核查")
        t = resolve_followup(self.s, t.semantic_key)
        self.assertEqual(t.focus_field, "parameters")
        self.s.confirm_conditions(eid, mode="actual", values=dict(conditions="PBS",
                                  parameters=[dict(name="温度", value="25", unit="°C")]),
                                  actor="合成核验者", reason="现场记录")
        t = resolve_followup(self.s, t.semantic_key)
        self.assertEqual(t.missing_fields, ("实际方法",))
        self.assertEqual(t.focus_field, "protocol")
        self.s.confirm_conditions(eid, mode="as_planned", values={}, actor="合成核验者",
                                  reason="当次纸面值已核对")
        self.assertIsNone(resolve_followup(self.s, t.semantic_key))
        p = self.lab.save("plan", dict(name="仅结构化参数", method="i-t",
                                     parameters=[dict(name="温度", value=25, unit="°C")]))
        new = self.lab.start(p, dict(status="进行中"))
        task, = self._kind("pending_conditions")
        self.assertEqual(task.experiment_id, new)
        self.assertEqual(task.focus_field, "parameters")

    def test_written_method_conflict_remains_a_dedicated_open_item(self):
        self.s.new("SYN · 已确认后的冲突")
        p = self.lab.save("plan", dict(name="缓冲液", method="PBS pH 7.4", conditions="25 °C"))
        eid = self.lab.start(p)
        self.s.confirm_conditions(eid, mode="as_planned", values={}, actor="SYN",
                                  reason="核对当时日志")
        self.assertFalse(self._kind("pending_conditions"))
        self.lab.save("record", dict(protocol="PBS pH 4.5"), eid)
        open_item, = self._kind("pending_conditions")
        self.assertEqual(open_item.focus_field, "protocol")
        self.assertIn("有冲突", open_item.detail)
        # An explicit, conflicting actual method must not hide third-party notes.
        self.s.confirm_conditions(eid, mode="actual", values=dict(protocol="PBS pH 5.0",
                                  conditions="25 °C"), actor="SYN", reason="复核记录")
        task = resolve_followup(self.s, open_item.semantic_key)
        self.assertEqual(task.focus_field, "protocol")
        self.lab.save("record", dict(protocol="PBS pH 5.0"), eid)
        self.assertFalse(self._kind("pending_conditions"))

    def test_same_names_do_not_join_imports_or_imply_confirmed_acquisitions(self):
        self.s.new("SYN · import")
        eid = self.lab.save("record", dict(name="明确归入的实验"))
        aid = self.lab.save("acquisition", dict(name="same", code="AC", experiment_id=eid,
                                                status="待确认", replicate_id="R1",
                                                repeat_type="技术重复"))
        paths = []
        for i in range(2):
            folder = self.root / str(i)
            folder.mkdir()
            p = folder / "same.csv"
            p.write_text(f"Time (s),Current (uA)\n0,{i}\n1,{i+1}\n2,{i+2}\n",
                         encoding="utf-8")
            paths.append(p)
        first, second = self.s.import_many(paths, eid, {"method": "i-t"})
        task = self._kind("unconfirmed_import")
        self.assertEqual({x.curve_id for x in task if not x.acquisition_id}, {first, second})
        self.assertEqual(len({x.semantic_key for x in task}), 3)
        self.lab.link_dataset(first, aid)
        task = self._kind("unconfirmed_import")
        acquisition = next(x for x in task if x.acquisition_id)
        self.assertEqual((acquisition.acquisition_id, acquisition.curve_id), (aid, first))
        self.lab.link_dataset(second, aid)
        self.assertEqual(resolve_followup(self.s, acquisition.semantic_key).curve_id, "")
        self.lab.save("acquisition", dict(status="已确认"), aid)
        self.assertFalse(self._kind("unconfirmed_import"))
        self.lab.link_dataset(first, "")
        self.assertTrue(self._kind("unconfirmed_import"))
        self.lab.save("record", dict(status="失败"), eid)
        self.assertFalse(self._kind("unconfirmed_import"))

    def test_stale_saved_comparison_uses_same_eligibility_as_saved_original(self):
        self.s.new("SYN · fit history")
        eids, fits = [], []
        for tag, n in (("A", 1), ("B", 1.5)):
            eid, ids = register_synthetic(self.s, self.root, tag, n)
            bid = next(b["id"] for b in self.lab.list("batch") if b["code"] == "B-" + tag)
            self.lab.save("batch", {"status": "已完成"}, bid)
            self.s.confirm_conditions(eid, mode="actual", values=dict(conditions="26 °C", protocol="i-t"),
                                      actor="合成核验者", reason="日志记载")
            self.s.analyze(ids, PARAMS)
            fits.append(self.s.fit(ids)["fit_id"])
            eids.append(eid)
        src = CompareSource(self.s)
        keys = {k["fit_id"]: k["id"] for k in list_candidates(src)}
        snapshot = build_comparison(src, [keys[fid] for fid in fits], target_x=2)
        saved = self.s.save_comparison(snapshot, NOTES)
        self.assertFalse(self._kind("stale_comparison"))
        self.s.confirm_conditions(eids[1], mode="actual", values=dict(conditions="27 °C", protocol="i-t"),
                                  actor="合成核验者", reason="更正回查")
        task, = self._kind("stale_comparison")
        self.assertEqual(task.entry_id, saved)
        self.assertEqual(task.related_experiment_ids, tuple(eids))
        self.assertEqual(self.s.project["extra53"]["comparisons"][0]["snapshot"], snapshot)


@skipUnless(importlib.util.find_spec("PySide6"), "needs existing Qt")
class FollowupQt(TestCase):
    def test_actual_home_controls_use_leaf_and_stable_identity(self):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1")
        subprocess.run([sys.executable, "-B", "-c", QT_TEST],
                       cwd=Path(__file__).resolve().parents[1], env=env,
                       check=True, timeout=30)


QT_TEST = r"""
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6 import QtCore as C, QtTest, QtWidgets as W
from electrochem_lab.workstation.followup54_view import HomePage54
from electrochem_lab.workstation.service531 import Workstation531
from electrochem_lab.workstation.matrix_adapter53 import commit_samples, prepare_context
from electrochem_lab.workstation.workflow521 import preview

class Host:
    def __init__(self, s):
        self.service = s
        self.seen = []
    def open_followup(self, item):
        self.seen.append(item)
    def recent(self):
        return []
    def new_project(self): pass
    def open_project(self, *a): pass
    def choose_import(self): pass

app = W.QApplication.instance() or W.QApplication([])
with TemporaryDirectory() as dest:
    s = Workstation531(Path(dest) / "state")
    s.new("SYN Qt")
    p = s.lab.save("plan", dict(name="计划", matrix=[dict(sample_code="B3"), dict(sample_code="B4")]))
    e = s.lab.start(p)
    b = s.lab.save("batch", dict(name="制备 B", code="B"))
    c = prepare_context(s, e, b)
    commit_samples(s, e, b, preview(c,[dict(row_id=c.rows[0]["row_id"],
                                              action="defer", reason="换电极")]))
    host = Host(s)
    w = HomePage54(host)
    w.resize(760, 620)
    w.show()
    w.refresh()
    app.processEvents()
    panel = w.followups
    assert panel.isVisible() and not w.todo.isVisible()
    assert panel.tree.topLevelItemCount() == 1
    assert panel.tree.topLevelItem(0).childCount() == 2
    assert "换电极" in panel.detail.toPlainText()
    assert panel.open_button.text() == "定位待补样品"
    QtTest.QTest.mouseClick(panel.open_button, C.Qt.MouseButton.LeftButton)
    task, = host.seen
    assert task.experiment_id == e and task.batch_id == b and task.row_id == c.rows[0]["row_id"]
    c = prepare_context(s, e, b)
    commit_samples(s, e, b, preview(c,[dict(row_id=task.row_id, action="new", code="B3")]))
    w.refresh()
    app.processEvents()
    assert panel.tree.topLevelItem(0).childCount() == 1
    assert not panel.open_button.isEnabled()  # no implicit redirect to an unrelated item
    w.close()
    s.release_drafts()
"""
