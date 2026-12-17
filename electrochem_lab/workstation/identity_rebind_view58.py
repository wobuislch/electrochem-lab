"""Explicit correction of one existing data→acquisition association."""
from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLineEdit,
    QListWidget, QListWidgetItem, QPlainTextEdit, QStackedWidget, QTabWidget,
    QVBoxLayout, QWidget,
)

from .execution_review_view57 import ExecutionReviewDialog57, _ACTUAL, _box, _issues, _lines, _small
from .research_view55 import _bounded_dialog, _button, _label


_BOUNDARY = ("只更正本曲线的当前采集关联；不改曲线、已封存事实或旧拟合。"
             "列出的旧比较须重新核对，不自动重算、撤回旧导出或建立新的身份。")
_NO_DEFAULT = ("请用本次的仪器或实验登记核对目标。原关联、未确认采集和不符合条件的对象不可作为新目标；"
               "不因同名、曲线相似或排列顺序而自动选择。")


def _identity_text(ids, labels=None):
    labels = labels or {}
    fields = (("采集","acquisition"), ("样品","sample"), ("电极","electrode"), ("制备批次","batch"))
    return _lines(*(
        f'{title}：{labels.get(k) or ids.get(k) or "未登记"}  [{ids.get(k+"_id") or "无 ID"}]'
        for title,k in fields
    ), f'重复登记：{labels.get("repeat_type") or ids.get("repeat_type") or "未登记"}'
       f' / {labels.get("replicate_id") or ids.get("replicate_id") or "未登记"}',
       "数据 ID：" + (ids.get("dataset_id") or labels.get("dataset_id") or "沿用所选数据 ID"))


def _impact_text(impact):
    content = [
        "可核对的本工程影响范围。未登记或已移走的导出无法穷举。",
        _BOUNDARY,
    ]
    for field,title in (("runs", "运行"), ("results", "已登记计算结果"), ("fits", "拟合"), ("comparisons", "旧比较"),
                        ("tracked_exports", "已登记导出"), ("unaffected_fits", "本次未涉及的拟合")):
        records = impact.get(field) or []
        content.append(f'{title} · {len(records)} 项')
        for record in records:
            ident = record.get("id") or record.get("entry_id")
            if ident is None and field=="results":
                ident = (f'运行 {record.get("run_id") or "未登记"} / '
                         f'曲线 {record.get("dataset_id") or "未登记"}')
            extra = " · ".join(str(record[key]) for key in ("name", "model", "at") if record.get(key))
            content.append(f'  {ident or "缺少稳定编号"}' + (" · " + extra if extra else ""))
    limits = impact.get("limitations")
    if limits:
        content.append(_issues(limits))
    return _lines(*content)


def _compare_csv_impact_text(service, impact, *, event_at=None):
    """Optional 5.12 presentation only; never changes an older impact receipt."""
    read = getattr(service, "comparison_csv_impact", None)
    if not callable(read):
        return ""
    try:
        rows = read(impact, event_at=event_at)
        if not isinstance(rows, list):
            raise ValueError("invalid impact projection")
        output = [f"已随工程保存的比较 CSV 回执 · {len(rows)} 项"]
        for item in rows:
            output.extend((f'  回执 {item["id"]} · 导出 {item["exported_at"]}',
                           f'  SHA-256：{item["sha256"]}'))
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        return "暂无法核对已保存的比较 CSV 回执；不能视作没有。"
    output.append("只列确切关联且已随工程保存的回执；未登记输出不明，不核对文件位置、是否仍存在或发布资格。")
    if event_at is not None:
        output.append("历史仅按不晚于该次更正的导出时间筛选；不证明当时已写入正式工程。")
    return _lines(*output)


def _figure_publication_impact_text(service, impact, *, event_id=None):
    """Optional 5.14 projection; don't rewrite a correction event or read any SVG."""
    read = getattr(service, "figure_publication_impact", None)
    if not callable(read):
        return ""
    try:
        rows = read(impact, event_id=event_id)
        if not isinstance(rows, list):
            raise ValueError("invalid SVG impact projection")
        output = [f"已随工程保存的比较 SVG 回执 · {len(rows)} 项"]
        for item in rows:
            output.extend((
                f'  回执 {item["id"]} · 图稿 {item["draft_id"]}',
                f'  比较条目 {item["entry_id"]} · 导出 {item["exported_at"]}',
                f'  SHA-256：{item["sha256"]}',
            ))
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        return "无法核对已保存的比较 SVG 回执；不能视作没有。"
    output.append("只列已正式保存、在确切影响范围内的回执，不核对文件位置、是否仍存在或发布资格。")
    if event_id is not None:
        output.append("历史按本工程的登记顺序，只列更正前已有的出件；不证明当时已正式保存工程。")
    return _lines(*output)


class IdentityRebindDialog58(QDialog):
    """A modal form won't write until the precise proposal is reviewed and confirmed."""

    def __init__(self, service, experiment_id, dataset_id, parent=None):
        super().__init__(parent)
        self.service, self.experiment_id, self.dataset_id = service, experiment_id, dataset_id
        self.outcome = None
        self._proposal = None
        self._committing = False
        self._seen_impact = False
        self._scope = self._read_candidates()
        _bounded_dialog(self, "更正曲线关联 · 不重写旧依据", 890, 700)
        layout = QVBoxLayout(self)
        subject = _label(f'本次执行 {experiment_id[-8:]}  |  所选曲线 {dataset_id[-8:]}', name="i58_subject")
        subject.setToolTip(f'执行 ID：{experiment_id}\n数据 ID：{dataset_id}')
        layout.addWidget(subject)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        form_page = QWidget()
        input_layout = QVBoxLayout(form_page)
        input_layout.addWidget(_label(_NO_DEFAULT))
        form = QFormLayout()
        input_layout.addLayout(form)
        self.target = QComboBox()
        self.target.setObjectName("i58_target")
        self.target.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.target.setMinimumContentsLength(9)
        form.addRow("新采集（明确选择）", self.target)
        self.actor = QLineEdit()
        self.actor.setObjectName("i58_actor")
        self.actor.setPlaceholderText("核对并提出此更正的记录人")
        self.actor.setMaxLength(80)
        form.addRow("记录人", self.actor)
        self.reason = QPlainTextEdit()
        self.reason.setObjectName("i58_reason")
        self.reason.setPlaceholderText("例如：复核实际登记编号，确认曲线原来绑到了另一支电极")
        self.reason.setFixedHeight(59)
        form.addRow("依据与原因", self.reason)
        self.current = _box("i58_current")
        input_layout.addWidget(self.current, 1)
        self.stack.addWidget(form_page)

        review = QWidget()
        preview = QVBoxLayout(review)
        preview.addWidget(_label("这是预览，尚未写入。请核对旧关联、新关联和受影响的旧结果。"))
        self.review_tabs = QTabWidget()
        self.review_tabs.setObjectName("i58_review_tabs")
        self.review_tabs.currentChanged.connect(self._visited_impact)
        preview.addWidget(self.review_tabs, 1)
        pairs = QWidget()
        both = QHBoxLayout(pairs)
        self.before = _box("i58_before")
        self.after = _box("i58_after")
        for box,title in ((self.before,"更正之前 · 已登记"), (self.after,"更正之后 · 拟关联")):
            col = QVBoxLayout()
            col.addWidget(_label(title))
            col.addWidget(box, 1)
            both.addLayout(col, 1)
        self.review_tabs.addTab(pairs, "关联前后")
        self.effects = _box("i58_impact")
        self.review_tabs.addTab(self.effects, "旧结果与导出影响")
        self.approve = QCheckBox("我已核对两端身份和影响，确认更正")
        self.approve.setObjectName("i58_approve")
        self.approve.setToolTip("先打开「旧结果与导出影响」看过影响范围，再明确勾选。")
        preview.addWidget(self.approve)
        self.stack.addWidget(review)

        self.message = _label(name="i58_message")
        layout.addWidget(self.message)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.preview_btn = _button("预览更正，不写入", "i58_preview", self._preview)
        self.back_btn = _button("返回修改", "i58_back", self._back)
        self.commit_btn = _button("确认更正", "i58_commit", self._commit)
        self.commit_btn.setStyleSheet("QPushButton:enabled {background:#126c79;color:white;}")
        self.cancel_btn = _button("取消", "i58_cancel", self.reject)
        for btn in (self.preview_btn,self.back_btn,self.commit_btn,self.cancel_btn):
            buttons.addWidget(btn)
        layout.addLayout(buttons)
        self.target.currentIndexChanged.connect(self._buttons)
        self.actor.textChanged.connect(self._buttons)
        self.reason.textChanged.connect(self._buttons)
        self.approve.toggled.connect(self._buttons)
        self._load_choices()

    def _read_candidates(self):
        scope = self.service.identity_rebind_candidates(self.experiment_id, self.dataset_id)
        if scope["experiment_id"] != self.experiment_id or scope["dataset_id"] != self.dataset_id:
            raise ValueError("更正候选不属于明确选中的曲线，未打开。")
        return deepcopy(scope)

    def _load_choices(self):
        self.target.blockSignals(True)
        try:
            self.target.clear()
            self.target.addItem("选择一条已核对的采集…", None)
            self._choices = {}
            rejected = []
            for row in self._scope.get("items", ()):
                aid = row["acquisition_id"]
                self._choices[aid] = row
                name = row.get("code") or row.get("name") or "已登记采集"
                label = f'{_small(name,50)}  ·  {aid[-8:]}  ·  {row.get("status") or "待确认"}'
                if row.get("current"):
                    label += "（原关联）"
                elif row.get("eligible") is not True:
                    label += "（不可选）"
                self.target.addItem(label, aid)
                pos = self.target.count()-1
                details = _lines(label,"采集 ID："+aid,_issues(row.get("blockers")))
                self.target.setItemData(pos,details,Qt.ItemDataRole.ToolTipRole)
                if row.get("eligible") is not True or row.get("current"):
                    self.target.model().item(pos).setEnabled(False)
                    rejected.append(details)
            self.target.setCurrentIndex(0)
        finally:
            self.target.blockSignals(False)
        self.current.setPlainText(_lines("当前关联（预览前没有改变）：",
                                         _identity_text(self._scope["before"], self._scope.get("before_identity")),
                                         "不可选的采集：" if rejected else "",
                                         *rejected))
        self._buttons()

    def _messages(self, value):
        self.message.setText(_small(value, 200))
        self.message.setToolTip(str(value))

    def _buttons(self, *_):
        review = self.stack.currentIndex()==1
        self.preview_btn.setVisible(not review)
        self.back_btn.setVisible(review)
        self.commit_btn.setVisible(review)
        selected = self._choices.get(self.target.currentData()) or {}
        self.preview_btn.setEnabled(bool(not review and selected.get("eligible") is True
                                         and not selected.get("current") and self.actor.text().strip()
                                         and self.reason.toPlainText().strip()))
        self.approve.setEnabled(bool(review and self._proposal and self._seen_impact))
        self.commit_btn.setEnabled(bool(review and self._proposal and self._seen_impact and self.approve.isChecked()
                                        and not self._committing))

    def _visited_impact(self,index):
        if index == 1 and self._proposal is not None and self.stack.currentIndex()==1:
            self._seen_impact = True
            self._buttons()

    def _preview(self):
        if not self.preview_btn.isEnabled():
            return
        self._proposal = None
        self._seen_impact = False
        self.approve.setChecked(False)
        self._messages("")
        aid = self.target.currentData()
        try:
            proposal = self.service.preview_identity_rebind(
                self.experiment_id,self.dataset_id,aid,actor=self.actor.text(),reason=self.reason.toPlainText())
            if (proposal["experiment_id"] != self.experiment_id or proposal["dataset_id"] != self.dataset_id
                    or proposal["after"]["acquisition_id"] != aid or not proposal.get("token")
                    or proposal["before"]["acquisition_id"] != self._scope["before"]["acquisition_id"]):
                raise ValueError("预览对象或原关联已变化。未写入，请重新打开。")
            self.before.setPlainText(_identity_text(proposal["before"],proposal.get("before_identity")))
            self.after.setPlainText(_identity_text(proposal["after"],proposal.get("after_identity")))
            impact = proposal["impact"]
            self.effects.setPlainText(_lines(
                _impact_text(impact),
                _compare_csv_impact_text(self.service, impact),
                _figure_publication_impact_text(self.service, impact),
                _issues(proposal.get("warnings")),
                "记录人："+proposal["actor"], "更正依据："+proposal["reason"],
            ))
            self.review_tabs.setTabText(1,
                f'旧结果影响 · {len(impact.get("fits", ()))} 拟合 / {len(impact.get("comparisons", ()))} 比较')
            self.review_tabs.setCurrentIndex(0)
            self._proposal = deepcopy(proposal)
            self.stack.setCurrentIndex(1)
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self._messages(exc)
        self._buttons()

    def _back(self):
        self._proposal = None
        self._seen_impact = False
        self.approve.setChecked(False)
        self.stack.setCurrentIndex(0)
        self._messages("")
        try:
            self._scope = self._read_candidates()
            self._load_choices()
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self._choices = {}
            self._messages(exc)
            self._buttons()

    def _commit(self):
        if not self._proposal or not self.commit_btn.isEnabled() or self._committing:
            return
        self._committing = True
        self._buttons()
        try:
            receipt = self.service.commit_identity_rebind(deepcopy(self._proposal))
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self._messages(exc)
            self._proposal = None
            self.approve.setChecked(False)
        else:
            self.outcome = deepcopy(receipt)
            self._proposal = None
            self.accept()
        finally:
            self._committing = False
            self._buttons()


class IdentityRebindHistory58(QDialog):
    def __init__(self, service, experiment_id, dataset_id, parent=None):
        super().__init__(parent)
        self._csv_impact_service = service
        _bounded_dialog(self,"此曲线的身份更正历史 · 只读",900,660)
        self._records = {}
        layout = QVBoxLayout(self)
        layout.addWidget(_label(f'只显示所选曲线 {dataset_id[-8:]} 的已记录更正，不重读或重写旧结果。'))
        self.events = QListWidget()
        self.events.setObjectName("i58_history")
        self.events.setMaximumHeight(119)
        layout.addWidget(self.events)
        self.details = _box("i58_history_details","请选择一条更正；没有默认项。")
        layout.addWidget(self.details,1)
        items = service.identity_rebind_history(experiment_id,dataset_id)
        for event in items:
            if event["dataset_id"] != dataset_id or event["experiment_id"] != experiment_id:
                raise ValueError("更正历史与所选曲线不一致。")
            ident = event["id"]
            self._records[ident] = event
            row = QListWidgetItem(f'{event.get("confirmed_at") or "时间未登记"}  ·  '
                                 f'{_small(event.get("actor") or "记录人未登记",42)}  ·  {ident[-8:]}')
            row.setData(Qt.ItemDataRole.UserRole,ident)
            row.setToolTip(ident)
            self.events.addItem(row)
        if not items:
            self.details.setPlainText("该曲线没有已登记的身份更正。")
        self.events.currentItemChanged.connect(self._show)
        buttons = QHBoxLayout()
        buttons.addStretch()
        close = _button("关闭","i58_history_close",self.reject)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        # QListWidget otherwise selects its first row when Qt gives it focus.
        close.setFocus(Qt.FocusReason.OtherFocusReason)

    def _show(self, item, *_):
        if not item:
            return
        event = self._records[item.data(Qt.ItemDataRole.UserRole)]
        self.details.setPlainText(_lines(
            "更正事件 ID："+event["id"],
            "依据："+(event.get("reason") or "未登记"),
            "更正前：",_identity_text(event["before"],event.get("before_identity")),
            "更正后：",_identity_text(event["after"],event.get("after_identity")),
            _impact_text(event["impact"]),
            _compare_csv_impact_text(self._csv_impact_service, event["impact"],
                                     event_at=event.get("confirmed_at") or ""),
            _figure_publication_impact_text(self._csv_impact_service, event["impact"], event_id=event["id"]),
        ))


class ExecutionReviewDialog58(ExecutionReviewDialog57):
    """Preserve the 5.7 review while adding a deliberately bounded correction path."""

    def __init__(self, service, experiment_id, parent=None, *, navigate=None, on_change=None):
        self._on_change = on_change
        self.rebind_outcome = None
        super().__init__(service,experiment_id,parent,navigate=navigate)

    def _make_datasets(self):
        super()._make_datasets()
        layout = self.tabs.widget(self.tabs.count()-1).layout()
        # Separate row keeps the existing 5.7 source controls readable on narrow displays.
        row = QHBoxLayout()
        self.rebind_btn = _button("更正所选曲线关联…","x58_rebind",self._rebind)
        self.history_btn = _button("查看该曲线更正历史","x58_history",self._history)
        row.addWidget(self.rebind_btn)
        row.addWidget(self.history_btn)
        row.addStretch()
        layout.addLayout(row)
        self._rebind_buttons()

    def _rebind_buttons(self):
        did = self._choice(self.datasets)
        rec = self._datasets.get(did) or {}
        eligible = bool(did and rec.get("acquisition_id") and rec.get("binding_state") == "linked")
        self.rebind_btn.setEnabled(eligible)
        self.rebind_btn.setToolTip("只更正本次执行已有的有效关联；未关联项沿用原登记入口。")
        self.history_btn.setEnabled(bool(did))

    def _show_dataset(self,*args):
        super()._show_dataset(*args)
        if hasattr(self,"rebind_btn"):
            self._rebind_buttons()

    def _refresh_rebind(self,did):
        report = deepcopy(self.service.inspect_execution_review(self.experiment_id))
        if report["experiment_id"] != self.experiment_id:
            raise ValueError("交接记录已变化，请重新打开。")
        self._review = report
        self._actions = {(r["kind"],r["object_id"]):r for r in report.get("actions",())}
        self._archive_receipts.clear()
        while self.tabs.count():
            old = self.tabs.widget(0)
            self.tabs.removeTab(0)
            old.deleteLater()
        self._make_summary()
        self._make_acquisitions()
        self._make_datasets()
        ready = "交接登记最低项已齐，文件与正式比较需分别核对" if report.get("minimum_ready") else "交接登记有待核项"
        self.state.setText(f'C 执行 {self.experiment_id[-8:]}  |  {ready}  |  '+
                           _ACTUAL.get(report["actual"].get("state"),"实际证据待核"))
        self.tabs.setCurrentIndex(2)
        for i in range(self.datasets.count()):
            item = self.datasets.item(i)
            if item.data(Qt.ItemDataRole.UserRole)==did:
                self.datasets.setCurrentItem(item)
                break

    def _rebind(self):
        did = self._choice(self.datasets)
        if not did or not self.rebind_btn.isEnabled():
            return
        try:
            dialog = IdentityRebindDialog58(self.service,self.experiment_id,did,self)
            if dialog.exec() and dialog.outcome:
                self.rebind_outcome = deepcopy(dialog.outcome)
                if self._on_change:
                    self._on_change(deepcopy(self.rebind_outcome))
                self._refresh_rebind(did)
                self._notice("该曲线的登记关联已更正，旧结果保留待核；请保存工程。")
        except (ValueError,TypeError,KeyError,OSError) as exc:
            self._notice(exc)

    def _history(self):
        did = self._choice(self.datasets)
        if did:
            try:
                IdentityRebindHistory58(self.service,self.experiment_id,did,self).exec()
            except (ValueError,TypeError,KeyError,OSError) as exc:
                self._notice(exc)
