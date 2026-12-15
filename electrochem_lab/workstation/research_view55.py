"""5.5: author-entered questions and explicitly reviewed blank plan drafts."""
from __future__ import annotations

from copy import deepcopy
import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget, QTabWidget, QTableWidget,
    QVBoxLayout, QWidget,
)

from .compare_view54 import CompareDialog54


_STATES = {"open": "待处理", "done": "已完成", "withdrawn": "已撤回", "converted": "已生成计划草稿"}
_NO_INHERIT = ("不会复制上一批的样品、电极、制备批次、重复编号、采集、原始文件或实际执行条件。"
               "计划值从本表新录入；不会生成实验记录、计算或导出。")
_CSS = """
QDialog {background:#f5f7f9;color:#233447;}
QLineEdit,QPlainTextEdit,QListWidget,QTableWidget {background:white;border:1px solid #d4dfe8;border-radius:3px;padding:4px;}
QPushButton {background:white;border:1px solid #cad9e5;border-radius:3px;padding:5px 12px;color:#235064;}
QPushButton:disabled {background:#edf1f5;color:#8091a1;}
QPushButton#p55_commit:enabled,QPushButton#r55_save:enabled {background:#126c79;color:white;}
"""


def _label(text="", *, wrap=True, name=None):
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    label.setText(text)
    if name:
        label.setObjectName(name)
    return label


def _button(text, name, slot):
    button = QPushButton(text)
    button.setObjectName(name)
    button.setAutoDefault(False)
    button.clicked.connect(slot)
    return button


def _editor(name, placeholder="", *, multiline=False, read_only=False):
    edit = QPlainTextEdit() if multiline else QLineEdit()
    edit.setObjectName(name)
    edit.setPlaceholderText(placeholder)
    edit.setReadOnly(read_only)
    return edit


def _scroll(widget):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(widget)
    area.setFrameShape(QScrollArea.Shape.NoFrame)
    return area


def _bounded_dialog(dialog, title, width, height):
    dialog.setWindowTitle(title)
    screen = dialog.screen()
    if screen:
        geom = screen.availableGeometry()
        width, height = min(width, int(geom.width()*.92)), min(height, int(geom.height()*.89))
    dialog.resize(width, height)
    dialog.setStyleSheet(_CSS)


def _lines(values):
    return "\n".join(x for x in values if x)


def _technical_text(value):
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)


class PlanDraftDialog55(QDialog):
    """No plan is written during form entry or preview."""

    def __init__(self, service, task_id, parent=None):
        super().__init__(parent)
        self.service = service
        self.task_id = task_id
        self.outcome = None
        self._proposal = None
        self._committing = False
        task = service.research_task(task_id)
        if task.get("state") != "open":
            raise ValueError("只允许为明确选中的待处理研究事项生成新的计划草稿。")
        _bounded_dialog(self, "新一批空计划 · 明确预览后才写入", 700, 730)
        layout = QVBoxLayout(self)
        self._task_text = task["task"]["text"]
        summary = " ".join(self._task_text.split())
        if len(summary) > 115:
            summary = summary[:114] + "…"
        self.source_hint = _label("来自选中的待办：" + summary, name="p55_task_source")
        self.source_hint.setToolTip(self._task_text)
        self.source_hint.setStyleSheet("color:#1c536c;background:#e9f3f8;padding:5px")
        layout.addWidget(self.source_hint)
        self.body = QStackedWidget()
        layout.addWidget(self.body, 1)
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.addRow(_label("这是新一批的计划意图。字段没有从 A/B 自动填充；需要什么由你明确填写。"))
        self.name = _editor("p55_name", "给新计划取名，例如 C 批验证")
        self.question = _editor("p55_question", "明确写出这次要回答的研究问题", multiline=True)
        self.use_task = _button("用所选待办作为研究问题", "p55_use_task", self._use_task_as_question)
        self.question.textChanged.connect(
            lambda: self.use_task.setEnabled(not self.question.toPlainText().strip()))
        self.conditions = _editor("p55_conditions", "可留空；这是拟采用的条件，不是实测条件", multiline=True)
        for edit in (self.question, self.conditions):
            edit.setFixedHeight(61)
        self.method = _editor("p55_method", "可留空；实验方法名称")
        self.method_version = _editor("p55_method_version", "如填方法，请同时明确版本")
        form.addRow("新计划名称", self.name)
        form.addRow("研究问题", self.question)
        form.addRow("", self.use_task)
        form.addRow("拟定条件", self.conditions)
        form.addRow("方法", self.method)
        form.addRow("方法版本", self.method_version)
        param_widget = QWidget()
        params_layout = QVBoxLayout(param_widget)
        params_layout.setContentsMargins(0, 0, 0, 0)
        self.parameters = QTableWidget(1, 3)
        self.parameters.setObjectName("p55_parameters")
        self.parameters.setHorizontalHeaderLabels(("计划参数名", "计划值", "单位（可空）"))
        self.parameters.horizontalHeader().setStretchLastSection(True)
        self.parameters.setMinimumHeight(82)
        self.parameters.setMaximumHeight(134)
        params_layout.addWidget(self.parameters)
        params_layout.addWidget(_button("添加一个计划参数", "p55_add_parameter",
                                       lambda: self.parameters.insertRow(self.parameters.rowCount())))
        form.addRow(param_widget)
        form.addRow(_label(_NO_INHERIT))
        self.body.addWidget(_scroll(form_widget))

        review = QWidget()
        review_layout = QVBoxLayout(review)
        review_layout.addWidget(_label("核对即将写入的研究问题、计划字段和来源。当前还没有写入。"))
        self.receipt = _editor("p55_preview_result", multiline=True, read_only=True)
        review_layout.addWidget(self.receipt, 1)
        self.approve = QCheckBox("我确认：仅生成新计划，不继承旧身份")
        self.approve.setObjectName("p55_approve")
        self.approve.toggled.connect(self._buttons)
        review_layout.addWidget(self.approve)
        self.body.addWidget(review)
        self.error = _editor("p55_error", multiline=True, read_only=True)
        self.error.setMaximumHeight(57)
        self.error.hide()
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        actions.addStretch()
        self.back_btn = _button("返回修改", "p55_back", self._back)
        self.preview_btn = _button("预览，不写入", "p55_preview", self._preview)
        self.commit_btn = _button("确认生成计划草稿", "p55_commit", self._commit)
        self.cancel_btn = _button("取消", "p55_cancel", self.reject)
        for button in (self.back_btn, self.preview_btn, self.commit_btn, self.cancel_btn):
            actions.addWidget(button)
        self._buttons()

    def _message(self, text=""):
        self.error.setPlainText(text)
        self.error.setVisible(bool(text))

    def _use_task_as_question(self):
        if not self.question.toPlainText().strip():
            self.question.setPlainText(self._task_text)

    def _buttons(self, *_):
        previewed = self.body.currentIndex() == 1
        self.preview_btn.setVisible(not previewed)
        self.back_btn.setVisible(previewed)
        self.commit_btn.setVisible(previewed)
        self.commit_btn.setEnabled(bool(previewed and self._proposal and self.approve.isChecked()
                                        and not self._committing))

    def _draft_values(self):
        rows = []
        for r in range(self.parameters.rowCount()):
            values = tuple(self.parameters.item(r, c).text().strip()
                           if self.parameters.item(r,c) else "" for c in range(3))
            if any(values):
                if not all(values[:2]):
                    raise ValueError("每个计划参数需填写名称和值，单位可留空。")
                rows.append(dict(zip(("name", "value", "unit"), values)))
        return dict(name=self.name.text().strip(), question=self.question.toPlainText().strip(),
                    conditions=self.conditions.toPlainText().strip(), parameters=rows,
                    method=self.method.text().strip(), method_version=self.method_version.text().strip())

    def _preview(self):
        self._proposal = None
        self._message()
        try:
            values = self._draft_values()
            if not values["name"] or not values["question"]:
                raise ValueError("先填写新计划名称和这次确切要回答的研究问题。")
            if bool(values["method"]) != bool(values["method_version"]):
                raise ValueError("请一起填写方法和版本，或都留空。")
            proposal = self.service.preview_plan_draft(self.task_id, **values)
            self.receipt.setPlainText(self._format_preview(proposal))
            self._proposal = deepcopy(proposal)
            self.approve.setChecked(False)
            self.body.setCurrentIndex(1)
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self._message(str(exc))
        self._buttons()

    def _format_preview(self, proposal):
        draft = proposal["initial"]
        params = draft.get("parameters") or []
        return _lines([
            "名称：" + draft["name"],
            "研究问题：" + draft["purpose"],
            "拟定条件：" + (draft.get("conditions") or "留空，未登记执行值"),
            "方法及版本：" + (f'{draft["method"]} · {proposal["method_version"]}'
                               if draft.get("method") else "留空"),
            "计划参数：" + ("；".join(f'{p["name"]} = {p["value"]} {p.get("unit", "")}'.rstrip()
                                     for p in params) if params else "留空"),
            "来自选中的待办：" + self._task_text,
            _NO_INHERIT,
        ])

    def _back(self):
        self.approve.setChecked(False)
        self._proposal = None
        self.body.setCurrentIndex(0)
        self._message()
        self._buttons()

    def _commit(self):
        if self._committing or not self._proposal or not self.approve.isChecked() or self.body.currentIndex()!=1:
            return
        self._committing = True
        self._buttons()
        try:
            lineage = self.service.commit_plan_draft(deepcopy(self._proposal))
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self._message(str(exc))
            self.approve.setChecked(False)
            self._proposal = None
        else:
            self.outcome = deepcopy(lineage)
            self._proposal = None
            self.accept()
        finally:
            self._committing = False
            self._buttons()


class ResearchDialog55(QDialog):
    """Keep notes and plan intent separate from frozen comparison results."""

    def __init__(self, service, parent=None, *, comparison_id=None, plan_id=None, open_comparison=None):
        super().__init__(parent)
        if bool(comparison_id) == bool(plan_id):
            raise ValueError("请选择一条已保存的比较，或者一份明确的新计划。")
        self.service = service
        self.comparison_id = comparison_id
        self.plan_id = plan_id
        self.outcome = None
        self._open_comparison = open_comparison
        _bounded_dialog(self, "计划来源" if plan_id else "研究记录与待办", 765, 680)
        self.layout_ = QVBoxLayout(self)
        self.source_state = _label(name="r55_source_state")
        self.source_state.setStyleSheet("color:#1b516b;background:#e7f2f8;padding:6px;")
        self.layout_.addWidget(self.source_state)
        if plan_id:
            self._plan_source(plan_id)
        else:
            self._comparison_form()

    def _plan_source(self, plan_id):
        lineage = self.service.source_for_plan(plan_id)
        if not lineage:
            self.source_state.setText("本计划没有登记来自比较待办的传承，不能猜测原结论。")
        else:
            self.source_state.setText("仅回查生成时的计划意图；当前计划编辑与当时来源分别保存。")
        self.source_doc = _editor("r55_plan_origin", multiline=True, read_only=True)
        self.source_doc.setPlainText(self._lineage_text(lineage) if lineage else "")
        self.layout_.addWidget(self.source_doc, 1)
        actions = QHBoxLayout()
        self.layout_.addLayout(actions)
        actions.addStretch()
        if lineage and self._open_comparison:
            entry_id = lineage["source_anchor"]["entry_id"]
            actions.addWidget(_button("查看原比较（只读历史）", "r55_source_open",
                                      lambda: self._go_to_comparison(entry_id)))
        actions.addWidget(_button("关闭", "r55_close", self.reject))

    def _go_to_comparison(self, entry_id):
        # The exact journal ID, never visual sort order or matching title.
        self.accept()
        self._open_comparison(entry_id)

    def _lineage_text(self, lineage):
        anchor = lineage["source_anchor"]
        initial = lineage["initial"]
        task = self.service.research_task(lineage["task_id"])["task"]
        return _lines([
            "待解决的旧问题：" + task["text"],
            f'生成时计划：{initial["name"]}',
            f'生成时研究问题：{initial["purpose"]}',
            "生成时拟定条件：" + (initial.get("conditions") or "未填写"),
            "生成时方法版本：" + (f'{initial["method"]} · {lineage["method_version"]}'
                                  if initial.get("method") else "未填写"),
            "生成时参数：" + _technical_text(initial.get("parameters") or []),
            "当前计划字段已编辑，以上仍为生成时记录。" if lineage.get("current_edited") else "",
            "原比较记录 ID：" + anchor["entry_id"],
            "研究待办 ID：" + task["id"],
            "完整来路（便于复制）：" + _technical_text(lineage),
        ])

    def _comparison_form(self):
        self.tabs = QTabWidget()
        self.layout_.addWidget(self.tabs, 1)
        inputs = QWidget()
        form = QFormLayout(inputs)
        form.addRow(_label("以下是作者的观察、可能解释与待核事项。不会写入旧比较，也不会冒充实测或自动给出结论。"))
        self.author = _editor("r55_author", "明确填写记录人")
        self.observation = _editor("r55_observation", "区分实测、模型估计和差值", multiline=True)
        self.hypotheses = _editor("r55_hypotheses", "可记录多个解释；不是已证实机制", multiline=True)
        self.evidence_gaps = _editor("r55_evidence_gaps", "现有条件、独立重复或对照还缺什么？", multiline=True)
        self.task_text = _editor("r55_tasks", "每行一条可验证的后续待办；只记观察可留空", multiline=True)
        for edit in (self.observation, self.hypotheses, self.evidence_gaps, self.task_text):
            edit.setFixedHeight(67)
        for name, edit in (("记录人", self.author), ("观察", self.observation), ("可能解释", self.hypotheses),
                           ("证据不足之处", self.evidence_gaps), ("下一步待办", self.task_text)):
            form.addRow(name, edit)
        self.tabs.addTab(_scroll(inputs), "记录观察与待办")
        tasks_page = QWidget()
        tasks_layout = QVBoxLayout(tasks_page)
        tasks_layout.addWidget(_label("选择一条明确的待办。历史或证据待核的比较可以保存研究笔记，不能发起新计划。"))
        self.task_list = QListWidget()
        self.task_list.setObjectName("r55_task_list")
        self.task_list.setWordWrap(True)
        self.task_list.currentItemChanged.connect(self._select_task)
        tasks_layout.addWidget(self.task_list, 1)
        self.task_details = _editor("r55_task_details", multiline=True, read_only=True)
        self.task_details.setMaximumHeight(123)
        tasks_layout.addWidget(self.task_details)
        self.tabs.addTab(tasks_page, "待办与来源")
        self.message = _label(name="r55_message")
        self.layout_.addWidget(self.message)
        row = QHBoxLayout()
        self.layout_.addLayout(row)
        row.addStretch()
        self.save_note_btn = _button("追加研究记录", "r55_save", self._save_note)
        self.prepare_btn = _button("为选中待办准备空计划", "r55_plan_open", self._prepare_plan)
        self.plan_origin_btn = _button("查看已生成计划来路", "r55_plan_origin_open", self._show_link)
        row.addWidget(self.save_note_btn)
        row.addWidget(self.prepare_btn)
        row.addWidget(self.plan_origin_btn)
        row.addWidget(_button("关闭", "r55_close", self.reject))
        self.tabs.currentChanged.connect(self._select_task)
        self._refresh()

    def _refresh(self, task_id=None):
        proof = self.service.capture_research_source(self.comparison_id, verify=False)
        self._can_plan = proof.get("can_draft") is True
        anchor = proof["anchor"]
        self.source_state.setText(("已保存比较 · 研究计划仍需提交时核对" if self._can_plan else
                                   "历史／待核比较 · 只记研究线索，不生成计划")
                                  + "   |   记录 " + anchor["entry_id"][:12])
        self.source_state.setToolTip(_technical_text(proof))
        notes = self.service.research_notes(self.comparison_id)
        self.task_list.blockSignals(True)
        try:
            self.task_list.clear()
            for note in notes:
                for task in note["tasks"]:
                    found = self.service.research_task(task["id"])
                    item = QListWidgetItem(f'[{_STATES.get(found["state"], "待核")}] {task["text"]}')
                    item.setData(Qt.ItemDataRole.UserRole, ("task", task["id"]))
                    self.task_list.addItem(item)
                    if task["id"] == task_id:
                        self.task_list.setCurrentItem(item)
                if not note["tasks"]:
                    first = (note.get("observation") or note.get("hypotheses") or
                             note.get("evidence_gaps") or "仅保留研究笔记")
                    item = QListWidgetItem(f'[仅笔记] {first[:90]}')
                    item.setData(Qt.ItemDataRole.UserRole, ("note", deepcopy(note)))
                    self.task_list.addItem(item)
        finally:
            self.task_list.blockSignals(False)
        self._select_task()

    def _selected(self):
        item = self.task_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else (None, None)

    def _select_task(self, *_):
        kind, key = self._selected()
        item = self.service.research_task(key) if kind == "task" else None
        note = item["note"] if item else key if kind == "note" else None
        show_tasks = self.tabs.currentIndex() == 1
        self.save_note_btn.setVisible(not show_tasks)
        self.prepare_btn.setVisible(show_tasks)
        self.plan_origin_btn.setVisible(bool(show_tasks and item and item.get("plan_id")))
        self.prepare_btn.setEnabled(bool(self._can_plan and item and item["state"] == "open"))
        self.task_details.setPlainText(_lines([
            "记录人：" + note["author"],
            "观察：" + (note.get("observation") or "未填写"),
            "可能解释：" + (note.get("hypotheses") or "未填写"),
            "证据不足：" + (note.get("evidence_gaps") or "未填写"),
        ]) if note else "")

    def _save_note(self):
        button = self.save_note_btn
        button.setEnabled(False)
        try:
            txt = self.task_text.toPlainText()
            self.service.add_research_note(self.comparison_id,
                observation=self.observation.toPlainText(), hypotheses=self.hypotheses.toPlainText(),
                evidence_gaps=self.evidence_gaps.toPlainText(), tasks=[r.strip() for r in txt.splitlines() if r.strip()],
                author=self.author.text())
            for editor in (self.observation, self.hypotheses, self.evidence_gaps, self.task_text):
                editor.clear()
            self._refresh()
            self.tabs.setCurrentIndex(1)
            self.message.setText("已追加研究记录，不改写原比较。请保存工程。")
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self.message.setText(str(exc))
        finally:
            button.setEnabled(True)

    def _prepare_plan(self):
        kind, task_id = self._selected()
        if kind != "task" or not self.prepare_btn.isEnabled():
            return
        try:
            proof = self.service.capture_research_source(self.comparison_id, verify=False)
            if proof.get("can_draft") is not True:
                self._refresh(task_id)
                raise ValueError("该比较的依据当前待核，只保留研究记录。")
            dialog = PlanDraftDialog55(self.service, task_id, self)
            if dialog.exec() and dialog.outcome:
                self.outcome = deepcopy(dialog.outcome)
                self._refresh(task_id)
                self.message.setText("已登记新的空计划草稿。旧实验和比较未改动；请保存工程。")
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self.message.setText(str(exc))

    def _show_link(self):
        kind, key = self._selected()
        if kind != "task":
            return
        try:
            plan_id = self.service.research_task(key).get("plan_id")
            if plan_id:
                ResearchDialog55(self.service, self, plan_id=plan_id,
                                 open_comparison=self._open_comparison).exec()
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self.message.setText(str(exc))


class PlanSourceDialog55(ResearchDialog55):
    """Provide Lab with an explicit, read-only plan-source entry point."""

    def __init__(self, service, plan_id, parent=None, *, open_comparison=None):
        super().__init__(service, parent, plan_id=plan_id, open_comparison=open_comparison)


class CompareDialog55(CompareDialog54):
    """Add an explicit handoff from a saved, stable comparison journal entry."""

    def __init__(self, service, parent=None, *, history=(), save=None, trace=None, export_safe=None,
                 current_evidence=None, open_research=None):
        self._research_service = getattr(service, "service", service)
        self._open_research = open_research
        self._saved_receipt = None
        def store(snap, notes):
            result = save(snap, notes)
            if isinstance(result, str) and result:
                self._saved_receipt = (result, snap["id"], snap["digest"])
            return result
        super().__init__(service, parent, history=history, save=store if save else None, trace=trace,
                         export_safe=export_safe, current_evidence=current_evidence)
        note_layout = self.notes["next_step"].parentWidget().layout()
        self.research_btn = _button("研究记录与待办", "phase55Research", self._handoff)
        note_layout.addRow(self.research_btn)
        for widget in self.notes.values():
            widget.textChanged.connect(self._update_research)
        self.history.currentIndexChanged.connect(self._update_research)
        self._update_research()

    def _entry(self):
        if self.snapshot is None or self._dirty:
            return None
        if self._historical:
            i = self.history.currentData()
            row = self._records[i] if type(i) is int and 0 <= i < len(self._records) else {}
            frozen = row.get("snapshot") or {}
            if frozen.get("id") == self.snapshot["id"] and frozen.get("digest") == self.snapshot["digest"]:
                return row.get("entry_id")
        elif self._saved_receipt and self._saved_receipt[1:] == (self.snapshot["id"], self.snapshot["digest"]):
            return self._saved_receipt[0]
        return None

    def _update_research(self, *_):
        button = getattr(self, "research_btn", None)
        if button is not None:
            entry = self._entry()
            button.setEnabled(bool(entry))
            button.setToolTip("基于这条已保存的比较记录单独记录研究事项。"
                              if entry else "先保存本次比较（含文字），或明确选择一条已存历史。")

    def _display(self, snap, historical):
        super()._display(snap, historical)
        self._update_research()

    def _clear(self, *, clear_notes=False):
        super()._clear(clear_notes=clear_notes)
        self._update_research()

    def save_record(self):
        before = len(self._records)
        self._saved_receipt = None
        super().save_record()
        if len(self._records) > before and self._saved_receipt:
            self._records[-1]["entry_id"] = self._saved_receipt[0]
        self._update_research()

    def _handoff(self):
        entry_id = self._entry()
        if not entry_id:
            return
        try:
            proof = self._research_service.capture_research_source(entry_id, verify=False)
            anchor = proof["anchor"]
            if (anchor["entry_id"] != entry_id or anchor["snapshot_id"] != self.snapshot["id"]
                    or anchor["snapshot_digest"] != self.snapshot["digest"]):
                raise ValueError("来源与当前选中的冻结比较不一致，没有打开研究记录。")
            if self._open_research:
                self._open_research(entry_id)
            else:
                ResearchDialog55(self._research_service, self, comparison_id=entry_id).exec()
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self.message.setText(str(exc))
