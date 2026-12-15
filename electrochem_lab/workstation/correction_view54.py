"""5.4 condition/method correction. Request preview first; then explicit commit."""
from __future__ import annotations

from copy import deepcopy
import json

from PySide6 import QtCore as C, QtWidgets as W

from .actual_conditions531 import MODES
from .actual_conditions_view531 import ConditionDialog


def _evidence_text(data, *, confirmed):
    values = data.get("values") or {}
    parts = [
        "状态：" + MODES[data["mode"]],
        "条件：" + (values.get("conditions") or "未登记"),
        "方法：" + (values.get("protocol") or "未登记"),
    ]
    if values.get("parameters"):
        parts.append("参数：" + json.dumps(values["parameters"], ensure_ascii=False))
    parts.extend(("确认人：" + data["actor"], "依据：" + data["reason"]))
    if confirmed:
        parts += ["时间（UTC）：" + data["confirmed_utc"], "证据 ID：" + data["evidence_id"]]
    else:
        parts += ["尚未登记。以实际确认时刻生成证据编号。"]
    return "\n".join(parts)


def _impact_text(item):
    impact = item["impact"]
    lines = []
    if not impact["scientific_values_changed"]:
        lines.append("条件、方法及确认范围不变。本次只更正依据；正式输出仍须使用新依据重算。")
    lines.append("以登记的来源关系核对。未关联的其他实验不随本次更正作废。")
    counts = (("runs", "分析运行"), ("fits", "标曲"), ("comparisons", "已保存对照"),
              ("tracked_exports", "登记过的计算导出"))
    lines.append(" · ".join(label + " " + str(len(impact[key])) for key, label in counts))
    lines.append(f'可定位本实验的曲线：{len(impact["dataset_ids"])} 条；登记不会自动重算。')
    lines.append("受影响的旧记录保留，不回写。已导出文件不会被修改，也不能撤回。"
                 "未记录来源的外部文件不在此清单。")
    for key, label in counts:
        if not impact[key]:
            continue
        lines.append("")
        lines.append(label)
        for row in impact[key]:
            info = [row.get("name", ""), row.get("at", ""), row["id"]]
            if key == "runs" and row["already_history"]:
                info.append("本来就不采用当前依据")
            if key in ("runs", "fits"):
                info.append(f'{len(row["dataset_ids"])}/{row["total_inputs"]} 个输入受影响')
            if key == "tracked_exports" and row.get("sha256"):
                info.append("SHA-256 " + row["sha256"])
            lines.append(" · ".join(part for part in info if part))
    return "\n".join(lines)


def _read_box(name, text=""):
    q = W.QPlainTextEdit()
    q.setObjectName(name)
    q.setReadOnly(True)
    q.setMinimumHeight(60)
    q.setPlainText(text)
    return q


class CorrectionDialog(ConditionDialog):
    """Standard condition input, plus a stable read-only review and history."""

    def __init__(self, service, record_id, parent=None):
        super().__init__(service, record_id, parent)
        self.setWindowTitle("登记更正 · 实际条件与方法")
        self.setObjectName("correction54Dialog")
        self.feedback.setTextFormat(C.Qt.TextFormat.PlainText)
        self.commit.setText("预览更正影响")
        self.commit.setObjectName("correction54Preview")
        self.attest.setText("已核对本次真实的执行依据。先预览，不直接登记。")
        self.outcome = None
        self.proposal = None

        review = W.QWidget()
        pane = W.QVBoxLayout(review)
        pane.setContentsMargins(5, 6, 5, 6)
        splitter = W.QSplitter(C.Qt.Orientation.Horizontal)
        self.previous = _read_box("correction54Previous")
        self.proposed = _read_box("correction54Proposed")
        for title, content in (("更正前（当时保存）", self.previous), ("更正后（拟登记）", self.proposed)):
            column = W.QWidget()
            col = W.QVBoxLayout(column)
            col.setContentsMargins(3, 2, 3, 2)
            col.addWidget(W.QLabel(title))
            col.addWidget(content, 1)
            splitter.addWidget(column)
        pane.addWidget(splitter, 2)
        pane.addWidget(W.QLabel("影响范围与后续重算"))
        self.impact = _read_box("correction54Impact", "请先填写本次更正，再预览影响。")
        pane.addWidget(self.impact, 3)
        self.confirm_review = W.QPushButton("确认登记更正")
        self.confirm_review.setAutoDefault(False)
        self.confirm_review.setObjectName("correction54Commit")
        self.confirm_review.setEnabled(False)
        self.confirm_review.clicked.connect(self._publish)
        pane.addWidget(self.confirm_review, 0, C.Qt.AlignmentFlag.AlignRight)
        self._review = self.tabs.addTab(review, "更正前后与影响")

        getter = getattr(service, "condition_corrections", None)
        if getter is not None:
            entries = getter(record_id)
        else:
            with service._lock:
                entries = deepcopy([e for e in service.project["extra54"]["corrections"]
                                    if e["record_id"] == record_id])
        history = []
        for e in reversed(entries):
            history.append(f'更正 {e["id"]} · {e["at"]}')
            history.append("更正前\n" + _evidence_text(e["previous"], confirmed=True))
            history.append("更正后\n" + _evidence_text(e["new"], confirmed=True))
            history.append(_impact_text(e))
            history.append("")
        self.history = _read_box("correction54History", "\n\n".join(history) or "本次实验暂无 5.4 更正。旧版依据仍可回看。")
        self.tabs.addTab(self.history, "更正历史")
        self.feedback.setText("只更正实际条件和方法。不修改采集、样品、电极或制备批次的身份。")

    def _clear_preview(self):
        self.proposal = None
        self.confirm_review.setEnabled(False)
        self.previous.clear()
        self.proposed.clear()
        self.impact.setPlainText("输入改变后请重新预览。尚未登记更正。")

    def _reset_attest(self):
        super()._reset_attest()
        if hasattr(self, "confirm_review"):
            self._clear_preview()

    def _args(self):
        mode = self.mode.currentData()
        values = None
        if mode != "as_planned":
            values = {}
            for key, val in (("conditions", self.free.toPlainText()), ("protocol", self.protocol.text())):
                if val.strip():
                    values[key] = val
            params = self.parameters.values()
            if params:
                values["parameters"] = params
        return dict(mode=mode, values=values, actor=self.actor.text(), reason=self.reason.text())

    def _commit(self):
        """Inherited preview button reaches this override; do not use 5.3.1 write."""
        if not self.commit.isEnabled():
            return
        try:
            with self.service._lock:
                if (self.service.project is not self._original_project
                        or self.service.condition_evidence(self.record_id) != self._before):
                    raise ValueError("本实验依据已经改变。请取消并重开更正面板。")
                data = self.service.preview_condition_correction(self.record_id, **self._args())
            self.proposal = data
            self.previous.setPlainText(_evidence_text(data["previous"], confirmed=True))
            self.proposed.setPlainText(_evidence_text(data["new"], confirmed=False))
            self.impact.setPlainText(_impact_text(data))
            self.confirm_review.setEnabled(True)
            self.tabs.setCurrentIndex(self._review)
            self.feedback.setText("请核对影响。只有点击「确认登记更正」才保存新依据。")
        except (KeyError, TypeError, ValueError) as exc:
            self._clear_preview()
            self.feedback.setText(str(exc))

    def _publish(self):
        if self.proposal is None or not self.confirm_review.isEnabled():
            return
        try:
            with self.service._lock:
                if self.service.project is not self._original_project:
                    raise ValueError("工程已切换，请重开更正面板。")
                self.confirm_review.setEnabled(False)
                self.outcome = self.service.commit_condition_correction(self.proposal)
        except (KeyError, TypeError, ValueError) as exc:
            self._clear_preview()
            self.feedback.setText(str(exc))
            return
        self.evidence = deepcopy(self.outcome["new"])
        self.accept()
