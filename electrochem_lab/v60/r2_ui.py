"""R2 exact read-only traversal of the selected evidence frame; no scientific computation."""
from html import escape
from time import monotonic

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel, QPlainTextEdit,
                               QPushButton, QVBoxLayout, QWidget)

from .r1_ui import R1Explorer, R1Panel, make_window_r1
from .r2_trace import R2TraceReader, format_trace

VERSION = "6.0 研发候选 · R2"
_INSTRUCTIONS = "先在「比较证据」选择并核对一条正式保存的记录，再进入来源。"
_CHOOSE = "请选择一个明确的已存观测点或模型值。不会自动选择第一个，也不会补算。"


class R2Panel(R1Panel):
    trace_requested = Signal()
    point_requested = Signal(object)
    trace_reset = Signal()

    def __init__(self, parent=None):
        self.trace_page = None
        self._manual = None
        self._jumping = False
        self._trace_active = False
        self._frame = None
        self._copy_text = None
        super().__init__(parent)
        self.trace_page = QWidget(self.tabs)
        self.trace_page.setObjectName("r2_trace_page")
        self.trace_index = self.tabs.addTab(self.trace_page, "数字与来源")
        box = QVBoxLayout(self.trace_page)
        box.setContentsMargins(8, 8, 8, 8)
        self.trace_caption = QLabel(_INSTRUCTIONS, self.trace_page)
        self.trace_caption.setObjectName("r2_trace_context")
        self.trace_caption.setWordWrap(True)
        self.trace_picker = QComboBox(self.trace_page)
        self.trace_picker.setObjectName("r2_point_choice")
        self.trace_picker.setAccessibleName("选择确切的保存数字和浓度")
        self.trace_picker.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.trace_picker.currentIndexChanged.connect(self._point_changed)
        self.trace_text = QPlainTextEdit(self.trace_page)
        self.trace_text.setObjectName("r2_point_source")
        self.trace_text.setAccessibleName("冻结依据、当前登记、本次归档复核")
        self.trace_text.setReadOnly(True)
        box.addWidget(self.trace_caption)
        box.addWidget(self.trace_picker)
        box.addWidget(self.trace_text,1)
        buttons = QHBoxLayout()
        self.back_evidence = QPushButton("返回此比较", self.trace_page)
        self.back_evidence.setObjectName("r2_back_evidence")
        self.back_evidence.clicked.connect(self._return_evidence)
        self.back_judgement = QPushButton("返回原人工判断", self.trace_page)
        self.back_judgement.setObjectName("r2_back_judgement")
        self.back_judgement.clicked.connect(self._return_review)
        self.copy_value = QPushButton("复制保存值与单位", self.trace_page)
        self.copy_value.setObjectName("r2_copy_saved_value")
        self.copy_value.clicked.connect(self._copy)
        buttons.addWidget(self.back_evidence)
        buttons.addWidget(self.back_judgement)
        buttons.addStretch(1)
        buttons.addWidget(self.copy_value)
        box.addLayout(buttons)
        self.trace_button = QPushButton("回查所选数字与来源…", self)
        self.trace_button.setObjectName("r2_open_trace")
        self.trace_button.setToolTip("打开所选正式比较的数字索引，再明确选择一个保存值。")
        self.trace_button.clicked.connect(lambda: self.tabs.setCurrentIndex(self.trace_index))
        # The native comparison choice remains above and independently actionable.
        self.layout().insertWidget(1,self.trace_button)
        self._reset_trace(_INSTRUCTIONS)
        self._tab()

    def _review_link(self, view, review_id, entry_id, ordinal):
        scope = "/".join((view.project_id,view.plan_id,entry_id,review_id))
        anchor = escape("r2-review-"+review_id,quote=True)
        href = escape("ecl-evidence:"+scope,quote=True)
        return f'<p><a name="{anchor}"></a><a href="{href}">查看依据：比较记录 {ordinal}</a></p>'

    def _link(self, url):
        v = self._view
        parts = url.path().split("/")
        if (v is None or url.scheme()!="ecl-evidence" or len(parts)!=4
                or parts[:2]!=[v.project_id,v.plan_id] or (parts[3],parts[2]) not in v.review_links):
            return
        self._reset_trace(_INSTRUCTIONS)
        self._manual = tuple(parts)
        self._jumping = True
        try:
            if not self.select_entry(parts[2]):
                self._manual=None
        finally:
            self._jumping=False

    def _choice(self, *_):
        if not self._jumping:
            self._manual=None
        self._reset_trace(_INSTRUCTIONS)
        super()._choice()

    def clear_projection(self, message="请先选择一个研究问题。"):
        self._manual=None
        self._reset_trace(_INSTRUCTIONS)
        super().clear_projection(message)

    def current_trace(self):
        v = self._view
        eid = self.entry_pick.currentData() if self.entry_pick is not None else None
        if (v is None or not eid or len(v.numbers)!=1 or v.numbers[0].entry_id!=eid or
                not any(r.entry_id==eid and r.project_saved for r in v.comparisons)):
            return None
        review = self._manual[3] if self._manual and self._manual[:3]==(v.project_id,v.plan_id,eid) else None
        if review is not None and (review,eid) not in v.review_links:
            return None
        return v,eid,review

    def _render(self,*_):
        super()._render()
        if self.trace_page is not None and hasattr(self,"trace_button"):
            self.trace_button.setEnabled(self.current_trace() is not None)

    def _tab(self,*_):
        super()._tab()
        if self.trace_page is None or not hasattr(self,"trace_button"):
            return
        current=self.tabs.currentIndex()
        self.trace_button.setVisible(current==1)
        self.trace_button.setEnabled(current==1 and self.current_trace() is not None)
        if current==self.trace_index and not self._trace_active:
            self._trace_active=True
            ctx=self.current_trace()
            self._reset_trace("正在核对所选比较的保存值…" if ctx else _INSTRUCTIONS)
            if ctx:
                _,eid,review=ctx
                self.trace_caption.setText("比较 …"+eid[-10:]+
                                           ("　·　来自人工判断 …"+review[-10:] if review else "　·　直接查看"))
                self.trace_caption.setToolTip(eid+(("\n"+review) if review else ""))
                self.back_evidence.setEnabled(True)
                self.back_judgement.setEnabled(review is not None)
                self.trace_requested.emit()
        elif current!=self.trace_index and self._trace_active:
            self._trace_active=False
            self._reset_trace(_INSTRUCTIONS)

    def _reset_trace(self, message):
        if self.trace_page is None or not hasattr(self,"copy_value"):
            return
        self._frame=self._copy_text=None
        self.trace_caption.setText(_INSTRUCTIONS)
        self.trace_caption.setToolTip("")
        self.back_evidence.setEnabled(False)
        self.back_judgement.setEnabled(False)
        self.copy_value.setEnabled(False)
        self.trace_picker.blockSignals(True)
        try:
            self.trace_picker.clear()
            self.trace_picker.setEnabled(False)
        finally:
            self.trace_picker.blockSignals(False)
        self.trace_text.setPlainText(message)
        self.trace_reset.emit()

    def show_frame(self, frame):
        self._frame=frame
        self.trace_picker.blockSignals(True)
        try:
            self.trace_picker.clear()
            self.trace_picker.addItem("请选择确切数字（不自动代选）",None)
            for choice in frame.choices:
                scope="本次比较目标" if choice.target else "标曲其他点"
                label=f"{scope} · {choice.label}"
                self.trace_picker.addItem(label,choice.key)
                self.trace_picker.setItemData(self.trace_picker.count()-1,label,
                                              Qt.ItemDataRole.ToolTipRole)
            self.trace_picker.setCurrentIndex(0)
            self.trace_picker.setEnabled(bool(frame.choices))
        finally:
            self.trace_picker.blockSignals(False)
        self.trace_text.setPlainText(_CHOOSE if frame.choices else "此比较没有可回查的保存值。")

    def selected_choice(self):
        key=self.trace_picker.currentData()
        if self._frame is None or key is None:
            return None
        choices=[c for c in self._frame.choices if c.key==key]
        return choices[0] if len(choices)==1 else None

    def select_point(self, key):
        if key is None:
            return False
        for i in range(1,self.trace_picker.count()):
            if self.trace_picker.itemData(i)==key:
                self.trace_picker.setCurrentIndex(i)
                return True
        return False

    def _point_changed(self,*_):
        self.copy_value.setEnabled(False)
        self._copy_text=None
        choice=self.selected_choice()
        self.trace_text.setPlainText("正在核对这个保存值及其来源…" if choice else _CHOOSE)
        self.point_requested.emit(choice.key if choice else None)

    def show_point(self, text, choice):
        self.trace_text.setPlainText(text)
        self._copy_text=None if choice.value is None else f"{choice.value!r} {choice.y_unit}".strip()
        self.copy_value.setEnabled(self._copy_text is not None)

    def _copy(self,*_):
        if self._copy_text is not None:
            QApplication.clipboard().setText(self._copy_text)

    def _return_evidence(self,*_):
        if self.current_trace():
            self.tabs.setCurrentIndex(1)

    def _return_review(self,*_):
        ctx=self.current_trace()
        if ctx and ctx[2]:
            self.tabs.setCurrentIndex(2)
            self._pages[2].scrollToAnchor("r2-review-"+ctx[2])


class R2Explorer(R1Explorer):
    panel_class = R2Panel

    def __init__(self, host):
        self._trace_serial=0
        self._trace_running=False
        self._trace_waiting=None
        self._trace_context=None
        self._trace_check_at=0.0
        super().__init__(host)
        self.setWindowTitle("6.0 · 比较证据与数字来源")
        self.trace_reader=R2TraceReader(self.source)
        self.panel.trace_requested.connect(self._trace_start)
        self.panel.point_requested.connect(self._point_start)
        self.panel.trace_reset.connect(self._trace_cancel)
        self.watch.timeout.connect(self._check_trace_delivery)

    def _ready(self):
        # Local marker writes acquire the same lock as archive rechecks.
        # Keep the controls inactive until the running read actually finishes.
        return not self._trace_running and super()._ready()

    def _trace_cancel(self,*_):
        self._trace_serial+=1
        self._trace_waiting=self._trace_context=None

    def _check_trace_delivery(self):
        ctx=self._trace_context
        now=monotonic()
        if ctx is not None and now>=self._trace_check_at:
            self._trace_check_at=now+1
            if self._check_stamp() and not self.reader.delivery_current(ctx[0]):
                self._invalidate("工程或本机标记已变化；请重新打开再回查。")

    def _trace_start(self):
        ctx=self.panel.current_trace()
        if self._check_stamp() and ctx and ctx[0] is self.shown:
            self._trace_context=ctx
            self._queue(ctx,None)

    def _point_start(self,key):
        self._trace_serial+=1
        self._trace_waiting=None
        ctx=self._trace_context
        if (key is not None and ctx is not None and self._check_stamp() and
                ctx[0] is self.shown and self._matches_context(ctx)):
            self._queue(ctx,key)

    def _matches_context(self,ctx):
        live=self.panel.current_trace()
        return bool(live and live[0] is ctx[0] and live[1:]==ctx[1:] and
                    self.panel.tabs.currentIndex()==self.panel.trace_index)

    def _queue(self,ctx,key):
        self._trace_serial+=1
        self._trace_waiting=(self._trace_serial,ctx,key)
        self._trace_schedule()

    def _trace_schedule(self):
        if self._trace_running or self._trace_waiting is None or self._closed:
            return
        seq,ctx,key=self._trace_waiting
        self._trace_running=True
        self._trace_waiting=None
        self._sync()
        v,eid,review=ctx
        def work():
            if key is None:
                return self.trace_reader.read_trace(v,eid,review_id=review)
            point=self.trace_reader.read_point(v,key)
            return point,format_trace(point)
        def done(payload,err):
            self._trace_running=False
            if not self._check_stamp():
                return
            self._sync()
            if seq==self._trace_serial and self.shown is v and self._matches_context(ctx):
                choice=self.panel.selected_choice()
                if not self.reader.delivery_current(v):
                    self._invalidate("工程或本机标记已变化；未显示旧来源。")
                    return
                if err:
                    self.panel.trace_text.setPlainText("未能核对所选来源："+str(err))
                elif key is None:
                    keys=[c.key for c in payload.choices]
                    binding=dict(v.bindings).get(eid)
                    if (payload.entry_id!=eid or binding is None or len(set(keys))!=len(keys)
                            or any((k.stamp,k.binding,k.entry_id,k.review_id)!=(v.stamp,binding,eid,review)
                                   for k in keys)):
                        self._invalidate("回应不属于所选条目或数字身份不唯一。")
                        return
                    self.panel.show_frame(payload)
                elif choice is not None and choice.key==key:
                    point,text=payload
                    if point.key!=key:
                        self._invalidate("已存数字的身份不一致；未显示来源。")
                        return
                    self.panel.show_point(text,choice)
            self._trace_schedule()
        self.host._submit(work,done)


def make_window_r2(state_dir,prompt_recovery=True):
    win=make_window_r1(state_dir,prompt_recovery=prompt_recovery,explorer_type=R2Explorer)
    win.version=VERSION
    win.badge.setText(VERSION)
    win._set_name()
    return win
