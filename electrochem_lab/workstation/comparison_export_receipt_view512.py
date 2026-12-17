"""Record one explicit new CSV for the exact saved current comparison."""
from __future__ import annotations

from copy import deepcopy
from pathlib import PureWindowsPath
from threading import Event

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout, QWidget,
)

from .compare_output53 import EVIDENCE_SCHEMA
from .execution_review_view57 import _box, _lines, _small
from .research_view55 import _bounded_dialog, _button, _label
from .source_copy_view5_11_3 import _Task


_ERRORS = (TypeError, ValueError, KeyError, OSError)
_RECEIPT_LIMIT = "回执不是签名，不证明 CSV 现在仍存在，也不恢复历史比较的导出资格。"
_PENDING = "文件和工程分开保存。关闭比较窗口后按 Ctrl+S 保存 .ecl5_12，回执才会写入工程。"
_NO_RECORD = "这条比较没有登记的 CSV 回执。普通导出和旧版文件不会被反查或补登。"


def _receipt_text(receipt):
    return _lines(
        "回执 ID：" + receipt["id"],
        "比较条目 ID：" + receipt["entry_id"],
        "快照 ID：" + receipt["snapshot_id"],
        "CSV SHA-256：" + receipt["sha256"],
        f'字节数：{receipt["size_bytes"]}',
        "写出时间（UTC）：" + receipt["exported_at"],
        "比较条目摘要：" + receipt["entry_digest"],
        "快照摘要：" + receipt["snapshot_digest"],
        "回执摘要：" + receipt["digest"],
    )


class ComparisonCsvReceiptList512(QDialog):
    """Read one exact ledger; verify bytes only following an explicit choice."""

    def __init__(self, service, scope, parent=None, *, still_selected=None):
        super().__init__(parent)
        self._check_service, self._scope = service, scope
        self._still_selected = still_selected or (lambda: True)
        self._check_supported = callable(getattr(service, "verify_saved_csv_file", None))
        self._check_origin = self._check_stamp()
        self._check_intent = None
        self._check_job = self._check_token = self._check_stop = None
        self._check_picker = self._check_leaving = False
        self.setObjectName("csv512_list_dialog")
        _bounded_dialog(self, "此条比较的 CSV 回执 · 只读", 820, 585)
        layout = QVBoxLayout(self)
        layout.addWidget(_label(_RECEIPT_LIMIT))
        self.state = _label(name="csv512_list_state")
        layout.addWidget(self.state)
        self.rows = QListWidget()
        self.rows.setObjectName("csv512_list_rows")
        self.rows.setMaximumHeight(96)
        layout.addWidget(self.rows)
        self.details = _box("csv512_list_text")
        layout.addWidget(self.details, 1)
        self.check_status = _label(name="csv512_check_status")
        layout.addWidget(self.check_status)
        row = QHBoxLayout()
        self.check_btn = _button("核对手头 CSV…", "csv512_check", self._check_file)
        self.cancel_check_btn = _button("取消核对", "csv512_check_cancel", self._cancel_check)
        row.addWidget(self.check_btn)
        row.addWidget(self.cancel_check_btn)
        row.addStretch()
        self.close_btn = _button("关闭", "csv512_list_close", self.reject)
        row.addWidget(self.close_btn)
        layout.addLayout(row)
        self.rows.currentItemChanged.connect(self._selected)
        self.rows.itemClicked.connect(self._check_select)
        self.rows.itemActivated.connect(self._check_select)
        self.close_btn.setFocus(Qt.FocusReason.OtherFocusReason)
        self._sync_check()

        entry_id, snapshot_id, digest = scope
        try:
            receipts = service.comparison_csv_receipts(entry_id)
            if any((r["entry_id"], r["snapshot_id"], r["snapshot_digest"], r["format"]) !=
                   (entry_id, snapshot_id, digest, "csv") or type(r["project_saved"]) is not bool
                   for r in receipts):
                raise ValueError("回执与当前所选的比较条目不一致。")
        except _ERRORS as exc:
            self.rows.hide()
            self.state.setText("没有读取到可核对的回执，不能据此判断是否登记。")
            self.details.setPlainText(str(exc))
            return
        if not receipts:
            self.rows.hide()
            self.state.setText(_NO_RECORD)
            self.details.setPlainText("所选比较条目 ID：" + entry_id)
            return
        for receipt in reversed(receipts):
            stamp = "已保存到工程" if receipt["project_saved"] else "已登记，待保存工程"
            item = QListWidgetItem(f'{receipt["exported_at"]} ｜ {stamp} ｜ …{receipt["id"][-10:]}')
            item.setData(Qt.ItemDataRole.UserRole, receipt)
            self.rows.addItem(item)
        self.rows.setCurrentRow(0)  # A read-only metadata choice, never a write.
        if self._check_supported:
            self._check_context_timer = QTimer(self)
            self._check_context_timer.setInterval(250)
            self._check_context_timer.timeout.connect(self._discard_stale_check)
            self.finished.connect(self._check_context_timer.stop)
            self._check_context_timer.start()

    def _selected(self, item, _):
        self._check_intent = None
        self._check_note("请明确选择一条已保存到工程的回执。" if self._check_supported else "")
        self._sync_check()
        if item is None:
            return
        receipt = item.data(Qt.ItemDataRole.UserRole)
        self.state.setText("这条回执已保存到工程。" if receipt["project_saved"] else "这条回执已登记。" + _PENDING)
        self.details.setPlainText(_receipt_text(receipt))

    def _check_stamp(self):
        service = self._check_service
        if not self._check_supported:
            return None
        try:
            project = service.project
            return (id(project), project["id"], service.draft_path.name, service.generation)
        except _ERRORS + (AttributeError,):
            return None

    def _check_note(self, text):
        self.check_status.setText(text)

    def _check_row(self):
        item = self.rows.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def _sync_check(self):
        item = self._check_row()
        active = self._check_job is not None
        self.check_btn.setVisible(self._check_supported)
        self.cancel_check_btn.setVisible(self._check_supported and active)
        self.cancel_check_btn.setEnabled(active and not self._check_stop.is_set())
        self.check_btn.setEnabled(bool(self._check_intent and item
            and self._check_intent == item["id"] and item["project_saved"] is True
            and self._check_origin is not None and self._check_origin == self._check_stamp()
            and not active and not self._check_picker and not self._check_leaving and self._still_selected()))
        self.rows.setEnabled(not active and not self._check_picker)
        self.close_btn.setEnabled(not self._check_leaving)

    def _check_select(self, item):
        if not self._check_supported or self._check_job is not None or self._check_picker:
            return
        if item is not self.rows.currentItem():
            return
        selected = item.data(Qt.ItemDataRole.UserRole)
        self._check_intent = selected["id"] if selected["project_saved"] is True else None
        self.details.setPlainText(_receipt_text(selected))
        self._sync_check()
        if not self._check_intent:
            text = "这条回执尚未随工程保存，不能核对。"
        elif self.check_btn.isEnabled():
            text = "请选择一份本机 CSV，只核对字节，不记录文件。"
        else:
            text = "工程或所选比较已变化，请关闭后重新打开回执。"
        self._check_note(text)

    def _check_in_context(self, token):
        row = self._check_row()
        return bool(not self._check_leaving and row and row["id"] == token[1] == self._check_intent
                    and row["digest"] == token[2] and row["project_saved"] is True
                    and self._check_stamp() == token[0] == self._check_origin
                    and self._still_selected())

    def _discard_stale_check(self):
        if self._check_origin == self._check_stamp() and self._still_selected():
            return
        self._check_context_timer.stop()
        row = self._check_row()
        self._check_intent = None
        if self._check_stop is not None:
            self._check_stop.set()
        if row:
            self.details.setPlainText(_receipt_text(row))
        self._check_note("无法核对。工程或所选比较已变化，没有沿用旧结果。")
        self._sync_check()

    def _check_file(self):
        if not self.check_btn.isEnabled() or self._check_job is not None or self._check_picker:
            return
        row = self._check_row()
        token = (self._check_stamp(), row["id"], row["digest"])
        self.details.setPlainText(_receipt_text(row))
        if not self._check_in_context(token):
            self._check_note("工程或所选比较已变化，请关闭后重新打开回执。")
            self._sync_check()
            return
        self._check_picker = True
        self._sync_check()
        try:
            path, _ = QFileDialog.getOpenFileName(self, "选一份本机 CSV 核对", "", "CSV 文件 (*.csv)")
        finally:
            self._check_picker = False
        if self._check_leaving:
            return
        if not path:
            self._check_note("已取消选择，未读取文件。")
        elif not self._check_in_context(token):
            self._check_note("选文件时工程或比较已变化，未读取文件。")
        else:
            service = self._check_service
            entry_id, receipt_id = self._scope[0], row["id"]
            stop = Event()
            self._check_token, self._check_stop = token, stop
            self._check_job = _Task(
                lambda: service.verify_saved_csv_file(entry_id, receipt_id, path,
                    cancelled=lambda: stop.is_set() or self._check_stamp() != token[0]), self)
            self._check_job.finished.connect(self._check_finished)
            self._check_note("正在核对所选 CSV 的字节，请等候……")
            self._check_job.start()
        self._sync_check()

    def _cancel_check(self):
        if self._check_job is not None:
            self._check_stop.set()
            self._check_note("已请求取消，等待读取结束……")
            self._sync_check()

    def _check_finished(self):
        job, self._check_job = self._check_job, None
        token, self._check_token = self._check_token, None
        stop, self._check_stop = self._check_stop, None
        job.deleteLater()
        if self._check_leaving:
            super().reject()
            return
        headlines = {"match": "与登记的导出字节一致。",
                     "mismatch": "与登记的导出字节不一致。",
                     "unavailable": "无法核对。"}
        if not self._check_in_context(token):
            message = "无法核对。工程或所选比较已变化，没有沿用旧结果。"
        elif stop.is_set() or (job.result and job.result.get("status") == "cancelled"):
            message = "已取消核对，未记录文件或结果。"
        elif job.error or not job.result or job.result.get("receipt_id") != token[1]:
            message = "无法核对。请重新选择一份可读的本机 CSV。"
        else:
            result = job.result
            status, size, digest = (result["status"], result["actual_size"], result["actual_sha256"])
            message = headlines.get(status, "无法核对。")
            if status == "match":
                message += " 只说明字节一致，不表示科研有效、签名或可导出。"
            elif status == "mismatch":
                message += " 字节数不同，未读取内容。" if digest is None else " 字节数相同，但 SHA-256 不同。"
            elif status == "unavailable":
                message += " 请选择仍可读取、不是链接的本机普通 CSV。"
            if status in ("match", "mismatch"):
                self.details.appendPlainText("\n" + _lines(
                    f"所选文件字节数：{size}" if size is not None else "",
                    "所选文件 SHA-256：" + digest if digest else "",
                ))
        self._check_note(message)
        self._sync_check()

    def reject(self):
        self._check_leaving = True
        if self._check_job is not None:
            self._cancel_check()
            return
        super().reject()

    def closeEvent(self, event):
        if self._check_job is not None:
            self.reject()
            event.ignore()
        else:
            self._check_leaving = True
            super().closeEvent(event)


class ComparisonCsvReceiptWrite512(QDialog):
    """Prepare against saved evidence, then atomically publish to a new name."""

    def __init__(self, service, scope, still_selected, parent=None):
        super().__init__(parent)
        self.service = service
        self._scope = scope
        self._still_selected = still_selected
        self._job = self._stage = self._token = None
        self._leaving = self._uncertain = False
        self.outcome = None
        self.setObjectName("csv512_export_dialog")
        _bounded_dialog(self, "导出 CSV 并登记回执", 800, 526)
        layout = QVBoxLayout(self)
        layout.addWidget(_label("另存一份新的 CSV，使用这条比较冻结的结果和备注。"
                                "不会覆盖旧文件，也不会自动保存工程。"))
        self.details = _box("csv512_write_details", _lines(
            "所选比较条目 ID：" + scope[0],
            "所选快照 ID：" + scope[1],
        ))
        layout.addWidget(self.details, 1)
        self.status = _label(name="csv512_write_status")
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.choose_btn = _button("选择新 CSV 文件…", "csv512_choose", self._choose)
        self.close_btn = _button("取消", "csv512_write_close", self.reject)
        buttons.addWidget(self.choose_btn)
        buttons.addWidget(self.close_btn)
        layout.addLayout(buttons)
        self.close_btn.setFocus(Qt.FocusReason.OtherFocusReason)
        self._notice("正在核对所选比较的当前导出资格……")
        self._start("prepare", lambda: service.prepare_csv_receipt(scope[0], scope[2]))

    def _notice(self, text):
        self.status.setText(_small(text, 225))
        self.status.setToolTip(str(text))

    def _buttons(self):
        self.choose_btn.setEnabled(self._job is None and self._token is not None
                                   and self.outcome is None and not self._uncertain)
        self.close_btn.setEnabled(self._stage != "write" and not self._leaving)
        self.close_btn.setText("关闭" if self.outcome or self._uncertain else "取消")

    def _start(self, stage, work):
        self._stage = stage
        self._job = _Task(work, self)
        self._job.finished.connect(self._finished)
        self._buttons()
        self._job.start()

    def _finished(self):
        job, self._job = self._job, None
        stage, self._stage = self._stage, None
        job.deleteLater()
        if self._leaving:
            super().reject()
            return
        try:
            if job.error:
                raise job.error
            if stage == "prepare":
                token = job.result
                if (token["entry_id"], token["snapshot_id"], token["snapshot_digest"]) != self._scope:
                    raise ValueError("待导出的来源不是当前所选比较。请重新核对。")
                self._token = deepcopy(token)
                self._notice("资格核对通过。请选择一个尚不存在的 .csv 文件；写出前会再次核对。")
            else:
                self._complete(job.result)
        except _ERRORS as exc:
            if stage == "write" and job.error is None:
                self._uncertain = True
                self._notice("未能核对写入结果。先检查所选位置，不要立即重试或覆盖。")
                self.details.appendPlainText("\n" + str(exc))
            else:
                self._notice("未完成：" + str(exc))
                if stage == "write":
                    # This service error was raised before publication. Close
                    # and reopen for a fresh token after any change to scope.
                    self._token = None
        except Exception:
            self._token = None
            self._uncertain = stage == "write"
            self._notice("未能核对操作结果。若已开始写出，请先检查所选位置。")
        self._buttons()

    def _complete(self, result):
        status, receipt = result["status"], result["receipt"]
        if status == "registered":
            if (receipt["entry_id"], receipt["snapshot_id"], receipt["snapshot_digest"]) != self._scope \
                    or receipt["id"] != self._token["id"] or result["project_saved"] is not False:
                raise ValueError("返回的登记回执不是本次选择。")
            self.details.setPlainText(_receipt_text(receipt))
            self._notice("CSV 已写出，回执已登记。" + _PENDING)
        elif status == "exported_unregistered" and receipt is None:
            self.details.appendPlainText(_lines(
                "", "已写文件的 SHA-256：" + result["sha256"], f'字节数：{result["size_bytes"]}',
                "登记失败：" + str(result["error"]),
            ))
            self._notice("CSV 已写出，但未登记回执。文件未删除；保存工程也不会补登这份 CSV。")
        else:
            raise ValueError("无法辨识写出的回执状态。")
        self.outcome = deepcopy(result)

    def _choose(self):
        if not self.choose_btn.isEnabled() or self._job is not None:
            return
        if not self._still_selected():
            self._token = None
            self._notice("所选比较、资格或备注已变化。请关闭后重新核对。")
            self._buttons()
            return
        token = deepcopy(self._token)
        name, _ = QFileDialog.getSaveFileName(
            self, "选一个尚不存在的本机 CSV 文件", "实验比较-带回执.csv",
            "所有文件 (*)", options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not name:
            self._notice("已取消选址，没有写出或登记。")
            return
        if PureWindowsPath(name).suffix.lower() != ".csv":
            self._notice("需要 .csv 后缀；没有改名或写出。")
            return
        if not self._still_selected():
            self._token = None
            self._notice("选址时当前比较已变化，没有写出或登记。")
            self._buttons()
            return
        self._notice("正在复核并写出 CSV。请等候写入和登记结果……")
        self._start("write", lambda: self.service.write_csv_receipt(token, name))

    def reject(self):
        if self._job is not None:
            if self._stage == "prepare":
                self._leaving = True
                self._notice("已取消，等只读核对结束后关闭；不会写出。")
            else:
                self._notice("写出已开始，请等候结果。")
            self._buttons()
            return
        super().reject()

    def closeEvent(self, event):
        if self._job is not None:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)


class ComparisonCsvReceiptMixin:
    """Add a distinct tab so the existing comparison table and export do not move."""

    def __init__(self, *args, **kwargs):
        self._csv512_saved_notes = None
        super().__init__(*args, **kwargs)
        page = QWidget()
        page.setObjectName("csv512_tab")
        area = QVBoxLayout(page)
        area.addWidget(_label("可为当前符合导出条件的已保存比较另存并登记一份 CSV。"
                              "已有回执可从此条历史回查。普通导出不变。"))
        self.csv_receipt_scope = _label(name="csv512_scope")
        self.csv_receipt_scope.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        area.addWidget(self.csv_receipt_scope)
        self.csv_receipt_status = _label(name="csv512_status")
        area.addWidget(self.csv_receipt_status)
        row = QHBoxLayout()
        self.csv_receipt_export = _button("导出 CSV 并登记…", "csv512_export", self._open_csv512)
        self.csv_receipt_list = _button("查看此条比较的回执", "csv512_list", self._list_csv512)
        row.addWidget(self.csv_receipt_export)
        row.addWidget(self.csv_receipt_list)
        row.addStretch()
        area.addLayout(row)
        area.addStretch()
        self.tabs.addTab(page, "CSV 回执")
        self.tabs.currentChanged.connect(self._sync_csv512)
        self._sync_csv512()

    def _set_actions(self, active):
        super()._set_actions(active)
        self._sync_csv512()

    def _update_research(self, *_):
        super()._update_research()
        self._sync_csv512()

    def save_record(self):
        before = len(self._records)
        super().save_record()
        if len(self._records) > before and self._entry():
            self._csv512_saved_notes = (self._entry(), self._notes())
        self._sync_csv512()

    def _csv512_scope(self, for_write=False):
        entry = self._entry()
        if not entry or self.snapshot is None:
            return None
        if for_write and (self._historical or not self.export_btn.isEnabled()
                          or self.snapshot.get("schema") != EVIDENCE_SCHEMA
                          or self._csv512_saved_notes != (entry, self._notes())):
            return None
        return entry, self.snapshot["id"], self.snapshot["digest"]

    def _sync_csv512(self, *_):
        if not hasattr(self, "csv_receipt_export"):
            return
        entry = self._csv512_scope()
        writable = self._csv512_scope(for_write=True)
        service = self._research_service
        self.csv_receipt_export.setEnabled(bool(writable)
            and callable(getattr(service, "prepare_csv_receipt", None))
            and callable(getattr(service, "write_csv_receipt", None)))
        self.csv_receipt_list.setEnabled(bool(entry) and callable(getattr(service, "comparison_csv_receipts", None)))
        self.csv_receipt_scope.setText("所选比较条目 ID：" + entry[0] if entry else "没有选中已保存的比较条目。")
        if entry and self._historical:
            state = "历史记录 · 只读回查，不可登记新导出。"
        elif writable:
            state = "使用本次明确保存的结果和备注。登记后仍需保存工程。"
        elif self.snapshot and self.export_btn.isEnabled():
            state = "先保存当前比较及其备注，再从这里登记导出。"
        elif entry:
            state = "当前比较不符合导出条件，可以只读查看已有回执。"
        else:
            state = "先生成并保存当前比较，或明确选择一条历史记录。"
        self.csv_receipt_status.setText(state)

    def _list_csv512(self):
        scope = self._csv512_scope()
        if self.csv_receipt_list.isEnabled() and scope:
            ComparisonCsvReceiptList512(self._research_service, scope, self,
                still_selected=lambda: self._csv512_scope() == scope).exec()

    def _open_csv512(self):
        scope = self._csv512_scope(for_write=True)
        if not self.csv_receipt_export.isEnabled() or not scope:
            return
        dialog = ComparisonCsvReceiptWrite512(
            self._research_service, scope, lambda: self._csv512_scope(for_write=True) == scope, self)
        dialog.exec()
        if dialog.outcome:
            self.message.setText("已写出 CSV，回执已登记；关闭比较后请 Ctrl+S 保存工程。"
                                 if dialog.outcome["status"] == "registered"
                                 else "CSV 已写出，但未登记回执。未覆盖或删除文件。")
