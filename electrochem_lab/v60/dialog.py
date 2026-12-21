"""Read-only question explorer. Legacy modification commands are intentionally absent."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QLabel, QVBoxLayout
from ..workstation.question_panel60 import QuestionPanel60
from ..workstation.resume_view520 import stamp
from .reader import QuestionReader

class Explorer(QDialog):
    reader_class = QuestionReader
    panel_class = QuestionPanel60

    def projection_changed(self):
        """Optional presentation hook after the base async selection settles."""

    def __init__(self, host):
        super().__init__(host)
        self.setObjectName("v60_explorer")
        self.setWindowTitle("6.0 · 研究问题总览（只读）")
        self.host, self.source = host, host.service
        self.stamp_at_open = stamp(self.source)
        self.project_id = self.source.project["id"]
        self.reader = self.reader_class(self.source)
        self._revision, self._running, self._closed = 0, False, False
        self._waiting = None
        self.shown = None
        self.resize(min(845, host.screen().availableGeometry().width()-32),
                    min(650, host.screen().availableGeometry().height()-64))
        box = QVBoxLayout(self)
        self.pick = QComboBox(); self.pick.setObjectName("v60_question_choice")
        self.pick.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        hint = QLabel("按计划选择问题。证据状态对应当前打开的工程，不监控其他窗口的磁盘改动。")
        hint.setWordWrap(True); box.addWidget(hint)
        box.addWidget(self.pick)
        self.pick.addItem("请选择问题（不自动代选）", None)
        rows = self.reader.choices()
        # Short labels are enough when unambiguous; exact full IDs remain item data/tooltips.
        from collections import Counter
        labels = [(r.name, r.id[-8:]) for r in rows]
        counts = Counter(labels)
        for row in rows:
            hint_id = "…" + row.id[-8:] if counts[(row.name, row.id[-8:])] == 1 else row.id
            self.pick.addItem(f"{row.name} · {hint_id}", row.id)
            self.pick.setItemData(self.pick.count()-1, row.id, Qt.ItemDataRole.ToolTipRole)
        self.panel = self.panel_class(self); box.addWidget(self.panel, 1)
        self.panel.clear_projection("请选择上方的确切计划。" if rows else
            "本工程没有从比较建立的后续计划。普通实验或同名记录不会自动成为研究问题。")
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        close.rejected.connect(self.reject); box.addWidget(close)
        self.pick.currentIndexChanged.connect(self._choose)
        self.finished.connect(self._finish)
        self.watch = QTimer(self); self.watch.setInterval(250)
        self.watch.timeout.connect(self._check_stamp); self.watch.start()

    def _finish(self, *_):
        self._closed = True
        self._waiting = self.shown = None
        self.watch.stop()

    def _check_stamp(self):
        if self._closed: return False
        if self.stamp_at_open != stamp(self.source):
            self.pick.setEnabled(False); self._waiting = self.shown = None
            self.panel.clear_projection("工程或保存状态已变化。请关闭并重新打开总览。")
            self.watch.stop()
            return False
        return True

    def _choose(self, *_):
        self._revision += 1
        self.shown = None
        if not self._check_stamp(): return
        self._waiting = self.pick.currentData()
        self.panel.clear_projection("正在核对所选问题…" if self._waiting else "请选择问题。")
        self._schedule()

    def _schedule(self):
        if self._running or self._waiting is None or self._closed: return
        key, version = self._waiting, self._revision
        self._waiting = None; self._running = True
        def done(view, error):
            self._running = False
            if not self._check_stamp(): return
            if version == self._revision:
                if error:
                    self.panel.clear_projection("无法核对所选问题：" + str(error))
                else:
                    self.panel.set_projection(view); self.shown = view
                self.projection_changed()
            self._schedule()
        self.host._submit(lambda: self.reader.read(self.project_id, key), done)

