"""Read-only presenter with real Qt controls and the public immutable projection."""
import os
import unittest
from dataclasses import replace
from importlib.util import find_spec

from electrochem_lab.v60.evidence import QuestionEvidence, ComparisonEvidence, HumanJudgement


def sample():
    comparison = ComparisonEvidence("compare-a", "abc", "snapshot-a", "def", True,
                                    "historical", "measured", 2.0, True)
    judgement = HumanJudgement("review-a", "compare-a", "tentative_support", "原记录依据",
                               "待做独立实验", True, "historical")
    return QuestionEvidence("project-a", "plan-a", "note-a", "task-a", "含 <b>原文</b> 的问题",
                            "formal", "", "run-c", "C 执行", "reference-a", "experiment-a",
                            "origin-a", "sha-a", 2.0, "uM", (comparison,), (judgement,))


@unittest.skipUnless(find_spec("PySide6"), "PySide6 unavailable")
class QuestionPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        if QApplication.instance() is None:
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from electrochem_lab.workstation.question_panel60 import QuestionPanel60
        self.w = QuestionPanel60()
        self.v = sample()
        self.w.set_projection(self.v)
        self.addCleanup(self.w.close)

    def content(self, index):
        return self.w.tabs.widget(index).toPlainText()

    def test_literal_user_text_and_identity_toggle(self):
        self.assertIn("<b>原文</b>", self.content(0))
        self.assertNotIn("project-a", self.content(0))
        self.w.show_ids.click()
        self.assertIn("project-a", self.content(0))
        self.assertIn("compare-a", self.content(1))
        self.assertIn("compare-a", self.content(2))
        self.w.show_ids.click()
        self.assertNotIn("compare-a", self.content(2))

    def test_frozen_historical_measurement_and_judgement_not_rewritten(self):
        self.assertIn("历史或失效", self.content(1))
        self.assertIn("原目标有双方共同实测记录", self.content(1))
        self.assertIn("历史或失效", self.content(2))
        self.assertIn("当时的判断：暂支持", self.content(2))
        self.assertIn("原记录依据", self.content(2))

    def test_switch_same_title_drops_old_rows_and_selection(self):
        self.w.tabs.setCurrentIndex(2)
        next_view = replace(self.v, plan_id="other", judgements=(), comparisons=(),
                            planned_target=0.0, execution_id=None, execution_name="旧执行")
        self.w.set_projection(next_view)
        self.assertEqual(0,self.w.tabs.currentIndex())
        self.assertIn("0.0 µM",self.content(0))
        self.assertNotIn("旧执行",self.content(0))
        self.assertNotIn("原记录依据",self.content(2))
        self.assertEqual("比较证据（0）",self.w.tabs.tabText(1))
        self.w.clear_projection("未能核对所选身份")
        self.assertIn("未能核对所选身份",self.content(0))
        self.assertNotIn("原文",self.content(0))
        self.assertFalse(self.w.show_ids.isEnabled())

    def test_neither_saved_nor_curve_means_exact_target(self):
        row = replace(self.v.comparisons[0], project_saved=False, whole_fit_state="pending_save",
                      target_state="not_met", selected_target=2.25, common_observed=False)
        self.w.set_projection(replace(self.v, comparisons=(row,)))
        page = self.content(1)
        for term in ("尚未正式保存", "待正式保存", "2.25 µM", "双方共同实测（冻结时）：无",
                     "原目标点实测要求未满足"):
            self.assertIn(term, page)
        self.assertNotIn("原目标有双方共同实测记录",page)

    def test_unknown_scope_does_not_present_a_point_or_affirm_a_unit(self):
        row = replace(self.v.comparisons[0], target_state="unknown",selected_target=999,
                      common_observed=True)
        self.w.set_projection(replace(self.v, comparisons=(row,)))
        self.assertNotIn("999",self.content(1))
        self.assertIn("所选浓度双方共同实测（冻结时）：待核",self.content(1))
        self.assertIn("原目标点证据待核",self.content(1))
        self.w.set_projection(None)
        self.assertIn("请先选择",self.content(0))
