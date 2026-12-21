"""R4 ordinary plans: one optional controller, no new workstation or window subtype."""
from dataclasses import dataclass, replace

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
    QVBoxLayout, QWidget)
from shiboken6 import isValid

from .r1_reader import _stat_hint
from .r4_plans import OrdinaryPlans

_ERROR = (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError)
_STATE = {"actual":"实测已确认", "as_planned":"明确确认按计划执行",
          "partial":"部分已确认，其余待核", "unconfirmed":"未确认", "review":"确认依据需复核"}
_RETRY = {"失败","已暂停","已暂缓","暂缓","延期"}


def button(parent, name, text, action):
    b = QPushButton(text, parent)
    b.setObjectName(name)
    b.setAutoDefault(False)
    b.clicked.connect(action)
    return b


def ask(parent, title, text):
    return QMessageBox.question(parent,title,text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes


class NewPlan(QDialog):
    def __init__(self, desk):
        super().__init__(desk)
        self.desk = desk
        self.setObjectName("r4_new_plan_form")
        self.setWindowTitle("登记普通计划")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        form = QFormLayout(self)
        self.inputs = {}
        for key, label in (("name","计划名称"), ("purpose","研究目的"),
                ("hypothesis","拟检验的假设"), ("conditions","计划条件（非实际）"),
                ("method","计划方法（非实际）")):
            field = QLineEdit(self)
            field.setObjectName("r4_new_" + key)
            form.addRow(label,field)
            self.inputs[key] = field
        self.notice = QLabel("先建计划，无需曲线或比较。登记后 Ctrl+S 保存正式工程。", self)
        self.notice.setWordWrap(True)
        form.addRow(self.notice)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.submit)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def submit(self):
        d = self.desk
        if not d.current():
            self.notice.setText("工程已变化；未登记。")
            return
        try:
            pid = d.api.create_plan(d.project_id,
                **{key:field.text() for key,field in self.inputs.items()})
        except _ERROR as exc:
            self.notice.setText(str(exc))
            return
        self.accept()
        d.controller.win.changed("普通计划已登记；Ctrl+S 保存正式工程。")
        d.reload(pid)
        d.read_position()


class PlanDesk(QDialog):
    def __init__(self, controller, exact_id=None):
        super().__init__(controller.win)
        self.controller = controller
        self.api = controller.api
        service = controller.win.service
        self.project = service.project
        self.project_id = self.project["id"]
        self.path = service.path
        self.starter_id = exact_id
        self.view = None
        self.position = None
        self.sequence = 0
        self.closed = False
        self.setObjectName("r4_plan_desk")
        self.setWindowTitle("普通计划与实验续做")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.resize(810, 460)
        box = QVBoxLayout(self)
        nav = QHBoxLayout()
        self.pick = QComboBox(self)
        self.pick.setObjectName("r4_plan_picker")
        self.pick.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.pick.setMinimumContentsLength(22)
        self.pick.setAccessibleName("按确切 ID 选择普通计划")
        self.pick.currentIndexChanged.connect(self.paint_view)
        nav.addWidget(self.pick,1)
        nav.addWidget(button(self,"r4_create_plan","登记普通计划",self.new_plan))
        nav.addWidget(button(self,"r4_project_question","项目与研究问题",
            lambda: self.go("project",self.project_id)))
        nav.addWidget(button(self,"r4_refresh_plans","刷新",self.refresh))
        box.addLayout(nav)
        self.notice = QLabel(self)
        self.notice.setObjectName("r4_plan_message")
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        box.addWidget(self.notice)
        self.details = QPlainTextEdit(self)
        self.details.setReadOnly(True)
        self.details.setObjectName("r4_plan_details")
        self.details.setAccessibleName("计划、执行及实际确认依据")
        box.addWidget(self.details,1)
        ebar = QHBoxLayout()
        self.execution = QComboBox(self)
        self.execution.setObjectName("r4_execution_picker")
        self.execution.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.execution.setAccessibleName("明确选择执行记录")
        self.execution.currentIndexChanged.connect(self.sync)
        ebar.addWidget(self.execution,1)
        self.open_exec = button(self,"r4_open_execution","打开执行记录",self.open_record)
        self.retry = button(self,"r4_retry_execution","关联原记录补做",self.restart)
        ebar.addWidget(self.open_exec); ebar.addWidget(self.retry)
        box.addLayout(ebar)
        tbar = QHBoxLayout()
        self.todo = QComboBox(self)
        self.todo.setObjectName("r4_todo_picker")
        self.todo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.todo.setAccessibleName("明确选择科研待办")
        self.todo.currentIndexChanged.connect(self.sync)
        tbar.addWidget(self.todo,1)
        self.open_todo = button(self,"r4_open_todo","打开该待办",self.follow)
        tbar.addWidget(self.open_todo)
        self.check_file = button(self,"r4_check_one_source","核对该原始文件",self.source)
        tbar.addWidget(self.check_file)
        box.addLayout(tbar)
        bar = QHBoxLayout()
        self.open_plan = button(self,"r4_open_plan","在实验室编辑计划",self.edit)
        self.start = button(self,"r4_first_execution","开始首个实验",lambda: self.run(None))
        self.pin = button(self,"r4_pin_plan","下次继续此计划",self.pin_current)
        self.unpin = button(self,"r4_unpin_plan","清除普通计划标记",self.clear)
        for b in (self.open_plan,self.start,self.pin,self.unpin):
            bar.addWidget(b)
        bar.addStretch()
        bar.addWidget(button(self,"r4_close_plan_desk","关闭",self.reject))
        box.addLayout(bar)
        self.finished.connect(self.finish)
        self.reload(exact_id)

    def finish(self,*_):
        self.closed = True
        self.sequence += 1

    def current(self):
        w = self.controller.win
        return (not self.closed and self.controller.visible() and not w.busy
                and w.service.project is self.project and w.service.path == self.path)

    def refresh(self):
        self.reload(self.pick.currentData())
        self.read_position()

    def new_plan(self):
        if self.current():
            self.creation = NewPlan(self)
            self.creation.finished.connect(self.creation.deleteLater)
            self.creation.open()

    def reload(self, exact_id=None):
        if not self.current():
            return
        with QSignalBlocker(self.pick):
            self.pick.clear()
            self.pick.addItem("请选择普通计划（不按同名或最近记录猜测）",None)
            try:
                for p in self.api.list_plans(self.project_id):
                    self.pick.addItem(f"{p.name} · {p.status or '待核'} · {p.plan_id}",p.plan_id)
                i = self.pick.findData(exact_id) if exact_id else 0
                self.pick.setCurrentIndex(max(0,i))
                if exact_id and i < 0:
                    self.notice.setText("没有打开原计划；确切身份已变化。")
                elif self.pick.count() == 1:
                    self.notice.setText("本工程没有普通计划；现在可在无曲线时先登记计划。")
            except _ERROR as exc:
                self.notice.setText("计划无法核对："+str(exc))
        self.paint_view()

    def paint_view(self,*_):
        if not self.current():
            return
        self.view = None
        with QSignalBlocker(self.execution), QSignalBlocker(self.todo):
            self.execution.clear(); self.todo.clear()
            self.execution.addItem("选择一条执行，不自动选择",None)
            self.todo.addItem("选择一条待办",None)
            pid = self.pick.currentData()
            if not pid:
                self.details.clear()
            else:
                try:
                    v = self.api.read_plan(self.project_id,pid)
                    if not self.api.delivery_current(v):
                        raise ValueError("工程状态已经变化；请刷新。")
                    self.view = v
                    self.details.setPlainText(self.render(v))
                    for r in v.executions:
                        self.execution.addItem(f"{r.status or '待核'} · {r.name} · {r.execution_id}",r.execution_id)
                    for t in v.todos:
                        self.todo.addItem(f"{t.text} · …{t.object_id[-8:]}",(t.kind,t.object_id))
                except _ERROR as exc:
                    self.details.setPlainText(str(exc))
        self.sync()

    @staticmethod
    def render(v):
        p = v.summary
        rows = [p.name+" ｜ "+(p.status or "待核"), "计划 ID："+p.plan_id,
            "研究问题："+(v.project_question or "未登记"),
            "目的："+(p.purpose or v.project_purpose or "未登记"),
            "假设："+(p.hypothesis or "未登记"),
            "计划条件（非实际）："+(v.planned_conditions or "未登记"),
            "计划方法（非实际）："+(v.planned_method or "未登记"),""]
        if not v.executions:
            rows.append("尚未创建实验；查看计划、标记位置和退出都不会新建实验。")
        for r in v.executions:
            rows.extend([f"{r.status or '待核'} ｜ {r.name}  ({r.execution_id})",
                "启动时的计划条件："+(r.planned_conditions or "未登记"),
                "实际确认："+_STATE.get(r.actual_state,"尚无完整确认"),
                "已核对的实际条件："+(r.actual_conditions or "未确认"),
                "偏离原因："+(r.reason or "未填写"),
                "异常："+(r.anomalies or "未填写"),
                "下一步："+(r.next_step or "未填写"),
                f"采集 {len(r.acquisition_ids)} 项，数据集 {len(r.dataset_ids)} 项，附件 {len(r.attachment_ids)} 项",
                *([f"本次补做关联：{r.followup_of}"] if r.followup_of else []),""])
        return "\n".join(rows)

    def sync(self,*_):
        if not self.current():
            return
        v = self.view
        valid = bool(v and self.api.delivery_current(v))
        self.open_plan.setEnabled(valid)
        self.start.setEnabled(valid and v.can_start)
        eid = self.execution.currentData()
        self.open_exec.setEnabled(valid and bool(eid))
        retry = bool(valid and any(r.execution_id == eid and r.status in _RETRY
                                   for r in v.executions))
        self.retry.setEnabled(retry and v.summary.status == "已计划")
        self.open_todo.setEnabled(valid and bool(self.todo.currentData()))
        self.check_file.setEnabled(valid and bool(self.file_selection()))
        pos = self.position
        pos_valid = bool(pos and self.api.delivery_current(pos))
        self.pin.setEnabled(valid and pos_valid and pos.state in ("ready","none"))
        self.unpin.setEnabled(pos_valid and pos.state == "ready")

    def read_position(self):
        self._position_job(self.api.position)

    def _position_job(self, call):
        if not self.current():
            return
        self.sequence += 1
        serial = self.sequence
        self.position = None
        self.sync()
        self.notice.setText("核对本机普通计划位置中…")
        def done(res, exc):
            if not isValid(self) or not self.current() or self.sequence != serial:
                return
            if exc or not self.api.delivery_current(res):
                self.notice.setText(str(exc) if exc else "工程或位置已改变；请刷新。")
                return
            self.position = res
            self.notice.setText(res.reason + (f" 位置：…{res.plan_id[-10:]}" if res.plan_id else ""))
            self.sync()
        self.controller.win._submit(call,done)

    def pin_current(self):
        view,pos = self.view,self.position
        if self.current() and view and pos and self.api.delivery_current(view):
            pid = view.summary.plan_id
            if pos.plan_id and pos.plan_id != pid and not ask(self,"更换普通计划位置",
                f"用该计划替换本机位置？\nID：{pid}\n不影响比较问题的位置。"):
                return
            self._position_job(lambda: self.api.pin(pid,pos))

    def clear(self):
        pos = self.position
        if self.current() and pos and pos.state == "ready":
            self._position_job(lambda: self.api.clear(pos))

    def go(self, kind, oid):
        if self.current() and self.controller.can_leave():
            self.accept()
            return self.controller.open_lab(kind,oid)
        return False

    def edit(self):
        if self.view and self.api.delivery_current(self.view):
            self.go("plan",self.view.summary.plan_id)

    def open_record(self):
        oid = self.execution.currentData()
        if self.view and self.api.delivery_current(self.view) and any(
                r.execution_id == oid for r in self.view.executions):
            self.go("record",oid)

    def follow(self):
        info = self.todo.currentData()
        if not info or not self.view or not self.api.delivery_current(self.view):
            return
        if not any((t.kind,t.object_id)==tuple(info) for t in self.view.todos):
            return
        self.go(*info)

    def file_selection(self):
        info = self.todo.currentData()
        if not self.view or not info or info[0] != "dataset":
            return None
        owners = [r.execution_id for r in self.view.executions if info[1] in r.dataset_ids]
        if len(owners) != 1:
            return None
        return owners[0],info[1]

    def source(self):
        v,pick = self.view,self.file_selection()
        if not self.current() or not v or not pick or not self.api.delivery_current(v):
            return
        self.check_file.setEnabled(False)
        self.notice.setText("仅核对选中的一条外部文件引用，不扫描其他文件。")
        def done(res,exc):
            if (not isValid(self) or not self.current() or self.view is not v
                    or self.file_selection()!=pick or not self.api.delivery_current(v)):
                return
            self.sync()
            if exc:
                self.notice.setText(str(exc))
                return
            text = {"ok":"已核对外部文件摘要",
                    "missing":"外部原始文件不存在",
                    "changed":"外部原始文件摘要已变化",
                    "unavailable":"外部文件当前无法读取",
                    "unknown":"缺少可核对的外部位置或摘要"}.get(res.external_state,"外部文件状态待核")
            archive = "项目内已登记归档（未逐字节核对）" if res.archive_state=="recorded" else "项目内未登记归档"
            self.notice.setText(f"{text}；{archive}。")
        self.controller.win._submit(lambda: self.api.inspect_source(v,*pick),done)

    def restart(self):
        self.run(self.execution.currentData())

    def run(self,retry):
        view = self.view
        if not self.current() or not view or not self.api.delivery_current(view):
            return
        result = self.controller.create_execution(view,retry,parent=self)
        if result:
            self.go("record",result)


@dataclass(frozen=True)
class _LabReturn:
    project: object
    path: object
    origin: tuple | None
    file_hint: tuple | None
    initial_save_allowed: bool
    plan_id: str
    created_utc: str


class OrdinaryController(QObject):
    def __init__(self,win):
        super().__init__(win)
        self.win = win
        self.api = OrdinaryPlans(win.service)
        self.seq = 0
        self.desk = None
        self.lab_plan = None
        self.home_row = QWidget(win.home)
        self.home_row.setObjectName("r4_ordinary_home")
        row = QHBoxLayout(self.home_row);row.setContentsMargins(0,0,0,0)
        row.addWidget(button(self.home_row,"r4_home_plans","普通计划与实验",self.open_desk))
        self.resume = button(self.home_row,"r4_home_resume","继续标记的普通计划",self.resume_plan)
        self.resume.setToolTip("仅检查本机正式工程的普通计划位置；比较问题书签使用原按钮。")
        row.addWidget(self.resume);row.addStretch()
        win.home.layout().insertWidget(2,self.home_row)
        self.return_button = button(win.lab,"r4_lab_return","返回普通计划",self.return_to_desk)
        self.return_button.setVisible(False)
        win.lab.right.insertWidget(2,self.return_button)
        self.original_start = win.lab.start_plan
        win.lab.start.clicked.disconnect()
        win.lab.start.clicked.connect(self.lab_start)
        win.installEventFilter(self)
        win.topbar.installEventFilter(self)

    def visible(self):
        return isValid(self.win) and self.win.isVisible()

    def eventFilter(self,watched,event):
        if watched is self.win and event.type()==QEvent.Type.Hide:
            self.seq += 1
            if self.desk and isValid(self.desk) and not self.desk.closed:
                self.desk.reject()
            self.resume.setEnabled(True)
            self.forget_lab_return()
        elif (watched is self.win.topbar and event.type()==QEvent.Type.EnabledChange
              and watched.isEnabled() and not self.win.busy):
            # The app reenables this only after the file job applied or failed.
            # Observe the first real path now, not at some later Return click:
            # a second Save As could otherwise be mistaken for the first save.
            self.observe_lab_return(file_job_finished=True)
        return False

    def can_leave(self):
        w = self.win
        return self.visible() and not w.busy and w._lab_flush()

    def open_desk(self,checked=False,*,exact_id=None):
        if not self.can_leave():
            return False
        if self.desk and isValid(self.desk) and not self.desk.closed:
            if exact_id:
                self.desk.reload(exact_id)
            self.desk.raise_()
            return True
        d = self.desk = PlanDesk(self,exact_id)
        d.finished.connect(d.deleteLater)
        d.open()
        d.read_position()
        return True

    def resume_plan(self):
        if not self.can_leave():
            return
        win = self.win;service = win.service;project,path = service.project,service.path
        self.seq += 1
        seq = self.seq
        self.resume.setEnabled(False)
        win.status("核对正式保存的普通计划位置…")
        def done(pos,exc):
            if not self.visible() or self.seq != seq:
                return
            self.resume.setEnabled(True)
            if exc or service.project is not project or service.path != path or not self.api.delivery_current(pos):
                win.status(str(exc) if exc else "工程或普通计划位置已变化，未打开。",True)
                return
            if pos.state != "ready":
                win.status(pos.reason,True)
                return
            self.open_desk(exact_id=pos.plan_id)
        win._submit(self.api.position,done)

    def open_lab(self,kind,oid):
        w = self.win
        if not self.can_leave():
            return False
        view = self.desk.view if self.desk and isValid(self.desk) else None
        # Preserve both sides of the identity on a round trip. Never infer by name.
        if view:
            self.remember_lab_return(view.summary)
        else:
            self.forget_lab_return()
        w.lab.open_object(kind,oid)
        opened = ((w.lab.kind,w.lab.oid)==(kind,oid) if kind!="dataset" else w.space=="data"
                  and any(d.get("id")==oid for d in w.data.filtered))
        self.return_button.setVisible(bool(self.lab_plan and w.space=="lab" and opened))
        return opened

    def remember_lab_return(self, summary):
        s = self.win.service
        origin = s.project._origin
        try:
            hint = _stat_hint(s.path) if s.path else None
        except OSError:
            self.forget_lab_return()
            return
        first = (s.path is None and origin is None and not getattr(s,"_recovered",None)
                 and not getattr(s,"_draft_source",None))
        self.lab_plan = _LabReturn(s.project,s.path,origin,hint,first,
                                   summary.plan_id,summary.created_utc)

    def forget_lab_return(self):
        self.lab_plan = None
        self.return_button.hide()

    def observe_lab_return(self, *, file_job_finished=False):
        ticket = self.lab_plan
        if ticket is None:
            return False
        s = self.win.service
        origin = s.project._origin
        plan = s.project["lab52"]["plans"].get(ticket.plan_id, {})
        if (s.project is not ticket.project or plan.get("created_utc") != ticket.created_utc):
            self.forget_lab_return()
            return False
        try:
            hint = _stat_hint(s.path) if s.path else None
            real_file = bool(s.path and origin and origin[0] == s.path and hint)
            if s.path != ticket.path:
                if not (file_job_finished and ticket.initial_save_allowed and
                        ticket.path is None and real_file):
                    self.forget_lab_return()
                    return False
                # This is a volatile route only; there is no write to either
                # the autosave or either kind of persistent bookmark.
                self.lab_plan = replace(ticket,path=s.path,origin=origin,file_hint=hint,
                                        initial_save_allowed=False)
            elif origin != ticket.origin:
                if not (file_job_finished and real_file):
                    self.forget_lab_return()
                    return False
                self.lab_plan = replace(ticket,origin=origin,file_hint=hint,
                                        initial_save_allowed=False)
            elif hint != ticket.file_hint or (s.path and not real_file):
                self.forget_lab_return()
                return False
        except OSError:
            self.forget_lab_return()
            return False
        return True

    def return_to_desk(self):
        w = self.win
        if w.busy:
            return False
        if (not self.observe_lab_return() or
                self.api.classify_plan(w.service.project["id"],self.lab_plan.plan_id)!="ordinary"):
            self.forget_lab_return()
            w.status("原普通计划或正式工程已改变。请重新选择。",True)
            return False
        return self.open_desk(exact_id=self.lab_plan.plan_id)

    def create_execution(self,view,retry=None,*,parent=None):
        w = self.win
        if not self.can_leave() or not self.api.delivery_current(view):
            return None
        p = view.summary
        title = "关联补做" if retry else "开始实验"
        detail = f"针对计划「{p.name}」创建独立执行？\n计划 ID：{p.plan_id}"
        if retry:
            detail += f"\n保留原执行，并明确关联：{retry}"
        detail += "\n计划条件仅保留参考，实际条件等待登记和确认。"
        if not ask(parent or w,title,detail):
            return None
        if not self.can_leave():
            return None
        try:
            eid = self.api.start(view,confirmed=True,retry_of=retry)
        except _ERROR as exc:
            w.status(str(exc),True)
            if parent is not None and isinstance(parent,PlanDesk):
                parent.notice.setText(str(exc))
            return None
        w.changed("已登记独立执行，实际条件保留未确认。Ctrl+S 保存正式工程。")
        return eid

    def lab_start(self,*_):
        w = self.win; lab = w.lab
        if not self.visible() or w.busy or lab.kind != "plan":
            return
        pid = w.service.project["id"]
        prior = self.api.classify_plan(pid,lab.oid) if lab.oid else None
        if prior == "followup":
            self.original_start()
            return
        if prior == "unknown":
            w.status("计划身份或后续谱系未核清，未启动实验。",True)
            return
        if not lab.save_form():
            return
        plan_id = lab.oid
        if self.api.classify_plan(pid,plan_id)!="ordinary":
            w.status("计划身份未核清，未启动实验。",True)
            return
        try:
            view = self.api.read_plan(pid,plan_id)
            if not view.can_start:
                self.open_desk(exact_id=plan_id)
                return
            eid = self.create_execution(view)
            if eid:
                lab.open_object("record",eid)
                if (lab.kind,lab.oid)==("record",eid):
                    self.remember_lab_return(view.summary)
                    self.return_button.setVisible(bool(self.lab_plan))
        except _ERROR as exc:
            w.status(str(exc),True)


def install_r4(win):
    """Own only R4 controls. Existing R1–R3 Compare and navigation routes remain."""
    existing = getattr(win,"r4_ordinary",None)
    if existing is not None:
        return existing
    win.r4_ordinary = OrdinaryController(win)
    return win.r4_ordinary


