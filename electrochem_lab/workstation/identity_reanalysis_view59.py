"""Read one correction and explicitly rerun an exact, frozen fitted subset."""
from __future__ import annotations

from concurrent.futures import CancelledError
from copy import deepcopy
import json
from threading import Event

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QListWidget, QListWidgetItem, QProgressBar,
    QStackedWidget, QTabWidget, QVBoxLayout, QWidget,
)

from .execution_review_view57 import _box, _issues, _lines, _small
from .identity_rebind_view58 import (
    ExecutionReviewDialog58, IdentityRebindHistory58, _identity_text,
)
from .research_view55 import _bounded_dialog, _button, _label


_BOUNDARY = (
    "只按旧标曲冻结的参数和完整输入重算。新结果单独登记，不覆盖旧结果，"
    "不恢复旧比较、不自动生成新比较或导出。"
)
_CANCELLED = "已取消重算，未追加结果。"
_ERRORS = (ValueError, TypeError, KeyError, OSError)
_MODELS = {"linear": "线性", "log10": "常用对数"}


def _params_text(proposal):
    params = proposal.get("params") or {}
    start = params.get("start")
    end = params.get("end")
    ends = {"both": "含两端", "left": "含左端、不含右端",
            "right": "不含左端、含右端", "neither": "不含两端"}
    closed = params.get("closed")
    start_text = str(start) if start is not None else "原算法按输入起点"
    end_text = str(end) if end is not None else "原算法按输入终点"
    model = proposal.get("model", "")
    algorithm = proposal.get("algorithm", "")
    return _lines(
        "原运行 ID：" + proposal["run_id"], "原标曲 ID：" + proposal["fit_id"],
        "模型：" + _MODELS.get(model, model or "未登记"),
        "冻结算法：" + (str(algorithm) if algorithm else "未登记"),
        f"统计窗：{start_text} 至 {end_text}；"
        + (ends.get(closed, str(closed)) if closed is not None else "沿用原端点定义"),
        "曲线时间单位见「确切输入与身份」；下列为原始冻结参数（不可编辑）。",
        json.dumps(params, ensure_ascii=False, sort_keys=True, indent=2),
        "输入曲线数：" + str(len(proposal.get("dataset_ids") or ())),
    )


def _input_text(proposal):
    ident = proposal["corrected_dataset_id"]
    parts = [
        "本次更正的曲线 ID：" + ident,
        "原标曲冻结时的关联：", _identity_text(proposal.get("before_identity") or {}),
        "此次更正确认的当前关联：", _identity_text(proposal.get("after_identity") or {}),
        "完整拟合输入 · 原顺序（包括同组未更正关联的曲线）：",
        "只核工程内归档及曲线摘要，不访问工程外的原仪器文件。",
    ]
    for idx, row in enumerate(proposal.get("inputs", ()), 1):
        did = row.get("dataset_id") or "未登记"
        parts.extend((
            f'{idx}. {did}' + (" · 本次更正" if did == ident else ""),
            '   时间单位：' + (row.get("x_unit") or "未登记")
            + '；响应单位：' + (row.get("y_unit") or "未登记"),
            '   源摘要：' + (row.get("data_source_sha256") or "未登记"),
            '   曲线摘要：' + (row.get("trace_sha256") or "未登记"),
        ))
    return _lines(*parts)


def _receipt_text(receipt):
    return _lines(
        "新结果已登记在工程中。请保存工程。比较或导出必须另行核对。",
        "旧结果仍按历史回查；本次不更改已出文件，也不替代当前分析选择。",
        "本次更正 ID：" + receipt["correction_id"],
        "原运行 ID：" + receipt["source_run_id"],
        "原标曲 ID：" + receipt["source_fit_id"],
        "新运行 ID：" + receipt["run_id"],
        "新标曲 ID：" + receipt["fit_id"],
        "重算登记 ID：" + receipt["id"], receipt.get("at"),
        "原标曲摘要：" + (receipt.get("source_fit_sha256") or "未登记"),
        "新标曲摘要：" + (receipt.get("fit_sha256") or "未登记"),
    )


class _RerunJob(QThread):
    progress = Signal(int, int)

    def __init__(self, service, proposal, parent):
        super().__init__(parent)
        self.service, self.proposal = service, deepcopy(proposal)
        self.interrupt = Event()
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.service.apply_identity_reanalysis(
                self.proposal, on_progress=self.progress.emit, should_cancel=self.interrupt.is_set)
        except Exception as exc:
            # Never leave a live modal waiting after an unexpected service failure.
            self.error = exc


class IdentityReanalysisDialog59(QDialog):
    """Read and confirm one stable correction/old-fit pair, with no default fit."""

    def __init__(self, service, event, parent=None):
        super().__init__(parent)
        self.service = service
        self._correction = deepcopy(event)
        self.correction_id = self._correction["id"]
        self.outcome = None
        self._job = None
        self._proposal = None
        self._seen_inputs = False
        self._candidates = {}
        self._expected = {(r["run_id"], r["id"])
                          for r in self._correction["impact"].get("fits", ())}
        _bounded_dialog(self, "按这条身份更正定向重算", 870, 680)
        layout = QVBoxLayout(self)
        label = _label(
            f'更正 {self.correction_id[-10:]} ｜ 曲线 {self._correction["dataset_id"][-10:]}',
            name="i59_subject")
        label.setToolTip(f'更正 ID：{self.correction_id}\n曲线 ID：{self._correction["dataset_id"]}')
        layout.addWidget(label)
        layout.addWidget(_label(_BOUNDARY, name="i59_boundary"))
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        choose = QWidget()
        form = QVBoxLayout(choose)
        form.setContentsMargins(0, 0, 0, 0)
        self.fits = QListWidget()
        self.fits.setObjectName("i59_fits")
        self.fits.setMaximumHeight(103)
        form.addWidget(self.fits)
        self.fit_details = _box("i59_fit_details")
        form.addWidget(self.fit_details, 1)
        self.stack.addWidget(choose)

        preview = QWidget()
        confirmations = QVBoxLayout(preview)
        confirmations.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("i59_tabs")
        self.recipe = _box("i59_recipe")
        self.inputs = _box("i59_inputs")
        self.tabs.addTab(self.recipe, "原标曲与冻结参数")
        self.tabs.addTab(self.inputs, "确切输入与身份")
        confirmations.addWidget(self.tabs, 1)
        self.approve = QCheckBox("我已核对原参数、完整输入及更正身份")
        self.approve.setObjectName("i59_approve")
        self.approve.setToolTip("请先打开「确切输入与身份」，再确认开始新的计算。")
        confirmations.addWidget(self.approve)
        self.stack.addWidget(preview)

        self.receipt = _box("i59_receipt")
        self.stack.addWidget(self.receipt)
        self.progress = QProgressBar()
        self.progress.setObjectName("i59_progress")
        self.progress.setFormat("已处理 %v / %m 条曲线")
        self.progress.hide()
        layout.addWidget(self.progress)
        self.message = _label(name="i59_message")
        layout.addWidget(self.message)
        row = QHBoxLayout()
        row.addStretch()
        self.preview_btn = _button("预览重算", "i59_preview", self._preview)
        self.back_btn = _button("返回选择", "i59_back", self._back)
        self.apply_btn = _button("确认并重算", "i59_apply", self._apply)
        self.apply_btn.setStyleSheet("QPushButton:enabled {background:#126c79;color:white;}")
        self.close_btn = _button("取消", "i59_close", self.reject)
        for button in (self.preview_btn, self.back_btn, self.apply_btn, self.close_btn):
            row.addWidget(button)
        layout.addLayout(row)
        self.fits.currentItemChanged.connect(self._show_fit)
        self.tabs.currentChanged.connect(self._open_inputs)
        self.approve.toggled.connect(self._buttons)
        self._load()
        self.close_btn.setFocus(Qt.FocusReason.OtherFocusReason)

    def _key(self):
        item = self.fits.currentItem()
        return tuple(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _note(self, text=""):
        self.message.setText(_small(text, 210))
        self.message.setToolTip(str(text))

    def _check_pair(self, row, key):
        expected = self._correction
        if (row["project_id"] != expected["project_id"] or row["correction_id"] != self.correction_id
                or row["record_id"] != expected["experiment_id"]
                or row["corrected_dataset_id"] != expected["dataset_id"]
                or (row["run_id"], row["fit_id"]) != key or key not in self._expected):
            raise ValueError("标曲与选中的更正关系不一致，不能重算。")

    def _load(self):
        self._candidates.clear()
        self.fits.clear()
        try:
            candidates = self.service.identity_reanalysis_candidates(self.correction_id)
            for row in candidates:
                key = (row["run_id"], row["fit_id"])
                self._check_pair(row, key)
                if key in self._candidates:
                    raise ValueError("原标曲登记编号重复，未加载候选。")
                self._candidates[key] = deepcopy(row)
            for (run, fit), row in self._candidates.items():
                state = "已登记重算" if row.get("receipt") else (
                    "可预览" if row.get("can_apply") is True else "待核，不能重算")
                model = row.get("model", "")
                item = QListWidgetItem(f'标曲 {fit[-10:]} ｜ 运行 {run[-10:]} ｜ '
                                       f'{_MODELS.get(model, model)} ｜ {state}')
                item.setData(Qt.ItemDataRole.UserRole, [run, fit])
                item.setToolTip(f'原运行 ID：{run}\n原标曲 ID：{fit}')
                self.fits.addItem(item)
        except _ERRORS as exc:
            self._candidates.clear()
            self.fits.clear()
            self._note(exc)
        self._show_fit()

    def _show_fit(self, *_):
        candidate = self._candidates.get(self._key())
        if candidate:
            contents = _lines(_params_text(candidate), _issues(candidate.get("blockers")),
                              "此对原运行/标曲已重算，不再重复写入。" if candidate.get("receipt") else "")
        elif self._candidates:
            contents = "请明确选一条受影响的原标曲；没有预先选中的标曲。"
        else:
            contents = "这条更正没有可定位的原标曲。不会自动改用最近分析。"
        self.fit_details.setPlainText(contents)
        self._buttons()

    def _buttons(self, *_):
        page = self.stack.currentIndex()
        busy = self._job is not None
        row = self._candidates.get(self._key()) or {}
        self.preview_btn.setVisible(page == 0)
        self.preview_btn.setText("查看新旧登记" if row.get("receipt") else "预览重算")
        self.preview_btn.setEnabled(bool(page == 0 and not busy
                                         and (row.get("receipt") or row.get("can_apply") is True)))
        self.back_btn.setVisible(page in (1, 2) and self.outcome is None)
        self.back_btn.setEnabled(not busy)
        self.apply_btn.setVisible(page == 1)
        self.approve.setEnabled(bool(page == 1 and self._proposal and self._seen_inputs and not busy))
        self.apply_btn.setEnabled(bool(self.approve.isEnabled() and self.approve.isChecked()))
        self.close_btn.setText("请求取消" if busy else ("关闭" if page == 2 else "取消"))
        self.close_btn.setEnabled(not busy or not self._job.interrupt.is_set())

    def _open_inputs(self, index):
        if index == 1 and self._proposal and self.stack.currentIndex() == 1:
            self._seen_inputs = True
            self._buttons()

    def _back(self):
        if self._job is not None:
            return
        self._proposal = None
        self._seen_inputs = False
        self.approve.setChecked(False)
        self.stack.setCurrentIndex(0)
        self._note()
        self._load()
        self.close_btn.setFocus(Qt.FocusReason.OtherFocusReason)

    def _check_receipt(self, receipt, key):
        if (
            receipt["correction_id"], receipt["source_run_id"], receipt["source_fit_id"],
            receipt["corrected_dataset_id"]
        ) != (self.correction_id, *key, self._correction["dataset_id"]):
            raise ValueError("无法展示该回执：它与选中的更正/标曲不一致。")

    def _preview(self):
        if not self.preview_btn.isEnabled():
            return
        key = self._key()
        self._note()
        self._proposal = None
        self._seen_inputs = False
        self.approve.setChecked(False)
        try:
            row = self.service.preview_identity_reanalysis(self.correction_id, *key)
            self._check_pair(row, key)
            if row.get("receipt"):
                self._check_receipt(row["receipt"], key)
                self.receipt.setPlainText(_receipt_text(row["receipt"]))
                self.stack.setCurrentIndex(2)
            elif row.get("can_apply") is True and not row.get("blockers") and row.get("digest"):
                self.recipe.setPlainText(_params_text(row))
                self.inputs.setPlainText(_input_text(row))
                self.tabs.setCurrentIndex(0)
                self._proposal = deepcopy(row)
                self.stack.setCurrentIndex(1)
            else:
                self._candidates[key] = deepcopy(row)
                self._show_fit()
                self._note("现在无法从该原标曲重算；未写入。请查看待核依据。")
        except _ERRORS as exc:
            self._note(exc)
        self._buttons()

    def _apply(self):
        if self._job is not None or not self._proposal or not self.apply_btn.isEnabled():
            return
        self._job = _RerunJob(self.service, self._proposal, self)
        self._job.progress.connect(self._progress_update)
        self._job.finished.connect(self._finished)
        self.progress.setRange(0, max(1, len(self._proposal["dataset_ids"])))
        self.progress.setValue(0)
        self.progress.show()
        self._note("正在复核工程内归档并重算。取消需等待本次校验完成。")
        self._buttons()
        self._job.start()

    def _progress_update(self, done, total):
        if self._job is not None:
            self.progress.setMaximum(total)
            self.progress.setValue(done)

    def _finished(self):
        job, self._job = self._job, None
        self.progress.hide()
        self._proposal = None
        self.approve.setChecked(False)
        job.deleteLater()
        if job.error is not None:
            if isinstance(job.error, CancelledError):
                self._note(_CANCELLED)
            elif isinstance(job.error, _ERRORS):
                self._note("重算未通过：" + str(job.error))
            else:
                self._note("重算遇到异常；请返回查看该原标曲的登记状态。")
        else:
            # A request arriving after commit cannot erase the receipt.
            self.outcome = deepcopy(job.result)
            try:
                self._check_receipt(job.result, self._key())
                self.receipt.setPlainText(_receipt_text(job.result))
            except _ERRORS as exc:
                self.receipt.setPlainText(str(exc) + " 请保存后从更正历史重新打开。")
            self.stack.setCurrentIndex(2)
            self._note()
        self._buttons()

    def reject(self):
        if self._job is not None:
            self._job.interrupt.set()
            self._note("已请求取消；请等候。如果已经提交，将保留并展示新结果。")
            self._buttons()
            return
        super().reject()

    def closeEvent(self, event):
        if self._job is not None:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)


class IdentityRebindHistory59(IdentityRebindHistory58):
    def __init__(self, service, experiment_id, dataset_id, parent=None, *, on_reanalysis=None):
        super().__init__(service, experiment_id, dataset_id, parent)
        self.service = service
        self._on_reanalysis = on_reanalysis
        self._rerun = _button("从这条更正重算…", "i59_from_history", self._start_reanalysis)
        self._rerun.setEnabled(False)
        self._rerun.setToolTip("须先明确选中一条更正；随后仍要选择原标曲并核对预览。")
        self.layout().itemAt(self.layout().count()-1).layout().insertWidget(1, self._rerun)

    def _show(self, item, *args):
        super()._show(item, *args)
        if hasattr(self, "_rerun"):
            self._rerun.setEnabled(item is not None)

    def _start_reanalysis(self):
        item = self.events.currentItem()
        if not item or not self._rerun.isEnabled():
            return
        event = self._records[item.data(Qt.ItemDataRole.UserRole)]
        try:
            dialog = IdentityReanalysisDialog59(self.service, event, self)
            dialog.exec()
            if dialog.outcome is not None:
                if self._on_reanalysis:
                    self._on_reanalysis(deepcopy(dialog.outcome))
                self.details.appendPlainText("\n新重算结果已登记。旧记录继续只读；请保存工程。")
        except _ERRORS as exc:
            self.details.appendPlainText("\n无法重算：" + str(exc))


class ExecutionReviewDialog59(ExecutionReviewDialog58):
    def __init__(self, service, experiment_id, parent=None, *, navigate=None, on_change=None,
                 on_reanalysis=None):
        self._on_reanalysis = on_reanalysis
        self.reanalysis_outcome = None
        super().__init__(service, experiment_id, parent, navigate=navigate, on_change=on_change)

    def _completed(self, receipt):
        self.reanalysis_outcome = deepcopy(receipt)
        if self._on_reanalysis:
            self._on_reanalysis(deepcopy(receipt))

    def _history(self):
        did = self._choice(self.datasets)
        if did:
            try:
                IdentityRebindHistory59(
                    self.service, self.experiment_id, did, self, on_reanalysis=self._completed).exec()
            except _ERRORS as exc:
                self._notice(exc)
