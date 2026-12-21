"""R3: explicit correction preview and native write/reanalysis/compare routes."""
import json

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QInputDialog, QVBoxLayout
from shiboken6 import isValid

from .r1_reader import _stat_hint
from .r1_ui import make_window_r1
from .r2_ui import R2Explorer
from .r3_impact import CorrectionReader
from ..workstation.correction_view54 import CorrectionDialog, _evidence_text
from ..workstation.identity_rebind_view58 import IdentityRebindDialog58, _identity_text
from ..workstation.execution_review_view57 import _box
from ..workstation.research_view55 import _bounded_dialog, _button, _label
from ..workstation.resume_view520 import stamp

VERSION="6.0 研发候选 · R3"
_BAD=(ValueError,TypeError,KeyError,AttributeError,IndexError,OSError,RuntimeError)
_ROLE={"reference":"参照侧", "candidate":"对照侧"}
_ORDER={"before":"更正之前登记","after":"更正之后登记",
        "as_of_preview":"截至预览已登记","unknown":"登记先后待核"}


def impact_text(report):
    """Plain display: known dependencies, not a publication or validity decision."""
    lines=["只展示可核对象；不改原始文件、旧拟合、旧比较或人工原话。",
           "原问题的 A 不会被后来的拟合偷偷替换。登记更正不自动重算或导出。"]
    if report.get("event_id"):
        lines.append("更正 ID："+report["event_id"])
        saved=report.get("event_saved")
        if saved is True:
            lines.append("本次更正：已在核对的正式工程快照中找到同一事件。")
        elif saved is False:
            lines.append("本次更正：已登记，但尚未随此工程正式保存。恢复草稿不算正式保存。")
        else:
            lines.append("本次更正：已登记；此事件是否随正式工程保存待核。")
        if report.get("event_save_reason"):
            lines.append("保存依据："+str(report["event_save_reason"]))
    else:
        lines.append("当前为预览，尚未登记或正式保存。")
    for k,name in (("actor","本次更正记录人"),("reason","本次更正依据")):
        if report.get(k):
            lines.append(name+"："+str(report[k]))
    for key,label in (("runs","相关运行"),("fits","受影响拟合"),
                      ("unaffected_fits","按记录未使用本次更正对象的拟合"),
                      ("comparisons","相关比较"),("judgments","原人工判断"),
                      ("outputs","已知的输出登记"),
                      ("later_outputs","更正之后登记（另列，不追记为当时影响）")):
        rows=report.get(key,())
        lines.append(f"\n{label} · {len(rows)} 项")
        for row in rows:
            ident=(row.get("id") or row.get("entry_id") or row.get("fit_id") or row.get("run_id")
                   or "未记录稳定编号")
            extras=[]
            for k in ("name","title","run_id","fit_id","entry_id","sha256"):
                if row.get(k) and row[k]!=ident:
                    extras.append(str(row[k]))
            if row.get("roles"):
                extras.append("依赖："+"、".join(_ROLE.get(v,str(v)) for v in row["roles"]))
            if key in ("outputs","later_outputs"):
                extras.extend((str(row.get("format") or "格式待核"),
                               _ORDER.get(row.get("registered_order"),"登记先后待核"),
                               "已随工程保存" if row.get("project_saved") is True else "正式保存状态待核",
                               "文件位置与字节未核验；不是当前出件资格"))
            lines.append("  "+" · ".join([str(ident),*extras]))
    for f,caption in (("unknown","待核"),("not_covered","未覆盖")):
        details=report.get(f,())
        lines.extend(caption+"："+str(x) for x in details)
    lines.append("未列出的外部文件或不完整证据不得理解成确认无影响。")
    return "\n".join(lines)


class _CorrectionLease:
    """Preview may be cancelled. The approved native write is a protected foreground task."""
    _reading=False
    _writing=False

    def _bind(self,host,reader):
        self.host,self.reader=host,reader
        self._born=stamp(host.service)
        self._epoch=host.r1_home.epoch
        self._ended=False
        self._nonce=0
        self.finished.connect(self._finish_lease)

    def _finish_lease(self,*_):
        self._ended=True
        self._nonce+=1

    def _alive(self):
        return (isValid(self) and not self._ended and
                self.host.r1_home.window_active(self._epoch) and stamp(self.host.service)==self._born)

    def reject(self):
        if not self._writing:
            super().reject()

    def closeEvent(self,event):
        if self._writing:
            event.ignore()
        else:
            super().closeEvent(event)

    def _submit_preview(self,work,paint,error):
        if self._reading or self._writing or not self._alive() or self.host.busy:
            return False
        self._nonce+=1
        request=self._nonce
        self._reading=True
        self._sync_lease()
        def done(result,err):
            if not isValid(self) or self._ended or request!=self._nonce:
                return
            self._reading=False
            if not self._alive():
                error("工程或保存状态已变化。未登记，请关闭后重开。")
            elif err:
                error(str(err))
            else:
                try:
                    if not self.reader.is_current(result):
                        raise ValueError("更正预览已失效，请重新明确选择。")
                    paint(result)
                except _BAD as exc:
                    error(str(exc))
            self._sync_lease()
        self.host._submit(work,done)
        return True

    def _submit_write(self,preview,success,error):
        if self._writing or self._reading or not self._alive() or self.host.busy:
            return False
        if not self.reader.is_current(preview):
            error("工程或更正依据已变化；旧预览不能登记。")
            return False
        self._writing=True
        self._sync_lease()
        def ok(event):
            self._writing=False
            if isValid(self) and not self._ended:
                success(event)
        def fail(exc):
            self._writing=False
            if isValid(self) and not self._ended:
                error(str(exc))
                self._sync_lease()
        if not self.host.run("登记已核对的更正（不是正式保存）",lambda:self.reader.commit(preview),ok,fail):
            self._writing=False
            self._sync_lease()
            return False
        return True


class ImpactIdentity(_CorrectionLease,IdentityRebindDialog58):
    def __init__(self,host,experiment_id,dataset_id,parent=None,reader=None):
        super().__init__(host.service,experiment_id,dataset_id,parent or host)
        self._bind(host,reader or CorrectionReader(host.service))
        self.setObjectName("r3_identity")
        self.setWindowTitle("更正影响 · 确切曲线采集")

    def _buttons(self,*_):
        super()._buttons()
        if self._reading or self._writing:
            self.preview_btn.setEnabled(False)
            self.back_btn.setEnabled(False)
            self.commit_btn.setEnabled(False)
            self.approve.setEnabled(False)
        self.cancel_btn.setEnabled(not self._writing)
        for widget in (self.target,self.actor,self.reason):
            widget.setEnabled(not (self._reading or self._writing))

    def _sync_lease(self):
        self._buttons()

    def _preview_error(self,message):
        self._proposal=None
        self.approve.setChecked(False)
        self._seen_impact=False
        self._messages(message)
        self._buttons()

    def _preview(self):
        if not self.preview_btn.isEnabled() or not self._alive():
            return
        aid=self.target.currentData()
        actor,reason=self.actor.text(),self.reason.toPlainText()
        self._proposal=None
        self._seen_impact=False
        self.approve.setChecked(False)
        self._messages("正在读取影响范围；取消不会登记。")
        def paint(preview):
            r=preview.report
            if (preview.kind!="identity" or r.get("record_id")!=self.experiment_id or
                    self.dataset_id not in r.get("dataset_ids",()) or
                    r["after"].get("acquisition_id")!=aid or
                    r["before"].get("acquisition_id")!=self._scope["before"].get("acquisition_id")):
                raise ValueError("实验、曲线或原关联已改变。未登记。")
            self.before.setPlainText(_identity_text(r["before"],r["before"].get("labels")))
            self.after.setPlainText(_identity_text(r["after"],r["after"].get("labels")))
            self.effects.setPlainText(impact_text(r))
            self.review_tabs.setTabText(1,"影响、待核与输出")
            self.review_tabs.setCurrentIndex(0)
            self._proposal=preview
            self.stack.setCurrentIndex(1)
            self._messages("预览尚未写入。打开影响页并勾选确认之后才可登记。")
        self._submit_preview(lambda:self.reader.preview_identity(
            self.experiment_id,self.dataset_id,aid,actor=actor,reason=reason),paint,self._preview_error)

    def _commit(self):
        p=self._proposal
        if p is None or not self.commit_btn.isEnabled():
            return
        def done(event):
            self.outcome=event
            self.accept()
        if self._submit_write(p,done,self._preview_error):
            self._messages("确认登记进行中；请等待完成后关闭。不会正式保存工程。")


class ImpactConditions(_CorrectionLease,CorrectionDialog):
    def __init__(self,host,record_id,parent=None,reader=None):
        super().__init__(host.service,record_id,parent or host)
        if self._before is None:
            raise ValueError("本记录尚无实际条件确认；请先使用实验页的确认入口。")
        self._bind(host,reader or CorrectionReader(host.service))
        self.setObjectName("r3_conditions")
        self.setWindowTitle("更正影响 · 已确认的实际条件")
        self.checked=QCheckBox("已核对前后条件、影响和待核范围，明确登记此次更正")
        self.checked.setObjectName("r3_conditions_approve")
        self.tabs.widget(self._review).layout().insertWidget(3,self.checked)
        self.checked.toggled.connect(self._sync_lease)
        self.tabs.currentChanged.connect(self._sync_lease)
        self._sync_lease()

    def _gate(self):
        super()._gate()
        if hasattr(self,"checked"):
            self._sync_lease()

    def _sync_lease(self,*_):
        if not hasattr(self,"checked"):
            return
        # Gate input edits and writes separately; no accept-on-return shortcut.
        eligible=(self.mode.currentData()!="as_planned" or (self._has_plan and not self._plan_conflicts))
        self.commit.setEnabled(bool(not (self._reading or self._writing) and self.mode.currentData()
                                    and eligible and self.attest.isChecked()
                                    and self.actor.text().strip() and self.reason.text().strip()))
        reviewed=self.tabs.currentIndex()==self._review and self.proposal is not None
        self.checked.setEnabled(reviewed and not (self._reading or self._writing))
        self.confirm_review.setEnabled(reviewed and self.checked.isChecked() and not self._writing)

    def _clear_preview(self):
        super()._clear_preview()
        if hasattr(self,"checked"):
            self.checked.setChecked(False)
            self._sync_lease()

    def _error(self,message):
        self._clear_preview()
        self.feedback.setText(message)

    def _commit(self):
        if not self.commit.isEnabled() or not self._alive():
            return
        args=self._args()
        self._clear_preview()
        self.feedback.setText("正在读取影响范围；取消不会登记。")
        def paint(preview):
            r=preview.report
            if (args!=self._args() or not self.attest.isChecked() or preview.kind!="conditions"
                    or r.get("record_id")!=self.record_id or r["before"]!=self._before):
                raise ValueError("输入、原确认或对象已改变。请重新预览。")
            self.previous.setPlainText(_evidence_text(r["before"],confirmed=True))
            self.proposed.setPlainText(_evidence_text(r["after"],confirmed=False))
            self.impact.setPlainText(impact_text(r))
            self.proposal=preview
            self.tabs.setCurrentIndex(self._review)
            self.feedback.setText("预览尚未登记。核对影响后，勾选确认并登记。")
        self._submit_preview(lambda:self.reader.preview_conditions(self.record_id,**args),paint,self._error)

    def _publish(self):
        p=self.proposal
        if p is None or not self.confirm_review.isEnabled():
            return
        def done(event):
            self.outcome=event
            self.evidence=event["new"]
            self.accept()
        if self._submit_write(p,done,self._error):
            self.feedback.setText("确认登记进行中；请等待完成后关闭。不会正式保存工程。")


def _pick(parent,title,prompt,choices):
    selected,ok=QInputDialog.getItem(parent,title,prompt,["请明确选择…",*choices],0,False)
    return choices.get(selected) if ok else None


class ImpactHistory(QDialog):
    def __init__(self,host,kind,event_id,parent=None):
        super().__init__(parent or host)
        self.setObjectName("r3_history")
        _bounded_dialog(self,"已登记更正的影响 · 只读",825,625)
        self.readout=_box("r3_history_impact","正在核对这次登记的影响…")
        layout=QVBoxLayout(self)
        layout.addWidget(self.readout,1)
        layout.addWidget(_button("关闭","r3_history_close",self.reject))
        s=host.service
        born=stamp(s)
        epoch=host.r1_home.epoch
        self._closed=False
        self.finished.connect(self._close)
        reader=CorrectionReader(s)
        def observed():
            origin=getattr(s.project,"_origin",None)
            if s.path is None or not origin:
                return None
            return origin[0],_stat_hint(origin[0])
        def work():
            seen=observed()
            report=reader.read_history(kind,event_id)
            if seen!=observed():
                raise ValueError("正式工程在核对时已变化，保存状态待核。")
            return report,seen
        def done(payload,err):
            if not isValid(self) or self._closed or not host.r1_home.window_active(epoch):
                return
            if born!=stamp(s):
                self.readout.setPlainText("工程或保存状态已变化；未显示旧报表。")
            elif err:
                self.readout.setPlainText("待核："+str(err))
            else:
                report,seen=payload
                try:
                    current=seen==observed()
                except OSError:
                    current=False
                if not current:
                    self.readout.setPlainText("正式工程在核对后已变化，保存状态待核；请重开。")
                    return
                self.readout.setPlainText(impact_text(report)+"\n\n更正前\n"+
                    json.dumps(report["before"],ensure_ascii=False,indent=2)+"\n\n更正后\n"+
                    json.dumps(report["after"],ensure_ascii=False,indent=2))
        host._submit(work,done)

    def _close(self,*_):
        self._closed=True


def open_correction_scope(host,record_id,parent=None):
    if host.busy:
        return None
    if host.space=="lab" and host.lab._dirty:
        host.status("请先在实验页登记或撤销未登记输入。打开更正预览不会替你登记该表。",True)
        return None
    owner=parent or host
    s=host.service
    born=stamp(s)
    try:
        with s._lock:
            record=s.lab.get("record",record_id)
            actual=s.condition_evidence(record_id)
            datasets=[d for d in s.datasets if d.get("experiment_id")==record_id and
                      s.project["lab52"]["dataset_links"].get(d["id"],{}).get("acquisition_id")]
            identity=s.is_execution_review(record_id)
            events={"条件 · "+e["id"]:("conditions",e["id"]) for e in s.condition_corrections(record_id)}
            if identity:
                events.update({"采集 · "+e["id"]:("identity",e["id"]) for e in s.identity_rebind_history(record_id)})
        actions={}
        if identity and datasets:
            actions["确切曲线的采集关联"]="identity"
        if actual is not None:
            actions["已确认的实际条件与方法"]="conditions"
        if events:
            actions["查看已登记更正的影响"]="history"
        if not actions:
            host.status("此执行尚无可预览的已确认条件或已绑定后续采集。未改工程。",True)
            return None
        selection=_pick(owner,"更正与影响","执行："+record["name"]+" · "+record_id+
                        "\n变更仅以已知依据为准，不替换原参照、不重写原始文件。"
                        "\n采集关联更正限有明确后续执行身份且已绑定的曲线；源映射在这里不修改。",actions)
        if selection is None or born!=stamp(s):
            return None
        if selection=="history":
            picked=_pick(owner,"选择确切更正","仅查看登记，不重算。",events)
            if picked and born==stamp(s):
                ImpactHistory(host,*picked,owner).exec()
            return None
        if selection=="conditions":
            d=ImpactConditions(host,record_id,owner)
        else:
            labels={(d.get("name") or "实验曲线")+" · "+d["id"]:d["id"] for d in datasets}
            did=_pick(owner,"选择确切曲线","只改一个明确选中的已绑定曲线。",labels)
            if did is None or born!=stamp(s):
                return None
            d=ImpactIdentity(host,record_id,did,owner)
        d.exec()
        if d.outcome:
            host.changed("更正已登记到本次会话，Ctrl+S 正式保存。旧结果保留；请依据实际影响选择复核或重算。")
        return d.outcome
    except _BAD as exc:
        host.status("更正入口待核："+str(exc),True)
        return None


class R3Explorer(R2Explorer):
    def __init__(self,host):
        super().__init__(host)
        self.setWindowTitle("6.0 · 研究问题、来源与更正影响")
        bar=QHBoxLayout()
        self.correction=_button("更正与影响（本次 C）…","r3_correction",self._correct)
        self.reanalysis=_button("本次 C 执行与重算…","r3_reanalysis",self._execution)
        self.recompare=_button("原问题 · 重新比较／复核…","r3_recompare",self._review_route)
        for button in (self.correction,self.reanalysis,self.recompare):
            bar.addWidget(button)
        self.layout().insertLayout(self.layout().count()-1,bar)
        self._sync()

    def _fresh_question(self):
        v=self.shown
        if (v is None or self._running or self._detail_running or self._trace_running
                or not self._check_stamp() or not self.reader.delivery_current(v) or self.host.busy
                or self.pick.currentData()!=v.plan_id):
            return None
        return v

    def _sync(self):
        super()._sync()
        if hasattr(self,"recompare"):
            v=self.shown
            ok=bool(v and not self._closed and self.pick.currentData()==v.plan_id
                    and not self._running and not self._detail_running and not self._trace_running
                    and not self.host.busy)
            self.recompare.setEnabled(ok)
            self.correction.setEnabled(bool(ok and v.execution_id))
            self.reanalysis.setEnabled(bool(ok and v.execution_id))

    def _route(self,call):
        born=stamp(self.host.service)
        epoch=self._host_epoch
        host=self.host
        self.reject()
        def enter():
            if host.r1_home.window_active(epoch) and stamp(host.service)==born and not host.busy:
                call()
        QTimer.singleShot(0,enter)

    def _correct(self,*_):
        v=self._fresh_question()
        if v and v.execution_id and open_correction_scope(self.host,v.execution_id,self):
            # Old evidence stays in its immutable history. Reopen exactly the same question.
            self._route(lambda h=self.host,pid=v.plan_id:h.open_marked_question(pid))

    def _execution(self,*_):
        v=self._fresh_question()
        if v and v.execution_id:
            self._route(lambda h=self.host,eid=v.execution_id:h.open_execution_review(eid))

    def _review_route(self,*_):
        v=self._fresh_question()
        if v:
            # The established Question520/ScopedCompare route holds original A fixed
            # and makes the user explicitly pick current C and the saved result to judge.
            self._route(lambda h=self.host,pid=v.plan_id:h.open_followup_review(pid))


def make_window_r3(state_dir,prompt_recovery=True):
    win=make_window_r1(state_dir,prompt_recovery=prompt_recovery,explorer_type=R3Explorer)
    win.version=VERSION
    win.badge.setText(VERSION)
    win._set_name()
    def selected():
        if win.lab.kind=="record" and win.lab.oid:
            open_correction_scope(win,win.lab.oid)
        else:
            win.status("先在实验管理明确打开一条已登记的实验记录。",True)
    sidebar=win.lab.find.parentWidget().layout()
    action=_button("更正与影响（实验）…","r3_lab_correction",selected)
    sidebar.insertWidget(sidebar.indexOf(win.lab.find),action)
    return win
