"""Positive and negative local integration controls for next-cycle plan drafts."""
from __future__ import annotations

import copy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from electrochem_lab.workstation import plan_draft55 as draft
from electrochem_lab.workstation.compare53 import build_comparison, list_candidates
from electrochem_lab.workstation.compare_adapter53 import CompareSource
from electrochem_lab.workstation.research_notes55 import resolve_research_task
from electrochem_lab.workstation.source_anchor55 import capture_source
from test_compare_adapter53 import PARAMS, register_synthetic
from test_compare_policy531 import NOTES


class Plan55BoundaryTests(TestCase):
    def test_positive_schema_unit_spelling_and_blank_are_preserved(self):
        data, version = draft._initial(
            name=" ", question="区分扩散与缓冲体系吗？", conditions="Ag/AgCl；pH 7.4",
            parameters=[{"name": "t", "value": "-0.5000", "unit": "s"},
                        {"name": "T", "value": 0, "unit": "°C"},
                        {"name": "浓度", "value": None, "unit": "µM"}],
            method="i-t", method_version="方案 v2.1")
        self.assertEqual(set(data), {"name", "purpose", "conditions", "method", "parameters", "status"})
        self.assertEqual(data["status"], "已计划")
        self.assertEqual(data["parameters"][0]["value"], "-0.5000")
        self.assertEqual(data["parameters"][1]["value"], 0)
        self.assertEqual(data["parameters"][2]["value"], "")
        self.assertEqual(version, "方案 v2.1")

    def test_rejects_paths_actual_result_nested_ids_and_nonfinite_input(self):
        defaults = dict(name="C 草稿", question="做怎样的独立对照？", conditions="",
                        parameters=None, method="", method_version="")
        cases = [
            {"question": "  "},
            {"question": r"使用 D:\保留实验\old.csv"},
            {"conditions": "从 /home/unused/source.bin 获取"},
            {"conditions": r"旧路径 \\desktop\share\sample"},
            {"conditions": "file:///old/evidence.csv"},
            {"conditions": "source/" + "curve.csv"},
            {"name": "依据 " + "aff345802131f0bdeb79b334ab55134f"},
            {"method": "i-t"},
            {"method_version": "v2"},
            {"parameters": [{"name": "温度", "value": 25, "unit": "°C", "sample_id": "SYN"}]},
            {"parameters": [{"name": "原始文件", "value": "curve", "unit": ""}]},
            {"parameters": [{"name": "实际条件", "value": "27 °C", "unit": ""}]},
            {"parameters": [{"name": "浓度", "value": float("inf"), "unit": "µM"}]},
            {"parameters": [{"name": "重复", "value": True, "unit": ""}]},
            {"parameters": [{"name": "Ｔ", "value": 25}, {"name": "T", "value": 26}]},
        ]
        for change in cases:
            with self.subTest(change=str(change)), self.assertRaises(ValueError):
                draft._initial(**dict(defaults, **change))


class Plan55IntegrationTests(TestCase):
    def setUp(self):
        from electrochem_lab.workstation.service55 import Workstation55
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.store = Workstation55(self.folder/"state")
        self.addCleanup(self.store.release_drafts)
        self.store.new("SYN · A/B 到独立计划")
        self.eids, fits = [], []
        for tag, offset in (("A", 1), ("B", 1.5)):
            eid, ids = register_synthetic(self.store, self.folder, tag, offset)
            self.eids.append(eid)
            lab = self.store.lab
            bid = next(b["id"] for b in lab.list("batch") if b["code"] == "B-" + tag)
            lab.save("batch", {"status": "已完成"}, bid)
            self.store.confirm_conditions(eid, mode="actual", values=dict(conditions="26 °C", protocol="i-t"),
                                             actor="SYN 研究者", reason="依据合成日志")
            self.store.analyze(ids, PARAMS)
            fits.append(self.store.fit(ids)["fit_id"])
        source = CompareSource(self.store)
        labels = {x["fit_id"]: x["id"] for x in list_candidates(source)}
        snap = build_comparison(source, [labels[f] for f in fits], target_x=2)
        self.entry = self.store.save_comparison(snap, NOTES)
        self.anchor = capture_source(self.store, self.entry)["anchor"]
        self.note = self.note_for(self.anchor, "核查是否受缓冲体系影响")
        self.task = self.note["tasks"][0]["id"]

    def note_for(self, anchor, text):
        self.store.add_research_note(
            anchor["entry_id"], observation="合成观察", hypotheses="仅为待验证线索",
            evidence_gaps="还没有独立制备", tasks=[text], author="SYN 研究者")
        picked = self.store.project["extra55"]["research_notes"][-1]
        self.assertEqual(picked["source_anchor"], anchor)
        return picked

    def preview(self, **opts):
        return draft.preview_plan_draft(self.store, self.task,
                                        **dict({"question": "控制温度后，差异是否仍然存在？"}, **opts))

    def test_preview_cancel_one_plan_save_reopen_and_edit_remain_distinct(self):
        p = self.store.project
        protected = {k: copy.deepcopy(p[k]) for k in ("experiments", "datasets", "results", "extra53", "extra531", "extra54")}
        lab_before = {k: copy.deepcopy(v) for k, v in p["lab52"].items() if k != "plans"}
        before = self.store.generation
        self.preview()
        self.assertEqual(before, self.store.generation)
        self.assertFalse(p["extra55"]["plan_drafts"])
        proposal = self.preview(name="C · 独立验证", conditions="另配同一缓冲液",
                                parameters=[{"name": "温度", "value": 23, "unit": "°C"}],
                                method="i-t", method_version="手册 vC-1")
        self.assertNotIn("26 °C", str(proposal["initial"]))
        self.assertNotIn("合成观察", str(proposal["initial"]))
        plan_id = draft.commit_plan_draft(self.store, proposal)
        plan = self.store.lab.get("plan", plan_id)
        self.assertEqual(self.store.generation, before + 1)
        self.assertEqual({k: v for k, v in plan.items() if k not in {"id", "created_utc", "updated_utc"}},
                         proposal["initial"])
        source = draft.source_for_plan(p, plan_id)
        self.assertFalse(source["current_edited"])
        self.assertEqual(source["source_anchor"]["entry_id"], self.entry)
        self.assertEqual(source["method_version"], "手册 vC-1")
        self.assertEqual(source["task_state"], "converted")
        self.assertEqual(source["note_id"], self.note["id"])
        self.assertEqual({k: p[k] for k in protected}, protected)
        self.assertEqual({k: p["lab52"][k] for k in lab_before}, lab_before)
        generated = p["extra55"]["plan_drafts"][0]
        frozen = copy.deepcopy(generated)
        self.store.lab.save("plan", {"matrix": [{"sample_code": "NEW-1"}]}, plan_id)
        self.assertTrue(draft.source_for_plan(p, plan_id)["current_edited"])
        self.assertEqual(generated, frozen)
        with self.assertRaisesRegex(ValueError, "已处理"):
            draft.commit_plan_draft(self.store, proposal)
        target = self.folder / ("C 计划草稿" + self.store.suffix)
        self.store.save(target)
        self.store.open(target)
        self.assertEqual(draft.source_for_plan(self.store.project, plan_id)["initial"], frozen["initial"])
        self.assertEqual(resolve_research_task(self.store.project, self.task)["plan_id"], plan_id)
        # Only a separate explicit Start can create a record. Even then the
        # C plan's settings are a frozen plan, not inferred actual settings.
        run = self.store.lab.start(plan_id)
        record = self.store.lab.get("record", run)
        self.assertEqual(record["planned_snapshot"]["parameters"], proposal["initial"]["parameters"])
        self.assertFalse(any(record.get(k) for k in ("conditions", "parameters", "protocol", "sample_ids")))
        self.assertIsNone(self.store.condition_evidence(run))
        self.assertEqual(self.store.source_for_plan(plan_id)["initial"], frozen["initial"])

    def test_altered_canceled_competing_or_authority_failed_never_writes(self):
        p = self.store.project
        old = self.preview()
        bad = copy.deepcopy(old)
        bad["initial"]["status"] = "进行中"
        for proposal in [bad, dict(old, project_id="another")]:
            before = copy.deepcopy(p)
            g = self.store.generation
            with self.assertRaises(ValueError):
                draft.commit_plan_draft(self.store, proposal)
            self.assertEqual(before, p)
            self.assertEqual(g, self.store.generation)
        with patch("electrochem_lab.workstation.plan_draft55.validate_plan_drafts",
                   side_effect=ValueError("合成最终写入失败")):
            g = self.store.generation
            before = copy.deepcopy(p)
            with self.assertRaisesRegex(ValueError, "合成最终写入失败"):
                draft.commit_plan_draft(self.store, old)
            self.assertEqual(before, p)
            self.assertEqual(g, self.store.generation)
        denied = dict(capture_source(self.store, self.entry),
                      verified=False, can_draft=False, reasons=["合成验证拒绝"])
        def proof(store, entry, *, verify=False):
            return denied if verify else capture_source(self.store, self.entry)
        with patch("electrochem_lab.workstation.source_anchor55.capture_source", side_effect=proof):
            before = copy.deepcopy(p)
            with self.assertRaisesRegex(ValueError, "合成验证拒绝"):
                draft.commit_plan_draft(self.store, old)
            self.assertEqual(before, p)
        self.store.set_research_task_state(self.task, "withdrawn", old["task_revision_id"],
                                           author="SYN 研究者", reason="明确不继续")
        with self.assertRaisesRegex(ValueError, "已处理"):
            draft.commit_plan_draft(self.store, old)
        self.assertFalse(p["extra55"]["plan_drafts"])

    def test_same_text_independent_tasks_and_historical_backlink(self):
        alternate = self.note_for(self.anchor, self.note["tasks"][0]["text"])
        other = alternate["tasks"][0]["id"]
        proposal = self.preview()
        plan_id = draft.commit_plan_draft(self.store, proposal)
        self.assertEqual(resolve_research_task(self.store.project, other)["state"], "open")
        initial = draft.source_for_plan(self.store.project, plan_id)

        # A new scientific evidence revision makes the old comparison historical.
        review = self.store.preview_condition_correction(
            self.eids[1], mode="actual", values=dict(protocol="i-t", conditions="27 °C"),
            actor="SYN 研究者", reason="合成复核")
        self.store.commit_condition_correction(review)
        with self.assertRaisesRegex(ValueError, "原比较当前不能"):
            draft.preview_plan_draft(self.store, other, question="是否需要补充对照？")
        current = draft.source_for_plan(self.store.project, plan_id)
        self.assertEqual(current, initial)
        target = self.folder / ("旧比较仍可回看" + self.store.suffix)
        self.store.save(target)
        self.store.open(target)
        self.assertEqual(draft.source_for_plan(self.store.project, plan_id), initial)
        self.assertFalse(capture_source(self.store, self.entry)["can_draft"])

    def test_draft_integrity_rejects_missing_plan_or_wrong_source(self):
        plan = draft.commit_plan_draft(self.store, self.preview())
        old = copy.deepcopy(self.store.project)
        del old["lab52"]["plans"][plan]
        with self.assertRaisesRegex(ValueError, "不能删除"):
            draft.validate_plan_drafts(old)
        old = copy.deepcopy(self.store.project)
        row = old["extra55"]["plan_drafts"][0]
        row["source_anchor"]["entry_id"] = "1" * 32
        row["digest"] = draft._digest({k: v for k, v in row.items() if k != "digest"})
        with self.assertRaisesRegex(ValueError, "原比较"):
            draft.validate_plan_drafts(old)
