"""Frozen comparison results with explicit scientific qualification."""
from __future__ import annotations

from copy import deepcopy
import json
import math
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSplitter,
    QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .compare53 import (build_comparison, comparison_status, list_candidates,
                        require_publishable, validate_snapshot)
from .compare_output53 import (COLORS, EVIDENCE_SCHEMA, NOTES, evidence,
                               export_comparison, fmt, metric_rows, ordered_pair,
                               render_chart, source_facts)


def _label(text="", wrap=False):
    box = QLabel()
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setWordWrap(wrap)
    box.setText(text)
    return box


def _table(columns):
    box = QTableWidget(0, len(columns))
    box.setHorizontalHeaderLabels(columns)
    box.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    box.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    box.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    box.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    box.setWordWrap(False)
    box.setAlternatingRowColors(True)
    box.horizontalHeader().setStretchLastSection(True)
    box.setShowGrid(False)
    box.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    box.horizontalHeader().setResizeContentsPrecision(-1)
    box.verticalHeader().hide()
    box.verticalHeader().setDefaultSectionSize(29)
    return box


def _append(table, row, *, signed=-1, tone=None):
    i = table.rowCount()
    table.insertRow(i)
    for j, obj in enumerate(row):
        item = QTableWidgetItem(fmt(obj, signed=(j == signed)))
        item.setToolTip(item.text())
        w = table.fontMetrics().horizontalAdvance(item.text()) + 32
        item.setSizeHint(QSize(max(52, w), 29))
        if isinstance(obj, (float, int)):
            item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if tone and j == 0:
            item.setForeground(QColor(tone))
        table.setItem(i, j, item)


class _Plot(QLabel):
    hit = Signal(int, int, int)

    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(280, 185)
        self.setSizePolicy(self.sizePolicy().Policy.Ignored, self.sizePolicy().Policy.Ignored)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setStyleSheet("background:white;border:1px solid #dce4ea;color:#435c70;")
        self.reset("选择两份标曲，查看观测点、拟合线和残差。")

    def reset(self, message):
        self.image = QPixmap()
        self.hits = []
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setText(message)

    def display(self, png, hits):
        self.image = QPixmap()
        if not self.image.loadFromData(png, "PNG"):
            raise ValueError("图形生成失败。")
        self.hits = hits
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._fit()

    def _fit(self):
        if not self.image.isNull():
            self.setPixmap(self.image.scaled(self.contentsRect().size(),
                                             Qt.AspectRatioMode.KeepAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def mousePressEvent(self, event):
        if not self.hits or event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        view = self.pixmap()
        x0, y0 = (self.width()-view.width()) / 2, (self.height()-view.height()) / 2
        sx, sy = view.width() / self.image.width(), view.height() / self.image.height()
        hits = sorted((math.hypot(event.position().x() - x0 - sx*x,
                                  event.position().y() - y0 - sy*y), si, pi)
                      for x, y, si, pi in self.hits)
        if hits[0][0] <= 9:
            _, si, pi = hits[0]
            self.hit.emit(si, pi, sum(dist < hits[0][0] + 1.0 for dist, *_ in hits))


class CompareDialog(QDialog):
    """The caller owns transactions, file protection and the saved journal."""

    def __init__(self, service, parent=None, *, history=(), save=None, trace=None, export_safe=None):
        super().__init__(parent)
        self.service, self._save, self._trace, self._safe = service, save, trace, export_safe
        self._records = deepcopy(list(history))
        self.snapshot = None
        self._historical = False
        self._dirty = self._busy = False
        self._row_keys = []
        self._issue_keys = []
        self.setWindowTitle("实验比较 · 标曲与残差")
        self.resize(1150, 700)
        self.setStyleSheet("""
            QDialog { background:#f5f7f9; }
            QDialog QLabel { color:#344960; }
            QDialog QLineEdit, QDialog QComboBox, QDialog QPlainTextEdit, QDialog QTableWidget {
                color:#233447; background:white; border:1px solid #d5dde5; padding:4px;
                selection-background-color:#d3e9f7; selection-color:#124779;
                alternate-background-color:#f1f6fa; border-radius:3px;
            }
            QDialog QComboBox { padding-right:22px; }
            QDialog QTableWidget::item { padding:3px 5px; }
            QDialog QHeaderView::section { color:#425a71; background:#edf3f8;
                border:0; border-bottom:1px solid #dce4ea; padding:5px; }
            QDialog QTabBar::tab { padding:7px 14px; color:#536980; background:#f5f7f9; }
            QDialog QTabBar::tab:selected { background:white; color:#0a565f;
                                              border-bottom:2px solid #126c79; }
            QDialog QTabWidget::pane { border:1px solid #dce4ea; background:white; }
            QDialog QPushButton { color:#234563; background:white; padding:5px 12px;
                                 border:1px solid #cedae3; border-radius:3px; }
            QDialog QPushButton:hover { background:#ecf5f9; }
            QDialog QPushButton#cmp53_build_btn:enabled { background:#126c79; color:white; }
            QDialog QPushButton#cmp53_build_btn:hover { background:#0a565f; }
            QDialog QPushButton:disabled { color:#8a9bae; background:#ecf0f4; }
        """)
        if self.screen():
            self.resize(self.size().boundedTo(self.screen().availableGeometry().size() * .94))
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        layout.addLayout(top)
        self.a, self.b, self.history = QComboBox(), QComboBox(), QComboBox()
        for combo, text in ((self.a, "A   参照"), (self.b, "B   对比"), (self.history, "历史记录")):
            top.addWidget(_label(text))
            combo.setMinimumContentsLength(7)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            top.addWidget(combo, 1)
        setup = QHBoxLayout()
        layout.addLayout(setup)
        setup.addWidget(_label("比较浓度"))
        self.target = QLineEdit()
        self.target.setPlaceholderText("可留空，不补点")
        self.target.setMaximumWidth(150)
        setup.addWidget(self.target)
        self.unit = _label("按 A 组单位")
        setup.addWidget(self.unit)
        self.rationale = QLineEdit()
        self.rationale.setPlaceholderText("确认后方可比较：请写明差异为何属于实验设计")
        setup.addWidget(self.rationale, 1)
        self.rationale.hide()
        self.build_btn = QPushButton("比较   B − A")
        setup.addStretch()
        setup.addWidget(self.build_btn)
        self.banner = _label("先明确选择当前工程中的两份拟合；不会自动沿用最近一次结果。")
        self.banner.setStyleSheet("color:#1b5070; background:#e9f3f8; padding:6px;")
        layout.addWidget(self.banner)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self._split = summary_page = QSplitter(Qt.Orientation.Horizontal)
        summary_page.setChildrenCollapsible(False)
        self.tabs.addTab(summary_page, "差异与叠图")
        graph_box = QWidget()
        graph_layout = QVBoxLayout(graph_box)
        self.plot = _Plot()
        graph_layout.addWidget(self.plot, 1)
        graph_layout.addWidget(_label("点击图中观测点或残差点查看冻结来源。重合点可在逐点表中分别查看。", True))
        summary_page.addWidget(graph_box)
        side = QWidget()
        self._side_layout = side_layout = QVBoxLayout(side)
        self.summary = _table(("指标", "单位", "A", "B", "B−A"))
        self.summary.horizontalHeader().setStretchLastSection(False)
        self.summary.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.summary.viewport().installEventFilter(self)
        self.summary.setMaximumHeight(215)
        side_layout.addWidget(self.summary, 3)
        self._hint = _label("斜率描述灵敏度，截距反映偏移。差值不代表显著性；空值不作零处理。", True)
        side_layout.addWidget(self._hint)
        self.info = QPlainTextEdit()
        self.info.setReadOnly(True)
        self.info.setMinimumHeight(56)
        self.info.setPlaceholderText("在这里核对参数、警告及排除原因")
        side_layout.addWidget(self.info, 2)
        self._summary_height_timer = QTimer(self)
        self._summary_height_timer.setSingleShot(True)
        self._summary_height_timer.timeout.connect(self._fit_summary_rows)
        summary_page.addWidget(side)
        self._narrow = None
        summary_page.setSizes([530, 520])

        detail = QSplitter(Qt.Orientation.Vertical)
        detail.setChildrenCollapsible(False)
        self.tabs.addTab(detail, "逐点与来源")
        self.points = _table(("组", "浓度", "单位 X", "观测响应", "模型估计", "残差", "单位 Y", "数据编号"))
        self.points.horizontalHeader().setMinimumSectionSize(77)
        detail.addWidget(self.points)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        detail.addWidget(self.detail)
        detail.setSizes([230, 270])
        note_page = QWidget()
        form = QFormLayout(note_page)
        form.addRow(_label("以下内容仅记录人工判断，与冻结的计算结果分开保存。"))
        self.notes = {}
        for key, title in NOTES:
            edit = QPlainTextEdit()
            self.notes[key] = edit
            edit.textChanged.connect(self._edited)
            form.addRow(title, edit)
        self.tabs.addTab(note_page, "观察与下一步")
        self.issues = _table(("组", "数据编号", "待核原因", "位置"))
        self._issues_tab = self.tabs.addTab(self.issues, "待核项")
        self.tabs.setTabVisible(self._issues_tab, False)
        self.issues.itemDoubleClicked.connect(self._follow_issue)
        bottom = QHBoxLayout()
        layout.addLayout(bottom)
        self.message = _label("", True)
        self.message.setStyleSheet("color:#3d5264;")
        bottom.addWidget(self.message, 1)
        self.save_btn = QPushButton("保存比较记录")
        self.export_btn = QPushButton("导出…")
        close_btn = QPushButton("关闭")
        for btn in (self.save_btn, self.export_btn, close_btn):
            bottom.addWidget(btn)
        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(False)
        for name in ("a", "b", "history", "target", "rationale", "build_btn", "banner", "tabs",
                     "plot", "summary", "info", "points", "detail", "issues", "save_btn", "export_btn", "message"):
            getattr(self, name).setObjectName("cmp53_" + name)
        for key, widget in self.notes.items():
            widget.setObjectName("cmp53_" + key)
        self._set_actions(False)
        self._fill_history()
        self._load_candidates()
        self._accepted_inputs = self._inputs()
        self.a.currentIndexChanged.connect(self._changed)
        self.b.currentIndexChanged.connect(self._changed)
        self.target.textChanged.connect(self._changed)
        self.rationale.textChanged.connect(self._reason_changed)
        self.build_btn.clicked.connect(self.build)
        self.save_btn.clicked.connect(self.save_record)
        self.export_btn.clicked.connect(self.choose_export)
        self.history.currentIndexChanged.connect(self._open_history)
        self.points.currentCellChanged.connect(self._point_changed)
        self.plot.hit.connect(self._select_point)
        close_btn.clicked.connect(self.reject)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, "_narrow"):
            return
        narrow = self.width() < 1030
        if narrow != self._narrow:
            # A stacked layout must not inherit the old split view's
            # row reservation while Qt is determining its minimum size.
            self.summary.setMinimumHeight(0)
            self._narrow = narrow
            self._hint.setVisible(not narrow)
            self._side_layout.setDirection(QBoxLayout.Direction.LeftToRight if narrow
                                           else QBoxLayout.Direction.TopToBottom)
            self._side_layout.setStretch(0, 8 if narrow else 3)
            self._side_layout.setStretch(2, 2 if narrow else 2)
            self._split.setOrientation(Qt.Orientation.Vertical if narrow else Qt.Orientation.Horizontal)
            self._split.setSizes([330,220] if narrow else [530,520])
        self._refit_summary()

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Type.Resize and hasattr(self, "summary")
                and obj is self.summary.viewport()):
            self._fit_summary_columns(event.size().width())
            if hasattr(self, "_summary_height_timer"):
                self._summary_height_timer.start(0)
        return super().eventFilter(obj, event)

    def _refit_summary(self):
        self._fit_summary_columns(self.summary.viewport().width())
        # Measure height after the style, header and splitter have settled.
        self._summary_height_timer.start(0)

    def _fit_summary_columns(self, width):
        """Fit the short summary, leaving overflow to Qt when text genuinely needs it."""
        table = self.summary
        metrics = table.fontMetrics()
        header_font = table.horizontalHeader().font()
        header_font.setBold(True)
        labels = QFontMetrics(header_font)
        # Include normal QSS cell/header padding and enough space for signed
        # values. Keep the displayed text/tooltip and font untouched.
        natural = []
        for col in range(table.columnCount()):
            label_width = labels.horizontalAdvance(table.horizontalHeaderItem(col).text())
            content_width = max(
                (metrics.horizontalAdvance(table.item(row, col).text())
                 for row in range(table.rowCount()) if table.item(row, col) is not None),
                default=0)
            natural.append(max(label_width, content_width) + 20)
        spare, remainder = divmod(max(0, width - sum(natural)), len(natural))
        for col, column in enumerate(natural):
            table.setColumnWidth(col, column + spare + (col < remainder))

    def _fit_summary_rows(self):
        """Reserve short rows in the split view without hiding the warning editor."""
        table = self.summary
        if self._narrow or not table.rowCount() or not table.isVisible():
            table.setMinimumHeight(0)
            return
        # Observed chrome includes actual styled margins, the header and
        # any horizontal scrollbar, independent of font family or DPI.
        chrome = max(0, table.height() - table.viewport().height())
        required = chrome + sum(table.rowHeight(row) for row in range(table.rowCount()))
        margins = self._side_layout.contentsMargins()
        room = (self._split.height() - margins.top() - margins.bottom()
                - self._hint.height() - self.info.minimumHeight()
                - 2 * self._side_layout.spacing())
        height = max(0, min(required, room, table.maximumHeight()))
        if height != table.minimumHeight():
            table.setMinimumHeight(height)

    def _fill_history(self):
        previous = self.history.blockSignals(True)
        self.history.clear()
        self.history.addItem("新比较", None)
        for idx in reversed(range(len(self._records))):
            item = self._records[idx]
            snap = item["snapshot"]
            self.history.addItem(f'#{idx+1} · {item.get("recorded_at", snap["created_at"])} · {snap["id"][:12]}', idx)
        self.history.blockSignals(previous)
        self._last_history = 0

    def _load_candidates(self):
        self._candidates = {s["id"]: s for s in list_candidates(self.service)}
        for combo in (self.a, self.b):
            combo.addItem("选择标曲…", None)
            for key, item in self._candidates.items():
                state = ("已失效" if not item["current"] else
                         "已冻结 · 非当前槽" if item.get("historical") else "当前")
                label = (f'{item["batch"]} · {item["label"]} · {state} · {item["fit_id"]}'
                         f' · {item["experiment"]} [{item.get("experiment_id", "")}]'
                         f' · {item["analyte"]} · {item["model"]} · {item["window"]}'
                         f' · {item.get("fit_time") or "时间未登记"} · {item["run_id"]}')
                combo.addItem(label, key)
                combo.setItemData(combo.count() - 1, label, Qt.ItemDataRole.ToolTipRole)
        if len(self._candidates) < 2:
            self.message.setText("本工程需先完成两份有独立来源的标曲拟合。")
        self.build_btn.setEnabled(False)

    def _set_actions(self, active):
        self.export_btn.setEnabled(active)
        self.save_btn.setEnabled(active and self._save is not None)
        for widget in self.notes.values():
            widget.setReadOnly(not active)

    def _edited(self):
        if not self._busy:
            self._dirty = True
            self.message.setText("有尚未保存的观察或解释。")

    def _confirm_discard(self):
        return not self._dirty or QMessageBox.question(
            self, "比较记录", "尚未保存人工记录。要放弃这些文字吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def reject(self):
        if self._confirm_discard():
            super().reject()

    def _clear(self, *, clear_notes=False):
        self.snapshot = None
        self._set_actions(False)
        self.summary.setRowCount(0)
        self.summary.setMinimumHeight(0)
        self._fit_summary_columns(self.summary.viewport().width())
        self.points.setRowCount(0)
        self._row_keys = []
        self._issue_keys = []
        self.issues.setRowCount(0)
        self.tabs.setTabVisible(self._issues_tab, False)
        self.info.clear()
        self.detail.clear()
        self.plot.reset("请先生成本次比较。")
        if clear_notes:
            self._busy = True
            for widget in self.notes.values():
                widget.clear()
            self._busy = self._dirty = False

    def _inputs(self):
        return (self.a.currentIndex(), self.b.currentIndex(), self.target.text(), self.rationale.text())

    def _allow_change(self):
        if self._confirm_discard():
            self._dirty = False
            return True
        self._busy = True
        ia, ib, x, why = self._accepted_inputs
        self.a.setCurrentIndex(ia)
        self.b.setCurrentIndex(ib)
        self.target.setText(x)
        self.rationale.setText(why)
        self._busy = False
        return False

    def _reason_changed(self):
        if self._busy or not self._allow_change():
            return
        self._accepted_inputs = self._inputs()
        self._set_actions(False)
        self.banner.setText("确认理由已变更，请重新比较。")
        self.message.setText("确认理由将和本次比较一起记录。")

    def _changed(self):
        if self._busy or not self._allow_change():
            return
        for combo in (self.a, self.b):
            combo.setToolTip(combo.currentText())
        a, b = self.a.currentData(), self.b.currentData()
        self.unit.setText(str(self._candidates[a]["x_unit"]) if a else "按 A 组单位")
        self._clear(clear_notes=True)
        self._busy = True
        self.rationale.clear()
        self.rationale.hide()
        self._busy = False
        self._accepted_inputs = self._inputs()
        self.build_btn.setEnabled(bool(a and b and a != b))
        self.banner.setText("请明确选择 A、B；比较方向固定为 B − A。")
        self.message.setText("两组不能指向同一份拟合。" if a and a == b else "")

    def build(self):
        if not self._confirm_discard():
            return
        reviewed = self.snapshot
        self._clear(clear_notes=True)
        self.tabs.setCurrentIndex(0)
        try:
            a, b = self.a.currentData(), self.b.currentData()
            x = float(self.target.text()) if self.target.text().strip() else None
            if x is not None and not math.isfinite(x):
                raise ValueError("浓度必须是有限数。")
            snap = build_comparison(self.service, [a, b], reference_id=a, target_x=x,
                                    confirmation=self.rationale.text().strip())
            if self.rationale.text().strip() and (not reviewed or
                    snap["native_records"] != reviewed["native_records"]):
                self.rationale.clear()
                self._display(build_comparison(self.service, [a, b], reference_id=a, target_x=x), False)
                self.message.setText("来源在确认期间发生变化，请重新核对。")
                return
            self._display(snap, False)
        except Exception as exc:
            self._error(exc)

    def _display(self, snap, historical):
        validate_snapshot(snap)
        status = comparison_status(self.service, snap)
        self.snapshot = deepcopy(snap)
        self._historical = historical
        verified_evidence = snap.get("schema") == EVIDENCE_SCHEMA
        qualification = status.get("eligibility", snap.get("eligibility"))
        active = bool(not historical and status["current"] and status["publishable"]
                      and snap["publishable"] and snap["compatible"]
                      and (not verified_evidence or qualification == "publishable"))
        self._set_actions(active)
        pair = ordered_pair(snap)
        review_only = (snap["requires_confirmation"] and not snap["blockers"]
                       and not snap["confirmation"])
        if historical:
            state = "历史记录 · 只读，禁止导出"
        elif qualification == "diagnostic":
            state = "故障复盘 · 仅预览，不计算差值或正式导出"
        elif review_only:
            state = "实验方法或条件差异 · 待说明"
        elif qualification == "historical" or (snap["compatible"] and not status["current"]):
            state = "来源已变化或证据为旧版 · 只读，禁止导出"
        elif active:
            state = "可导出 · 描述性比较"
        elif not snap["compatible"]:
            state = "证据待核 · 仅预览，不计算差值或正式导出"
        else:
            state = "待确认 · 禁止保存与导出"
        direction = "   |   B − A" if snap["compatible"] else ""
        self.banner.setStyleSheet("color:#1b5070; background:#e9f3f8; padding:6px;" if active else
                                  "color:#6e4115; background:#fff3db; padding:6px;")
        self.banner.setText(f'{state}{direction}   ·   {snap["created_at"]}')
        self.banner.setToolTip(str(snap["id"]))
        reason = bool(snap["requires_confirmation"] and not historical and not snap["blockers"]
                      and qualification not in ("diagnostic", "historical"))
        self.rationale.setVisible(reason)
        self.message.setText("请核对两组原文，说明差异为何是有意设计，再次点击比较。" if reason and not active else
                             "冻结来源可追溯；无统计显著性判断。" if active else
                             "历史只读，切回“新比较”后重新选择。" if historical else
                             "仅用于复盘失败的实验或制备；不得用于普通比较。" if qualification == "diagnostic" else
                             "双击“待核项”中的记录可查看来源；补核后重新分析和比较。"
                             if snap.get("blocker_details") else "请检查阻断原因与科研警告。")
        lines = []
        for label, values in (("阻断", snap["blockers"]), ("需确认", snap["requires_confirmation"]),
                              ("警告", [*snap["warnings"], *status["warnings"]])):
            lines.extend(f"{label}：{x}" for x in dict.fromkeys(values))
        if snap.get("confirmation"):
            lines.append("确认理由：" + snap["confirmation"])
        for tag, series in zip("AB", pair):
            lines.append(f'{tag} 实验 {series.get("experiment_id")} · 批次 {series.get("batch_id")}')
            if verified_evidence:
                groups = {}
                for source in series["sources"]:
                    facts = source_facts(source)
                    actual = "；".join(str(val) if isinstance(val, str) else
                                      json.dumps(val, ensure_ascii=False)
                                      for val in (facts["actual"], facts["parameters"]) if val)
                    method = str(facts["actual_protocol"] or "未登记")
                    line = (f'{facts["condition_label"]} · 已获确认：{actual or "无"}'
                            f' · 实际实验方法：{method}'
                            f' · 采集 {facts["acquisition_status"]}／执行 {facts["record_status"]}'
                            f'／制备 {facts["batch_status"]}／重复 {source.get("repeat_kind") or "未登记"}')
                    groups.setdefault(line, []).append(source["dataset_id"])
                for summary, ids in groups.items():
                    lines.append(f'{tag} 数据 {"、".join(ids)}：{summary}')
            else:
                legacy = "；".join(dict.fromkeys(src.get("conditions") or "未登记" for src in series["sources"]))
                lines.append(f'{tag} 旧版条件原文（不是确认实际值）：{legacy}')
        for i, s in enumerate(pair):
            lines.extend([f'{"AB"[i]} · {s["experiment"]} · 批次 {s["batch"]} · {s["analyte"]} · {s["method"]}',
                          f'{s["model"]} · {s["window"]} · 拟合 {s["fit_id"]} · 运行 {s["run_id"]}',
                          "拟合时间：" + (s.get("fit_time") or "未登记") +
                          (" · 非当前槽，按冻结记录核验" if s.get("historical") else ""),
                          "参数：" + json.dumps(s["settings"], ensure_ascii=False)])
            lines.extend(f'排除 {e["dataset_id"]}：{e["reason"]}' for e in s.get("excluded", []))
            for j, p in enumerate(s["points"]):
                self._row_keys.append((i, j))
                _append(self.points, ("AB"[i], p["x"], s["x_unit"], p["y"], p["predicted"],
                                      p["residual"], s["y_unit"], " / ".join(p["dataset_ids"])), tone=COLORS[i])
        if "counts" in snap:
            lines.append("身份去重计数（不代表独立重复数）：A / B / 共有 / 合计")
            for key, label in (("dataset","曲线"), ("acquisition","采集"), ("sample","样品"),
                               ("electrode","电极"), ("batch","制备批次"), ("experiment","实验")):
                counts = [p["counts"][key] for p in pair] + [snap["overlap"][key], snap["counts"][key]]
                lines.append(label + "：" + " / ".join(map(str, counts)) +
                             f'；未登记身份的曲线 {snap["counts"]["unknown"].get(key, 0)} 条')
        self.info.setPlainText("\n".join(lines))
        if snap.get("blocker_details"):
            self.tabs.setTabText(self._issues_tab, f'待核项（{len(snap["blocker_details"])}）')
            self.tabs.setTabVisible(self._issues_tab, True)
            for issue in snap["blocker_details"]:
                key = (issue["series"], issue["dataset_id"])
                self._issue_keys.append(key)
                _append(self.issues, (*key, issue["message"], issue["location"]))
        if self._row_keys:
            self.points.setCurrentCell(0, 0)
        if not snap["compatible"]:
            # Do not label incompatible quantities with a common unit or calculate deltas.
            for metric, field in (("斜率","slope"), ("截距","intercept"), ("R²","r2")):
                entries = []
                for s in pair:
                    unit = s["y_unit"] if field != "r2" else ""
                    if field == "slope":
                        unit += "/dec" if s["model"] == "log10" else "/" + s["x_unit"]
                    entries.append((fmt(s[field]) + " " + unit).strip())
                _append(self.summary, (metric, "各自", *entries, None))
            self._refit_summary()
            self.plot.reset("当前不可叠加。两组先按原单位并列，未计算差值。")
            return
        for row in metric_rows(snap):
            _append(self.summary, row, signed=4)
        self._refit_summary()
        png, hits = render_chart(snap, status=status, history=historical)
        self.plot.display(png, hits)

    def _select_point(self, si, pi, count):
        row = self._row_keys.index((si, pi))
        self.tabs.setCurrentIndex(1)
        self.points.setCurrentCell(row, 0)
        self.points.scrollToItem(self.points.item(row, 0))
        if count > 1:
            self.message.setText(f'此处有 {count} 个重叠点，当前选中 {"AB"[si]} 的一个点。请在表内切换。')

    def _follow_issue(self, item):
        if self.snapshot is None or not 0 <= item.row() < len(self._issue_keys):
            return
        tag, dataset_id = self._issue_keys[item.row()]
        si = "AB".index(tag)
        series = ordered_pair(self.snapshot)[si]
        for pi, point in enumerate(series["points"]):
            if dataset_id in point["dataset_ids"]:
                self._select_point(si, pi, 1)
                return

    def _point_changed(self, row, *_):
        if self.snapshot is None or not 0 <= row < len(self._row_keys):
            return
        si, pi = self._row_keys[row]
        s = ordered_pair(self.snapshot)[si]
        p = s["points"][pi]
        lines = [f'{"AB"[si]} · {s["label"]}    {fmt(p["x"])} {s["x_unit"]}    观测 {fmt(p["y"])} {s["y_unit"]}',
                 f'拟合：{s["fit_id"]}   |   运行：{s["run_id"]}   |   {s["method"]} · {s["model"]}',
                 "冻结参数：" + json.dumps(s["settings"], ensure_ascii=False),
                 f'原单位：{s["native_x_unit"]}、{s["native_y_unit"]}  |  窗口：{s["window"]}']
        sources = evidence(s, p)
        for src in sources:
            def field(k):
                return str(src.get(k) or "未登记")
            lines.extend(("", f'实验：{field("experiment")} [{field("experiment_id")}]',
                          f'批次：{field("batch")} [{field("batch_id")}]    样品：{field("sample")} [{field("sample_id")}]    '
                          f'电极：{field("electrode")} [{field("electrode_id")}]',
                          f'采集：{field("acquisition_id")}    数据：{field("dataset_id")}    '
                          f'重复：{field("repeat_id")} · {field("repeat_kind")}',
                          f'原始文件：{field("filename")}    SHA-256：{field("sha256")}'))
            if self.snapshot.get("schema") == EVIDENCE_SCHEMA:
                facts = source_facts(src)
                label = "已确认部分" if facts["state"] == "partial" else "已确认实际"
                lines.extend((f'条件证据：{facts["condition_label"]}',
                              f'{label}：{facts["actual"]}' if facts["actual"] else "实际条件原文：无已确认文字",
                              f'已确认参数：{json.dumps(facts["parameters"], ensure_ascii=False)}',
                              f'依据：{facts["evidence_id"] or "无"} · 人员：{facts["actor"] or "未登记"}'
                              f' · 时间 UTC：{facts["confirmed_utc"] or "未登记"}',
                              f'确认说明：{facts["reason"] or "未登记"}',
                              f'分析时证据 SHA-256：{facts["run_evidence_sha256"] or "未登记"}',
                              f'实际实验方法原文：{facts["actual_protocol"] or "未登记"}',
                              f'方法依据：{json.dumps(facts["method_evidence"], ensure_ascii=False)}',
                              f'记录状态：采集 {facts["acquisition_status"]} · 实验 {facts["record_status"]}'
                              f' · 制备 {facts["batch_status"]}'))
            else:
                lines.append(f'旧版条件原文（不是确认实际值）：{field("conditions")}')
            for issue in self.snapshot.get("blocker_details", []):
                if issue["series"] == "AB"[si] and issue["dataset_id"] == src.get("dataset_id"):
                    lines.append(f'待核：{issue["message"]}')
            if any(src.get(k) for k in ("plan_id", "planned_conditions", "deviation", "replacement_reason")):
                lines.extend([f'计划：{field("plan_id")} · 版本 {field("plan_version")} · 行 {field("row_id")}',
                              f'计划条件：{field("planned_conditions")}    偏离：{field("deviation")}',
                              f'登记事件：{field("event_id")}    计划编号：{field("planned_code")}'])
                if src.get("replacement_reason"):
                    lines.append(f'替换说明：{field("replacement_reason")}')
        if not sources:
            lines.append("缺少冻结来源。")
        self.detail.setPlainText("\n".join(lines))

    def _open_history(self, index):
        if self._busy or index < 0:
            return
        if not self._confirm_discard():
            self._busy = True
            self.history.setCurrentIndex(self._last_history)
            self._busy = False
            return
        self._last_history = index
        self._clear(clear_notes=True)
        self.tabs.setCurrentIndex(0)
        self._busy = True
        try:
            for widget in (self.a, self.b, self.target, self.rationale, self.build_btn):
                widget.setEnabled(not index)
            self.a.setCurrentIndex(0)
            self.b.setCurrentIndex(0)
            self.target.clear()
            self.unit.setText("按 A 组单位")
            self.rationale.clear()
            self.rationale.hide()
            self.build_btn.setEnabled(False)
            self._historical = bool(index)
            self._accepted_inputs = self._inputs()
            for box in (self.a, self.b):
                box.setToolTip("")
            if index:
                rec = self._records[self.history.itemData(index)]
                snap = rec["snapshot"]
                self._display(snap, True)
                for combo, series in zip((self.a, self.b), ordered_pair(snap)):
                    combo.setItemText(0, f'历史 · {series["fit_id"]} · {series["batch"]}')
                self.target.setText(fmt(snap["target_x"]))
                self.unit.setText(snap["x_unit"])
                for key, widget in self.notes.items():
                    widget.setPlainText(rec["notes"].get(key, ""))
            else:
                for combo in (self.a, self.b):
                    combo.setItemText(0, "选择标曲…")
                self.banner.setText("新比较 · 重新选择两份标曲。")
                self.message.clear()
        except Exception as exc:
            self._error(exc)
        finally:
            self._busy = False

    def _notes(self):
        return {key: widget.toPlainText() for key, widget in self.notes.items()}

    def _error(self, exc):
        self._clear()
        self.banner.setText("本次操作未通过。请核对来源或输入，再重新比较。")
        self.message.setText(str(exc)[:140])
        self.message.setToolTip(str(exc))

    def _check(self):
        if self.snapshot is None or self._historical or not self.export_btn.isEnabled():
            raise ValueError("请先重新比较当前有效的两份拟合。")
        require_publishable(self.service, self.snapshot)

    def save_record(self):
        try:
            self._check()
            snapshot, notes = deepcopy(self.snapshot), self._notes()
            if self._save is None:
                raise ValueError("未接入工程保存。")
            self._save(deepcopy(snapshot), deepcopy(notes))
        except Exception as exc:
            self._handle_failed_write(exc)
            return
        self._records.append({"snapshot": snapshot, "notes": notes})
        self._fill_history()
        self._dirty = False
        self.message.setText("已添加比较记录。请保存工程以保留此版本；旧记录未改动。")

    def _handle_failed_write(self, exc):
        try:
            self._check()
        except Exception:
            self._set_actions(False)
            self.plot.reset("原结果已停用，请重新比较。")
            self.banner.setText("当前比较不可发布，不能另存或导出。")
        self.message.setText("未完成：" + str(exc)[:140])
        self.message.setToolTip(str(exc))

    def choose_export(self):
        try:
            self._check()
            path, selected = QFileDialog.getSaveFileName(
                self, "导出实验比较（请选择新文件）", "实验比较",
                "Excel (*.xlsx);;CSV (*.csv);;矢量图 (*.svg);;高分辨率图 (*.png);;PDF (*.pdf)")
            if not path:
                return
            p = Path(path)
            if not p.suffix and "*." in selected:
                p = p.with_suffix(selected.split("*")[-1].rstrip(")"))
            export_comparison(p, self.snapshot, service=self.service, notes=self._notes(),
                              history=self._historical, export_safe=self._safe)
        except Exception as exc:
            self._handle_failed_write(exc)
            return
        self.message.setText("已导出 " + p.name[:90])
        self.message.setToolTip(str(p))
