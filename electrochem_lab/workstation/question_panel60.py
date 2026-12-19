"""Phase 6.0/1: read-only presentation. No project, file, or service access."""
from html import escape

from PySide6.QtGui import QTextOption
from PySide6.QtWidgets import QCheckBox, QTabWidget, QTextBrowser, QVBoxLayout, QWidget


STAGE = {"plan": "计划待执行", "handoff": "执行交接待核", "fit": "待选曲线与拟合",
         "prepare": "可准备 A/C 比较", "pending": "会话比较待保存", "formal": "已有正式比较",
         "blocked": "当前证据待核"}
FIT = {"current": "当前可核", "historical": "历史或失效，需复核",
       "unknown": "待核", "pending_save": "待正式保存"}
POINT = {"measured": "原目标有双方共同实测记录", "not_met": "原目标点实测要求未满足",
         "not_specified": "原计划未指定目标点", "unknown": "原目标点证据待核"}
DECISION = {"tentative_support": "暂支持", "tentative_no_support": "暂不支持",
            "unresolved": "仍缺证据"}
CSS = """<style>body {color:#233648;font-family:'Microsoft YaHei UI',sans-serif;}
h3 {font-size:13pt;color:#175952;margin:8px 0 4px;}
p {margin:4px 0 6px;} .key {color:#4d636a;} .note {color:#52656e;}
</style>"""


def _text(value):
    if value is None or value == "":
        return "未登记"
    return escape(str(value)).replace("\n", "<br>")


def _row(key, value):
    return '<p><span class="key">'+escape(key)+'：</span>'+_text(value)+'</p>'


def _tri(value, yes, no):
    return yes if value is True else no if value is False else "待核"


def _stage(mapping, key):
    return mapping.get(key, "待核（未识别状态）")


def _level(value, unit):
    if value is None or value == "":
        return "未指定"
    unit = {"uM": "µM", "umol/L": "µmol/L"}.get(unit, unit)  # glyph only; no unit conversion
    return f"{value} {unit}" if unit else f"{value}（单位待核）"


class QuestionPanel60(QWidget):
    """One explicit question, one immutable projection. No inference from labels."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("p600_question_panel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        self.tabs = QTabWidget(self)
        self.tabs.setAccessibleName("研究问题只读摘要")
        self._pages = []
        for name, caption in (("overview", "原问题"), ("comparisons", "比较证据"),
                              ("judgements", "人工判断")):
            page = QTextBrowser(self.tabs)
            page.setObjectName("p600_" + name)
            page.setAccessibleName(caption)
            page.setOpenLinks(False)
            page.setOpenExternalLinks(False)
            page.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
            self.tabs.addTab(page, caption)
            self._pages.append(page)
        self.show_ids = QCheckBox("显示完整溯源编号", self)
        self.show_ids.setToolTip("仅展示工程内身份与摘要，不更改任何记录。")
        self.show_ids.toggled.connect(self._render)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.show_ids)
        self.clear_projection()

    def clear_projection(self, message="请先选择一个研究问题。"):
        self._view = None
        self._message = message or "未能读取所选问题。"
        self.tabs.setCurrentIndex(0)
        self._render()

    def set_projection(self, view):
        if view is None:
            self.clear_projection()
            return
        same_question = (self._view is not None and
            (view.project_id, view.plan_id) == (self._view.project_id, self._view.plan_id))
        self._view = view
        if not same_question:
            self.tabs.setCurrentIndex(0)
        self._render()

    def _render(self, *_):
        v = self._view
        ids = self.show_ids.isChecked()
        self.show_ids.setEnabled(v is not None)
        if v is None:
            blocks = ["<h3>研究问题</h3><p>"+_text(self._message)+"</p>", "<p>无所选问题。</p>",
                      "<p>无所选问题。</p>"]
            counts = ("比较证据", "人工判断")
        else:
            first = ["<h3>原研究问题</h3><p>"+_text(v.question)+"</p>",
                     _row("当前进度", _stage(STAGE, v.stage))]
            if v.reason:
                first.append(_row("进度说明", v.reason))
            first += [_row("原计划目标", _level(v.planned_target, v.concentration_unit)),
                      _row("关联的实验执行", v.execution_name if v.execution_id else "未确认关联"),
                      '<p class="note">实验计划不等于实际完成；以下证据与人工判断分开查看。</p>']
            if ids:
                first += [_row(k, val) for k, val in (
                    ("项目 ID", v.project_id), ("计划 ID", v.plan_id), ("研究记录 ID", v.note_id),
                    ("任务 ID", v.task_id), ("执行 ID", v.execution_id),
                    ("原参照 ID", v.reference_id), ("原参照实验 ID", v.reference_experiment_id),
                    ("原比较 ID", v.origin_entry_id), ("原比较摘要", v.origin_entry_digest))]
            evidence = []
            for n, item in enumerate(v.comparisons, 1):
                evidence += [f"<h3>比较记录 {n}</h3>",
                    _row("工程保存", _tri(item.project_saved, "已正式保存", "尚未正式保存")),
                    _row("整条标曲", _stage(FIT, item.whole_fit_state)),
                    _row("本条对照浓度", "待核（浓度或单位未确认）" if item.target_state == "unknown" else _level(item.selected_target, v.concentration_unit)),
                    _row("所选浓度双方共同实测（冻结时）", _tri(item.common_observed, "有", "无") if item.target_state != "unknown" else "待核"),
                    _row("原计划目标点（冻结时）", _stage(POINT, item.target_state))]
                if ids:
                    evidence += [_row(k, val) for k, val in (("比较 ID", item.entry_id),
                        ("比较摘要", item.entry_digest), ("快照 ID", item.snapshot_id),
                        ("快照摘要", item.snapshot_digest))]
            if evidence:
                evidence.insert(0,'<p class="note">整条标曲可核，不等于目标点已实测。模型估计不能替代实测；冻结时有记录，不等于现在仍有效。</p>')
            else:
                evidence = ["<p>此问题暂无可列出的比较记录。</p>"]
            human = []
            for n, item in enumerate(v.judgements, 1):
                # Human statement is historical text; never reclassify it from scientific status.
                human += [f"<h3>人工记录 {n}</h3>", _row("当时的判断", _stage(DECISION, item.decision)),
                          _row("判断依据", item.basis), _row("仍缺的证据", item.gap),
                          _row("证据状态", _stage(FIT,item.evidence_state)),
                          _row("工程保存", _tri(item.project_saved, "已正式保存", "尚未正式保存"))]
                if ids:
                    human += [_row("人工复核 ID",item.review_id), _row("依据的比较 ID",item.entry_id)]
            if human:
                human.insert(0, '<p class="note">这里保留研究者当时的判断；不会随标曲更正自动改写。</p>')
            else:
                human = ["<p>尚无人工判断；软件不会代为下结论。</p>"]
            blocks = ["".join(first), "".join(evidence), "".join(human)]
            counts = (f"比较证据（{len(v.comparisons)}）", f"人工判断（{len(v.judgements)}）")
        for i, (page, block) in enumerate(zip(self._pages, blocks)):
            page.setHtml(CSS+block)
            if i:
                self.tabs.setTabText(i, counts[i-1])
