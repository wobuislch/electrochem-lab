"""5.18: inspect archived attachment identity before selecting an operation.

The summary is scoped metadata, never a file check or a receipt. All byte operations
still use the explicit 5.17 provider, its sealed previews and separate confirmation.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import QComboBox, QFileDialog, QTableWidgetItem

from .attachment_archive_view517 import TraceDialog517
from .lab_trace_ui import _CHECK, _NAMES
from .theme import label, row

_ID = Qt.ItemDataRole.UserRole
_TITLES = dict(saved="已随工程保存", add="待存入", remove="待移除", external="仅外链",
               save_as="待另存", draft="草稿内有副本", verify="需核实")
_PENDING = frozenset(("add", "remove", "save_as", "draft", "verify"))
_UNSAVED = dict(new="尚无正式版本", recovered="恢复草稿，原正式版本未确认", legacy="旧版副本，尚未另存")
_NOTES = dict(saved="当前正式基线登记有内档，取回时仍须核对字节。",
              add="仅在本次工作副本中；成功正式保存后才随工程携带。",
              remove="当前工作副本已移除；上次正式版本仍含该内档。外部原件不动。",
              external="只登记外部位置和摘要；工程没有此附件的内容。",
              save_as="此工作副本含内档，先另存正式工程才可取回。",
              draft="当前恢复草稿含内档；原正式版本未确认，须另存。",
              verify="内档身份或状态不一致，不能据此决定取回或更改。")


def _count(value):
    return "待核实" if value is None else str(value)


class TraceDialog518(TraceDialog517):
    def __init__(self, service, parent=None, *, kind="record", target_id=""):
        self._snapshot518 = self._scope_token518 = None
        self._index518 = {}
        self._check_for518 = {}
        super().__init__(service, parent, kind=kind, target_id=target_id)

    def _build_files(self):
        super()._build_files()
        box = self.files.parentWidget().layout()
        box.setSpacing(3)
        self.handoff_scope = box.itemAt(0).widget()
        self.handoff_scope.setObjectName("a518_scope")
        self.handoff_scope.setWordWrap(False)
        self.handoff_summary = label("", "muted", True)
        self.handoff_summary.setObjectName("a518_summary")
        self.handoff_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.handoff_filter = QComboBox()
        self.handoff_filter.setObjectName("a518_filter")
        self.handoff_filter.setAccessibleName("附件列表筛选")
        for title, code in (("全部", "all"), ("待处理", "pending"), ("仅外链", "external")):
            self.handoff_filter.addItem(title, code)
        top = row(self.handoff_summary, self.handoff_filter)
        top.setStretch(0, 1)
        box.insertLayout(1, top)
        self.handoff_filter.currentIndexChanged.connect(self._filter_changed518)
        self.files.setColumnCount(7)
        self.files.setHorizontalHeaderLabels(["文件名", "附件编号", "工程内副本", "外部位置", "归属", "类型", "添加时间"])
        self.files.setSortingEnabled(False)
        self.files.verticalHeader().setDefaultSectionSize(25)
        self.files.setMinimumHeight(66)
        head = self.files.horizontalHeader()
        head.setStretchLastSection(False)
        for i, width in enumerate((150, 108, 126, 120, 160, 60, 174)):
            self.files.setColumnWidth(i, width)
        self.file_detail.setMinimumHeight(49)
        self.file_detail.setMaximumHeight(67)
        self.file_detail.setToolTip("完整身份、摘要、位置、类型和添加时间；内容可滚动复制。")

    def _scope518(self):
        return (self.kind, self.target) if self.kind in {"record", "sample", "batch"} else ("project", None)

    def _refresh_tab(self, index):
        super()._refresh_tab(index)
        if index == 2:
            self._neutral_feedback518()

    def _neutral_feedback518(self):
        self._notice("列表只显示已登记的附件。点击一行或按 Enter 后可操作；外部位置只在明确核验后更新。")

    def _watch(self):
        if self._leaving or self.job or self._picking or self.tabs.currentIndex() != 2:
            return
        token = (self.service.attachment_handoff_token(), self._scope518())
        if token != self._scope_token518 or (self._armed and self._context() != self._pin):
            if self._proposal:
                self._invalidate()
            else:
                self._list_files()
                self._neutral_feedback518()

    def _scope_title518(self, kind, key):
        if kind == "project":
            return "全工程"
        try:
            target = self.service.lab.get(kind, key)
            title = str(target.get("name") or target.get("code") or "未命名")
        except (ValueError, KeyError, TypeError):
            title = "对象不可核实"
        return f"{_NAMES[kind]}：{title} · {str(key)[:12]}"

    def _list_files(self, select=None):
        # An operation completing is not a fresh human choice; all controls requiring
        # authority must be explicitly armed again, even when the same row is retained.
        self._forget()
        kind, key = self._scope518()
        self.add.setEnabled(kind != "project")
        token = self.service.attachment_handoff_token()
        if self._scope_token518 and self._scope_token518[0][:2] != token[:2]:
            self.checks.clear()
            self._check_for518.clear()
        try:
            snap = self.service.attachment_handoff(kind, key)
        except (ValueError, TypeError, KeyError, OSError, RuntimeError):
            snap = None
        self._snapshot518 = snap
        self._scope_token518 = (snap.token if snap else token, (kind, key))
        self._index518 = {r.id:r for r in snap.rows} if snap else {}
        title = self._scope_title518(kind, key)
        self.handoff_scope.setToolTip(title)
        shown = title if len(title) <= 45 else title[:26] + "…" + title[-13:]
        self.handoff_scope.setText("附件交接  /  " + shown)
        self._draw_rows518(select)

    def _filter_changed518(self, *_):
        self._forget()
        self._draw_rows518(None)
        self._neutral_feedback518()

    def _draw_rows518(self, select=None):
        s = self._snapshot518
        mode = self.handoff_filter.currentData()
        rows = [] if not s else [r for r in s.rows if mode == "all" or
                                  (mode == "external" and r.status == "external") or
                                  (mode == "pending" and r.status in _PENDING)]
        if s is None:
            summary = "状态待核实；未确认正式版本或当前内档清单。"
        elif s.baseline == "known":
            summary = (f"本范围 {s.registered} 条 · 上次正式保存 {_count(s.formal)} 份"
                       f" · 本次若保存成功 {_count(s.expected)} 份"
                       f" · 待存入 {_count(s.added)} · 待移除 {_count(s.removed)}")
        else:
            summary = (f"本范围 {s.registered} 条 · {_UNSAVED.get(s.baseline, '原正式版本未确认')}"
                       f" · 本次若保存成功 {_count(s.expected)} 份")
        if s is not None:
            summary += f"  ｜  显示 {len(rows)} 行"
        self.handoff_summary.setText(summary)
        table = self.files
        block = table.blockSignals(True)
        table.setUpdatesEnabled(False)
        # A colliding 8-character prefix must be distinguishable on the canvas,
        # not just in a tooltip. Up to the entire stable ID fits before the state.
        widest = max((table.fontMetrics().horizontalAdvance(r.short_id) for r in rows), default=0)
        table.setColumnWidth(1, max(108, widest + 22))
        try:
            table.clearSelection()
            table.setCurrentCell(-1, -1)
            table.setRowCount(len(rows))
            self.entries = []
            index = -1
            for i, r in enumerate(rows):
                # Lightweight compatibility data for 5.17 row guards/details.
                self.entries.append(self._as_entry518(r))
                ext = _CHECK.get(self.checks.get(r.id), "待核验") if self._check_for518.get(r.id) == (r.path,r.sha256) else "待核验"
                values = [r.name, r.short_id, _TITLES.get(r.status,"需核实"),
                          ext, _NAMES.get(r.kind,r.kind) + " · " + r.target_id[:10], r.type, r.added_at]
                for j, value in enumerate(values):
                    cell = QTableWidgetItem(str(value))
                    cell.setData(_ID, r.id)
                    cell.setToolTip(r.id if j == 1 else (r.target_id if j == 4 else str(value)))
                    table.setItem(i, j, cell)
                if r.id == select:
                    index = i
            if index >= 0:
                table.setCurrentCell(index,0)
            else:
                table.setCurrentCell(-1,-1)
                table.clearSelection()
        finally:
            table.setUpdatesEnabled(True)
            table.blockSignals(block)
        self._file_changed()

    @staticmethod
    def _as_entry518(r):
        return dict(id=r.id,kind=r.kind,target_id=r.target_id,name=r.name,
                    type=r.type,original_path=r.original_path,path=r.path,
                    sha256=r.sha256,size=r.size,added_at=r.added_at,relocations=range(r.relocation_count))

    def _row518(self):
        i = self.files.currentRow()
        cell = self.files.item(i, 0) if i >= 0 else None
        return self._index518.get(cell.data(_ID)) if cell else None

    def _entry(self):
        r = self._row518()
        return self._as_entry518(r) if r else None

    def _file_changed(self, *event):
        r = self._row518()
        changed_row = bool(event and event[0] != event[2])
        if not r or r.id != self._armed or changed_row:
            self._forget()
        if changed_row and self.tabs.currentIndex() == 2:
            self._neutral_feedback518()
        self._render517()

    def _render517(self):
        r = self._row518()
        self._state = None
        if r:
            current = r.status in ("saved", "add", "save_as", "draft")
            self._state = dict(attachment_id=r.id,
                state="saved" if r.status=="saved" else "pending" if current else "external_only",
                eligible=r.eligible, project_saved=r.status=="saved", removal_pending=r.status=="remove",
                archive=current)
        if not self._proposal:
            if r:
                self.file_detail.setPlainText(
                    f"附件 ID：{r.id}   |   {_NAMES.get(r.kind,r.kind)} ID：{r.target_id}\n"
                    f"SHA-256：{r.sha256}   |   {r.size} B · {r.type} · {r.added_at}\n"
                    f"原始位置：{r.original_path}\n当前位置：{r.path} · 重定位 {r.relocation_count} 次")
            else:
                self.file_detail.setPlainText("请选择一行查看完整编号、登记位置及 SHA-256。" if self.files.rowCount()
                                              else ("此范围尚无已登记附件。" if self._snapshot518 and not self._snapshot518.registered
                                                    else "没有符合筛选的附件，或状态无法核实。"))
        note = (_NOTES.get(r.status, _NOTES["verify"]) if r else "不选行也可对照每份附件。")
        if r and r.reason:
            note += " " + r.reason
        self.archive_status.setText(note)
        self._buttons517()

    def _buttons517(self, *_):
        super()._buttons517()
        r = self._row518()
        explicit = bool(r and self._armed==r.id and self._pin==self._context() and
                        r.status!="verify" and not self._leaving and not self.job and not self._picking)
        for btn in (self.verify,self.locate):
            btn.setEnabled(bool(explicit and not self._proposal))
        if not explicit:
            for btn in (self.embed,self.remove_archive,self.recover,self.remove,self.confirm):
                btn.setEnabled(False)
        elif self._proposal:
            self.remove.setEnabled(False)

    def _require_selection(self):
        if (self.service.attachment_handoff_token(),self._scope518()) != self._scope_token518:
            self._invalidate()
            return None
        if not self._row518() or self._row518().status=="verify":
            return None
        return super()._require_selection()

    def _select_exact(self, picked, column):
        if (self.service.attachment_handoff_token(),self._scope518()) != self._scope_token518:
            self._invalidate()
            return
        if (self._leaving or self.job or self._picking or self.tabs.currentIndex()!=2 or
                picked < 0 or self.files.currentRow()!=picked):
            return
        r=self._row518()
        if r is not None and (self._armed!=r.id or self._pin!=self._context()):
            self._forget()
            self._armed,self._pin=r.id,self._context()
            self._render517()

    def _invalidate(self):
        self._forget()
        if self.tabs.currentIndex()==2:
            self._list_files()
        self._notice("工程、窗口或行已变化。旧预览未用，请明确重新选择。", True)

    def _checked(self, key, code):
        if (not self._scope_token518 or
                self.service.attachment_handoff_token()[:2]!=self._scope_token518[0][:2]):
            self._list_files()
            return
        self._list_files(key)
        r=self._index518.get(key)
        if r is not None:
            self.checks[key]=code
            self._check_for518[key]=(r.path,r.sha256)
            self._draw_rows518(key)
        self._notice("附件："+_CHECK.get(code,"待核验")+"。",code!="ok")

    def _verify(self):
        scope=self._require_selection()
        if not scope or not self.verify.isEnabled():
            return
        stamp,key=scope
        def finish(code):
            if self._matches(stamp,key):
                self._checked(key[0], code)
            else:
                self._invalidate()
        self._file_job(lambda: self.trace.verify(key[0]), finish)

    def _locate(self):
        scope=self._require_selection()
        if not scope or not self.locate.isEnabled():
            return
        stamp,key=scope
        self._picking=True
        self._buttons517()
        try:
            path=QFileDialog.getOpenFileName(self, "选择移动后的同一附件", "", "全部文件 (*)")[0]
        finally:
            self._picking=False
            self._buttons517()
        if not self._matches(stamp,key):
            self._invalidate()
            return
        if path:
            self._file_job(lambda: self.trace.relink(key[0],path),lambda _: self._checked(key[0],"ok"))

    @Slot()
    def _finish517(self):
        super()._finish517()
        if self.tabs.currentIndex()==2 and not self._leaving:
            token=(self.service.attachment_handoff_token(),self._scope518())
            if token!=self._scope_token518:
                old=self._armed
                self._list_files(old)
