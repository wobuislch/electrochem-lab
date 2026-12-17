"""Retrieve the archived bytes of one explicitly selected saved point source."""
from __future__ import annotations

from copy import deepcopy
from pathlib import PureWindowsPath

from PySide6.QtCore import QThread, Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout

from .compare_output53 import EVIDENCE_SCHEMA
from .execution_review_view57 import _box, _lines, _small
from .research_view55 import _bounded_dialog, _button, _label


_BOUNDARY = ("只取回此工程内嵌的原文件字节。不使用外部同名文件、不改工程或旧文件，"
             "不恢复比较的导出资格，也不表示实验已核准。")
_ERRORS = (TypeError, ValueError, KeyError, OSError)


class _Task(QThread):
    def __init__(self, action, parent):
        super().__init__(parent)
        self.action = action
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.action()
        except Exception as exc:
            self.error = exc


class SourceCopyDialog5113(QDialog):
    """Explicit source and destination; all byte verification/writes use the service."""

    def __init__(self, service, entry_id, snapshot_digest, side, point_index, parent=None):
        super().__init__(parent)
        self.service = service
        self._scope = (entry_id, snapshot_digest, side, point_index)
        self._rows = {}
        self._single = None
        self._job = None
        self._stage = None
        self._leaving = False
        self.outcome = None
        self._requested_source = None
        _bounded_dialog(self, "取回原文件副本", 860, 650)
        layout = QVBoxLayout(self)
        layout.addWidget(_label(_BOUNDARY, name="s5113_boundary"))
        self.sources = QListWidget()
        self.sources.setObjectName("s5113_sources")
        self.sources.setMaximumHeight(107)
        self.sources.hide()
        layout.addWidget(self.sources)
        self.details = _box("s5113_details", "正在读取所选观测的冻结来源登记……")
        layout.addWidget(self.details, 1)
        self.status = _label(name="s5113_status")
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.save_btn = _button("选择新文件并保存副本…", "s5113_save", self._choose_target)
        self.close_btn = _button("取消", "s5113_close", self.reject)
        for btn in (self.save_btn, self.close_btn):
            buttons.addWidget(btn)
        layout.addLayout(buttons)
        self.sources.currentItemChanged.connect(self._current_changed)
        self.close_btn.setFocus(Qt.FocusReason.OtherFocusReason)
        self._start("prepare", lambda: service.prepare_sources(*self._scope))

    def _notice(self, text=""):
        self.status.setText(_small(text, 230))
        self.status.setToolTip(str(text))

    def _token(self):
        if self._single is not None:
            return self._rows[self._single]
        item = self.sources.currentItem()
        return self._rows.get(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _buttons(self):
        token = self._token()
        self.sources.setEnabled(self._job is None and self.outcome is None)
        self.save_btn.setEnabled(bool(self.outcome is None and self._job is None
                                      and token and token["available"] is True))
        self.close_btn.setEnabled(self._stage != "write" and not self._leaving)
        self.close_btn.setText("关闭" if self.outcome else "取消")

    def _current_changed(self, *_):
        token = self._token()
        if not token:
            self.details.setPlainText("这个观测点包含多条输入曲线。请按数据、样品和采集编号明确选择一条。")
        else:
            self.details.setPlainText(_lines(
                f'所选观测：{token["side"]} 组 · 点序号 {token["point_index"]+1}',
                f'旧比较条目 ID：{token["entry_id"]}',
                '原档案名：' + (token.get("basename") or "未登记"),
                '数据 ID：' + token["dataset_id"],
                '样品：' + _lines(token.get("sample"), token.get("sample_id")).replace("\n", "  ｜  "),
                '采集：' + _lines(token.get("acquisition"), token.get("acquisition_id")).replace("\n", "  ｜  "),
                '原档案登记 SHA-256：' + (token.get("sha256") or "未登记"),
                '冻结映射 SHA-256：' + (token.get("trace_sha256") or "未登记"),
                f'长度：{token["size_bytes"]} 字节' if token.get("size_bytes") is not None else "",
                "写出前重新核验内档字节。请用原后缀（" + token["allowed_suffix"] + "）另存新文件。"
                if token["available"] else ("不能取回：" + (token.get("reason") or "依据待核")),
            ))
        self._buttons()

    def _load_rows(self, rows):
        new = {}
        for token in rows:
            if (token["entry_id"], token["snapshot_digest"], token["side"], token["point_index"]) != self._scope:
                raise ValueError("返回的来源不属于所选的比较和观测点。")
            did = token["dataset_id"]
            if did in new:
                raise ValueError("同一观测点的来源身份不唯一。")
            new[did] = deepcopy(token)
        self._rows = new
        self._single = next(iter(new)) if len(new) == 1 else None
        if not new:
            self.details.setPlainText("这个观测点没有可定位的冻结来源。")
            self._buttons()
            return
        if len(new) > 1:
            for did, token in new.items():
                label = f'{token.get("basename") or "无档名"}  ｜  数据 …{did[-10:]}  ｜  ' + (
                    "可核对后取回" if token["available"] else "不能取回")
                item = QListWidgetItem(_small(label, 105))
                item.setData(Qt.ItemDataRole.UserRole, did)
                item.setToolTip(label + "\n" + did)
                self.sources.addItem(item)
            self.sources.show()
        self._current_changed()
        self.close_btn.setFocus(Qt.FocusReason.OtherFocusReason)

    def _start(self, stage, action):
        self._stage = stage
        self._job = _Task(action, self)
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
                if isinstance(job.error, _ERRORS):
                    raise job.error
                raise ValueError("操作未完成，请关闭窗口后重新核对。")
            if stage == "prepare":
                self._load_rows(job.result)
            else:
                result = job.result
                if (result["dataset_id"], result["sha256"], result["bytes"]) != self._requested_source:
                    raise ValueError("未能核对写入回执，请检查所选位置。")
                self.outcome = deepcopy(result)
                self._notice(f'副本已写出：{result["filename"]}（{result["bytes"]} 字节）。'
                             "旧比较的导出资格和工程未变。")
                self.details.appendPlainText("\n副本 SHA-256：" + result["sha256"])
        except _ERRORS as exc:
            self._notice(str(exc))
            if stage == "prepare":
                self.details.setPlainText("没有开启保存。请核对选中的已保存比较和曲线。")
        self._buttons()

    def _choose_target(self):
        if not self.save_btn.isEnabled():
            return
        token = deepcopy(self._token())
        suffix = token["allowed_suffix"]
        if suffix not in (".csv", ".txt"):
            self._notice("这个原档案后缀不能取回。")
            return
        original = PureWindowsPath(token["basename"])
        suggested = (original.stem if original.name == token["basename"] else "原档") + "-副本" + suffix
        name, _ = QFileDialog.getSaveFileName(
            self, f"选一个尚不存在的本机 {suffix} 文件",
            suggested, "所有文件 (*)", options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not name:
            self._notice("已取消选址，未写出文件。")
            return
        if PureWindowsPath(name).suffix.lower() != suffix:
            self._notice(f"副本需使用原后缀 {suffix}，没有补后缀或改格式。")
            return
        self._requested_source = (token["dataset_id"], token["sha256"], token["size_bytes"])
        self._notice("正在重新核对并写入所选副本，请等候……")
        self._start("write", lambda: self.service.write_source_copy(token, name))

    def reject(self):
        if self._job is not None:
            if self._stage == "prepare":
                self._leaving = True
                self._notice("已取消；等只读核对结束后关闭。不会写出文件。")
            else:
                self._notice("已开始写出，请等候写入结果。")
            self._buttons()
            return
        super().reject()

    def closeEvent(self, event):
        if self._job is not None:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)


class SourceCopyMixin:
    """Add a separate archive action without changing ordinary comparison/export."""

    def __init__(self, *args, **kwargs):
        self._source_copy_point = None
        super().__init__(*args, **kwargs)
        self.source_copy_btn = _button("取回原文件副本", "s5113_copy", self._open_source_copy5113)
        pane = self._copy.parentWidget().layout()
        toolbar = next(pane.itemAt(i).layout() for i in range(pane.count())
                       if pane.itemAt(i).layout() is not None
                       and pane.itemAt(i).layout().indexOf(self._copy) >= 0)
        toolbar.insertWidget(toolbar.indexOf(self._copy)+1, self.source_copy_btn)
        self.points.itemClicked.connect(self._intentional_row5113)
        self.points.itemActivated.connect(self._intentional_row5113)
        self._sync_source_copy5113()

    def _point_key5113(self, row):
        snap = self.snapshot
        if not snap or snap.get("schema") != EVIDENCE_SCHEMA or not 0 <= row < len(self._row_keys):
            return None
        si, pi = self._row_keys[row]
        if not 0 <= si < 2 or pi < 0:
            return None
        return (snap["digest"], "AB"[si], pi)

    def _intentional_row5113(self, item):
        self._source_copy_point = self._point_key5113(item.row())
        self._sync_source_copy5113()

    def _select_point(self, si, pi, count):
        super()._select_point(si, pi, count)
        # The inherited hit tester selects an arbitrary row to show overlapping
        # read-only evidence. It is not explicit authorization for a copy.
        self._source_copy_point = self._point_key5113(self.points.currentRow()) if count == 1 else None
        self._sync_source_copy5113()

    def _point_changed(self, row, *args):
        super()._point_changed(row, *args)
        if self._point_key5113(row) != self._source_copy_point:
            self._source_copy_point = None
        self._sync_source_copy5113()

    def _clear(self, *, clear_notes=False):
        self._source_copy_point = None
        super()._clear(clear_notes=clear_notes)
        self._sync_source_copy5113()

    def _update_research(self, *_):
        super()._update_research()
        self._sync_source_copy5113()

    def _copy_scope5113(self):
        wanted = self._source_copy_point
        if wanted is None or wanted != self._point_key5113(self.points.currentRow()):
            return None
        entry = self._entry()
        return (entry, *wanted) if entry else None

    def _sync_source_copy5113(self):
        btn = getattr(self, "source_copy_btn", None)
        if btn is not None:
            btn.setEnabled(self._copy_scope5113() is not None
                           and callable(getattr(self._research_service, "prepare_sources", None)))
            btn.setToolTip("只从工程内嵌原档取回一份字节相同的副本。"
                           if btn.isEnabled() else "在已有的新版保存比较里，明确点击一条观测。")

    def _open_source_copy5113(self):
        scope = self._copy_scope5113()
        if not self.source_copy_btn.isEnabled() or not scope:
            return
        popup = SourceCopyDialog5113(self._research_service, *scope, self)
        popup.exec()
        if popup.outcome:
            self.message.setText("已取回工程内原文件副本。比较和旧档案未改变。")
