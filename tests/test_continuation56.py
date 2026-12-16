"""Phase 5.6 synthetic first-execution/reopen and isolation regressions."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation import continuation56 as resume
from electrochem_lab.workstation.compare53 import build_comparison, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.service55 import Workstation55
from electrochem_lab.workstation.service56 import Workstation56
from test_compare_adapter53 import PARAMS, register_synthetic
from test_compare_policy531 import NOTES


class Continuation56Tests(TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.s = self._store(Workstation56, "state")
        self.eids, self.entry, self.plan = self._preconditions(self.s, self.root)

    def _store(self, cls, name):
        s = cls(self.root / name)
        self.addCleanup(s.release_drafts)
        return s

    @staticmethod
    def _preconditions(service, folder):
        service.new("SYN two groups, one new follow-up")
        eids, fit_ids = [], []
        for tag, shift in (("A", 1), ("B", 1.5)):
            eid, ids = register_synthetic(service, folder, tag, shift)
            eids.append(eid)
            batch = next(x["id"] for x in service.lab.list("batch") if x["code"] == "B-" + tag)
            service.lab.save("batch", {"status": "已完成"}, batch)
            service.confirm_conditions(eid, mode="actual", values={"conditions": "26 °C", "protocol": "i-t"},
                                       actor="SYN", reason="合成证据")
            service.analyze(ids, PARAMS)
            fit_ids.append(service.fit(ids)["fit_id"])
        source = CompareSource(service)
        labels = {fit["fit_id"]: fit["id"] for fit in list_candidates(source)}
        snap = build_comparison(source, [labels[f] for f in fit_ids], target_x=2)
        entry = service.save_comparison(snap, NOTES)
        note = service.add_research_note(entry, observation="合成差异", tasks=["另外做固定条件对照"],
                                         author="SYN researcher")
        p = service.preview_plan_draft(note["tasks"][0]["id"], question="缓冲体系是否影响已有差异？",
                                      name="C · 确认后才登记", conditions="计划 23 °C",
                                      method="i-t", method_version="SYN-C1",
                                      parameters=[{"name": "温度", "value": 23, "unit": "°C"}])
        new = service.commit_plan_draft(p)
        return eids, entry, new["plan_id"]

    def test_one_record_verified_never_copies_actual_and_keeps_history_on_reopen(self):
        p = self.s.project
        generation = self.s.generation
        before = deepcopy(p)
        draft = self.s.preview_continuation(self.plan)
        self.assertEqual(before, p)
        self.assertEqual(generation, self.s.generation)
        self.assertEqual(draft["plan"]["conditions"], "计划 23 °C")
        self.assertEqual(set(draft["intent"]), {"name", "purpose", "status", "plan_id"})
        outcome = self.s.start_continuation(draft)
        rid = outcome["experiment_id"]
        self.assertEqual(outcome["plan_id"], self.plan)
        self.assertEqual(generation + 1, self.s.generation)
        self.assertEqual(len(before["experiments"]) + 1, len(p["experiments"]))
        self.assertEqual(p["experiments"][:-1], before["experiments"])
        self.assertEqual(p["datasets"], before["datasets"])
        self.assertEqual(p["results"], before["results"])
        for key in ("extra53", "extra531", "extra54", "extra55"):
            self.assertEqual(p[key], before[key])
        self.assertEqual({k: v for k, v in p["lab52"].items() if k != "records"},
                         {k: v for k, v in before["lab52"].items() if k != "records"})
        record = self.s.lab.get("record", rid)
        self.assertEqual(record["planned_snapshot"], draft["plan"])
        self.assertTrue(record["created_utc"])
        self.assertFalse(any(record.get(k) for k in (
            "conditions", "parameters", "protocol", "date", "temperature",
            "sample_ids", "electrode_id", "batch_id", "acquisition_id", "file", "created_actual")))
        self.assertIsNone(self.s.condition_evidence(rid))
        self.assertEqual(p["extra56"]["continuations"][0]["plan_sha256"], draft["plan_sha256"])

        # Later real editing never changes the immutable first execution stamp.
        current_plan = deepcopy(record["planned_snapshot"])
        self.s.lab.save("plan", {"conditions": "later planned 24 °C"}, self.plan)
        self.s.lab.save("record", {"observations": "typed later, not an attestation"}, rid)
        path = self.root / "合成首次续做.ecl56"
        self.s.save(path)
        self.s.open(path)
        status = self.s.inspect_continuation(self.plan)
        self.assertFalse(status["can_start"])
        self.assertEqual([x["id"] for x in status["executions"]], [rid])
        self.assertEqual(self.s.lab.get("record", rid)["planned_snapshot"], current_plan)
        self.assertFalse(status["executions"][0]["has_confirmed_actual"])
        with self.assertRaisesRegex(ValueError, "已有执行"):
            self.s.preview_continuation(self.plan)

    def test_stale_or_altered_preview_does_not_apply_to_different_window(self):
        initial = self.s.preview_continuation(self.plan)
        changed = deepcopy(initial)
        changed["intent"]["conditions"] = "25 °C"
        before = deepcopy(self.s.project)
        with self.assertRaisesRegex(ValueError, "预览内容"):
            self.s.start_continuation(changed)
        self.assertEqual(self.s.project, before)
        target = self.root / "SYN 同一个工程另开.ecl56"
        self.s.save(target)
        other = self._store(Workstation56, "second window")
        other.open(target)
        # Probe the window lock independent of generation.
        other.generation = initial["generation"]
        with self.assertRaisesRegex(ValueError, "窗口"):
            other.start_continuation(initial)
        self.assertFalse(other.project["extra56"]["continuations"])
        self.s.lab.save("plan", {"name": "新的名称"}, self.plan)
        p = deepcopy(self.s.project)
        with self.assertRaisesRegex(ValueError, "版本"):
            self.s.start_continuation(initial)
        self.assertEqual(self.s.project, p)
        same_name = self.s.lab.save("plan", {"name": "新的名称", "status": "已计划"})
        with self.assertRaisesRegex(ValueError, "研究待验证项"):
            self.s.preview_continuation(same_name)

    def test_cancelled_corrupted_archive_and_authority_change_block(self):
        q = self.s.preview_continuation(self.plan)
        origin = self.s.project["datasets"][0]["source"]
        valid = origin["archive_b64"]
        origin["archive_b64"] = "YQ=="
        before = deepcopy(self.s.project)
        with self.assertRaisesRegex(ValueError, "当前不能登记"):
            self.s.start_continuation(q)
        self.assertEqual(before, self.s.project)
        origin["archive_b64"] = valid
        self.s.lab.save("plan", {"status": "已取消"}, self.plan)
        with self.assertRaisesRegex(ValueError, "已计划"):
            self.s.preview_continuation(self.plan)
        # Current source can also become historical without cancelling the plan.
        self.s.lab.save("plan", {"status": "已计划"}, self.plan)
        corrected = self.s.preview_condition_correction(
            self.eids[1], mode="actual", values={"conditions": "27 °C", "protocol": "i-t"},
            actor="SYN", reason="合成修正")
        self.s.commit_condition_correction(corrected)
        with self.assertRaisesRegex(ValueError, "当前不能登记"):
            self.s.preview_continuation(self.plan)
        self.assertFalse(self.s.project["extra56"]["continuations"])
        self.assertEqual(self.s.source_for_plan(self.plan)["source_anchor"]["entry_id"], self.entry)

    def test_concurrent_double_confirmation_only_once_and_no_ordinary_bypass(self):
        s = self.s
        ordinary = s.lab.save("plan", {"name": "普通计划", "status": "已计划"})
        self.assertTrue(s.lab.start(ordinary))
        for call in (lambda: s.lab.start(self.plan),
                     lambda: s.lab.save("record", {"name": "旁路", "plan_id": self.plan})):
            with self.assertRaises(ValueError):
                call()
        q = s.preview_continuation(self.plan)
        with ThreadPoolExecutor(max_workers=2) as pool:
            calls = [pool.submit(s.start_continuation, q) for _ in (0, 1)]
        accepted, denied = [], 0
        for task in calls:
            if isinstance(task.exception(), ValueError):
                denied += 1
            else:
                accepted.append(task.result()["experiment_id"])
        self.assertEqual(denied, 1)
        self.assertEqual(s.project["extra56"]["continuations"][0]["experiment_id"], accepted[0])
        self.assertEqual(len(accepted), 1)

    def test_commit_error_rolls_back_both_record_and_audit_even_after_final_event(self):
        q = self.s.preview_continuation(self.plan)
        before, epoch, dirty = deepcopy(self.s.project), self.s.generation, self.s.dirty
        with patch.object(resume, "validate_continuations", side_effect=ValueError("staged failure")):
            with self.assertRaisesRegex(ValueError, "staged failure"):
                self.s.start_continuation(q)
        self.assertEqual(self.s.project, before)
        original_change = self.s._change
        def fail_after_log(*args, **kwargs):
            original_change(*args, **kwargs)
            raise ValueError("publish failure")
        with patch.object(self.s, "_change", side_effect=fail_after_log):
            with self.assertRaisesRegex(ValueError, "publish failure"):
                self.s.start_continuation(q)
        self.assertEqual(self.s.project, before)
        self.assertEqual(self.s.generation, epoch)
        self.assertEqual(self.s.dirty, dirty)
        self.s.start_continuation(q)

    def test_existing_55_duplicates_are_read_only_in_56_no_auto_select(self):
        source_folder = self.root / "legacy"
        source_folder.mkdir()
        original = self._store(Workstation55, "old state")
        _, _, plan = self._preconditions(original, source_folder)
        explicit = [original.lab.start(plan), original.lab.start(plan)]
        path = source_folder / "旧版允许过两个同计划实验.ecl55"
        original.save(path)
        bytes_before = path.read_bytes()
        self.s.open_legacy_copy(path)
        check = self.s.inspect_continuation(plan)
        self.assertFalse(check["can_start"])
        self.assertEqual([e["id"] for e in check["executions"]], explicit)
        self.assertFalse(self.s.project["extra56"]["continuations"])
        with self.assertRaisesRegex(ValueError, "已有执行"):
            self.s.preview_continuation(plan)
        self.s.save(self.root / "旧版副本.ecl56")
        self.assertEqual(path.read_bytes(), bytes_before)

    def test_loading_rejects_changed_execution_snapshot_even_if_event_is_resigned(self):
        outcome = self.s.start_continuation(self.s.preview_continuation(self.plan))
        old = deepcopy(self.s.project)
        eid = outcome["experiment_id"]
        old["lab52"]["records"][eid]["planned_snapshot"]["conditions"] = "synthetic changed"
        with self.assertRaisesRegex(ValueError, "冻结计划"):
            resume.validate_continuations(old)
        old = deepcopy(self.s.project)
        event = old["extra56"]["continuations"][0]
        event["source_digest"] = "f" * 64
        event["digest"] = resume._sha({k: v for k, v in event.items() if k != "digest"})
        with self.assertRaisesRegex(ValueError, "原比较摘要"):
            resume.validate_continuations(old)
