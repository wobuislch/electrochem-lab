"""Return an exact C comparison to its frozen question with a human review."""
from copy import deepcopy

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLineEdit,
    QListWidget, QListWidgetItem, QPlainTextEdit, QSplitter, QTabWidget,
    QVBoxLayout, QWidget,
)

from .compare_output53 import fmt, metric_rows, ordered_pair
from .execution_review_view57 import _box, _lines, _small
from .research_view55 import _bounded_dialog, _button, _label
from .source_copy_view5_11_3 import _Task


_ACTIONS = {
    "tentative_support": "暂支持",
    "tentative_no_support": "暂不支持",
    "unresolved": "仍缺证据",
}
_HEALTH = {
    "current": "当前可核（不代替研究者判断）",
    "historical": "历史或失效 · 需复核",
    "unknown": "目前无法核定",
}
_ERRORS = (ValueError, TypeError, KeyError, AttributeError, RuntimeError, OSError)
_SAVE = "关闭复核窗口后按 Ctrl+S，才会随 .ecl5_15 正式保存。"
_NEW = "选择确切的新 A/C 比较。保存人工判断，不自动关闭原待办或改变出件资格。"
_REFS = ("entry_id", "entry_digest", "snapshot_id", "snapshot_digest")


def _entry_keys(entry):
    return entry["entry_id"], entry["digest"], entry["snapshot"]["id"], entry["snapshot"]["digest"]


def _status_text(label, value):
    return _lines(label + "：" + _HEALTH.get(value.get("state"), _HEALTH["unknown"]), value.get("reason"),
                  *[f"  {warning}" for warning in value.get("warnings", ())])


def _numbers(entry):
    snap = entry["snapshot"]
    pair = ordered_pair(snap)
    lines = [
        "固定方向：C − A（表中 B 是确切的后续 C，不是原 A/B 的 B）。",
        f'浓度单位：{snap["x_unit"]} ；响应单位：{snap["y_unit"]}',
        "以下是当时写入比较的既有数值；不是重算、因果或显著性判断。",
    ]
    for name, unit, a, c, delta in metric_rows(snap):
        # The shared scientific formatter preserves nulls, signs and units.
        lines.append(f"{name}：A {fmt(a)}  ｜  C {fmt(c)}  ｜  C − A {fmt(delta, signed=True)}  {unit}")
    for role, side in zip(("A 参照", "C 后续执行（比较的 B 侧）"), pair, strict=True):
        lines.extend((
            "\n" + role,
            f'实验：{side["experiment"]}；批次：{side["batch"]}',
            "拟合 ID：" + side["fit_id"] + "；运行 ID：" + side["run_id"],
            "模型/窗口：" + str(side["model"]) + " / " + str(side["window"]),
        ))
        for row in side.get("sources", ()):
            lines.append(f'数据 {row["dataset_id"]} · 采集 {row.get("acquisition_id") or "未登记"}')
    return _lines(*lines)


class FollowupReviewDialog515(QDialog):
    """One plan at a time; the first highlighted record is never a selection."""

    _save_message = _SAVE

    def __init__(self, service, plan_id, parent=None):
        super().__init__(parent)
        self.service, self.plan_id = service, plan_id
        self._origin = self._stamp()
        self._catalog, self._candidates, self._reviews = None, {}, {}
        self._entry_id = self._result = self._proposal = None
        self._job = self._job_kind = None
        self._closing = self._stale = False
        self.outcome = None
        self.setObjectName("p515_review_dialog")
        _bounded_dialog(self, "复核原问题 · 确切 C 执行", 1130, 735)
        outer = QVBoxLayout(self)
        self.head = _label("正在核对确切计划与执行……", name="p515_plan_scope")
        outer.addWidget(self.head)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("p515_tabs")
        outer.addWidget(self.tabs, 1)

        review = QWidget()
        work = QVBoxLayout(review)
        panes = QSplitter(Qt.Orientation.Horizontal)
        panes.setChildrenCollapsible(False)
        shelf = QWidget()
        left = QVBoxLayout(shelf)
        left.setContentsMargins(0, 0, 0, 0)
        left.addWidget(_label("明确选择已保存的比较"))
        self.candidates = QListWidget()
        self.candidates.setObjectName("p515_candidates")
        self.candidates.setWordWrap(True)
        left.addWidget(self.candidates, 1)
        shelf.setMinimumWidth(200)
        panes.addWidget(shelf)
        self.evidence = _box("p515_evidence", "先明确选中一条比较。不会采用最新、同名或同数值的记录。")
        panes.addWidget(self.evidence)
        panes.setStretchFactor(1, 1)
        panes.setSizes([240, 655])
        work.addWidget(panes, 1)
        form = QFormLayout()
        self.judgment = QComboBox()
        self.judgment.setObjectName("p515_judgment")
        self.judgment.addItem("请明确选择…", "")
        for key, caption in _ACTIONS.items():
            self.judgment.addItem(caption, key)
        self.reviewer = QLineEdit()
        self.reviewer.setObjectName("p515_reviewer")
        self.reviewer.setPlaceholderText("记录人自填，不是身份认证")
        self.reviewer.setMaxLength(80)
        self.basis, self.gap = QPlainTextEdit(), QPlainTextEdit()
        for w, name, hint in (
            (self.basis, "basis", "写清哪些观察与原问题相关；不把拟合当成因果"),
            (self.gap, "gap", "仍缺什么证据／下一步；不能只写一个结论"),
        ):
            w.setObjectName("p515_" + name)
            w.setPlaceholderText(hint)
            w.setMaximumHeight(60)
        initial = QHBoxLayout()
        initial.addWidget(self.judgment, 1)
        initial.addWidget(_label("署名"))
        initial.addWidget(self.reviewer, 2)
        form.addRow("人工判断", initial)
        form.addRow("依据", self.basis)
        form.addRow("尚缺／下一步", self.gap)
        work.addLayout(form)
        self.tabs.addTab(review, "C 证据与人工复核")

        self.context_text = _box("p515_context", "正在核对原问题。")
        self.tabs.addTab(self.context_text, "原问题与执行")
        rd = QSplitter(Qt.Orientation.Horizontal)
        rd.setChildrenCollapsible(False)
        self.history = QListWidget()
        self.history.setObjectName("p515_history")
        self.history.setMinimumWidth(175)
        self.history.setWordWrap(True)
        self.history_text = _box("p515_history_details", "请选择旧复核，只读查看当初判断及现在资格。")
        rd.addWidget(self.history)
        rd.addWidget(self.history_text)
        rd.setStretchFactor(1, 1)
        rd.setSizes([230, 670])
        self.tabs.addTab(rd, "复核历史")

        self.today = _label("现在资格：未选择确切比较。", name="p515_today")
        self.status = _label(_NEW, name="p515_status")
        outer.addWidget(self.today)
        outer.addWidget(self.status)
        bottom = QHBoxLayout()
        self.preview_btn = _button("预览人工复核", "p515_preview", self._preview)
        self.attest = QCheckBox("核对了所选比较和人工判断")
        self.attest.setObjectName("p515_attest")
        self.confirm_btn = _button("追加这次复核", "p515_confirm", self._commit)
        self.close_btn = _button("关闭", "p515_close", self.reject)
        for w in (self.preview_btn, self.attest, self.confirm_btn):
            bottom.addWidget(w)
        bottom.addStretch()
        bottom.addWidget(self.close_btn)
        outer.addLayout(bottom)
        for signal in (self.judgment.currentIndexChanged, self.reviewer.textChanged,
                       self.basis.textChanged, self.gap.textChanged):
            signal.connect(self._edited)
        self.attest.toggled.connect(self._sync)
        self.candidates.currentItemChanged.connect(self._candidate_highlight)
        self.candidates.itemClicked.connect(self._select_result)
        self.candidates.itemActivated.connect(self._select_result)
        self.history.currentItemChanged.connect(self._history_highlight)
        self.history.itemActivated.connect(self._select_history)
        self.history.itemClicked.connect(self._select_history)
        self.tabs.currentChanged.connect(self._tab)
        self.close_btn.setFocus(Qt.FocusReason.OtherFocusReason)
        self._watch = QTimer(self)
        self._watch.setInterval(275)
        self._watch.timeout.connect(self._fresh)
        self.finished.connect(self._watch.stop)
        if self._origin is not None:
            self._watch.start()
            self._start("load", lambda: service.followup_review_context(plan_id), self._loaded)
        else:
            self._notice("没有可核对的当前工程。")
            self._sync()

    def _stamp(self):
        try:
            s = self.service
            return (id(s.project), s.project["id"], s.draft_path.name, s.generation,
                    getattr(s, "_durable_comparison_ids", ()),
                    getattr(s, "_durable_followup_review_ids", ()),
                    getattr(s, "_durable_followup_execution_ids", ()))
        except _ERRORS:
            return None

    def _fresh(self):
        if self._stale:
            return False
        if self._job_kind == "write" or self._origin == self._stamp():
            return True
        self._stale = True
        self._result = self._entry_id = self.outcome = None
        self._forget_preview()
        self._watch.stop()
        self.today.setText("现在资格：无法沿用旧状态。")
        self.evidence.setPlainText("工程、版本或窗口已变化，不能沿用先前预览。")
        self.history_text.setPlainText("工程已经变化，旧查看结果已清除。")
        self._notice("请关闭并重新打开此计划的复核。")
        self._sync()
        return False

    def _notice(self, value):
        self.status.setText(_small(value, 245))
        self.status.setToolTip(str(value))

    @staticmethod
    def _item_id(widget):
        item = widget.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def _selected(self):
        return self._result is not None and self._entry_id == self._item_id(self.candidates)

    def _current(self):
        evidence = self._result["evidence"] if self._selected() else {}
        prior_saved = self._catalog and (self._catalog["latest_review_id"] is None or
                                         self._catalog["latest_review_saved"] is True)
        return bool(self._catalog and self._catalog["can_review"] and prior_saved
                    and self._result and self._result["project_saved"] and evidence.get("state") == "current"
                    and evidence.get("current") is True and evidence.get("publishable") is True)

    def _human(self):
        return dict(decision=self.judgment.currentData(), author=self.reviewer.text().strip(),
                    basis=self.basis.toPlainText().strip(), gap=self.gap.toPlainText().strip())

    def _clear_fields(self):
        for widget in (self.judgment,self.reviewer,self.basis,self.gap):
            widget.blockSignals(True)
            try:
                if widget is self.judgment:
                    widget.setCurrentIndex(0)
                else:
                    widget.clear()
            finally:
                widget.blockSignals(False)

    def _forget_preview(self):
        self._proposal = None
        self.attest.setChecked(False)
        self.attest.setText("核对了所选比较和人工判断")

    def _tab(self, index):
        if index == 2:
            self.today.setText("复核历史：以下分别保留当时人工判断和今天资格。")
        elif self._selected():
            value = self._result["evidence"].get("state")
            self.today.setText("新 A/C 现在资格：" + _HEALTH.get(value, _HEALTH["unknown"]))
        else:
            self.today.setText("现在资格：尚未明确选择新证据。")
        self._sync()

    def _sync(self, *_):
        idle = self._job is None and not self._closing and not self._stale
        current = idle and self._current()
        form_active = current and self.tabs.currentIndex() == 0
        for w in (self.judgment,self.reviewer,self.basis,self.gap):
            w.setEnabled(form_active)
        human = self._human()
        ready = (human["decision"] in _ACTIONS and human["author"] and human["basis"]
                 and (human["decision"] != "unresolved" or human["gap"]))
        self.preview_btn.setEnabled(bool(form_active and ready and self._proposal is None))
        self.attest.setEnabled(bool(form_active and self._proposal))
        self.confirm_btn.setEnabled(bool(form_active and self._proposal and self.attest.isChecked()))
        self.candidates.setEnabled(idle)
        self.history.setEnabled(idle)
        self.close_btn.setEnabled(not self._closing)

    def _load_rows(self, widget, rows, ident, display):
        widget.blockSignals(True)
        try:
            widget.clear()
            for row in rows:
                key = row[ident]
                item = QListWidgetItem(display(row))
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setToolTip(key)
                widget.addItem(item)
            widget.setCurrentRow(-1)
        finally:
            widget.blockSignals(False)

    def _loaded(self, report):
        if (report["plan_id"], report["project_id"]) != (self.plan_id, self._origin[1]):
            raise ValueError("报告不属于所选确切 C 计划。")
        self._catalog = report
        plan = report["plan"]
        execution = report["execution"]
        old = report["origin"]
        self.head.setText(f'C 计划：{_small(plan["name"], 36)} · …{self.plan_id[-10:]}；'
                          + (f'执行 …{execution["id"][-10:]} · {execution["status"]}'
                             if execution else "尚未找到确切执行"))
        self.context_text.setPlainText(_lines(
            "当时明确提出的问题：" + (report["question"] or "未登记"),
            "原待办：" + report["task"]["text"],
            "原待办 ID：" + report["task"]["id"], "来源笔记 ID：" + report["note_id"],
            "本次 C 计划 ID：" + self.plan_id,
            "确切执行 ID：" + (report["experiment_id"] or "尚未执行"),
            "原 A/B 比较条目 ID：" + old["entry_id"],
            "原 A/B 快照 ID：" + old["snapshot"]["id"], "原 A/B 快照摘要：" + old["snapshot"]["digest"],
            _status_text("原 A/B 现在状态（只作来路）", report["origin_status"]),
            "实验完成、原待办已转为计划、人工判断是否回应原问题，三件事分别登记。",
            *report.get("blockers", ()),
        ))
        self._candidates = {r["entry_id"]:r for r in report["candidates"]}
        self._reviews = {r["id"]:r for r in report["reviews"]}
        self._load_rows(self.candidates, self._candidates.values(), "entry_id", lambda r:
                        f'{_small(r.get("title") or "已存比较", 22)} · …{r["entry_id"][-10:]}')
        self._load_rows(self.history, self._reviews.values(), "id", lambda r:
                        _ACTIONS.get(r["decision"],"待核") + f' · …{r["id"][-10:]}\n'
                        + ("已随工程保存" if r["project_saved"] else "待保存工程"))
        if not self._candidates:
            self.evidence.setPlainText("尚无确切候选。没有出件、同一拟合或相同科学数值都不会代替候选。")
        if report.get("blockers"):
            self._notice("；".join(report["blockers"]))
        elif report["latest_review_id"] and not report["latest_review_saved"]:
            self._notice("最新复核仍待保存工程。" + self._save_message)
        else:
            self._notice(_NEW)

    def _candidate_highlight(self, *_):
        if self._item_id(self.candidates) != self._entry_id:
            self._result = self._entry_id = None
            self._forget_preview()
            self.today.setText("现在资格：尚未明确选择新证据。")
            self.evidence.setPlainText("列表高亮不算选择；请点击或按 Enter 确认。")
        self._sync()

    def _history_highlight(self, *_):
        self.history_text.setPlainText("再点击或按 Enter 查看选中的旧复核，不会用于本次确认。")

    def _select_result(self, item):
        ident = item.data(Qt.ItemDataRole.UserRole)
        if (self._job is not None or ident != self._item_id(self.candidates)
                or ident not in self._candidates or not self._fresh()):
            return
        card = self._candidates[ident]
        self._entry_id, self._result = ident, None
        self._forget_preview()
        self._clear_fields()
        self._notice("正在核对这条比较的冻结身份和内档……")
        self.today.setText("现在资格：核对中。")
        def done(packet):
            exact = _entry_keys(packet["entry"])
            if (ident != self._item_id(self.candidates) or exact != tuple(card[k] for k in _REFS)
                    or packet["origin"]["entry_id"] != self._catalog["origin"]["entry_id"]
                    or packet["project_saved"] is not True):
                raise ValueError("返回证据与所选正式比较不一致。")
            self._result = packet
            state = packet["evidence"]
            self.today.setText("新 A/C 现在资格：" + _HEALTH.get(state.get("state"), _HEALTH["unknown"]))
            self.evidence.setPlainText(self._result_text())
            self._notice("可以录入人工判断，预览后单独确认。" if self._current()
                         else "保存资格未通过，只回查证据与限制。")
        self._start("read", lambda: self.service.read_followup_result(self.plan_id, ident), done)

    def _result_text(self):
        entry, state = self._result["entry"], self._result["evidence"]
        entry_key = _entry_keys(entry)
        return _lines(
            "原问题：" + (self._catalog["question"] or "未登记"),
            "C 执行 ID：" + self._catalog["experiment_id"],
            "新比较条目 ID：" + entry_key[0], "新比较条目摘要：" + entry_key[1],
            "新快照 ID：" + entry_key[2], "新快照摘要：" + entry_key[3],
            _status_text("新 A/C 资格", state),
            _numbers(entry),
        )

    def _select_history(self, item):
        ident = item.data(Qt.ItemDataRole.UserRole)
        if (self._job is not None or ident != self._item_id(self.history)
                or ident not in self._reviews or not self._fresh()):
            return
        def done(packet):
            row = packet["review"]
            old = self._reviews[ident]
            if (row["id"], row["digest"]) != (ident, old["digest"]) or ident != self._item_id(self.history):
                raise ValueError("旧复核与保存的精确版本不一致。")
            evidence = packet["evidence"]
            self.history_text.setPlainText(_lines(
                "当时人工判断：" + _ACTIONS[row["decision"]],
                "署名：" + row["author"], "依据：" + row["basis"],
                "尚缺／下一步：" + (row.get("gap") or "未另记"),
                "复核 ID：" + row["id"], "复核摘要：" + row["digest"],
                "记录时间（UTC）：" + row["created_at"],
                "上一版复核 ID：" + (row.get("previous_id") or "这是第一版"),
                "复核版本已随工程保存。" if row["project_saved"] else "会话记录，仍待保存工程。",
                _status_text("这份证据现在状态（不修改旧判断）", evidence),
                "原问题：" + (row["question"] or "未登记"),
                "本次 C 执行 ID：" + row["experiment_id"],
                "当时明确选中的新比较 ID：" + row["binding"]["entry_id"],
                "当时选中的条目摘要：" + row["binding"]["entry_digest"],
            ))
        self._start("history", lambda: self.service.read_followup_review(self.plan_id, ident), done)

    def _edited(self, *_):
        had_preview = self._proposal is not None
        self._forget_preview()
        if had_preview and self._selected():
            self.evidence.setPlainText(self._result_text())
            self._notice("判断、依据或署名已变，请重新预览。")
        self._sync()

    def _preview(self):
        if not self.preview_btn.isEnabled() or not self._fresh():
            return
        wanted = self._entry_id
        latest = self._catalog["latest_review_id"]
        author = self._human()
        self._notice("正在重核确切 C 证据、版本和人工内容；尚未写入。")
        def done(proposal):
            if (proposal["binding"] != self._result["binding"] or wanted != self._item_id(self.candidates)
                    or proposal["previous_id"] != latest
                    or self._human() != author or any(proposal[k] != v for k,v in author.items())):
                raise ValueError("预览版本未对上所选确切条目和人工判断。")
            self._proposal = deepcopy(proposal)
            self.attest.setChecked(False)
            if latest:
                self.attest.setText("核对了证据、人工判断和上一版")
            self.evidence.setPlainText(_lines(
                "待确认；未写入。",
                "拟追加人工判断：" + _ACTIONS[author["decision"]],
                "署名：" + author["author"], "依据：" + author["basis"],
                "尚缺／下一步：" + (author["gap"] or "未另记"),
                "确认最新正式复核 ID：" + latest if latest else "这是第一版人工复核。",
                "上一版摘要：" + proposal["previous_digest"] if latest else "",
                self._result_text(),
            ))
            self._notice("请复核所选比较和人工文字，主动勾选确认后才能追加。")
        self._start("preview", lambda: self.service.preview_followup_review(
            self.plan_id, wanted, **author, expected_previous_id=latest,
            expected_generation=self._origin[3]), done)

    def _commit(self):
        if not self.confirm_btn.isEnabled() or not self._fresh():
            return
        proposal = deepcopy(self._proposal)
        self._forget_preview()
        self._notice("正在重验并追加一条人工复核；既有科学结果与旧版本不会覆盖。")
        def done(row):
            if (row["binding"], row["plan_id"], row["project_saved"]) != (
                    proposal["binding"], self.plan_id, False):
                raise ValueError("追加回执未确认，请重开审阅。")
            self.outcome = deepcopy(row)
            self._catalog["latest_review_saved"] = False
            self._catalog["latest_review_id"] = row["id"]
            self._reviews[row["id"]] = deepcopy(row)
            self._load_rows(self.history, self._reviews.values(), "id", lambda r:
                            _ACTIONS.get(r["decision"],"待核") + f' · …{r["id"][-10:]}\n'
                            + ("已随工程保存" if r["project_saved"] else "待保存工程"))
            self._notice("已追加人工复核，仍待保存工程。" + self._save_message)
            self.evidence.setPlainText(_lines("新复核 ID：" + row["id"], self._save_message, self._result_text()))
        self._start("write", lambda: self.service.commit_followup_review(proposal), done)

    def _start(self, kind, action, done):
        self._job_kind, self._done = kind, done
        self._job = _Task(action, self)
        self._job.finished.connect(self._finish)
        self._sync()
        self._job.start()

    def _finish(self):
        job, self._job = self._job, None
        kind,self._job_kind = self._job_kind,None
        job.deleteLater()
        if self._closing:
            super().reject()
            return
        try:
            stamp = self._stamp()
            if kind == "write" and stamp is not None and stamp[:3] == self._origin[:3] and not job.error:
                self._origin = stamp
            if not self._fresh():
                return
            if job.error:
                if kind == "read":
                    self.today.setText("新 A/C 现在资格：核对未通过。")
                    self.evidence.setPlainText("未获取所选的确切证据。")
                if kind == "history":
                    self.history_text.setPlainText("旧复核的来源或当前状态暂无法核对。")
                if isinstance(job.error, _ERRORS):
                    self._notice(str(job.error) or "没有完成核对。")
                else:
                    self._notice("没有完成核对。请重新打开确切计划。")
            else:
                self._done(job.result)
        except _ERRORS as exc:
            self._notice(str(exc) or "证据或确认回执不完整。")
        self._sync()

    def reject(self):
        if self._job_kind == "write":
            self._notice("确认后正在追加，请等候结果。")
            return
        self._closing = True
        self._forget_preview()
        self._watch.stop()
        if self._job is None:
            super().reject()
        else:
            self._notice("等待读取结束后关闭；不会写入人工复核。")
            self._sync()

    def closeEvent(self, event):
        if self._job is not None:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)
