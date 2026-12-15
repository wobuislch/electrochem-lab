"""Qt editor for plan execution. The host owns the transactional on_commit hook."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy

from PySide6 import QtCore as C, QtWidgets as W

from .workflow521 import MatrixContext, current, is_cancelled, preview

_ACTION = {"skip": "本次不处理", "new": "新建", "link": "关联已有",
           "defer": "暂缓", "replace": "替换"}
_STATES = {"new": "已新建", "link": "已关联", "defer": "暂缓", "replace": "已替换"}
_PAGE = 50


def _cell(value):
    item = W.QTableWidgetItem(str(value))
    item.setToolTip(str(value))
    item.setFlags(item.flags() & ~C.Qt.ItemFlag.ItemIsEditable)
    return item


def _label(value=""):
    label = W.QLabel(value)
    label.setTextFormat(C.Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def _button(title, function):
    b = W.QPushButton(title)
    b.setAutoDefault(False)
    b.clicked.connect(function)
    return b


def _table(headers, widths):
    grid = W.QTableWidget(0, len(headers))
    grid.setHorizontalHeaderLabels(headers)
    grid.verticalHeader().setDefaultSectionSize(39)
    grid.horizontalHeader().setMinimumSectionSize(80)
    grid.horizontalHeader().setStretchLastSection(True)
    grid.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
    grid.setHorizontalScrollMode(W.QAbstractItemView.ScrollMode.ScrollPerPixel)
    grid.setAlternatingRowColors(True)
    for n, width in enumerate(widths):
        grid.setColumnWidth(n, width)
    return grid


class MatrixDialog(W.QDialog):
    """One frozen execution and one explicitly selected actual batch per dialog."""

    def __init__(self, context: MatrixContext, on_commit, parent=None):
        super().__init__(parent)
        self.ctx = deepcopy(context)
        self.on_commit = on_commit
        self.states = current(self.ctx)
        self._event_index = {e["event_id"]: e for e in self.ctx.history}
        self.edits = {}
        self._proposal = None
        self._busy = self._done = False
        self._page = 0
        self._by_sample_id = {x["sample_id"]: x for x in self.ctx.samples}
        self._samples = [x for x in self.ctx.samples if x["batch_id"] == self.ctx.batch_id]
        self.setWindowTitle("从计划登记实际样品")
        self.resize(1100, 565)
        screen = self.screen()
        if screen:
            area = screen.availableGeometry()
            self.resize(min(1100, max(520, area.width() - 48)),
                        min(565, max(355, area.height() - 78)))
        outer = W.QVBoxLayout(self)
        def caption(label, identity):
            return f"{label[:36]} / {identity[-8:]}" if label else identity[-16:]
        head = _label("本次登记的制备批次：" + caption(self.ctx.batch_label, self.ctx.batch_id)
                      + "   ·   实验 " + caption(self.ctx.experiment_label, self.ctx.experiment_id)
                      + "   ·   计划 " + caption(self.ctx.plan_label, self.ctx.plan_id)
                      + "   ·   快照 " + self.ctx.plan_version[:10])
        head.setToolTip(f"实际批次 {self.ctx.batch_id}\n实验 {self.ctx.experiment_id}\n"
                        f"原计划 {self.ctx.plan_id}\n快照 {self.ctx.plan_version}")
        outer.addWidget(head)
        self.hint = _label("只登记本次实际制备的样品。已取消的计划行不登记；暂缓不建样，替换须写原因。")
        outer.addWidget(self.hint)
        self.pages = W.QStackedWidget()
        outer.addWidget(self.pages, 1)
        editor = W.QWidget()
        self.pages.addWidget(editor)
        layout = W.QVBoxLayout(editor)
        layout.setContentsMargins(0, 0, 0, 0)
        bar = W.QHBoxLayout()
        layout.addLayout(bar)
        self.fill_button = _button("本页未关联行按计划预填", self._fill)
        bar.addWidget(self.fill_button)
        self.pending = W.QCheckBox("仅待登记及暂缓")
        self.pending.toggled.connect(lambda: self._show(0))
        bar.addWidget(self.pending)
        bar.addStretch()
        self.prev = _button("上一页", lambda: self._show(self._page - 1))
        self.next = _button("下一页", lambda: self._show(self._page + 1))
        self.page_info = W.QLabel()
        for w in (self.prev, self.page_info, self.next):
            bar.addWidget(w)
        self.table = _table(("计划编号", "组别与条件", "执行记录", "本次动作",
                             "新样品编号", "关联已有样品", "原因 / 备注"),
                            (106, 120, 192, 120, 131, 169, 150))
        layout.addWidget(self.table)
        self.review = _table(("原计划", "组别与条件", "执行", "实际样品", "已有样品 ID 或新建", "原因"),
                             (124, 165, 115, 138, 205, 150))
        self.pages.addWidget(self.review)
        self.feedback = _label()
        outer.addWidget(self.feedback)
        controls = W.QHBoxLayout()
        outer.addLayout(controls)
        self.back_button = _button("返回修改", self._back)
        self.preview_button = _button("预览登记", self._preview)
        self.confirm_button = _button("确认登记", self._confirm)
        self.cancel_button = _button("取消", self.reject)
        controls.addWidget(self.back_button)
        controls.addStretch()
        for button in (self.cancel_button, self.preview_button, self.confirm_button):
            controls.addWidget(button)
        self._back()
        self._show(0)

    def _back(self):
        self._proposal = None
        self.pages.setCurrentIndex(0)
        self.confirm_button.setEnabled(False)
        self.confirm_button.hide()
        self.back_button.hide()
        self.preview_button.show()
        self._count()

    def _count(self):
        n = sum(v["action"] != "skip" for v in self.edits.values())
        deferred = sum(e["action"] == "defer" for e in self.states.values())
        cancelled = sum(is_cancelled(r) for r in self.ctx.rows)
        self.feedback.setText(f"已登记 {len(self.states) - deferred} 行 · 暂缓 {deferred} 行 · "
                              f"取消 {cancelled} 行 · 待预览 {n} 行 · 本次尚未写入项目")
        self.preview_button.setEnabled(n > 0)

    def _show(self, page):
        rows = self.ctx.rows
        if self.pending.isChecked():
            rows = [r for r in rows if not is_cancelled(r)
                    and self.states.get(r["row_id"], {}).get("action") in (None, "defer")]
        last = max(0, (len(rows) - 1) // _PAGE)
        self._page = max(0, min(page, last))
        self.prev.setEnabled(self._page > 0)
        self.next.setEnabled(self._page < last)
        self.page_info.setText(f"{self._page + 1} / {last + 1} 页")
        self.visible_rows = rows[self._page * _PAGE: (self._page + 1) * _PAGE]
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.visible_rows))
        for n, row in enumerate(self.visible_rows):
            rid = row["row_id"]
            self.table.setVerticalHeaderItem(n, _cell(self._page * _PAGE + n + 1))
            planned = _cell(row.get("planned_code", "") or "—")
            planned.setData(C.Qt.ItemDataRole.UserRole, rid)
            planned.setToolTip(planned.text() + "\n行 ID：" + rid)
            self.table.setItem(n, 0, planned)
            self.table.setRowHeight(n, 39)
            self.table.setItem(n, 1, _cell(self._detail(row)))
            state = self.states.get(rid)
            cancelled = is_cancelled(row)
            if state:
                tag = ("已补做 · " if state["makeup"] else "") + _STATES[state["action"]]
                other_batch = state["batch_id"] != self.ctx.batch_id
                prefix = "其他批次 · " if other_batch else ""
                sid = state["sample_id"]
                historical_code = state["code"] or "无编号"
                current_code = self._by_sample_id[sid]["code"] or "无编号" if sid else ""
                if cancelled:
                    tag += "（旧登记，计划已取消）"
                caption = (prefix + tag + (f" · {sid[-8:]}\n登记时：{historical_code}\n当前：{current_code}" if sid else ""))
                status = _cell(caption)
                if sid:
                    self.table.setRowHeight(n, max(72, self.table.fontMetrics().lineSpacing() * 3 + 8))
                previous = self._event_index.get(state["previous_id"])
                history = [previous, state] if previous else [state]
                identity = (f"登记时编号：{historical_code}\n当前编号：{current_code}\n样品 ID：{sid}\n" if sid else "")
                status.setToolTip(identity + "\n".join(
                    f"{e.get('confirmed_at') or '旧登记未保存确认时间'} {_STATES[e['action']]} · "
                    f"预览 {e['at']} · 原计划 {e['planned_code']} · 批次 {e['batch_id']} · "
                    f"{e['code']} {e['sample_id']} · {e['reason']}" for e in history))
                self.table.setItem(n, 2, status)
                if state["action"] != "defer":
                    reasons = [state["reason"]]
                    if previous and previous["reason"]:
                        reasons.append("原暂缓：" + previous["reason"])
                    self.table.setItem(n, 6, _cell(" · ".join(filter(None, reasons))))
                    continue
            else:
                self.table.setItem(n, 2, _cell("已取消 · 不登记" if cancelled else "未关联"))
            if not cancelled:
                self._controls(n, row, state)
        has_actions = any(self.table.cellWidget(i, 3) is not None for i in range(len(self.visible_rows)))
        for column in (3, 4, 5):
            self.table.setColumnHidden(column, not has_actions)
        self.fill_button.setEnabled(any(not is_cancelled(r) and r["row_id"] not in self.states
                                       for r in self.visible_rows))
        self._count()

    @staticmethod
    def _detail(row):
        plan_status = f"计划：{row['status']}" if row.get("status") else ""
        return " · ".join(x for x in (row.get("group"), row.get("detail"), plan_status) if x)

    def _controls(self, n, row, state):
        rid = row["row_id"]
        draft = self.edits.setdefault(rid, dict(row_id=rid, action="skip", code="",
                                               reason="", sample_id=""))
        choice, code, existing, reason = W.QComboBox(), W.QLineEdit(), W.QComboBox(), W.QLineEdit()
        for k, name in _ACTION.items():
            if not state or k != "defer":
                choice.addItem(("补做 · " if state and k != "skip" else "") + name, k)
        choice.setCurrentIndex(choice.findData(draft["action"]))
        code.setText(draft["code"])
        reason.setText(draft["reason"])
        existing.addItem("未选", "")
        if state:
            reason.setPlaceholderText("原暂缓：" + state["reason"])
        for col, w in enumerate((choice, code, existing, reason), 3):
            self.table.setCellWidget(n, col, w)

        def change(*_):
            action = choice.currentData()
            if action in ("link", "replace") and existing.count() == 1:
                existing.blockSignals(True)
                for s in self._samples:
                    name = s["code"] or ("无编号 · " + s.get("name", ""))
                    existing.addItem(f"{name}  ·  {s['sample_id']}", s["sample_id"])
                    existing.setItemData(existing.count() - 1, existing.itemText(existing.count() - 1),
                                         C.Qt.ItemDataRole.ToolTipRole)
                existing.setCurrentIndex(max(0, existing.findData(draft["sample_id"])))
                existing.blockSignals(False)
            if draft["action"] != action:
                for widget in (code, reason, existing):
                    widget.blockSignals(True)
                code.setText(row.get("planned_code", "") if action == "new" else "")
                existing.setCurrentIndex(0)
                reason.clear()
                for widget in (code, reason, existing):
                    widget.blockSignals(False)
            link = action in ("link", "replace")
            sid = existing.currentData() if link else ""
            if sid and code.text():
                code.blockSignals(True)
                code.clear()
                code.blockSignals(False)
            code.setEnabled(action == "new" or (action == "replace" and not sid))
            existing.setEnabled(link)
            existing.setToolTip(existing.currentText())
            reason.setEnabled(action != "skip")
            if state and action == "skip":
                reason.setPlaceholderText("原暂缓：" + state["reason"])
            if action != "skip":
                reason.setPlaceholderText("必填：替换原因" if action == "replace" else "选填")
            draft.update(action=action, code=code.text(), sample_id=sid, reason=reason.text())
            self._count()
        choice.currentIndexChanged.connect(change)
        existing.currentIndexChanged.connect(change)
        code.textChanged.connect(change)
        reason.textChanged.connect(change)
        change()

    def _fill(self):
        for n, row in enumerate(self.visible_rows):
            if not is_cancelled(row) and row["row_id"] not in self.states:
                choice = self.table.cellWidget(n, 3)
                if choice is not None and choice.currentData() == "skip":
                    choice.setCurrentIndex(choice.findData("new"))

    def _preview(self):
        if self._done or self._busy:
            return
        try:
            self._proposal = preview(self.ctx, [v for v in self.edits.values() if v["action"] != "skip"])
        except ValueError as exc:
            self.feedback.setText("未写入：" + str(exc))
            return
        rows = {r["row_id"]: r for r in self.ctx.rows}
        created = {s["sample_id"] for s in self._proposal.created}
        self.review.setRowCount(0)
        self.review.setRowCount(len(self._proposal.events))
        for n, ev in enumerate(self._proposal.events):
            action = ("补做 · " if ev["makeup"] else "") + _ACTION[ev["action"]]
            sid = ev["sample_id"]
            for col, value in enumerate((ev["planned_code"], self._detail(rows[ev["row_id"]]), action,
                                         ev["code"] or ("无编号" if sid else "不建样"),
                                         "新建" if sid in created else sid,
                                         ev["reason"])):
                self.review.setItem(n, col, _cell(value))
            cell = self.review.item(n, 0)
            cell.setToolTip(f"{ev['planned_code']}\n行 ID：{ev['row_id']}")
        counts = Counter(e["action"] for e in self._proposal.events)
        self.pages.setCurrentIndex(1)
        cancelled = sum(is_cancelled(r) for r in self.ctx.rows)
        self.feedback.setText(f"将新增 {len(created)} 个样品，暂缓 {counts['defer']} 行，"
                              f"替换 {counts['replace']} 行。已取消 {cancelled} 行不在本次登记内。"
                              "确认后不改写原计划。")
        self.preview_button.hide()
        self.back_button.show()
        self.confirm_button.show()
        self.confirm_button.setEnabled(True)
        self.back_button.setFocus()

    def _confirm(self):
        if self._busy or self._done or self._proposal is None:
            return
        self._busy = True
        self.confirm_button.setEnabled(False)
        try:
            self.on_commit(self._proposal)
        except Exception as exc:
            self._back()
            self.feedback.setText("登记未确认：" + str(exc))
        else:
            self._done = True
            self.accept()
        finally:
            self._busy = False

