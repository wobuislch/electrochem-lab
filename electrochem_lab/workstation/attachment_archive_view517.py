"""Explicit in-project custody and recovery from the existing Lab attachment page."""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt, Slot
from PySide6.QtWidgets import QCheckBox, QFileDialog, QLabel, QMessageBox, QTableWidgetItem

from .lab_trace_ui import TraceDialog, _CHECK
from .source_copy_view5_11_3 import _Task
from .theme import action, label, row

_KIND = {"embed": "存入此副本", "recover": "选择新位置并另存…", "remove": "移除工程内副本"}
_ACK = {"embed": "确认整份附件随工程和草稿携带",
        "recover": "确认核验后另存，不修改工程",
        "remove": "确认移除前已考虑是否需另存唯一副本"}
_LIMIT = "仅实验记录的 TXT／PDF 可存入。单份最多 4 MiB；工程原字节合计最多 16 MiB／16 份。"
_SAVED = "已随工程保存，可核验并另存副本。"
_PENDING = "已存入工程，尚未正式保存。关闭后按 Ctrl+S；当前不可取回。"
_REMOVED = "已移除工程内副本，尚未正式保存。关闭后按 Ctrl+S；保留外部引用。"
_DEFAULT = "先明确点击或按 Enter 选一行；默认高亮不代表选定。"
_NONE = "未找到这一行的有效工程内档。"


class TraceDialog517(TraceDialog):
    """Augment only the attachment tab; authority always belongs to the service."""

    def __init__(self, service, parent=None, *, kind="record", target_id=""):
        self._armed = self._pin = self._proposal = self._work = None
        self._picking = self._leaving = False
        self._state = None
        self.last_archive = self.last_copy = self.last_removal = None
        super().__init__(service, parent, kind=kind, target_id=target_id)
        self._timer517 = QTimer(self)
        self._timer517.setInterval(180)
        self._timer517.timeout.connect(self._watch)
        self._timer517.start()

    def _build_files(self):
        super()._build_files()
        body = self.files.parentWidget().layout()
        caption = body.itemAt(0).widget()
        caption.setText("外部引用与工程内副本是两回事。只按需核验，不自动搜索、打开或预览附件内容。")
        self.files.horizontalHeaderItem(3).setText("外部位置状态")
        self.files.setColumnCount(6)
        self.files.setHorizontalHeaderLabels(
            ["原始文件名", "对象", "类型", "外部位置状态", "添加时间", "附件编号"])
        self.files.cellClicked.connect(self._select_exact)
        self.files.cellActivated.connect(self._select_exact)
        self.file_detail.setMaximumHeight(145)
        self.file_detail.setMinimumHeight(102)
        self.archive_status = label(_DEFAULT, "muted", True)
        self.archive_status.setObjectName("a517_status")
        self.archive_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.addWidget(self.archive_status)
        self.embed = action("a517_embed", "存入工程内…", self._choose_embed)
        self.recover = action("a517_recover", "另存副本…", self._preview_recovery)
        self.remove_archive = action("a517_remove", "移除工程内副本…", self._preview_removal)
        body.addLayout(row(self.embed, self.recover, None, self.remove_archive, gap=6))
        self.ack = QCheckBox()
        self.ack.setObjectName("a517_ack")
        self.ack.toggled.connect(self._buttons517)
        self.confirm = action("a517_confirm", "确认", self._confirm_intent, role="primary")
        self.cancel = action("a517_cancel", "取消预览", self._cancel_intent)
        body.addLayout(row(self.ack, None, self.cancel, self.confirm, gap=6))
        self._buttons517()

    def _refresh_tab(self, index):
        if index != 2:
            self._forget()
        super()._refresh_tab(index)
        if index == 2:
            self._notice("旧位置核验仍使用原入口。工程内副本须以明确选中的实验附件另行存入。")

    def _list_files(self, select=None):
        keep = (self._armed if self._armed == select and self._pin == self._context() else None)
        self._forget()
        super()._list_files(select)
        for index, entry in enumerate(self.entries):
            item = QTableWidgetItem(entry["id"][:8] + "…")
            item.setToolTip(entry["id"])
            item.setData(Qt.ItemDataRole.UserRole, entry["id"])
            self.files.setItem(index, 5, item)
        self.files.resizeColumnToContents(5)
        if keep and self._entry() and self._entry()["id"] == keep:
            self._select_exact(self.files.currentRow(), self.files.currentColumn())

    def _file_changed(self, *event):
        item = self._entry()
        if item is None or item["id"] != self._armed or (event and event[0] != event[2]):
            self._forget()
        super()._file_changed(*event)
        self._render517()

    def _context(self):
        s = self.service
        with s._lock:
            return id(s.project), s.project["id"], s.draft_path.name, s.generation, s.path, s.dirty

    def _row_pin(self):
        item = self._entry()
        if item is None or self.tabs.currentIndex() != 2:
            return None
        return (item["id"], item["kind"], item["target_id"], item["sha256"], item["size"])

    def _matches(self, pin, row_key):
        return not self._leaving and self._context() == pin and self._row_pin() == row_key

    def _watch(self):
        if self._armed and not self.job and not self._picking and self._context() != self._pin:
            self._invalidate()
            self._list_files()

    def _forget(self):
        self._armed = self._pin = self._proposal = None
        if hasattr(self, "ack"):
            self.ack.setChecked(False)
            self._buttons517()

    def _invalidate(self):
        self._forget()
        if self.tabs.currentIndex() == 2:
            super()._file_changed()
            self._render517()
        self._notice("工程、窗口或行已变化。旧预览未用，请明确重新选择。", True)

    def _select_exact(self, picked, _column):
        if (self.job or self._picking or self._leaving or picked < 0
                or self.files.currentRow() != picked or self.tabs.currentIndex() != 2):
            return
        item = self._entry()
        if not item:
            return
        pin = self._context()
        if self._armed != item["id"] or self._pin != pin:
            self._forget()
            self._armed, self._pin = item["id"], pin
            super()._file_changed()
            self._render517()

    def _render517(self):
        item = self._entry()
        self._state = None
        if item:
            try:
                self._state = self.service.attachment_archive_state(item["id"])
            except (ValueError, KeyError, TypeError, OSError, RuntimeError):
                pass
            if not self._proposal:
                self.file_detail.appendPlainText("确切附件 ID：" + item["id"])
        state = self._state or {}
        code = state.get("state")
        if not item:
            text = "尚无已登记附件。" + _LIMIT
        elif not state:
            text = _NONE
        elif state.get("removal_pending"):
            text = _REMOVED
        elif code == "saved":
            text = _SAVED
        elif code == "pending":
            text = _PENDING
        elif state.get("eligible"):
            text = "仅外部引用，工程没有此附件字节。旧原件缺失时不能凭摘要找回。"
        else:
            text = str(state.get("reason") or _LIMIT)
        if item and self._armed != item["id"]:
            text = _DEFAULT + " " + text
        self.archive_status.setText(text)
        self._buttons517()

    def _buttons517(self, *_):
        state = self._state or {}
        ready = not (self.job or self._picking or self._leaving)
        explicit = bool(state and self._armed == state.get("attachment_id"))
        exists = state.get("state") in {"saved", "pending"}
        removing = state.get("removal_pending", False)
        idle = ready and explicit and self._proposal is None
        self.embed.setEnabled(bool(idle and state.get("eligible") and not exists and not removing))
        self.recover.setEnabled(bool(idle and state.get("state") == "saved" and state.get("project_saved")))
        self.remove_archive.setEnabled(bool(idle and exists))
        # No detachment while the only in-project copy exists or its removal
        # has not yet been durably saved; the backend also enforces this.
        self.remove.setEnabled(bool(ready and state and not exists and not removing and not self._proposal))
        preview = self._proposal is not None
        for widget in (self.ack,self.confirm,self.cancel):
            widget.setVisible(preview)
        self.ack.setEnabled(ready and preview)
        self.cancel.setEnabled(ready and preview)
        self.confirm.setEnabled(ready and preview and self.ack.isChecked())

    def _require_selection(self):
        key = self._row_pin()
        if self.job or self._picking or self._leaving or not key or self._armed != key[0]:
            return None
        if not self._matches(self._pin, key):
            self._invalidate()
            return None
        return self._pin, key

    def _choose(self, stamp, key, *, suffix=None):
        self._picking = True
        self._buttons517()
        try:
            if suffix is None:
                path, _ = QFileDialog.getOpenFileName(
                    self, "手选与登记完全相同的本机附件", "", "实验附件 (*.txt *.pdf)")
            else:
                label_filter = f"工程附件 (*{suffix})"
                path, _ = QFileDialog.getSaveFileName(
                    self, "另存工程内附件副本", f"attachment-copy{suffix}", label_filter,
                    options=QFileDialog.Option.DontConfirmOverwrite)
        finally:
            self._picking = False
            self._buttons517()
        if not self._matches(stamp, key):
            if not self._leaving:
                self._invalidate()
            return ""
        return path

    def _choose_embed(self):
        scope = self._require_selection()
        if not scope or not self.embed.isEnabled():
            return
        stamp, key = scope
        path = self._choose(stamp,key)
        if not path:
            if self._matches(stamp,key):
                self._notice("已取消选址：没有读取新文件，也没有存入。")
            return
        self._run517("embed", "preview", stamp,key,
                     lambda: self.service.prepare_attachment_archive(key[0],path))

    def _preview_recovery(self):
        scope = self._require_selection()
        if scope and self.recover.isEnabled():
            stamp,key = scope
            self._run517("recover","preview",stamp,key,
                         lambda: self.service.prepare_attachment_recovery(key[0]))

    def _preview_removal(self):
        scope = self._require_selection()
        if scope and self.remove_archive.isEnabled():
            stamp,key = scope
            self._run517("remove","preview",stamp,key,
                         lambda: self.service.preview_attachment_archive_removal(key[0]))

    def _draft_intent(self, mode, stamp, key, token):
        self._proposal = (mode, stamp, key, token)
        suffix = token["suffix"]
        self.file_detail.setPlainText(
            f"{token['name']} · {suffix} · {token['size']} 字节\n"
            f"实验 ID：{token['record_id']}\n附件 ID：{token['attachment_id']}\nSHA-256：{token['sha256']}")
        texts = {
            "embed": "候选字节与原登记一致。整份内容将随本工程和草稿携带（非脱敏或分享授权）。"
                     "旧外部位置仍保留；待 Ctrl+S 才正式保存。未打开或解析附件。",
            "recover": "只从已正式保存的工程内副本核验并另存。不会打开文件、更新工程或重定位旧路径。",
            "remove": "外部原件可能已缺失，建议先另存可用副本。移除后需 Ctrl+S；保留外链和历史，"
                      "旧工程版本或其他独立副本不会被删除。"
        }
        self._notice(texts[mode], mode == "remove")
        self.ack.setText(_ACK[mode])
        self.ack.setChecked(False)
        self.confirm.setText(_KIND[mode])
        self._buttons517()

    def _cancel_intent(self):
        if self.job or self._picking:
            return
        self._proposal = None
        self.ack.setChecked(False)
        super()._file_changed()
        self._render517()
        self._notice("已取消预览，工程与本地文件均未更改。")

    def _confirm_intent(self):
        if not self._proposal or not self.confirm.isEnabled() or not self._require_selection():
            return
        mode, stamp, key, token = self._proposal
        if not self._matches(stamp,key):
            self._invalidate()
            return
        self.ack.setChecked(False)
        if mode == "embed":
            operation = lambda: self.service.confirm_attachment_archive(token)
        elif mode == "remove":
            operation = lambda: self.service.confirm_attachment_archive_removal(token)
        else:
            path = self._choose(stamp,key,suffix=token["suffix"])
            if not path:
                if self._matches(stamp,key):
                    self._notice("已取消选择新位置，未写文件。")
                return
            operation = lambda: self.service.write_attachment_copy(token,path)
        self._run517(mode,"confirm",stamp,key,operation)

    def _run517(self, mode, stage, stamp, key, operation):
        if self.job or not self._matches(stamp,key):
            return
        self._work = (mode,stage,stamp,key)
        self.job = _Task(operation,self)
        self.job.finished.connect(self._finish517)
        self._notice("正在读取并核对明确选择的附件字节…" if mode != "remove"
                     else "正在核对确切附件和当前工程…")
        for w in (self.tabs,self.back,self.close_btn):
            w.setEnabled(False)
        self._buttons517()
        self.job.start()

    @Slot()
    def _finish517(self):
        job, self.job = self.job, None
        mode,stage,stamp,key = self._work
        self._work = None
        result,error = job.result,job.error
        job.action = job.result = job.error = None
        job.deleteLater()
        self.tabs.setEnabled(True)
        self.back.setEnabled(bool(self.trail))
        self.close_btn.setEnabled(True)
        current = self._context()
        committed = stage == "confirm" and mode in {"embed","remove"} and error is None
        if (committed and not self._leaving and self._row_pin() == key
                and current[:3] == stamp[:3] and current[3:] == (stamp[3]+1,stamp[4],True)):
            self._pin = current
        elif not self._matches(stamp,key):
            if not self._leaving:
                self._invalidate()
                self._list_files()
            return
        if error:
            self._failed517(mode,stage,error)
        elif stage == "preview":
            self._draft_intent(mode,stamp,key,result)
        else:
            self._proposal = None
            super()._file_changed()
            self._render517()
            if mode == "embed":
                self.last_archive = result
                self._notice(_PENDING)
            elif mode == "remove":
                self.last_removal = result
                self._notice(_REMOVED)
            else:
                self.last_copy = result
                self._notice(f"已核验并另存 {result['bytes']} 字节；未更改工程或旧外部位置。")
        self._buttons517()

    def _failed517(self, mode, stage, error):
        # Never display selected paths, bytes, source text, or OS error strings.
        detail = str(error) if isinstance(error, ValueError) else ""
        if mode == "recover" and stage == "confirm":
            msg = ("新位置已存在或受保护，未覆盖；请另选。"
                   if isinstance(error,FileExistsError) or any(s in detail for s in ("已存在","覆盖","占用","保护"))
                   else "未能另存。请先核对正式保存的副本，再选择未占用、后缀相同的本机位置。")
        else:
            self._proposal = None
            super()._file_changed()
            self._render517()
            if mode == "embed" and stage == "preview":
                msg = ("候选与该行原登记字节数或 SHA-256 不一致，未存入。"
                       if any(s in detail for s in ("摘要","SHA-256","字节数","原登记","同一"))
                       else "无法存入；请核对是合格的本机 TXT／PDF，并检查类型和容量。没有更改工程。")
            else:
                msg = "未完成；附件记录、工程状态或正式副本无法核对。请重新选择确切行。"
        self._notice(msg,True)

    def _remove(self):
        # Inherited detach is retained only for genuinely external-only rows.
        item, state = self._entry(), self._state or {}
        if (not item or not self.remove.isEnabled() or state.get("archive")
                or state.get("removal_pending") or state.get("attachment_id") != item["id"]):
            return
        stamp,key = self._context(),self._row_pin()
        answer = QMessageBox.question(
            self,"解除外部附件关联","只解除外部引用，不删除物理文件。是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        if not self._matches(stamp,key):
            self._invalidate()
            return
        try:
            self.trace.detach(item["id"])
        except (ValueError,TypeError,KeyError,OSError,RuntimeError):
            self._notice("附件不能解除，可能仍有工程内副本或状态已变化。", True)
            return
        self._list_files()
        self._notice("已解除外部关联，原件保留。")

    def done(self,result):
        if self.job:
            return
        self._leaving = True
        timer = getattr(self,"_timer517",None)
        if timer:
            timer.stop()
        super().done(result)
