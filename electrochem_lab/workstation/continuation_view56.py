"""First execution review for one explicitly selected follow-up plan."""
from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QPlainTextEdit, QStackedWidget,
    QTabWidget, QVBoxLayout, QWidget,
)

from .research_view55 import _bounded_dialog, _button, _label


_SOURCE = {
    "eligible": "原比较当前可作为依据",
    "current": "原比较当前可作为依据",
    "historical": "原比较仅供历史回查",
    "stale": "原比较依据已变更",
    "unverified": "原比较尚待核验",
    "unavailable": "原比较无法核对",
    "blocked": "原比较资格未通过",
    "method_unavailable": "原比较方法依据待核",
    "verification_failed": "原比较来源核验未通过",
}
_ACTUAL = {
    "as_planned": "明确确认按计划执行",
    "actual": "已确认实际值",
    "partial": "只确认了部分实际值",
    "unconfirmed": "未确认实际执行条件",
    "review": "实际凭证需要复核",
}
_SCOPE = (
    "仅创建一条新执行记录，冻结这份计划作为参照。实际条件与方法不从计划写入，"
    "不复制样品、电极、制备批次、采集或文件，也不计算或导出。"
)


def _plain_box(name, text=""):
    box = QPlainTextEdit()
    box.setObjectName(name)
    box.setReadOnly(True)
    box.setPlainText(text)
    return box


def _lines(*text):
    return "\n".join(str(t) for t in text if t)


def _param_lines(rows):
    return "；".join(f'{p["name"]} = {p["value"]} {p.get("unit", "")}'.rstrip()
                    for p in (rows or [])) or "留空"


def _plan_text(row, *, method_version=None):
    return _lines(
        "名称：" + (row.get("name") or "未登记"),
        "研究问题：" + (row.get("purpose") or "未登记"),
        "拟定条件：" + (row.get("conditions") or "留空"),
        "拟定方法：" + (row.get("method") or "留空"),
        "方法版本：" + (method_version or "未登记"),
        "计划参数：" + _param_lines(row.get("parameters")),
    )


def _warning_lines(values):
    if isinstance(values, str):
        values = (values,)
    return "\n".join("• " + str(v) for v in values if v)


class ContinuationDialog56(QDialog):
    """The only write in this dialog is a confirmed, service-validated start."""

    def __init__(self, service, plan_id, parent=None, *, open_plan=None, open_comparison=None,
                 open_record=None):
        super().__init__(parent)
        self.service, self.plan_id = service, plan_id
        self.outcome = None
        self._proposal = None
        self._committing = False
        self._open_plan = open_plan
        self._open_comparison = open_comparison
        self._open_record = open_record
        _bounded_dialog(self, "后续计划 · 首次执行前审阅", 910, 675)
        layout = QVBoxLayout(self)
        self.state = _label(name="c56_state")
        self.state.setStyleSheet("color:#164d65;background:#e6f2f8;padding:6px;")
        layout.addWidget(self.state)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.tabs = QTabWidget()
        self.stack.addWidget(self.tabs)
        self.summary = _plain_box("c56_summary")
        self.tabs.addTab(self.summary, "待验证问题与状态")

        plans = QWidget()
        both = QHBoxLayout(plans)
        for attr, title in (("initial", "生成时的计划意图"), ("current", "这次要审阅的当前计划")):
            col = QVBoxLayout()
            col.addWidget(_label(title))
            edit = _plain_box("c56_" + attr)
            setattr(self, attr, edit)
            col.addWidget(edit, 1)
            both.addLayout(col, 1)
        self.tabs.addTab(plans, "初始计划 / 当前计划")

        executions = QWidget()
        exe_layout = QVBoxLayout(executions)
        combo_row = QHBoxLayout()
        self.executions = QComboBox()
        self.executions.setObjectName("c56_executions")
        self.executions.setMinimumContentsLength(9)
        self.executions.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.executions.currentIndexChanged.connect(self._show_execution)
        combo_row.addWidget(self.executions, 1)
        self.record_btn = _button("打开所选执行记录", "c56_open_record", self._record)
        combo_row.addWidget(self.record_btn)
        exe_layout.addLayout(combo_row)
        self.actual = _plain_box("c56_actual")
        exe_layout.addWidget(self.actual, 1)
        self.tabs.addTab(executions, "执行与实际条件")

        preview = QWidget()
        pv = QVBoxLayout(preview)
        pv.addWidget(_label("当前仍未写入。只有明确勾选并确认后才创建执行记录。"))
        self.review = _plain_box("c56_preview_data")
        pv.addWidget(self.review, 1)
        self.approve = QCheckBox("我确认：开始本计划，实际条件仍待确认")
        self.approve.setObjectName("c56_approve")
        self.approve.toggled.connect(self._update_buttons)
        pv.addWidget(self.approve)
        self.stack.addWidget(preview)

        links = QHBoxLayout()
        self.plan_btn = _button("打开当前计划", "c56_open_plan", self._plan)
        self.source_btn = _button("回看准确的原比较", "c56_open_comparison", self._comparison)
        links.addWidget(self.plan_btn)
        links.addWidget(self.source_btn)
        links.addStretch()
        layout.addLayout(links)
        self.message = _label(name="c56_message")
        layout.addWidget(self.message)
        actions = QHBoxLayout()
        actions.addStretch()
        self.preview_btn = _button("预览启动，不写入", "c56_preview", self._preview)
        self.back_btn = _button("返回审阅", "c56_back", self._back)
        self.start_btn = _button("确认登记执行", "c56_start", self._start)
        self.start_btn.setStyleSheet("QPushButton:enabled {background:#126c79;color:white;}")
        self.close_btn = _button("关闭", "c56_close", self.reject)
        for button in (self.preview_btn, self.back_btn, self.start_btn, self.close_btn):
            actions.addWidget(button)
        layout.addLayout(actions)
        self._report = {}
        self.refresh()

    @property
    def _lineage(self):
        return self._report.get("lineage") or {}

    @property
    def _anchor(self):
        return self._lineage.get("source_anchor") or {}

    def refresh(self):
        """Reading the report does not assert that external originals were inspected."""
        self._report = deepcopy(self.service.inspect_continuation(self.plan_id, verify=False))
        plan = self._report["current_plan"]
        source = self._report.get("source_status") or {}
        actual_rows = self._report.get("executions") or []
        blockers = self._report.get("blockers") or []
        can_start = self._report.get("can_start") is True and not actual_rows and not blockers
        caption = ("待首次执行 · 提交时再次核验" if can_start else
                   "已有执行 · 查看进度，不重复启动" if actual_rows else "只读审阅 · 暂不能启动")
        source_label = _SOURCE.get(source.get("status"), "原比较资格待核")
        reasons = list(dict.fromkeys([*blockers, *self._report.get("reasons", ()),
                                      *source.get("reasons", ())]))
        self.state.setText(f'{plan.get("name") or "后续计划"}  |  {caption}')
        task = self._report.get("source_task") or {}
        self.summary.setPlainText(_lines(
            "原待验证项：" + (task.get("text") or "无可核对待办"),
            "当前研究问题：" + (plan.get("purpose") or "未填写"),
            "准确的来源比较：" + (self._anchor.get("entry_id") or "无法核对"),
            "依据状态：" + source_label,
            "此处为登记状态。创建执行前会重新核对冻结来源。",
            "当前执行：" + (f"已登记 {len(actual_rows)} 条，请核对实际记录。" if actual_rows else
                            "尚无执行记录，实际条件没有确认。"),
            "需处理：" if reasons else "",
            _warning_lines(reasons),
            _warning_lines(self._report.get("warnings") or []),
            _SCOPE,
        ))
        self.initial.setPlainText(_plan_text(self._lineage.get("initial") or {},
                                             method_version=self._lineage.get("method_version")))
        self.current.setPlainText(_lines(
            _plan_text(plan, method_version=plan.get("method_version")),
            "这些是当前拟定值，不是实际执行条件。",
            "当前已编辑，未改写生成时的计划来路。" if self._lineage.get("current_edited") else "",
        ))
        self.executions.blockSignals(True)
        try:
            self.executions.clear()
            self.executions.addItem("选择一条已登记执行…" if actual_rows else "尚无执行记录", None)
            for row in actual_rows:
                rid = row["record_id"]
                state = _ACTUAL.get(row.get("condition_status"), "实际待核")
                self.executions.addItem(f'{row.get("name") or rid[:12]} · {state}', rid)
                self.executions.setItemData(self.executions.count()-1, rid, Qt.ItemDataRole.ToolTipRole)
        finally:
            self.executions.blockSignals(False)
        self._show_execution()
        self._update_buttons()

    def _selected_execution(self):
        selected = self.executions.currentData()
        return next((row for row in self._report.get("executions", ()) if row["record_id"] == selected), None)

    def _show_execution(self, *_):
        row = self._selected_execution()
        self.record_btn.setEnabled(bool(row and self._open_record))
        if row is None:
            self.actual.setPlainText(
                "请先选择确切的已登记执行；计划不是实际。" if self._report.get("executions") else
                "未创建执行记录，也没有已确认的实际条件、方法或采集。")
            return
        status = row.get("condition_status")
        evidence = (row.get("actual_evidence") or {}) if (
            row.get("has_confirmed_actual") is True or status == "partial") else {}
        values = evidence.get("values") or {}
        self.actual.setPlainText(_lines(
            "执行记录 ID：" + row["record_id"],
            "确认状态：" + _ACTUAL.get(status, "实际待核"),
            "已确认条件：" + (values.get("conditions") or "无已确认文字"),
            "已确认方法：" + (values.get("protocol") or "未确认"),
            "已确认参数：" + _param_lines(values.get("parameters")),
            "确认凭证：" + (evidence.get("evidence_id") or "未登记"),
        ))

    def _can_start(self):
        return (self._report.get("can_start") is True and not self._report.get("executions")
                and not self._report.get("blockers"))

    def _update_buttons(self, *_):
        reviewing = self.stack.currentIndex() == 1
        self.preview_btn.setVisible(not reviewing)
        self.preview_btn.setEnabled(self._can_start())
        self.back_btn.setVisible(reviewing)
        self.start_btn.setVisible(reviewing)
        self.start_btn.setEnabled(bool(reviewing and self._proposal and self.approve.isChecked()
                                       and not self._committing))
        self.plan_btn.setVisible(bool(self._open_plan) and not reviewing)
        self.source_btn.setVisible(bool(self._open_comparison and self._anchor.get("entry_id")) and not reviewing)

    def _open(self, callback, stable_id):
        if callback and stable_id:
            self.reject()
            callback(stable_id)

    def _plan(self):
        self._open(self._open_plan, self.plan_id)

    def _comparison(self):
        self._open(self._open_comparison, self._anchor.get("entry_id"))

    def _record(self):
        row = self._selected_execution()
        self._open(self._open_record, row["record_id"] if row else None)

    def _preview(self):
        if not self._can_start():
            return
        self._proposal = None
        self.approve.setChecked(False)
        self.message.clear()
        try:
            proposal = self.service.preview_continuation(self.plan_id)
            intent = proposal["intent"]
            if (proposal["plan_id"] != self.plan_id or not proposal.get("token")
                    or intent["plan_id"] != self.plan_id
                    or proposal["entry_id"] != self._anchor.get("entry_id")):
                raise ValueError("预览与所选计划不一致，未发起执行。")
            if proposal["generation"] != self._report["generation"]:
                self.refresh()
                raise ValueError("选中计划或工程已变化，请重新查看后预览。")
            plan = proposal["plan"]
            self.review.setPlainText(_lines(
                "即将登记的执行名称：" + intent["name"],
                "研究问题：" + (intent.get("purpose") or "未填写"),
                "新执行状态：" + intent["status"],
                "仅作为冻结计划参照：",
                _plan_text(plan, method_version=self._report["current_plan"].get("method_version")),
                "实际执行条件：未确认。",
                _SCOPE,
                _warning_lines(proposal.get("warnings") or []),
            ))
            self._proposal = deepcopy(proposal)
            self.stack.setCurrentIndex(1)
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self.message.setText(str(exc))
        self._update_buttons()

    def _back(self):
        self._proposal = None
        self.approve.setChecked(False)
        self.stack.setCurrentIndex(0)
        self.message.clear()
        self.refresh()

    def _start(self):
        if (self.stack.currentIndex() != 1 or not self._proposal or not self.approve.isChecked()
                or self._committing):
            return
        self._committing = True
        self._update_buttons()
        try:
            result = self.service.start_continuation(deepcopy(self._proposal))
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self._proposal = None
            self.approve.setChecked(False)
            self.message.setText(str(exc))
        else:
            self.outcome = {"plan_id": self.plan_id, "experiment_id": result} if isinstance(result, str) else deepcopy(result)
            self._proposal = None
            self.accept()
        finally:
            self._committing = False
            self._update_buttons()
