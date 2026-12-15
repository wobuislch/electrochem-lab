"""Qt confirmation UI used only by the 5.3.1 preview."""
from __future__ import annotations

from copy import deepcopy
import json

from PySide6 import QtWidgets as W
from .actual_conditions531 import MODES, planned_conflicts, validate_evidence
from .lab_forms52 import caption
from .lab_matrix52 import StructuredTable


def _reader(value, name):
    widget = W.QPlainTextEdit()
    widget.setObjectName(name)
    widget.setReadOnly(True)
    widget.setMinimumHeight(110)
    widget.setPlainText(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2))
    return widget


class ConditionDialog(W.QDialog):
    """Opening and switching modes never write. Commit requires explicit attestation."""

    def __init__(self, service, record_id, parent=None):
        super().__init__(parent)
        self.service, self.record_id = service, record_id
        with service._lock:
            self._original_project = service.project
            self._before = deepcopy(service.project["extra531"]["facts"].get(record_id))
            record = service.lab.get("record", record_id)
            validate_evidence(self._before, record)
        self.evidence = None
        self.setWindowTitle("确认实际实验条件 · 以本次执行为准")
        self.resize(700, 630)
        if self.screen():
            self.resize(self.size().boundedTo(self.screen().availableGeometry().size() * .94))
        heading = W.QLabel("实验：" + caption(record))
        heading.setWordWrap(True)
        heading.setToolTip("实验内部 ID：" + record_id)
        layout = W.QVBoxLayout(self)
        layout.addWidget(heading)

        self.mode = W.QComboBox()
        self.mode.setObjectName("conditions531Mode")
        self.mode.addItem("请选择确认方式…", None)
        for key, text in MODES.items():
            self.mode.addItem(text, key)
        info = W.QFormLayout()
        info.addRow("确认方式", self.mode)
        layout.addLayout(info)

        self.tabs = W.QTabWidget()
        prefer = self._before
        if prefer is None:
            first = "暂无已确认条件。旧文字、制备条件或计划值均不等于本次实际条件。"
        else:
            first = (f'{MODES[prefer["mode"]]} · {prefer["confirmed_utc"]} UTC\n'
                     f'确认人：{prefer["actor"]}\n依据：{prefer["reason"]}\n'
                     + json.dumps(prefer["values"], ensure_ascii=False, indent=2))
        self.tabs.addTab(_reader(first, "conditions531Existing"), "已有确认")
        plan = record.get("planned_snapshot") or {}
        self._has_plan = bool(plan)
        self._plan_conflicts = planned_conflicts(record, plan)
        planned = {label: plan[k] for k, label in (("conditions", "条件"),
                                                   ("method", "方法"), ("parameters", "参数"))
                   if plan.get(k) not in (None, "", [])}
        plan_text = (f'计划：{caption(plan)}，启动时版本 {plan.get("updated_utc", "日期未填写")}\n'
                     + json.dumps(planned, ensure_ascii=False, indent=2)
                     if plan else "没有启动时冻结的计划，不能使用「明确按计划执行」。")
        self.tabs.addTab(_reader(plan_text, "conditions531Plan"), "启动时计划")
        form, self.inputs = W.QWidget(), W.QWidget()
        scroller = W.QScrollArea()
        scroller.setWidgetResizable(True)
        scroller.setWidget(form)
        details = W.QVBoxLayout(form)
        form_ = W.QFormLayout(self.inputs)
        details.addWidget(self.inputs, 1)
        self.free = W.QPlainTextEdit()
        self.free.setObjectName("conditions531Text")
        self.free.setPlaceholderText("只填本次能证实的实际条件，例如实验记录中的温度或介质")
        self.free.setFixedHeight(58)
        self.protocol = W.QLineEdit()
        self.protocol.setObjectName("conditions531Protocol")
        self.protocol.setPlaceholderText("可选，填写可核的实际方法；原有方法文字未自动带入")
        self.parameters = StructuredTable("conditions531Parameters", [])
        self.parameters.setObjectName("conditions531Parameters")
        self.parameters.setMinimumHeight(90)
        self.parameters.setMaximumHeight(140)
        form_.addRow("实际条件", self.free)
        form_.addRow("实际方法", self.protocol)
        form_.addRow(self.parameters.bar("conditionParameter531"))
        form_.addRow(self.parameters)
        details.addStretch()
        self.tabs.addTab(scroller, "填写实际值")
        legacy = {label: record[k] for k, label in (
            ("conditions", "旧文字条件"), ("parameters", "旧参数"),
            ("protocol", "登记方法"), ("temperature", "旧温度"), ("potential", "旧电位"))
            if record.get(k) not in (None, "", [])}
        legacy_text = ("保留旧记录供核对，不自动作为本次实际证据。\n\n" +
                       json.dumps(legacy, ensure_ascii=False, indent=2))
        self.tabs.addTab(_reader(legacy_text, "conditions531Legacy"), "原记录 · 未确认文本")
        layout.addWidget(self.tabs, 1)

        fields = W.QFormLayout()
        self.actor = W.QLineEdit()
        self.actor.setObjectName("conditions531Actor")
        self.actor.setMaxLength(80)
        self.reason = W.QLineEdit()
        self.reason.setObjectName("conditions531Reason")
        self.reason.setPlaceholderText("例如：纸质记录编号、仪器记录或当时观察；部分确认请说明尚缺什么")
        self.reason.setMaxLength(2000)
        fields.addRow("确认人", self.actor)
        fields.addRow("依据与说明", self.reason)
        layout.addLayout(fields)
        self.attest = W.QCheckBox("已核对本次实际执行，并确认所选范围。")
        self.attest.setObjectName("conditions531Attest")
        layout.addWidget(self.attest)
        self.feedback = W.QLabel()
        self.feedback.setObjectName("conditions531Feedback")
        self.feedback.setWordWrap(True)
        layout.addWidget(self.feedback)
        footer = W.QDialogButtonBox()
        self.commit = footer.addButton("确认并登记", W.QDialogButtonBox.ButtonRole.AcceptRole)
        self.commit.setObjectName("conditions531Commit")
        self.commit.setAutoDefault(False)
        leave = footer.addButton("取消", W.QDialogButtonBox.ButtonRole.RejectRole)
        leave.setAutoDefault(False)
        layout.addWidget(footer)
        self.commit.clicked.connect(self._commit)
        footer.rejected.connect(self.reject)
        self.mode.currentIndexChanged.connect(self._mode)
        for change in (self.free.textChanged, self.protocol.textChanged, self.parameters.edited,
                       self.reason.textChanged, self.actor.textChanged):
            change.connect(self._reset_attest)
        self.attest.toggled.connect(self._gate)
        self._mode()

    def _reset_attest(self):
        self.attest.setChecked(False)
        self._gate()

    def _gate(self):
        mode = self.mode.currentData()
        eligible = mode != "as_planned" or (self._has_plan and not self._plan_conflicts)
        self.commit.setEnabled(bool(mode and eligible and self.attest.isChecked()
                                    and self.actor.text().strip() and self.reason.text().strip()))

    def _mode(self):
        mode = self.mode.currentData()
        self.inputs.setEnabled(mode in ("actual", "partial"))
        if mode == "as_planned":
            self.tabs.setCurrentIndex(1)
            text = "仅登记所示冻结计划的条件、参数和方法。请确认确实按计划执行。"
            if not self._has_plan:
                text = "没有启动时冻结的计划。请登记实际条件或部分条件。"
            elif self._plan_conflicts:
                text = "原执行记录和启动计划的文字有差异：" + "、".join(self._plan_conflicts)
                text += "。不能确认按计划执行，请核对后填写实际或部分条件。"
        elif mode == "partial":
            self.tabs.setCurrentIndex(2)
            text = "只登记已确认项。其他内容仍待核，不能作为普通比较输出。"
        elif mode == "actual":
            self.tabs.setCurrentIndex(2)
            text = "如实填写实际条件。未核清全部计划条件时，请选择「部分确认」。"
        else:
            self.tabs.setCurrentIndex(0)
            text = "旧记录不变。先选择核对方式；关闭或取消不会登记。"
        self.feedback.setText(text)
        self._reset_attest()

    def _commit(self):
        if not self.commit.isEnabled():
            return
        try:
            mode = self.mode.currentData()
            values = None
            if mode != "as_planned":
                # No input copied from the old record or the planned snapshot.
                values = {}
                for key, val in (("conditions", self.free.toPlainText()), ("protocol", self.protocol.text())):
                    if val.strip():
                        values[key] = val
                entries = self.parameters.values()
                if entries:
                    values["parameters"] = entries
            with self.service._lock:
                if (self.service.project is not self._original_project
                        or self.service.project["extra531"]["facts"].get(self.record_id) != self._before):
                    raise ValueError("本实验的依据已变化。请取消并重开，再核对。")
                self.evidence = self.service.confirm_conditions(
                    self.record_id, mode=mode, values=values,
                    actor=self.actor.text(), reason=self.reason.text())
        except (KeyError, TypeError, ValueError) as exc:
            self.feedback.setText(str(exc))
            self._reset_attest()
            return
        self.accept()
