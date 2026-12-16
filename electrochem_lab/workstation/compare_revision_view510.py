"""From an exact rerun receipt to a fresh, explicitly chosen comparison."""
from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import QThread, Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QListWidget, QListWidgetItem, QStackedWidget,
    QTabWidget, QVBoxLayout, QWidget,
)

from .execution_review_view57 import _box, _issues, _lines, _small
from .identity_reanalysis_view59 import (
    ExecutionReviewDialog59, IdentityReanalysisDialog59, IdentityRebindHistory59,
)
from .research_view55 import _bounded_dialog, _button, _label


_ERRORS = (ValueError, KeyError, TypeError, OSError)
_BOUNDARY = (
    "只带入明确选中的 A/B 角色和原目标浓度，不带入原比较的确认理由或科研记录。"
    "旧比较不改；继续后仍须手动生成、核对和保存，不自动导出。"
)


def _target(row):
    x = row.get("target_x")
    if x is None:
        return "原比较未设置目标浓度，本次留空"
    return f'原目标浓度：{x!s} {row.get("x_unit") or "（单位待核）"}'


def _caption(series, *, current=False):
    if not series:
        return "尚未找到可核对的对应来源"
    parts = [x for x in (series.get("batch"), series.get("label"), series.get("experiment")) if x]
    label = " · ".join(dict.fromkeys(parts)) or "未登记名称"
    fid = series.get("fit_id") or ""
    evidence = "来源匹配，资格另核" if series.get("current") is True else "待核或已失效"
    return (_small(label, 58) + (f' ｜ 标曲 …{fid[-10:]}' if fid else "")
            + (f'（{evidence}）' if current else ""))


def _roles(row):
    old = {x["role"]: x for x in row.get("old_series", ())}
    new = {x["role"]: x for x in row.get("new_series", ())}
    replacement = row.get("replaced_role")
    result = ["方向保留：B − A", _target(row)]
    for role in ("A", "B"):
        result.extend(("", f'{role} 组｜' + ("只替换此侧" if role == replacement else "保留原角色"),
                       "原比较：" + _caption(old.get(role)),
                       "新比较拟用：" + _caption(new.get(role), current=True)))
    return _lines(*result)


def _evidence(row):
    details = [
        "原比较 ID：" + row["old_entry_id"],
        "原快照 ID：" + (row.get("old_snapshot_id") or "未登记"),
        "本次重算 ID：" + row["reanalysis_id"],
    ]
    for prefix, field in (("历史原比较", "old_series"), ("新比较拟用", "new_series")):
        for fit in row.get(field, ()):
            details.extend(("", prefix + " · " + fit["role"],
                       "横轴／响应单位：" + (fit.get("native_x_unit") or "未登记")
                       + " ／ " + (fit.get("native_y_unit") or "未登记"),
                       "运行 ID：" + (fit.get("run_id") or "未登记"),
                            "标曲 ID：" + (fit.get("fit_id") or "未登记"),
                            "候选来源 ID：" + (fit.get("id") or "未登记"),
                            "来源摘要：" + (fit.get("source_digest") or "未登记")))
    return _lines(*details)


class _ResolveJob(QThread):
    def __init__(self, service, proposal, parent):
        super().__init__(parent)
        self.service, self.proposal = service, deepcopy(proposal)
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.service.resolve_comparison_revision(self.proposal)
        except Exception as error:
            self.error = error


class CompareRevisionDialog510(QDialog):
    """Preview only. Return a checked seed, never create or save a comparison."""

    def __init__(self, service, receipt, parent=None):
        super().__init__(parent)
        self.service = service
        self._receipt = deepcopy(receipt)
        self.outcome = None
        self._candidate_rows = {}
        self._proposal = None
        self._job = None
        self._cancelled = False
        _bounded_dialog(self, "按这次重算发起新比较", 880, 670)
        layout = QVBoxLayout(self)
        layout.addWidget(_label(_BOUNDARY, name="j510_boundary"))
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        choose = QWidget()
        list_layout = QVBoxLayout(choose)
        list_layout.setContentsMargins(0, 0, 0, 0)
        list_layout.addWidget(_label("明确选择一条确实用了原标曲的已保存比较。没有默认项。"))
        self.entries = QListWidget()
        self.entries.setObjectName("j510_entries")
        self.entries.setMaximumHeight(116)
        list_layout.addWidget(self.entries)
        self.entry_summary = _box("j510_entry_summary")
        list_layout.addWidget(self.entry_summary, 1)
        self.stack.addWidget(choose)

        preview = QWidget()
        review = QVBoxLayout(preview)
        review.setContentsMargins(0, 0, 0, 0)
        self.review_state = _label(name="j510_review_state")
        review.addWidget(self.review_state)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("j510_tabs")
        self.roles = _box("j510_roles")
        self.ids = _box("j510_ids")
        self.findings = _box("j510_findings")
        self.tabs.addTab(self.roles, "A/B 原角色与新来源")
        self.tabs.addTab(self.findings, "待核和限制")
        self.tabs.addTab(self.ids, "完整编号与摘要")
        review.addWidget(self.tabs, 1)
        self.stack.addWidget(preview)

        self.status = _label(name="j510_status")
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.preview_btn = _button("预览新比较", "j510_preview", self._preview)
        self.continue_btn = _button("继续到新比较", "j510_continue", self._continue)
        self.continue_btn.setStyleSheet("QPushButton:enabled {background:#126c79;color:white;}")
        self.back_btn = _button("返回选择", "j510_back", self._back)
        self.close_btn = _button("取消", "j510_cancel", self.reject)
        for btn in (self.preview_btn, self.back_btn, self.continue_btn, self.close_btn):
            buttons.addWidget(btn)
        layout.addLayout(buttons)
        self.entries.currentItemChanged.connect(self._show_selection)
        self._load_entries()
        self.close_btn.setFocus(Qt.FocusReason.OtherFocusReason)

    def _entry_id(self):
        item = self.entries.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _notice(self, text=""):
        self.status.setText(_small(text, 210))
        self.status.setToolTip(str(text))

    def _validate_proposal(self, row, selected):
        if (row["project_id"], row["reanalysis_id"], row["old_entry_id"]) != (
                self._receipt["project_id"], self._receipt["id"], selected):
            raise ValueError("原比较或重算回执已变化，未开启新比较。")
        if row.get("can_open") is not True:
            return
        old, new = row.get("old_series", ()), row.get("new_series", ())
        role = row["replaced_role"]
        if (role not in ("A", "B") or not row.get("digest") or row.get("blockers")
                or [x["role"] for x in old] != ["A", "B"]
                or [x["role"] for x in new] != ["A", "B"]):
            raise ValueError("无法确定新比较的 A/B 角色。")
        for a, b in zip(old, new, strict=True):
            if a["role"] == role:
                if (a["run_id"], a["fit_id"], b["run_id"], b["fit_id"]) != (
                    self._receipt["source_run_id"], self._receipt["source_fit_id"],
                    self._receipt["run_id"], self._receipt["fit_id"]
                ):
                    raise ValueError("拟替换的标曲不属于这次重算。")
            elif (a["run_id"], a["fit_id"]) != (b["run_id"], b["fit_id"]):
                raise ValueError("另一侧拟合已变化，不能按原角色继续。")

    def _load_entries(self):
        self.entries.clear()
        self._candidate_rows.clear()
        try:
            for row in self.service.comparison_revision_candidates(self._receipt["id"]):
                key = row["old_entry_id"]
                self._validate_proposal(row, key)
                if key in self._candidate_rows:
                    raise ValueError("原比较登记重复，无法按确切编号选择。")
                self._candidate_rows[key] = deepcopy(row)
            for key, row in self._candidate_rows.items():
                role = row.get("replaced_role") or "位置待核"
                state = "可预览" if row.get("can_open") else "有阻断，可查看原因"
                title = _small(row.get("old_title") or "已保存比较", 38)
                item = QListWidgetItem(f'{title} ｜ {key[-10:]} ｜ {role} ｜ {state}')
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setToolTip(_lines("原比较 ID：" + key, row.get("old_recorded_at"), _target(row)))
                self.entries.addItem(item)
        except _ERRORS as exc:
            self._candidate_rows.clear()
            self.entries.clear()
            self._notice(exc)
        self._show_selection()

    def _show_selection(self, *_):
        row = self._candidate_rows.get(self._entry_id())
        if row:
            detail = _lines("原比较 ID：" + row["old_entry_id"],
                            row.get("old_recorded_at"), _target(row),
                            "进入预览后可核对拟替换的一侧与原比较来源。",
                            _issues(row.get("blockers")))
        elif self._candidate_rows:
            detail = "请选择一条原比较；不会自动选最近保存的一条。"
        else:
            detail = "没有找到确切使用原标曲的已保存比较。没有自动新建比较。"
        self.entry_summary.setPlainText(detail)
        self._buttons()

    def _buttons(self):
        reviewing = self.stack.currentIndex() == 1
        self.preview_btn.setVisible(not reviewing)
        self.preview_btn.setEnabled(not reviewing and self._entry_id() in self._candidate_rows)
        self.back_btn.setVisible(reviewing)
        self.back_btn.setEnabled(self._job is None)
        self.continue_btn.setVisible(reviewing)
        self.continue_btn.setEnabled(bool(reviewing and self._job is None and self._proposal
                                          and self._proposal.get("can_open") is True))
        self.close_btn.setEnabled(not self._cancelled)

    def _preview(self):
        if not self.preview_btn.isEnabled():
            return
        self._notice()
        self._proposal = None
        try:
            key = self._entry_id()
            row = self.service.preview_comparison_revision(self._receipt["id"], key)
            self._validate_proposal(row, key)
            self.roles.setPlainText(_roles(row))
            self.ids.setPlainText(_evidence(row))
            blocked = row.get("blockers")
            warnings = row.get("warnings")
            self.findings.setPlainText(_lines(
                "这是新比较的准备核对，不代表可正式使用或可导出。",
                "目前不能继续：" if blocked else "",
                _issues(blocked), "需重新核对：" if warnings else "", _issues(warnings),
                "两侧有差异，须在新比较中单独核对并重新填写确认理由。"
                if row.get("requires_confirmation") else "",
                "原比较留存的提示（只作历史回查）：" if row.get("historical_warnings") else "",
                _issues(row.get("historical_warnings")),
                "进入正常比较时，原确认理由、观察、解释和下一步均留空。",
            ))
            self.review_state.setText("可继续到新比较；预览未写入。"
                                      if row.get("can_open") else "目前不能继续，请查看阻断原因。")
            self.tabs.setCurrentIndex(0 if row.get("can_open") else 1)
            self._proposal = deepcopy(row)
            self.stack.setCurrentIndex(1)
        except _ERRORS as exc:
            self._notice(exc)
        self._buttons()

    def _back(self):
        if self._job is not None:
            return
        self._proposal = None
        self._notice()
        self.stack.setCurrentIndex(0)
        self._load_entries()
        self.close_btn.setFocus(Qt.FocusReason.OtherFocusReason)

    def _continue(self):
        if not self.continue_btn.isEnabled():
            return
        self._job = _ResolveJob(self.service, self._proposal, self)
        self._job.finished.connect(self._resolved)
        self._notice("正在重验两个来源的工程内归档，不写入工程，不访问外部原文件。")
        self._buttons()
        self._job.start()

    def _resolved(self):
        job, self._job = self._job, None
        job.deleteLater()
        if self._cancelled:
            super().reject()
            return
        proposal = self._proposal
        try:
            if job.error:
                if isinstance(job.error, _ERRORS):
                    raise job.error
                raise ValueError("来源校验未完成。请返回选择并重新核对。")
            seed = job.result
            a, b = proposal["new_series"]
            if (seed.get("verified") is not True or not seed.get("reference_id")
                    or (seed["source_entry_id"], seed["reanalysis_id"], seed["reference_id"]) !=
                        (proposal["old_entry_id"], self._receipt["id"], a["id"])
                    or list(seed["ids"]) != [a["id"], b["id"]]
                    or list(seed["fit_ids"]) != [a["fit_id"], b["fit_id"]]
                    or (seed.get("target_x"), seed.get("x_unit")) !=
                        (proposal.get("target_x"), proposal.get("x_unit"))):
                raise ValueError("继续时比较的标曲、角色或目标已变化，请重新预览。")
            self.outcome = deepcopy(seed)
            self.accept()
        except _ERRORS as exc:
            self._proposal = None
            self._notice(exc)
        self._buttons()

    def reject(self):
        if self._job is not None:
            self._cancelled = True
            self._notice("已取消继续。等待当前只读核验结束，不会打开新比较。")
            self._buttons()
            return
        super().reject()

    def closeEvent(self, event):
        if self._job is not None:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)


class IdentityReanalysisDialog510(IdentityReanalysisDialog59):
    def __init__(self, service, event, parent=None, *, revision_available=False):
        self._revision_available = revision_available
        self._revision_receipt = None
        self.revision_seed = None
        super().__init__(service, event, parent)
        self.revision_btn = _button("按这次重算发起新比较…", "j510_from_receipt", self._open_revision)
        self.layout().itemAt(self.layout().count()-1).layout().insertWidget(0, self.revision_btn)
        self._buttons()

    def _check_receipt(self, receipt, key):
        super()._check_receipt(receipt, key)
        self._revision_receipt = deepcopy(receipt)

    def _buttons(self, *_):
        super()._buttons()
        if hasattr(self, "revision_btn"):
            visible = self.stack.currentIndex() == 2 and self._revision_available
            self.revision_btn.setVisible(visible)
            self.revision_btn.setEnabled(visible and self._revision_receipt is not None)

    def _back(self):
        self._revision_receipt = None
        super()._back()

    def _open_revision(self):
        if not self.revision_btn.isEnabled() or not self._revision_receipt:
            return
        dialog = CompareRevisionDialog510(self.service, self._revision_receipt, self)
        if dialog.exec() and dialog.outcome is not None:
            self.revision_seed = deepcopy(dialog.outcome)
            self.accept()


class IdentityRebindHistory510(IdentityRebindHistory59):
    def __init__(self, service, experiment_id, dataset_id, parent=None, *, on_reanalysis=None,
                 revision_available=False):
        self._revision_available = revision_available
        self.revision_seed = None
        super().__init__(service, experiment_id, dataset_id, parent, on_reanalysis=on_reanalysis)

    def _start_reanalysis(self):
        item = self.events.currentItem()
        if not item or not self._rerun.isEnabled():
            return
        event = self._records[item.data(Qt.ItemDataRole.UserRole)]
        try:
            dialog = IdentityReanalysisDialog510(
                self.service, event, self, revision_available=self._revision_available)
            dialog.exec()
            if dialog.outcome is not None:
                if self._on_reanalysis:
                    self._on_reanalysis(deepcopy(dialog.outcome))
                self.details.appendPlainText("\n新重算结果已登记。旧记录继续只读；请保存工程。")
            if dialog.revision_seed is not None:
                self.revision_seed = deepcopy(dialog.revision_seed)
                self.accept()
        except _ERRORS as exc:
            self.details.appendPlainText("\n无法打开后续核对：" + str(exc))


class ExecutionReviewDialog510(ExecutionReviewDialog59):
    def __init__(self, service, experiment_id, parent=None, *, navigate=None, on_change=None,
                 on_reanalysis=None, open_revision=None):
        self._open_revision = open_revision
        super().__init__(service, experiment_id, parent, navigate=navigate, on_change=on_change,
                         on_reanalysis=on_reanalysis)

    def _history(self):
        did = self._choice(self.datasets)
        if did:
            try:
                dialog = IdentityRebindHistory510(
                    self.service, self.experiment_id, did, self, on_reanalysis=self._completed,
                    revision_available=self._open_revision is not None)
                if dialog.exec() and dialog.revision_seed is not None and self._open_revision:
                    self._open_revision(deepcopy(dialog.revision_seed))
                    self.accept()
            except _ERRORS as exc:
                self._notice(exc)
