"""5.4 point-evidence reader. It does not change fit or export eligibility."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import PureWindowsPath

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QScrollArea, QVBoxLayout, QWidget

from .compare_policy531 import inspected_facts
from .compare_output53 import CONDITION_LABELS, evidence, fmt, ordered_pair, source_facts
from .compare_view53 import CompareDialog, _label


_FIELD_NAMES = {
    "conditions": "实际条件", "condition_evidence": "条件凭证", "condition_status": "条件确认状态",
    "actual_protocol": "实验方法", "protocol": "实验方法", "method": "实验方法",
    "sample": "样品", "sample_id": "样品", "sample_code": "样品编号",
    "electrode": "电极", "electrode_id": "电极", "electrode_code": "电极编号",
    "batch": "制备批次", "batch_id": "制备批次", "batch_status": "制备状态",
    "record": "实验记录", "record_id": "实验记录", "record_status": "实验状态",
    "experiment": "实验", "experiment_id": "实验",
    "acquisition": "采集", "acquisition_id": "采集", "acquisition_status": "采集状态",
    "sha256": "文件摘要", "filename": "源文件", "raw_referenced_name": "源文件",
    "repeat_kind": "重复层级", "repeat_type": "重复层级", "repeat_id": "重复编号",
}
_UNITS = {"uA": "µA", "uM": "µM", "uV": "µV", "umol/L": "µmol/L"}


def _compact(value):
    return " ".join(str(value or "").split())


def _unit(value):
    return _UNITS.get(value, value)


def _basename(value):
    return PureWindowsPath(str(value)).name if value else ""


def _short(value, limit=22):
    value = _compact(value)
    return value[:limit-1] + "…" if len(value) > limit else value


def _identity(row, name):
    code = _compact(row.get(name + "_code"))
    label = _compact(row.get(name))
    if code and label and code != label:
        return f"{code} · {label}"
    return code or label or _short(row.get(name + "_id")) or "未登记"


def _conditions(text, parameters):
    values = [_compact(text)] if _compact(text) else []
    for row in parameters:
        values.append(" ".join(_compact(row.get(k)) for k in ("name", "value", "unit")).strip())
    return "；".join(values) or "无已确认实际值"


def _now_facts(row, record_id):
    # A current ledger check is not an analysis-time freeze. Require a genuine
    # explicit attestation bound to this execution and do not reuse old text.
    raw = row.get("condition_evidence")
    mode, facts = inspected_facts(raw, row.get("experiment_id") or row.get("record_id") or record_id)
    protocol = _compact(facts.get("protocol"))
    method = row.get("actual_protocol")
    # Prefer the attestation (it is the proof). If the provider also supplies an
    # explicit method, a contradiction must not be displayed as verified.
    if method is not None and _compact(method) != protocol:
        protocol = ""
    return (
        CONDITION_LABELS.get(mode, "实际未确认"),
        _conditions(facts.get("conditions"), facts.get("parameters", [])),
        protocol or "无已确认实验方法",
    )


class _FactsCard(QWidget):
    def __init__(self, label, key):
        super().__init__()
        self.layout_ = layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 5)
        layout.setSpacing(3)
        self.heading = _label(label, True)
        self.heading.setStyleSheet("font-weight:600; color:#12646b;")
        layout.addWidget(self.heading)
        self.labels = {}
        for field in ("state", "conditions", "protocol", "identity", "provenance"):
            text = _label("", True)
            text.setObjectName("cmp54_" + key + "_" + field)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            if field in ("conditions", "protocol"):
                text.setStyleSheet("color:#153147;")
            layout.addWidget(text)
            self.labels[field] = text
        layout.addStretch()

    def load(self, row, state="", conditions="", protocol=""):
        if row is None:
            self.labels["state"].setText(state)
            for field in ("conditions", "protocol", "identity", "provenance"):
                self.labels[field].clear()
            return
        source_status = _compact(row.get("source_status"))
        self.labels["state"].setText(state + (f"  |  {source_status}" if source_status else ""))
        field_label = "已确认部分：" if state == "部分确认" else "实际条件："
        self.labels["conditions"].setText(field_label + conditions)
        self.labels["protocol"].setText("实验方法：" + protocol)
        self.labels["identity"].setText(
            f'样品 {_identity(row, "sample")}  |  电极 {_identity(row, "electrode")}')
        short_id = _short(row.get("acquisition_id"))
        origin = _basename(row.get("raw_referenced_name") or row.get("filename"))
        self.labels["provenance"].setText(
            f'制备 {_identity(row, "batch")}  |  采集 {short_id or "未登记"}'
            + (f'  |  {origin}' if origin else ""))


class CompareDialog54(CompareDialog):
    """Use a read-only ledger lookup, separate from validated frozen sources.

    The callback receives (snapshot, frozen_source) and returns the current
    evidence bundle, or an absent-source marker. A failure never fills the
    current column using the analysis-time values.
    """

    def __init__(self, service, parent=None, *, history=(), save=None, trace=None,
                 export_safe=None, current_evidence=None):
        super().__init__(service, parent, history=history, save=save, trace=trace,
                         export_safe=export_safe)
        self._current_evidence = current_evidence or getattr(
            getattr(service, "service", service), "source_current_evidence", None)
        splitter = self.detail.parentWidget()
        self.detail.setParent(None)
        body = QWidget()
        splitter.addWidget(body)
        pane = QVBoxLayout(body)
        pane.setContentsMargins(8, 5, 8, 6)
        pane.setSpacing(4)
        self._reading = _label("选择浓度点查看分析时与当前证据。", True)
        self._reading.setObjectName("cmp54_observation")
        pane.addWidget(self._reading)
        bar = QHBoxLayout()
        pane.addLayout(bar)
        self._change = _label("", True)
        self._change.setObjectName("cmp54_revision")
        bar.addWidget(self._change, 1)
        self._source_chooser = QComboBox()
        self._source_chooser.setObjectName("cmp54_source")
        self._source_chooser.setMinimumContentsLength(8)
        self._source_chooser.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        bar.addWidget(self._source_chooser)
        self._source_chooser.currentIndexChanged.connect(self._show_source)

        scroller = QScrollArea()
        scroller.setObjectName("cmp54_facts_scroll")
        scroller.setWidgetResizable(True)
        scroller.setFrameShape(QScrollArea.Shape.NoFrame)
        scroller.setMinimumHeight(89)
        scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        cards = QWidget()
        columns = QHBoxLayout(cards)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(7)
        self._at_analysis = _FactsCard("分析时 · 冻结依据", "frozen")
        self._now = _FactsCard("当前 · 登记证据", "current")
        self._at_analysis.setStyleSheet("QWidget { background:#eaf3f7; }")
        self._now.setStyleSheet("QWidget { background:#eef5ee; }")
        columns.addWidget(self._at_analysis, 1)
        columns.addWidget(self._now, 1)
        scroller.setWidget(cards)
        pane.addWidget(scroller, 1)
        self._facts_scroll = scroller

        extras = QHBoxLayout()
        self._toggle = QPushButton("展开技术明细")
        self._toggle.setObjectName("cmp54_technical")
        self._toggle.setCheckable(True)
        self._toggle.toggled.connect(self._toggle_details)
        self._copy = QPushButton("复制完整编号与凭证")
        self._copy.setObjectName("cmp54_copy")
        self._copy.clicked.connect(self._copy_details)
        for button in (self._toggle, self._copy):
            button.setAutoDefault(False)
        extras.addWidget(self._toggle)
        extras.addWidget(self._copy)
        extras.addStretch()
        pane.addLayout(extras)
        self.detail.setMaximumHeight(124)
        pane.addWidget(self.detail)
        self.detail.hide()
        self.points.setMinimumHeight(72)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([113, 1000])
        self._datum_sources = []
        self._series_points_detail = ""
        self._reset_evidence()

    def _clear(self, *, clear_notes=False):
        super()._clear(clear_notes=clear_notes)
        if hasattr(self, "_source_chooser"):
            self._reset_evidence()

    def _reset_evidence(self):
        self._datum_sources = []
        self._series_points_detail = ""
        self._source_chooser.clear()
        self._source_chooser.hide()
        self._toggle.setChecked(False)
        self._toggle.setEnabled(False)
        self._copy.setEnabled(False)
        self._reading.setText("选择浓度点查看分析时与当前证据。")
        self._change.clear()
        self._at_analysis.load(None, "未选择来源")
        self._now.load(None, "未选择来源")

    def _point_changed(self, row, *args):
        super()._point_changed(row, *args)
        if not hasattr(self, "_source_chooser") or self.snapshot is None or not 0 <= row < len(self._row_keys):
            return
        si, pi = self._row_keys[row]
        series = ordered_pair(self.snapshot)[si]
        point = series["points"][pi]
        unit = _unit(series["y_unit"])
        self._reading.setText(
            f'{"AB"[si]} · {fmt(point["x"])} {_unit(series["x_unit"])}  |  '
            f'观测 {fmt(point["y"])} {unit}  ·  '
            f'模型 {fmt(point["predicted"])} {unit}  ·  残差 {fmt(point["residual"])} {unit}  |  {series["window"]}')
        self._series_points_detail = self.detail.toPlainText()
        self._datum_sources = evidence(series, point)
        self._source_chooser.blockSignals(True)
        try:
            self._source_chooser.clear()
            for index, src in enumerate(self._datum_sources, 1):
                label = f'来源 {index} · {_identity(src, "sample")}'
                self._source_chooser.addItem(_short(label, 25))
                self._source_chooser.setItemData(index-1, label, Qt.ItemDataRole.ToolTipRole)
        finally:
            self._source_chooser.blockSignals(False)
        self._source_chooser.setVisible(len(self._datum_sources) > 1)
        self._toggle.setChecked(False)
        self._show_source(0)

    def _toggle_details(self, visible):
        self.detail.setVisible(visible)
        self._toggle.setText("收起技术明细" if visible else "展开技术明细")

    def _copy_details(self):
        if not self.detail.toPlainText():
            return
        QGuiApplication.clipboard().setText(self.detail.toPlainText())
        self.message.setText("已复制完整编号、方法参数和证据摘要。")

    def _show_source(self, index):
        if not 0 <= index < len(self._datum_sources):
            self._at_analysis.load(None, "该点无冻结来源")
            self._now.load(None, "无法按同一数据编号定位当前来源")
            self._change.clear()
            self._toggle.setEnabled(False)
            self._copy.setEnabled(False)
            return
        frozen = self._datum_sources[index]
        # Only the verified snapshot supplies the analysis-time panel. Pass
        # copies to any pluggable reader so the reader cannot rewrite history.
        f = source_facts(frozen)
        self._at_analysis.load(frozen, f["condition_label"], _conditions(f["actual"], f["parameters"]),
                               f["actual_protocol"] or "无已确认实验方法")
        lookup = None
        if self._current_evidence is not None:
            try:
                lookup = self._current_evidence(deepcopy(self.snapshot), deepcopy(frozen))
            except (ValueError, KeyError, TypeError, OSError):
                # Evidence UI must stay usable for read-only history regardless
                # of the state of the current ledger.
                pass
        lookup = lookup if isinstance(lookup, dict) else {}
        current = lookup.get("current") if lookup.get("current_source_found") is True else None
        if isinstance(current, dict) and current and current.get("dataset_id") not in (None, "", frozen["dataset_id"]):
            current = None
        corrections = lookup.get("corrections") or []
        changed = lookup.get("changed_fields") or []
        if not isinstance(current, dict) or not current:
            self._now.load(None, "无法核对对应的当前来源；不沿用旧值。")
            self._change.setText("只显示有凭证的分析时记录" if not corrections else "有更正记录；当前来源无法核对")
        else:
            self._now.load(current, *_now_facts(current, frozen.get("experiment_id")))
            # A label missing from the old schema is not evidence it changed.
            comparable_changes = [k for k in changed if k in frozen and k in current]
            if corrections or comparable_changes:
                keys = changed if corrections else comparable_changes
                names = list(dict.fromkeys(_FIELD_NAMES.get(k, "其他登记信息") for k in keys))
                title = f"已登记更正（{len(corrections)} 条）" if corrections else "当前登记与冻结记录不同"
                self._change.setText(title + " · " + ("、".join(names) or "查看技术明细")
                                     + "；不会回写旧结果")
            else:
                self._change.setText("按同一数据编号查看；两个时间点的依据独立显示")
        self._facts_scroll.verticalScrollBar().setValue(0)
        self._toggle.setEnabled(True)
        self._copy.setEnabled(True)
        document = {
            "分析时冻结来源": frozen,
            "当前登记来源（非新计算）": current,
            "更正事件": corrections,
            "改动字段": changed,
        }
        self.detail.setPlainText(self._series_points_detail
                                 + "\n\n当前与冻结依据 · 完整技术明细\n"
                                 + json.dumps(document, ensure_ascii=False, indent=2))
