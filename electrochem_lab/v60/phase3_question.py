"""Project read-only overview with one explicit, local-only navigation preference."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton
from .dialog import Explorer
from .phase3_numbers import NumericQuestionReader
from .phase3_panel import Phase3QuestionPanel
from ..workstation import resume520
from ..workstation.resume_view520 import ERRORS

class QuestionExplorer3(Explorer):
    reader_class = NumericQuestionReader
    panel_class = Phase3QuestionPanel

    def __init__(self, host):
        super().__init__(host)
        self.setWindowTitle("6.0 第三阶段 · 研究问题与比较证据")
        # Token is captured exactly once per open, and renewed only on *our*
        # successful write. A background Home refresh cannot authorize this view.
        self._pin_token = getattr(self.source, "_resume_observed", None)
        position = host.home._position or {}
        self._marked_id = (position.get("plan_id") if position.get("state") == "ready"
                           and position.get("marker_revision") == self._pin_token else None)
        bar = QHBoxLayout()
        self.mark = QPushButton("下次继续此问题", self)
        self.mark.setObjectName("v63_mark_question")
        self.mark.setToolTip("仅标记此电脑上这份正式工程与所选计划，不改科研记录。")
        self.unmark = QPushButton("取消此问题标记", self)
        self.unmark.setObjectName("v63_unmark_question")
        self.mark.setAutoDefault(False); self.unmark.setAutoDefault(False)
        self.notice = QLabel("书签仅保存在本机，不会保存、修改工程或科研判断。", self)
        self.notice.setObjectName("v63_mark_status")
        self.notice.setTextFormat(Qt.TextFormat.PlainText); self.notice.setWordWrap(True)
        self.layout().insertLayout(self.layout().count()-1, bar)
        bar.addWidget(self.mark);bar.addWidget(self.unmark);bar.addWidget(self.notice,1)
        self.mark.clicked.connect(lambda: self._write(False))
        self.unmark.clicked.connect(lambda: self._write(True))
        self.pick.currentIndexChanged.connect(self._selection_reset)
        self.watch.timeout.connect(self._sync)
        self._sync()

    def _selection_reset(self,*_):
        self.notice.setText("仅标记当前明确选择的、已正式保存的问题。")
        self._sync()

    def projection_changed(self):
        self._sync()

    def _ready(self):
        selected = self.pick.currentData()
        return bool(not self._closed and self.pick.isEnabled() and selected and self.shown
                    and self.shown.plan_id == selected and self.shown.project_id == self.project_id
                    and self.source.path and not self.source.dirty and self._pin_token
                    and not self.host.busy)

    def _sync(self):
        ok = self._ready()
        is_marked = bool(self._marked_id and self._marked_id == self.pick.currentData())
        self.mark.setEnabled(ok and not is_marked)
        self.unmark.setEnabled(ok and is_marked)
        self.mark.setText("已标记此问题" if is_marked else "下次继续此问题")

    def _write(self, clear):
        if not self._check_stamp() or not self._ready():
            self._sync();return
        plan = self.pick.currentData()
        try:
            if clear:
                if self._marked_id != plan:
                    raise ValueError("未清除：标记并非当前显示的问题。")
                resume520.clear(self.source, expected=self._pin_token)
                self._marked_id = None
            else:
                resume520.pin(self.source, plan, expected=self._pin_token)
                self._marked_id = plan
            self._pin_token = self.source._resume_observed
            self.notice.setText(("已清除此本机标记。" if clear else
                                 "已标记 …"+plan[-8:]+"，下次打开同一工程后可继续。")+"科研工程未改。")
            self.host.home.reload_position()
        except ERRORS as exc:
            self.notice.setText("未修改标记："+str(exc))
            # Never adopt a new revision by accident; close/reopen to opt in.
        self._sync()
