"""Qt workstation shell: local-only, separate from the 0.4.7 launcher and settings."""
from __future__ import annotations

import os
import traceback
from pathlib import Path
from concurrent.futures import CancelledError
from threading import Event

from PySide6.QtCore import (
    QByteArray, QObject, QRunnable, QSettings, QSize, QThreadPool, QTimer, Qt, Signal,
)
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,QComboBox,QDialog,QFileDialog,QMainWindow,QMessageBox,QProgressBar,QScrollArea,
    QSizePolicy,QStackedWidget,QToolButton,QWidget,
)

from . import VERSION, workstation_state_dir
from .theme import STYLE,ElideLabel,action,label,row,symbol,vertical
from .dialogs import AssociateDialog,ExperimentDialog,ImportDialog,ProjectDialog
from .service import Workstation
from . import drafts
from .analysis_page import AnalysisPage, prepare_display_traces
from .workspace_pages import HomePage,LabPage,DataPage,StudioPage,WorkflowPage

SPACES={
    "home":("主页","科研主页",HomePage),
    "lab":("实验","实验管理",LabPage),
    "data":("数据","数据中心",DataPage),
    "analysis":("分析","分析工作区",AnalysisPage),
    "studio":("绘图","科学绘图",StudioPage),
    "workflow":("流程","工作流",WorkflowPage),
}
PROJECT_FILTER="科研工作站预览工程 (*.ecl51)"


def _recent_paths(settings):
    items=settings.value("recent",[])
    if isinstance(items,str):
        items=[items]
    if not isinstance(items,(tuple,list)):
        return []
    return [str(x) for x in items if x and not str(x).startswith(("\\\\","//"))][:7]


def _remember_recent(state_dir,path):
    """Only after success, inside the file worker, never on the GUI thread.

    QSettings sync can take hundreds of ms on external storage. Use the
    worker's own instance and skip unchanged MRUs; layout stays GUI-owned.
    Preferences must not change a completed scientific save into a failure.
    """
    try:
        prefs=QSettings(str(state_dir/"layout.ini"),QSettings.Format.IniFormat)
        p=str(path)
        recent=_recent_paths(prefs)
        updated=([p]+[x for x in recent if x!=p])[:7]
        if updated!=recent:
            prefs.setValue("recent",updated)
            prefs.sync()
    except (OSError,RuntimeError,TypeError,ValueError):
        return


class _Relay(QObject):
    result=Signal(object,object)


class _Job(QRunnable):
    def __init__(self,fn,relay):
        super().__init__()
        self.fn=fn
        self.relay=relay

    def run(self):
        try:
            output=self.fn()
        except Exception as exc:
            self.relay.result.emit(None,exc)
        else:
            self.relay.result.emit(output,None)


class _ForegroundJob:
    def __init__(self):
        self.cancel=Event()
        self.progress=(0,0)

    def report(self,done,total):
        self.progress=(done,total)


class MainWindow(QMainWindow):
    """Active workspace + one editable project. Scientific state is owned by Workstation."""

    spaces=SPACES
    version=VERSION
    project_filter=PROJECT_FILTER
    project_suffix=".ecl51"
    workstation_type=Workstation

    def __init__(self,state_dir=None,prompt_recovery=True):
        super().__init__()
        self.state_dir=Path(state_dir) if state_dir else workstation_state_dir()
        self.state_dir.mkdir(parents=True,exist_ok=True)
        self.settings=QSettings(str(self.state_dir/"layout.ini"),QSettings.Format.IniFormat)
        self.service=self.workstation_type(state_dir=self.state_dir)
        self._jobs=set()
        self._pool=QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self.busy=False
        self.autosaving=False
        self._active_job=None
        self._close_after_task=False
        self._shown_progress=(0,0)
        self._task_timer=QTimer(self)
        self._task_timer.setInterval(100)
        self._task_timer.timeout.connect(self._task_progress)
        self.last_autosave_generation=-1
        self.autosave_timer=QTimer(self)
        self.autosave_timer.setSingleShot(True)
        self.autosave_timer.setInterval(2000)
        self.autosave_timer.timeout.connect(self._autosave)
        self._draft_failure=None
        self._draft_watch=QTimer(self)
        self._draft_watch.setInterval(2500)
        self._draft_watch.timeout.connect(self._check_draft)
        self._draft_watch.start()
        self.current_eid=None
        self.space="home"
        self.setObjectName("workstation")
        self.setMinimumSize(560,310)
        self.setWindowIcon(symbol("wave","#126c79",32))
        self.setStyleSheet(STYLE)
        screen=self.screen().availableGeometry()
        self.resize(min(1470,screen.width()-20),min(900,screen.height()-55))
        self.body=QWidget()
        self.body.setObjectName("body")
        self.setCentralWidget(self.body)
        main=vertical(self.body,0,0)
        self.topbar=self._top()
        main.addWidget(self.topbar)
        self.nav={}
        self.rail=self._rail()
        self.stack=QStackedWidget()
        self.stack.setObjectName("spaces")
        self.stack.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
        mid=row(self.rail,self.stack,gap=0)
        mid.setStretch(1,1)
        main.addLayout(mid,1)
        self.progress=QProgressBar()
        self.progress.setRange(0,0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(4)
        self.progress.hide()
        progress_slot=QWidget()
        progress_slot.setFixedHeight(4)
        vertical(progress_slot,0,0).addWidget(self.progress)
        main.addWidget(progress_slot)
        self.error=label("","error",True)
        self.error.setObjectName("errorBanner")
        self.error.setMaximumHeight(68)
        self.error.hide()
        main.addWidget(self.error)
        self.footer=QWidget()
        self.footer.setObjectName("foot")
        foot=vertical(self.footer,5,0)
        self.counts=label("","tiny")
        self.message=ElideLabel("就绪 · 本地离线","tiny")
        self.message.setObjectName("statusMessage")
        self.autostate=label("","tiny")
        self.cancel_task=action("taskCancel","取消任务",self.request_cancel)
        self.cancel_task.setToolTip("在安全检查点停止计算。尚未提交的结果不会写入工程。")
        policy=self.cancel_task.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.cancel_task.setSizePolicy(policy)
        self.cancel_task.hide()
        self.footer.setMinimumHeight(self.cancel_task.sizeHint().height()+4)
        strip=row(self.counts,self.message,self.cancel_task,self.autostate,gap=14)
        strip.setStretch(1,1)
        foot.addLayout(strip)
        main.addWidget(self.footer)
        self.pages={}
        self.screens={}
        for key,(_,__,cls) in self.spaces.items():
            page=cls(self)
            self.pages[key]=page
            setattr(self,key,page)
            # Analysis keeps its own collapsing splitters. Other pages have a last-resort
            # vertical scroll at 175/200% rather than clipping actions out of reach.
            frame=page
            if key!="analysis":
                frame=QScrollArea()
                frame.setObjectName("spaceScroll"+key.title())
                frame.setWidgetResizable(True)
                frame.setWidget(page)
            self.screens[key]=frame
            self.stack.addWidget(frame)
        self._restore_layout()
        self._adapt_layout()
        self.navigate("home")
        self.shortcuts=[]
        bindings=[("Ctrl+S",self.save_project),("Ctrl+Shift+S",self.save_as),
                  ("Ctrl+O",self.open_project),("Ctrl+N",self.new_project)]
        bindings.extend((f"Alt+{i}",lambda k=k:self.navigate(k)) for i,k in enumerate(self.spaces,1))
        for key,fn in bindings:
            item=QShortcut(QKeySequence(key),self)
            item.activated.connect(fn)
            self.shortcuts.append(item)
        if prompt_recovery:
            QTimer.singleShot(0,self.offer_recovery)

    def _top(self):
        bar=QWidget()
        bar.setObjectName("topbar")
        layout=vertical(bar,9,0)
        mark=label()
        mark.setPixmap(symbol("wave","#ffffff",23).pixmap(QSize(23,23)))
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setFixedSize(32,32)
        mark.setStyleSheet("background:#165f6b; border-radius:7px;")
        self.brand=label("ElectroChem Lab","brand")
        self.crumb=ElideLabel("","section")
        self.crumb.setMinimumWidth(65)
        self.heading=label("","muted")
        self.saved=label("","tag")
        self.badge=label(self.version,"muted")
        self.bNew=action("projectNew","新建",self.new_project,"new")
        self.bOpen=action("projectOpen","打开",self.open_project,"folder")
        self.bSave=action("projectSave","保存",self.save_project,"save","primary")
        self.bAs=action("projectSaveAs","另存为",self.save_as)
        for button,help_text in ((self.bNew,"新建研究项目 (Ctrl+N)"),(self.bOpen,"打开预览工程 (Ctrl+O)"),
                                 (self.bSave,"保存工程 (Ctrl+S)"),(self.bAs,"另存工程 (Ctrl+Shift+S)")):
            button.setToolTip(help_text)
            button.setAccessibleName(help_text)
        self.separator=label(" / ","muted")
        strip=row(mark,self.brand,self.badge,self.separator,self.crumb,self.heading,
                  self.saved,self.bNew,self.bOpen,self.bSave,self.bAs)
        strip.setStretch(4,1)
        layout.addLayout(strip)
        return bar

    def _rail(self):
        rail=QWidget()
        rail.setObjectName("rail")
        rail.setFixedWidth(64)
        layout=vertical(rail,5,5)
        for i,(key,(short,full,_)) in enumerate(self.spaces.items(),1):
            btn=QToolButton()
            btn.setProperty("role","nav")
            btn.setObjectName("nav"+key.title())
            btn.setText(short)
            btn.setAccessibleName(full)
            btn.setToolTip(f'{full} (Alt+{i})')
            btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            btn.setIcon(symbol(key))
            btn.setIconSize(QSize(19,19))
            btn.setCheckable(True)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
            btn.clicked.connect(lambda checked=False,k=key:self.navigate(k))
            layout.addWidget(btn)
            self.nav[key]=btn
        layout.addStretch()
        self.railnote=label("预览版","tiny")
        self.railnote.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.railnote)
        return rail

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,"footer"):
            self._adapt_layout()

    def _adapt_layout(self):
        width,height=self.width(),self.height()
        tight=width<810 or height<475
        self.badge.setVisible(width>=1050)
        self.brand.setVisible(width>=845)
        self.separator.setVisible(width>=845)
        self.heading.setVisible(width>=735)
        self.railnote.setVisible(height>=525 and not tight)
        if self.rail.width()!=(44 if tight else 64):
            self.rail.setFixedWidth(44 if tight else 64)
            style=(Qt.ToolButtonStyle.ToolButtonIconOnly if tight else
                   Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            for b in self.nav.values():
                b.setProperty("compact",tight)
                b.setToolButtonStyle(style)
                b.style().unpolish(b)
                b.style().polish(b)
        self.autostate.setVisible(width>=700)
        self._set_name()

    def _set_name(self):
        name=self.service.project["name"]
        self.crumb.setText(name)
        self.setWindowTitle(f"{'* ' if self.service.dirty else ''}{name} · ElectroChem Lab {self.version}")

    def _splitters(self):
        return {name:w for name,w in (
            ("analysis",getattr(self.analysis,"splitter",None)),
            ("results",getattr(self.analysis,"vertical",None)),
            ("lab",getattr(self.lab,"splitter",None)),
            ("data",getattr(self.data,"splitter",None)),
            ("studio",getattr(self.studio,"splitter",None)),
            ("workflow",getattr(self.workflow,"splitter",None)),
        ) if w is not None and hasattr(w,"saveState")}

    def _restore_layout(self):
        geo=self.settings.value("window")
        if isinstance(geo,QByteArray):
            self.restoreGeometry(geo)
        for name,s in self._splitters().items():
            buf=self.settings.value("split/"+name)
            if isinstance(buf,QByteArray):
                s.restoreState(buf)

    def _remember_layout(self):
        self.settings.setValue("window",self.saveGeometry())
        for name,s in self._splitters().items():
            self.settings.setValue("split/"+name,s.saveState())
        self.settings.sync()

    def recent(self):
        return _recent_paths(self.settings)

    def status(self,message,error=False):
        msg=str(message).strip()
        self.message.setText(msg)
        self.message.setToolTip(msg)
        self.error.setToolTip(msg if error else "")
        self.error.setText(msg[:420] if error else "")
        self.error.setVisible(bool(error))
        self._chrome()

    def _chrome(self):
        svc=self.service
        self._set_name()
        self.saved.setText("未保存" if svc.dirty else ("已保存" if svc.path else "当前会话"))
        self.saved.setToolTip(str(svc.path or "尚未保存为工程文件"))
        self.heading.setText(self.spaces[self.space][1])
        state=("写入草稿…" if self.autosaving else
               "草稿保存失败" if svc.dirty and self._draft_failure==svc.generation else
               "恢复草稿已更新" if svc.dirty and self.last_autosave_generation==svc.generation else
               "等待自动保存" if svc.dirty and self.autosave_timer.isActive() else
               "更改尚未备份" if svc.dirty else
               "旧草稿未清理" if svc.cleanup_warning else "自动保存已启用")
        self.autostate.setText(state)
        self.autostate.setToolTip(svc.cleanup_warning or
            "每个窗口独立保存。恢复只读取未占用的草稿；请另存为正式工程。")
        n=sum(len(d["x"]) for d in svc.datasets)
        self.counts.setText(f"本地   ·   {len(svc.experiments)} 个实验   /   {len(svc.datasets)} 条曲线   /   {n:,} 点")

    def navigate(self,key):
        if key not in self.pages or self.busy:
            return
        self.space=key
        for k,b in self.nav.items():
            b.setChecked(key==k)
        self.stack.setCurrentWidget(self.screens[key])
        if key!="analysis":
            self.pages[key].refresh()
        elif not getattr(self,"_analysis_initialized",False):
            self.analysis.refresh()
            self._analysis_initialized=True
        else:
            # An experiment or filter may have changed while analysis was hidden.
            self.analysis.refresh_scope()
        self._chrome()
        QTimer.singleShot(0,self._set_name)

    def changed(self,message=""):
        self.autosave_timer.start()
        if self.space!="analysis" and self.space in self.pages:
            self.pages[self.space].refresh()
        if message:
            self.status(message)
        else:
            self._chrome()

    def _external_change(self,message,ids=None):
        self.analysis.refresh(ids=ids)
        self._analysis_initialized=True
        self.changed(message)

    def _submit(self,fn,callback):
        relay=_Relay(self)
        self._jobs.add(relay)
        def complete(result,exc):
            self._jobs.discard(relay)
            relay.deleteLater()
            callback(result,exc)
        relay.result.connect(complete,Qt.ConnectionType.QueuedConnection)
        self._pool.start(_Job(fn,relay))

    def _task_progress(self):
        job=self._active_job
        if job is None or job.cancel.is_set() or not self.busy:
            return
        update=job.progress
        if update==self._shown_progress:
            return
        n,total=update
        if not 0 < n <= total:
            return
        self._shown_progress=update
        if n < total:
            self.progress.setRange(0,total)
            self.progress.setValue(n)
            self.status(f"已完成 {n} / {total} 条计算；本轮尚未提交。")
        else:
            self.progress.setRange(0,0)
            self.status(f"已计算 {total} 条，正在核验来源与提交。")

    def request_cancel(self):
        job=self._active_job
        if self.busy and job is not None and not job.cancel.is_set():
            job.cancel.set()
            self.cancel_task.setEnabled(False)
            self.progress.setRange(0,0)
            self.status("已请求取消；将在安全检查点停止。")
            return True
        return False

    def run_cancelable(self,label,fn,done,failed=None):
        """Run a cancellable command. fn receives two pure worker callbacks."""
        job=_ForegroundJob()
        return self.run(label,lambda:fn(job.cancel.is_set,job.report),done,failed,cancel=job)

    def run(self,label,fn,done,failed=None,*,cancel=None):
        if self.busy:
            self.status("当前任务未结束。请等待完成，或在任务支持时点击取消。",True)
            return False
        self.busy=True
        self._active_job=cancel
        self._shown_progress=(0,0)
        if cancel is not None:
            self._task_timer.start()
        self.cancel_task.setEnabled(True)
        self.cancel_task.setVisible(cancel is not None)
        self.progress.setRange(0,0)
        self.progress.show()
        self.status(label+"…")
        target=self.pages.get(self.space)
        set_busy=getattr(target,"set_task_busy",None)
        if callable(set_busy):
            set_busy(True)
        else:
            self.stack.setEnabled(False)
        self.rail.setEnabled(False)
        self.topbar.setEnabled(False)
        def apply(result,exc):
            self.busy=False
            self._active_job=None
            self._task_timer.stop()
            self.cancel_task.hide()
            self.progress.hide()
            if callable(set_busy):
                set_busy(False)
            else:
                self.stack.setEnabled(True)
            self.rail.setEnabled(True)
            self.topbar.setEnabled(True)
            try:
                if isinstance(exc,CancelledError):
                    self.status("已取消。未写入本轮结果。")
                elif exc is None:
                    self.status(label+"完成")
                    if done:
                        done(result)
                else:
                    self.status(str(exc),True)
                    if failed:
                        failed(exc)
            except Exception as callback_error:
                self.status(str(callback_error),True)
                traceback.print_exc()
            finally:
                close,self._close_after_task=self._close_after_task,False
                if close:
                    QTimer.singleShot(0,self.close)
        self._submit(fn,apply)
        return True

    def _check_draft(self):
        svc=self.service
        if self.busy or self.autosaving or not svc.dirty or self.autosave_timer.isActive():
            return
        if self.last_autosave_generation==svc.generation and not svc.draft_intact():
            self.last_autosave_generation=-1
            self.status("恢复草稿丢失或发生变化，正在检查；请及时另存。",True)
            self._autosave()

    def _autosave(self):
        if not self._draft_watch.isActive():
            return
        if self.busy or self.autosaving:
            self.autosave_timer.start()
            return
        if not self.service.dirty:
            return
        self.autosaving=True
        generation=self.service.generation
        self._chrome()
        def complete(result,exc):
            self.autosaving=False
            if not self._draft_watch.isActive():
                return
            if self.service.dirty and generation==self.service.generation:
                if exc or not self.service.draft_intact():
                    retry=self._draft_failure!=generation
                    self._draft_failure=generation
                    self.last_autosave_generation=-1
                    if retry:
                        self.autosave_timer.start()
                    detail="将自动重试一次。" if retry else "重试失败。"
                    self.status("恢复草稿未更新："+str(exc or "文件不可用")+"。"+detail+"请立即另存工程。",True)
                else:
                    self.last_autosave_generation=generation
                    self._draft_failure=None
                    if self.error.text().startswith(("恢复草稿未更新","恢复草稿丢失")):
                        self.status("已重新核对并保存恢复草稿。")
            if self.service.dirty and generation!=self.service.generation and not self.autosave_timer.isActive():
                self.autosave_timer.start()
            self._chrome()
        # A modal confirmation runs a nested event loop. A worker queued there
        # must not resurrect edits explicitly discarded before it starts.
        self._submit(lambda:self.service.autosave(expected=generation),complete)

    def offer_recovery(self):
        if self.busy or self.service.path or self.service.dirty:
            return
        try:
            skipped=[]
            choices=drafts.candidates(self.service.state_dir,skipped)
        except (OSError,ValueError) as exc:
            self.status("无法检查恢复草稿，请核对状态目录："+str(exc),True)
            return
        buttons=QMessageBox.StandardButton
        if skipped:
            self.status(f"{len(skipped)} 份草稿暂时不可读，已保留，稍后重启重试。",True)
        for path,observed,detail in choices:
            if self.busy or self.service.path or self.service.dirty:
                return
            # User names are plain text, not Qt rich-text markup.
            question=("请先核对后续版本。仍要打开这份旧稿的副本吗？" if detail.startswith(drafts.OLDER)
                      else "发现未占用的草稿。是否打开副本？")
            prompt=(question+"\n"+detail.replace("<","＜")+
                    "\n选择“否”会保留草稿。恢复后另存时，原件归档保留。")
            answer=QMessageBox.question(self,"恢复草稿",prompt,buttons.Yes|buttons.No,buttons.No)
            if answer==buttons.Yes:
                self.restore_project(path,observed)
                return

    def restore_project(self,path,expected=None):
        if self.service.dirty:
            self.status("请先另存当前工程，再恢复其他草稿。",True)
            return False
        return self.run("读取恢复草稿",lambda:self.service.restore(path,claim=True,expected=expected),
                        lambda _:self._loaded("已恢复草稿。请核对后另存为新工程。"))

    def _confirm_leave(self,follow=None):
        if not self.service.dirty:
            return True
        choices=QMessageBox.StandardButton
        answer=QMessageBox.warning(self,"工程尚未保存","是否先保存当前工程？放弃只清除本窗口的编辑草稿，保留恢复来源。",
                choices.Save|choices.Discard|choices.Cancel,choices.Cancel)
        if answer==choices.Discard:
            self.autosave_timer.stop()
            try:
                self.service.discard_draft()
            except Exception as exc:
                self.autosave_timer.start()
                self.status(str(exc),True)
                return False
            return True
        if answer==choices.Save:
            self.save_project(after=follow)
        return False

    def _new_context(self):
        # Release large hidden tables and old figure captions on a project switch.
        self.data.filtered=[]
        self.data.model.set_data(None)
        self.data.set_experiment(self.current_eid)
        self.studio.title.clear()
        self.studio.kind.blockSignals(True)
        self.studio.kind.setCurrentIndex(0)
        self.studio.kind.blockSignals(False)
        self.studio.stale()

    def _loaded(self,message):
        self.autosave_timer.stop()
        self.last_autosave_generation=-1
        self.current_eid=self.service.experiments[-1]["id"] if self.service.experiments else None
        self._new_context()
        self.analysis.refresh(ids=None)
        self._analysis_initialized=True
        self.navigate("home")
        if self.service.dirty:
            if self.service.draft_intact():
                self.last_autosave_generation=self.service.generation
            else:
                self.autosave_timer.start()
        self.status(message)

    def new_project(self):
        if self.busy:
            return
        dialog=ProjectDialog(self)
        if not dialog.exec():
            return
        def new():
            self.service.new(**dialog.values)
            self.current_eid=None
            self._new_context()
            self.last_autosave_generation=-1
            self.navigate("lab")
            self._external_change("已创建新项目。可以先登记实验计划，不要求已有文件。",ids=[])
        if self._confirm_leave(new):
            new()

    def edit_project(self):
        d=ProjectDialog(self,True)
        if d.exec():
            try:
                self.service.update_project(**d.values)
                self._external_change("项目内容已更新。")
            except Exception as exc:
                self.status(str(exc),True)

    def rename_project(self,name):
        self.service.update_project(name=name)
        self.changed("项目名称已更新。")

    def open_project(self,path=None):
        if self.busy:
            return False
        if path is None:
            path=QFileDialog.getOpenFileName(self,"打开预览工程","",self.project_filter)[0]
        if not path:
            return False
        if Path(path).suffix.lower()!=self.project_suffix:
            self.status(f"仅支持 {self.project_suffix} 工程；如需旧版数据请显式创建副本。",True)
            return False
        def load():
            def failed(_):
                if self.service.dirty:
                    self.autosave_timer.start()
            def read():
                project=self.service.open(path)
                _remember_recent(self.state_dir,self.service.path)
                return prepare_display_traces(project)
            def opened(traces):
                self.analysis.chart.cache.update(traces)
                self._loaded("已通过工程完整性检查。")
            return self.run("打开工程",read,opened,failed)
        if self._confirm_leave(load):
            return load()
        return False

    open_project_path=open_project

    def save_as(self):
        return self.save_project(as_copy=True)

    def save_project(self,path=None,*,as_copy=False,after=None):
        if self.busy:
            return False
        if path is None and not as_copy:
            path=self.service.path
        if not path:
            path=QFileDialog.getSaveFileName(self,"保存预览工程","",self.project_filter)[0]
            if not path:
                return False
        p=Path(path)
        if not p.suffix:
            p=p.with_suffix(self.project_suffix)
        if p.suffix.lower()!=self.project_suffix:
            self.status(f"请选择 {self.project_suffix} 文件，不能覆盖旧工程或原始数据。",True)
            return False
        self.autosave_timer.stop()
        def write():
            self.service.save(p)
            _remember_recent(self.state_dir,self.service.path)
        def saved(_):
            warning=self.service.cleanup_warning
            self.status("已保存："+str(p)+("。"+warning if warning else ""),bool(warning))
            if self.space=="home":
                self.home.refresh()
            if after:
                QTimer.singleShot(0,after)
        def failed(exc):
            if self.service.dirty:
                self.autosave_timer.start()
        return self.run("校验并保存工程",write,saved,failed)


    def experiment_dialog(self,edit=False):
        previous=next((e for e in self.service.experiments if e["id"]==self.current_eid),None)
        if edit and not previous:
            self.status("请先选择一个实验。",True)
            return
        dialog=ExperimentDialog(self,previous if edit else None)
        if not dialog.exec():
            return
        try:
            if edit:
                self.service.update_experiment(self.current_eid,**dialog.values)
            else:
                self.current_eid=self.service.add_experiment(**dialog.values)
            self.navigate("lab")
            self._external_change("已更新实验记录。请保存工程以保留本次修改。")
        except Exception as exc:
            self.status(str(exc),True)

    def choose_import(self):
        if not self.service.experiments:
            self.experiment_dialog()
            if not self.service.experiments:
                return
        paths=QFileDialog.getOpenFileNames(self,"导入仪器导出文件","",
             "数据文件 (*.csv *.txt *.tsv *.xlsx);;CSV (*.csv);;工作表 (*.xlsx);;文本 (*.txt *.tsv)")[0]
        if not paths:
            return
        def ready(preview):
            d=ImportDialog(self,paths,preview,self.current_eid)
            if d.exec():
                self.import_paths(paths,d.eid,d.mapping,d.metadata,expected_columns=d.expected_columns,
                                  expected_first_sha256=preview["sha256"])
        self.run("读取首份文件的表头与样例",lambda:self.service.preview_file(paths[0]),ready)

    def import_paths(self,paths,eid=None,mapping=None,metadata=None,*,expected_columns=None,
                     expected_first_sha256=None,acquisition_refs=None):
        paths=list(paths)
        if not paths:
            self.status("未选择数据文件。",True)
            return False
        eid=eid or self.current_eid
        def read():
            guards=dict(expected_columns=expected_columns,expected_first_sha256=expected_first_sha256)
            if acquisition_refs is not None: guards["acquisition_refs"]=acquisition_refs
            if isinstance(metadata,list):
                ids=self.service.import_many(paths,eid,mapping,per_file=metadata,**guards)
            else:
                ids=self.service.import_many(paths,eid,mapping,**guards,**(metadata or {}))
            return ids,prepare_display_traces(self.service.project,ids)
        def added(result):
            ids,traces=result
            self.current_eid=eid
            self.data.set_experiment(eid)
            self.autosave_timer.start()
            self.analysis.chart.cache.update(traces)
            self.analysis.refresh(ids=ids)
            self._analysis_initialized=True
            # Refresh Data once, with the final calculation scope already known.
            self.navigate("data")
            self.status(f"已导入并关联 {len(ids)} 条曲线。请核对单位、来源和采集身份。")
        return self.run(f"核验并导入 {len(paths)} 份文件",read,added)

    def associate(self,ds):
        d=AssociateDialog(self,ds)
        if d.exec():
            try:
                self.service.associate(ds["id"],d.eid,**d.values)
                self.current_eid=d.eid
                self.data.set_experiment(d.eid)
                self._external_change("数据归属已更新；旧结果需核对后重新计算。")
            except Exception as exc:
                self.status(str(exc),True)

    def closeEvent(self,event:QCloseEvent):
        if self.busy:
            event.ignore()
            if self._active_job is None:
                self.status("当前文件操作尚未结束，请等待完成后关闭。",True)
            elif not self._close_after_task:
                answer=QMessageBox.question(self,"任务尚未结束","请求取消本轮并在安全停止后关闭？",
                    QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No)
                if answer==QMessageBox.StandardButton.Yes:
                    if self.busy:
                        self._close_after_task=True
                        self.request_cancel()
                    else:
                        QTimer.singleShot(0,self.close)
            return
        if self.autosaving:
            self.status("恢复草稿写入中，完成后可关闭。")
            event.ignore()
            return
        if not self._confirm_leave(self.close):
            event.ignore()
            return
        self.autosave_timer.stop()
        self._draft_watch.stop()
        self.service.release_drafts()
        self._remember_layout()
        event.accept()

