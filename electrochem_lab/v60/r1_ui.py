"""R1: navigation is cheap; only the explicitly selected frozen comparison is read.

GUI state is local to a window. Workers return detached models; callbacks require
the same source, window, plan, request, entry, snapshot, edit and marker epoch.
"""
from html import escape

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import QComboBox, QPushButton
from shiboken6 import isValid

from .app import make_window as make_phase1_window
from .phase2_ui import install_phase2_ui
from .phase3_question import QuestionExplorer3
from .phase3_panel import numeric_table
from .r1_reader import R1Reader, resolve_position
from ..workstation.question_panel60 import (QuestionPanel60, CSS, FIT, POINT, DECISION, STAGE,
                                           _row, _tri, _stage, _text, _level)
from ..workstation.resume_view520 import stamp


class R1Panel(QuestionPanel60):
    requested = Signal(object)

    def __init__(self, parent=None):
        self.entry_pick = None
        self._detail_message = ""
        super().__init__(parent)
        self.entry_pick = QComboBox(self)
        self.entry_pick.setObjectName("r1_comparison_choice")
        self.entry_pick.setAccessibleName("按确切编号选择要核验的比较")
        self.entry_pick.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.layout().insertWidget(0, self.entry_pick)
        self.entry_pick.currentIndexChanged.connect(self._choice)
        self.tabs.currentChanged.connect(self._tab)
        self._pages[2].anchorClicked.connect(self._link)
        self.clear_projection()

    def _tab(self, *_):
        if self.entry_pick is not None:
            self.entry_pick.setVisible(self.tabs.currentIndex() == 1 and self._view is not None)

    def _choice(self, *_):
        self.requested.emit(self.entry_pick.currentData())

    def clear_projection(self, message="请选择一个研究问题。"):
        self._detail_message = ""
        if self.entry_pick is not None:
            self.entry_pick.blockSignals(True)
            self.entry_pick.clear()
            self.entry_pick.blockSignals(False)
            self.entry_pick.hide()
        super().clear_projection(message)

    def show_index(self, view):
        box = self.entry_pick
        box.blockSignals(True)
        try:
            box.clear()
            box.addItem("请选择一条比较以读取数值（不自动代选）", None)
            for i, r in enumerate(view.comparisons, 1):
                box.addItem(f"比较 {i} · …{r.entry_id[-10:]} · " +
                            ("已保存" if r.project_saved else "会话中"), r.entry_id)
                box.setItemData(i, r.entry_id, Qt.ItemDataRole.ToolTipRole)
            box.setCurrentIndex(0)
        finally:
            box.blockSignals(False)
        self._detail_message = ""
        self.set_projection(view)
        self._tab()

    def select_entry(self, entry_id):
        idx = self.entry_pick.findData(entry_id)
        if idx < 1:
            return False
        self.tabs.setCurrentIndex(1)
        self.entry_pick.setCurrentIndex(idx)
        return True

    def _link(self, url):
        v = self._view
        if v is None or url.scheme() != "ecl-evidence":
            return
        parts = url.path().split("/")
        if (len(parts) == 3 and parts[:2] == [v.project_id, v.plan_id] and
                any(eid == parts[2] for _, eid in v.review_links)):
            self.select_entry(parts[2])

    def _review_link(self, view, review_id, entry_id, ordinal):
        href=escape("ecl-evidence:"+"/".join((view.project_id,view.plan_id,entry_id)),quote=True)
        return f'<p><a href="{href}">查看依据：比较记录 {ordinal}</a></p>'

    def _render(self, *_):
        v = self._view
        if v is None:
            return super()._render()
        # No formatting or text layout of every evidence frame in the overview.
        ids = self.show_ids.isChecked()
        self.show_ids.setEnabled(True)
        head = ["<h3>原研究问题</h3><p>" + _text(v.question) + "</p>",
                _row("当前进度", "已定位问题，按条核验" if v.stage == "located" else _stage(STAGE, v.stage)),
                _row("说明", v.reason), _row("原计划目标", _level(v.planned_target, v.concentration_unit)),
                _row("关联实验执行", v.execution_name if v.execution_id else "未确认关联"),
                _row("历史记录", f"{len(v.comparisons)} 条比较，{len(v.judgements)} 条人工记录。"),
                "<p>切换到「比较证据」选择一条记录，或从人工判断打开其确切依据。列表不代表当前资格。</p>"]
        if ids:
            head += [_row(k, getattr(v, a)) for k,a in (
                     ("项目 ID","project_id"),("计划 ID","plan_id"),("研究记录 ID","note_id"),
                     ("任务 ID","task_id"),("执行 ID","execution_id"),("原参照 ID","reference_id"),
                     ("原参照实验 ID","reference_experiment_id"),("原比较 ID","origin_entry_id"),
                     ("原比较摘要","origin_entry_digest"))]
        eid = self.entry_pick.currentData() if self.entry_pick is not None else None
        row = next((r for r in v.comparisons if r.entry_id == eid), None)
        frame = next((n for n in v.numbers if n.entry_id == eid), None)
        if row is None:
            evidence = ["<p>请选择一条确切比较以核验当前资格并读取实测值和模型值。</p>"
                        if v.comparisons else "<p>此问题暂无比较记录。</p>"]
        else:
            evidence = ["<h3>所选比较 …" + escape(eid[-10:]) + "</h3>",
                        _row("工程保存", _tri(row.project_saved, "已正式保存", "尚未正式保存"))]
            if frame is None:
                evidence.append(_row("数值详情", self._detail_message or "尚未加载；当前资格未核验。"))
            else:
                evidence += [_row("整条标曲", _stage(FIT, row.whole_fit_state)),
                             _row("对照浓度", _level(row.selected_target,v.concentration_unit) if row.target_state!="unknown" else "待核"),
                             _row("原计划目标点（冻结时）", _stage(POINT,row.target_state)),
                             _row("双方共同实测（冻结时）", _tri(row.common_observed, "有","无") if row.target_state!="unknown" else "待核")]
                if v.planned_target is not None and row.selected_target != v.planned_target:
                    evidence.append(_row("原计划目标",_level(v.planned_target,v.concentration_unit)) +
                                    "<p>数值只对应本条对照浓度，并非原目标。</p>")
                if row.whole_fit_state=="historical":
                    evidence.append("<p>以下是历史冻结值，不作为当前有效依据。</p>")
                evidence.extend((numeric_table(frame), "<p>描述性差异；不代表显著性或反应机理。</p>"))
            if ids:
                evidence += [_row(k, getattr(row, a)) for k,a in (
                    ("比较 ID","entry_id"),("比较摘要","entry_digest"),
                    ("快照 ID","snapshot_id"),("快照摘要","snapshot_digest"))]
        human = ["<p>保留当时人工原文；未核验的历史依据不是当前有效证据。</p>"]
        links = dict(v.review_links)
        indexes = {r.entry_id:i for i,r in enumerate(v.comparisons,1)}
        for j in v.judgements:
            human.extend((_row("当时的判断", _stage(DECISION,j.decision)),_row("判断依据",j.basis),
                          _row("仍缺的证据",j.gap),
                          _row("依据状态",_stage(FIT,j.evidence_state) if frame and links.get(j.review_id)==eid else "当前资格未核验"),
                          _row("工程保存",_tri(j.project_saved,"已正式保存","尚未正式保存"))))
            ref = links.get(j.review_id)
            if ref in indexes:
                human.append(self._review_link(v,j.review_id,ref,indexes[ref]))
            else:
                human.append("<p>无法核对确切依据。</p>")
            if ids:
                human += [_row("人工复核 ID",j.review_id), _row("依据的比较 ID",j.entry_id)]
        if not v.judgements:
            human.append("<p>尚无人工判断。</p>")
        for page, block in zip(self._pages, (head,evidence,human)):
            page.setHtml(CSS+"".join(block))
        self.tabs.setTabText(1, f"比较证据（{len(v.comparisons)}）")
        self.tabs.setTabText(2, f"人工判断（{len(v.judgements)}）")


class _DeferredChoices(R1Reader):
    def choices(self):
        # Explorer's constructor normally reads the list on the UI thread.
        # Actual loading is started after displaying the cancellable dialog.
        return ()


class R1Explorer(QuestionExplorer3):
    reader_class = _DeferredChoices
    panel_class = R1Panel

    def __init__(self, host):
        self._host_epoch = host.r1_home.epoch
        self._index = None
        self._detail_request = 0
        self._detail_running = False
        self._detail_pending = None
        super().__init__(host)
        self.setWindowTitle("6.0 · 研究问题与按需证据")
        self.panel.requested.connect(self._select_detail)

    def begin(self, plan_id):
        self.pick.setEnabled(False)
        self.panel.clear_projection("正在核对确切研究问题…" if not plan_id else "正在核对计划 …"+plan_id[-10:]+"…")
        def done(rows, err):
            if not self._check_stamp():
                return
            if err:
                self.panel.clear_projection("无法核对计划清单："+str(err));return
            self.pick.blockSignals(True)
            try:
                for row in rows:
                    self.pick.addItem(f"{row.name} · …{row.id[-10:]}",row.id)
                    self.pick.setItemData(self.pick.count()-1,row.id,Qt.ItemDataRole.ToolTipRole)
            finally:
                self.pick.blockSignals(False)
            self.pick.setEnabled(True)
            if plan_id is not None:
                idx = self.pick.findData(plan_id)
                if idx < 1:
                    self.pick.setEnabled(False)
                    self.panel.clear_projection("原计划已失效，不按名称选择其他问题。")
                    return
                self.pick.setCurrentIndex(idx)
            else:
                self.panel.clear_projection("请选择上方的确切计划。" if rows else "本工程没有从比较建立的后续问题。")
        self.host._submit(lambda: R1Reader.choices(self.reader), done)

    def _finish(self, *_):
        self._index = self._detail_pending = None
        self._detail_request += 1
        super()._finish()
        self.panel.clear_projection()

    def _check_stamp(self):
        if (self._closed or not isValid(self) or
                not self.host.r1_home.window_active(self._host_epoch)):
            return False
        ok = super()._check_stamp()
        if ok and (getattr(self.source,"_resume_observed",None) != self._pin_token or
                   (self._index is not None and not self.reader.is_current(self._index))):
            self._invalidate("工程或本机标记已变化，请重新打开问题。")
            return False
        return ok

    def _invalidate(self, message):
        self.shown = self._index = self._waiting = self._detail_pending = None
        self._detail_request += 1
        self.pick.setEnabled(False)
        self.panel.clear_projection(message)
        self.watch.stop()
        self._sync()

    def _choose(self,*_):
        self._index = self._detail_pending = None
        self._detail_request += 1
        super()._choose()

    def _schedule(self):
        if self._closed or self._running or self._waiting is None:
            return
        key, version = self._waiting, self._revision
        self._waiting=None; self._running=True
        def done(view,err):
            self._running=False
            if not self._check_stamp(): return
            if version==self._revision and self.pick.currentData()==key:
                if err:
                    self.panel.clear_projection("无法核对所选问题："+str(err))
                elif (view.project_id!=self.project_id or view.plan_id!=key or
                        not self.reader.delivery_current(view)):
                    self._invalidate("问题或标记已变化，未显示旧摘要。");return
                else:
                    self._index=self.shown=view
                    self.panel.show_index(view)
                self.projection_changed()
            self._schedule()
        self.host._submit(lambda:self.reader.read(self.project_id,key),done)

    def _select_detail(self, eid):
        self._detail_request+=1
        self._detail_pending=None
        if not self._check_stamp() or self._index is None:
            return
        self.shown=self._index
        self.panel._detail_message="正在核验所选条目；其他记录不载入。"
        self.panel.set_projection(self._index)  # clear any earlier frame immediately
        if eid is not None and any(row.entry_id==eid for row in self._index.comparisons):
            self._detail_pending=(self._detail_request,self._index,eid)
            self._detail_schedule()

    def _detail_schedule(self):
        if self._closed or self._detail_running or self._detail_pending is None: return
        seq, v, eid=self._detail_pending
        self._detail_pending=None;self._detail_running=True
        def done(result,err):
            self._detail_running=False
            if not self._check_stamp():return
            if (seq==self._detail_request and v is self._index and self.pick.currentData()==v.plan_id
                    and self.panel.entry_pick.currentData()==eid):
                if err:
                    self.panel._detail_message="未能核验当前条目："+str(err)
                    self.panel.set_projection(v)
                elif (not self.reader.delivery_current(result) or result.stamp!=v.stamp or
                      (result.project_id,result.plan_id)!=(v.project_id,v.plan_id) or
                      len(result.numbers)!=1 or result.numbers[0].entry_id!=eid or
                      [(r.entry_digest,r.snapshot_id,r.snapshot_digest) for r in result.comparisons if r.entry_id==eid] !=
                      [(r.entry_digest,r.snapshot_id,r.snapshot_digest) for r in v.comparisons if r.entry_id==eid]):
                    self._invalidate("条目或快照已变化；不显示旧数值。");return
                else:
                    self.shown=result
                    self.panel.set_projection(result)
            self._detail_schedule()
        self.host._submit(lambda:self.reader.read_detail(v,eid),done)

    def _write(self, clear):
        old=self._pin_token
        super()._write(clear)
        if self._pin_token!=old:
            self._choose()  # explicit pin/clear creates a new authorization epoch


class _HomePosition(QObject):
    """Cancellable resume route; the native shell alone decides whether to close."""
    def __init__(self, win):
        super().__init__(win)
        self.win=win
        h=self.home=win.home
        self.serial=0
        self.epoch=0
        self.visible=win.isVisible()
        win.installEventFilter(self)
        self.cancel_button=QPushButton("取消定位",h)
        self.cancel_button.setObjectName("r1_cancel_resume")
        self.cancel_button.hide()
        self.cancel_button.clicked.connect(self.cancel)
        h.bar.addWidget(self.cancel_button)
        # The original action is a lambda that captured the legacy slot at creation.
        h.open_pin.clicked.disconnect()
        h.open_pin.clicked.connect(self.open)
        h._defer.timeout.disconnect()
        h._defer.timeout.connect(self.refresh)
        h.return_to_pin=self.open
        h.reload_position()

    def window_active(self, epoch=None):
        return (self.visible and (epoch is None or epoch==self.epoch) and
                isValid(self.win) and self.win.isVisible())

    def eventFilter(self, watched, event):
        if watched is self.win:
            if event.type()==QEvent.Type.Hide:
                # QWidget hides after an accepted close, not when a close is refused.
                # Invalidate both pending Home reads and child evidence before the
                # event loop can deliver a completion (another host may remain open).
                self.visible=False
                self.epoch+=1
                self.serial+=1
                self.home._defer.stop()
                self.home._position_token+=1
                self.home._position=None
                self.cancel_button.hide()
                explorer=getattr(self.win,"explorer60",None)
                if explorer is not None and isValid(explorer) and not explorer._closed:
                    explorer.reject()
            elif event.type()==QEvent.Type.Show:
                self.visible=True
                self.home.reload_position()
        return False

    def cancel(self,*_):
        self.serial+=1
        self.cancel_button.hide()
        self.home.reload_position()

    def refresh(self):
        h,w=self.home,self.win
        if not self.window_active():
            return
        self.serial+=1
        self.cancel_button.hide()
        epoch,req,born=self.epoch,h._position_token,stamp(w.service)
        def done(res,err):
            if (not self.window_active(epoch) or not isValid(h) or
                    req!=h._position_token or born!=stamp(w.service)):
                return
            if err:
                h._clear_widgets("本机标记未能核对："+str(err));return
            h._position=res
            if res["state"]!="ready":
                h._clear_widgets(res["reason"])
                h.clear_pin.setEnabled(res["state"]=="stale" and "marker_revision" in res)
                return
            ctx=res["context"]
            h.caption.setText("下次继续："+ctx["name"]+" · …"+res["plan_id"][-10:])
            h.caption.setToolTip(res["plan_id"])
            h.summary.setText("原问题："+(ctx["question"] or "未登记"))
            h.summary.setToolTip(ctx["question"] or "")
            h.progress.setText(ctx["reason"]);h.progress.setToolTip(ctx["reason"])
            h.progress.show();h.clear_pin.setEnabled(True);h.open_pin.setEnabled(True)
        w._submit(lambda:resolve_position(w.service),done)

    def open(self,*_):
        h,w=self.home,self.win
        selected=h._position
        if not self.window_active() or not selected or selected["state"]!="ready" or w.busy:
            return
        self.serial+=1
        epoch,serial,req,born=self.epoch,self.serial,h._position_token,stamp(w.service)
        h.open_pin.setEnabled(False)
        h.progress.setText("正在核对计划 …"+selected["plan_id"][-10:]+"，可取消。")
        h.progress.show();self.cancel_button.show()
        def done(result,err):
            if (not self.window_active(epoch) or not isValid(h) or
                    serial!=self.serial or req!=h._position_token):
                return
            self.cancel_button.hide()
            if err or born!=stamp(w.service) or w.busy or result.get("state")!="ready" or (
                result.get("plan_id"),result.get("marker_revision"))!=(
                    selected["plan_id"],selected.get("marker_revision")):
                h.reload_position();w.status("标记或工程已变化；未打开旧问题。",True);return
            h.open_pin.setEnabled(True)
            h.progress.setText(result["context"]["reason"])
            w.open_marked_question(result["plan_id"])
        w._submit(lambda:resolve_position(w.service),done)


def make_window_r1(state_dir,prompt_recovery=True,*,explorer_type=R1Explorer):
    """Create the ordinary desktop shell with a cancellable, exact-identity question route."""
    win=make_phase1_window(state_dir,prompt_recovery=prompt_recovery,explorer_class=explorer_type)
    def show(plan_id=None):
        if not win.r1_home.window_active():
            return
        if win.busy:
            win.status("请等待当前工程操作结束。",True);return
        d=explorer_type(win)
        win.explorer60=d
        d.setWindowModality(Qt.WindowModality.WindowModal)
        d.finished.connect(d.deleteLater)
        d.open()
        d.begin(plan_id)
    win.open_question_overview=win.open_marked_question=show
    btn=win.home.findChild(QPushButton,"v60_home_question")
    btn.clicked.disconnect()
    btn.clicked.connect(lambda checked=False:show())
    win.version="6.0 研发候选 · R1"
    win.badge.setText(win.version)
    win.badge.setObjectName("v63_version")
    win.badge.setToolTip("程序版本；工程格式仍为 .ecl5_17")
    win._set_name()
    win.phase2_controller=install_phase2_ui(win)
    win.r1_home=_HomePosition(win)
    return win
