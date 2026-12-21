"""Next-day navigation is a local preference, not a project event or an edit."""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from . import resume520
from .profile5_20 import SUFFIX, VERSION, settings_dir
from .resume_view520 import ERRORS, Question520, stage_text, stamp
from .service5_20 import Workstation520
from .shell5_19 import MainWindow519
from .theme import action, ElideLabel


class Home520(MainWindow519.spaces["home"][2]):
    def __init__(self,host):
        super().__init__(host)
        self.position=QWidget();self.position.setObjectName("p520_home_position")
        self.position.setStyleSheet("QWidget#p520_home_position {background:#eff6f6;border:1px solid #cde0df;border-radius:5px;}")
        box=QVBoxLayout(self.position);box.setContentsMargins(8,3,8,3);box.setSpacing(1)
        self.bar=QHBoxLayout();self.bar.setSpacing(4)
        self.caption=ElideLabel("下次继续 · 本机位置","section");self.caption.setObjectName("p520_home_title")
        self.open_pin=action("p520_home_resume","回到原问题",self.return_to_pin,"folder","primary")
        self.clear_pin=action("p520_home_clear","清除",self.clear_position)
        self.clear_pin.setToolTip("仅清除此工程在本机的位置，不改工程。")
        self.bar.addWidget(self.caption,1);self.bar.addWidget(self.open_pin);self.bar.addWidget(self.clear_pin)
        box.addLayout(self.bar)
        self.summary=ElideLabel("","muted");self.summary.setObjectName("p520_home_question");box.addWidget(self.summary)
        self.progress=ElideLabel("","tiny");self.progress.setObjectName("p520_home_progress");box.addWidget(self.progress)
        self.layout().insertWidget(1,self.position)
        self._position=None;self._position_token=0
        self._defer=QTimer(self);self._defer.setSingleShot(True)
        self._defer.timeout.connect(self._load_position)
        self._clear_widgets("未指定本机续做位置。")

    def _clear_widgets(self,notice):
        self.caption.setText("下次继续 · 本机位置")
        self.summary.setText(notice);self.summary.setToolTip(notice)
        self.progress.hide();self.open_pin.setEnabled(False);self.clear_pin.setEnabled(False)

    def refresh(self):
        super().refresh()
        self.resume.setText("打开最近工作" if self.target else "设计首个计划")
        if hasattr(self,"_defer"):self.reload_position()

    def reload_position(self):
        self._position_token+=1;self._position=None
        self._clear_widgets("正在定位本工程的本机标记…")
        self._defer.start(0)

    def _load_position(self):
        # This reads the exact live evidence. Never perform it in paint events,
        # nor accept a result from a different file, epoch or more recent pin.
        host=self.host; request=self._position_token; born=stamp(host.service)
        def done(res,exc):
            if request!=self._position_token or born!=stamp(host.service):return
            if exc:
                self._clear_widgets("本机位置未能核对："+str(exc));return
            self._position=res
            if res["state"]!="ready":
                self._clear_widgets(res["reason"])
                self.clear_pin.setEnabled(res["state"]=="stale" and "marker_revision" in res)
                return
            ctx=res["context"];self.caption.setText("下次继续："+ctx["name"]+" · …"+res["plan_id"][-10:])
            self.caption.setToolTip("计划："+ctx["name"]+"\n"+res["plan_id"])
            self.summary.setText("原问题："+(ctx.get("question") or "未登记"));self.summary.setToolTip(ctx.get("question") or "")
            xp=ctx.get("experiment_id")
            msg=("执行 …"+xp[-10:]+"  |  " if xp else "")+stage_text(ctx)+"  ·  "+ctx["reason"]
            self.progress.setText(msg);self.progress.setToolTip(("执行："+str(xp)+"\n" if xp else "")+msg)
            self.progress.show();self.clear_pin.setEnabled(True);self.open_pin.setEnabled(True)
        host._submit(lambda:resume520.resolve(host.service),done)

    def return_to_pin(self):
        selected=self._position
        self.open_pin.setEnabled(False)
        if not selected or selected["state"]!="ready" or self.host.busy:return
        # No human choice/authorization is restored, and no scientific write occurs.
        now=resume520.resolve(self.host.service)
        if now.get("state")!="ready" or now.get("plan_id")!=selected["plan_id"]:
            self.reload_position();self.host.status(now["reason"],True);return
        destination = getattr(self.host, "open_marked_question", self.host.open_followup_review)
        if now.get("marker_revision") != selected.get("marker_revision"):
            self.reload_position();self.host.status("本机标记已变化。请核对刷新后的问题再继续。",True);return
        destination(now["plan_id"]);self.reload_position()

    def clear_position(self):
        try:
            shown=self._position or {}
            if "marker_revision" not in shown:return
            resume520.clear(self.host.service, expected=shown["marker_revision"]);self.reload_position()
            self.host.status("已清除本机续做位置；工程和科研历史未改。")
        except ERRORS as exc:self.host.status(str(exc),True)


class Lab520(MainWindow519.spaces["lab"][2]):
    def __init__(self,host):
        super().__init__(host)
        self.pin520=action("p520_lab_pin","下次从此计划继续",self.pin_plan,"folder")
        parent_layout=self.origin55.parentWidget().layout()
        parent_layout.insertWidget(parent_layout.indexOf(self.origin55)+1,self.pin520)
        self.update_evidence_status()

    def update_evidence_status(self):
        super().update_evidence_status()
        if hasattr(self,"pin520"):
            self.pin520.setVisible(self.kind=="plan" and not self.origin55.isHidden())
            self._pin_revision=getattr(self.host.service,"_resume_observed",None)

    def pin_plan(self):
        if self.kind!="plan" or not self.oid:return
        if self._dirty:
            self.host.status("先核对并保存未提交的计划编辑，再设置本机位置。",True);return
        try:
            resume520.pin(self.host.service,self.oid,expected=self._pin_revision)
            self._pin_revision=self.host.service._resume_observed
            self.host.home.reload_position()
            self.host.status("下次将回到这个确切 C 计划；未改工程或历史。")
        except ERRORS as exc:self.host.status(str(exc),True)


class MainWindow520(MainWindow519):
    version=VERSION
    project_suffix=SUFFIX
    project_filter="科研工作站 5.17–5.20 工程 (*.ecl5_17)"
    workstation_type=Workstation520
    spaces={**MainWindow519.spaces,"home":("主页","科研主页",Home520),"lab":("实验","实验管理",Lab520)}

    def __init__(self,state_dir=None,prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(),prompt_recovery=prompt_recovery)
        # Fold the existing picker into one compact toolbar, not one more full-width row.
        self.home.layout().removeWidget(self.followup_review_button)
        self.followup_review_button.setText("C 结果复核…")
        self.followup_review_button.setSizePolicy(QSizePolicy.Policy.Maximum,QSizePolicy.Policy.Preferred)
        self.followup_review_button.setToolTip("选择准确计划：查看问题、核对比较，或重新指定本机续做位置。")
        self.home.bar.insertWidget(1,self.followup_review_button)
        self.home.reload_position()

    def changed(self,message=""):
        return super().changed(str(message).replace(".ecl5_15",self.project_suffix))

    def open_followup_review(self,plan_id,parent=None):
        if self.busy or not plan_id:return False
        try:
            dialog=Question520(self,plan_id,parent)
            dialog.exec()
            if dialog.outcome:
                self.changed("本次登记仍待保存。关闭窗口后 Ctrl+S 保存 "+self.project_suffix+"；复核不会自动结束原待办。")
            if dialog.route:
                kind,oid=dialog.route
                if kind=="handoff":return self.open_execution_review(oid)
                if kind=="plan":self.lab.open_object("plan",oid)
                if kind=="data":
                    self.data.set_experiment(oid)
                    self.navigate("data")
                    self.status("仅筛选本次执行的数据。计算曲线须在分析工作区自己勾选。")
            if self.space=="home":self.home.reload_position()
            return True
        except ERRORS as exc:
            self.status("不能打开指定原问题："+str(exc),True);return False
