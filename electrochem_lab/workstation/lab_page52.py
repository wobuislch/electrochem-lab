"""Home and notebook workspaces for the independent 0.5.2 desktop."""
from __future__ import annotations

from pathlib import Path
from PySide6.QtCore import Qt, QSignalBlocker, QTimer
from PySide6.QtWidgets import (QApplication, QFileDialog, QGridLayout, QInputDialog, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QSizePolicy, QSplitter, QTabBar, QTabWidget,
    QWidget)

from .dialogs import combo
from .lab_forms52 import (CAPTIONS, NAMES, STATUS, Editor, caption, display, page, readable,
                          read_panel)
from .lab_matrix52 import Sheet
from .theme import ElideLabel, action, label, panel, row, vertical

ROLE = Qt.ItemDataRole.UserRole
PENDING = ("未执行计划", "进行中", "完成未导入", "待分析", "待复核", "失败")
USABLE_TEMPLATES = ("record", "plan", "batch")
TRACEABLE = ("record", "batch", "sample", "electrode", "acquisition")


def item(text, target):
    w = QListWidgetItem(text)
    w.setToolTip(text)
    w.setData(ROLE, target)
    return w


def add_reports(w, data):
    for msg, key in data:
        w.addItem(item(msg,key))


def listbox(key):
    w = QListWidget()
    w.setObjectName(key)
    w.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    w.setMinimumSize(130,81)
    w.setWordWrap(False)
    return w


def _pending(project, plans, records):
    """Never count files as independent acquisitions or treat a failed experiment as lost."""
    used = {r.get("plan_id") for r in records}
    entries = [("未执行计划","plan",p) for p in plans if p["id"] not in used
               and p.get("status") not in {"已取消","已完成","已暂停","待复核"}]
    entries.extend(("待复核","plan",p) for p in plans if p.get("status")=="待复核")
    from ..desktop import state
    from .service import _view
    analyzed, current = set(), set()
    active = project["settings"].get("active_run")
    projected = _view(project) if active else None
    opts = project["settings"].get("params51")
    for r in project["results"]:
        if not r.get("run_id") or not r.get("dataset_id"):
            continue
        ref = (r["dataset_id"], r.get("record_id") or r.get("experiment_id"))
        analyzed.add(ref)
        if active==r["run_id"] and state.status(projected,r,opts,verify=False)==state.VALID:
            current.add(ref)
    data = {}
    for d in project["datasets"]:
        data.setdefault(d.get("experiment_id"),set()).add(d["id"])
    for r in records:
        key, status = r["id"], r.get("status")
        if status in ("进行中","待复核","失败"):
            entries.append((status,"record",r))
        if status=="已完成" and key not in data:
            entries.append(("完成未导入","record",r))
        attached = {(did,key) for did in data.get(key,())}
        if attached - analyzed:
            entries.append(("待分析","record",r))
        if status != "待复核" and attached & (analyzed-current):
            entries.append(("待复核","record",r))
    return entries


def _recent(project, records):
    # Opening a historic run must not recalculate it with today's settings.
    entries = []
    if records:
        record = max(reversed(records),key=lambda r:r.get("updated_utc") or r.get("created_utc") or "")
        entries.append(("实验记录    "+caption(record),("record",record["id"])))
    if project["datasets"]:
        ds = project["datasets"][-1]
        entries.append(("最近导入    "+ds["name"],("dataset",ds["id"])))
    if project["results"]:
        run = next((r for r in reversed(project["results"]) if r.get("run_id")), None)
        if run:
            entries.append(("分析历史    "+str(run.get("run_utc",""))[:19].replace("T"," ")+
                            " UTC  ·  "+run["run_id"][-6:], ("run",run["run_id"])))
    workflows = project["workflows"]
    last = next((e.get("workflow_name") for e in reversed(project["history"]) if e.get("workflow_name")),None)
    if workflows:
        wid = next((key for key,v in reversed(list(workflows.items())) if v.get("name")==last),None)
        title = "最近应用" if wid else "最近方法"
        wid = wid or next(reversed(workflows))
        entries.append((title+"    "+workflows[wid]["name"], ("workflow",wid)))
    return entries


class HomePage52(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.setMinimumWidth(630)
        self.setStyleSheet("QListWidget::item {min-height:30px;padding:4px 8px;}")
        layout = vertical(self, 16, 11)
        layout.addLayout(row(label("科研主页","title"),label("个人工作站  /  本地离线","muted"),None,
                             action("homeProjectNew","新建研究项目",host.new_project,"new"),
                             action("homeProjectOpen","打开工程",host.open_project,"folder")))
        current, top = panel(15)
        self.name = ElideLabel("","title")
        self.stage = label("","tag")
        self.entries = []
        self.purpose = ElideLabel("","muted")
        self.count = ElideLabel("","muted")
        self.revision = ElideLabel("","muted")
        self.revision.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
        upper = row(self.stage, self.name, action("projectEdit","编辑项目",
                    lambda:host.lab.open_object("project"),"edit","ghost"))
        upper.setStretch(1,1)
        top.addLayout(upper)
        top.addWidget(self.purpose)
        meta = row(self.count,self.revision)
        meta.setStretch(0,3)
        meta.setStretch(1,2)
        top.addLayout(meta)
        self.resume = action("homeResume52","继续上次工作", self._resume, "play","primary")
        top.addLayout(row(action("homeNewPlan52","新建计划",lambda:host.lab.new_object("plan"),"new"),
                          action("homeNewRecord52","实验记录",lambda:host.lab.new_object("record"),"lab"),
                          action("homeNewSample52","登记样品",lambda:host.lab.new_object("sample"),"new"),
                          action("homeImport52","导入数据",host.choose_import,"import"),None,self.resume,gap=6))
        layout.addWidget(current)
        columns = QGridLayout()
        columns.setSpacing(10)
        pending, p = panel(12)
        self.filter = combo("homeStage52",["全部待办",*PENDING])
        self.filter.setMinimumContentsLength(9)
        self.filter.currentIndexChanged.connect(self._filter)
        self.tally = label("","tag")
        p.addLayout(row(label("待办实验","section"),self.tally,None,self.filter))
        self.todo = listbox("homePending52")
        self.filter.setToolTip("待复核包括明确登记待复核或只剩历史结果的实验。数据状态按已登记信息判断，未读取外部原文件。")
        p.addWidget(self.todo,1)
        self.pending_button = action("homePendingOpen52","打开所选",lambda:self._open(self.todo),"folder")
        p.addLayout(row(self.pending_button,None,
                        action("homeToLab","全部实验",lambda:host.lab.show_kind("record"),"lab","ghost")))
        columns.addWidget(pending,0,0)
        recent, r = panel(12)
        self.tab = QTabWidget()
        self.tab.setObjectName("homeRecent52")
        self.work = listbox("homeWork52")
        self.recent = listbox("recentProjects")
        self.tab.addTab(self.work,"最近工作")
        self.tab.addTab(self.recent,"最近工程")
        self.tab.currentChanged.connect(self._buttons)
        r.addWidget(self.tab,1)
        self.recent_button = action("recentOpen","打开所选",lambda:self._open(self.tab.currentWidget()),"folder")
        r.addLayout(row(self.recent_button,None,action("homeToAnalysis","进入分析",lambda:host.navigate("analysis"),"analysis","ghost")))
        columns.addWidget(recent,0,1)
        columns.setColumnStretch(0,1)
        columns.setColumnStretch(1,1)
        layout.addLayout(columns,1)
        layout.addWidget(label("双击列表项可继续工作。分析历史不代表结论有效；恢复草稿不能替代正式保存的 .ecl52 工程。","muted",True))
        for w in (self.todo,self.work,self.recent):
            w.itemActivated.connect(lambda it:self._dispatch(it.data(ROLE)))

    def _dispatch(self, target):
        if target:
            kind, oid = target
            if kind=="file":
                self.host.open_project(oid)
            else:
                self.host.lab.open_object(kind,oid)

    def _open(self, w):
        if w.currentItem():
            self._dispatch(w.currentItem().data(ROLE))

    def _resume(self):
        if self.target:
            self._dispatch(self.target)
        else:
            self.host.lab.new_object("plan")

    def _buttons(self):
        self.recent_button.setEnabled(bool(self.tab.currentWidget().count() and
            self.tab.currentWidget().item(0).data(ROLE)))

    def _filter(self):
        self.todo.clear()
        active = self.filter.currentText() if self.filter.currentIndex()>0 else ""
        entries = [(stage+"    "+caption(obj), (kind,obj["id"]))
                   for stage,kind,obj in self.entries if not active or stage==active]
        add_reports(self.todo,entries)
        self.tally.setText(str(len(entries)))
        self.pending_button.setEnabled(bool(entries))
        if entries:
            self.todo.setCurrentRow(0)
        else:
            self.todo.addItem("暂无符合条件的待办。" if active else "暂无待办。可以先新建计划，不必导入数据。")

    def refresh(self):
        svc, lab = self.host.service, self.host.service.lab
        project = svc.project
        meta = lab.get("project")
        records, plans = lab.list("record"), lab.list("plan")
        self.entries = _pending(project,plans,records)
        self.stage.setText((meta.get("status") or "阶段未填")[:15])
        self.stage.setToolTip(meta.get("status") or "")
        self.name.setText(" · ".join(x for x in [meta.get("code"),meta["name"]] if x))
        self.purpose.setText(meta.get("purpose") or meta.get("plan") or "从一个问题开始：你打算验证什么？")
        self.count.setText(f"{len(plans)} 项计划    /    {len(records)} 次实验    /    "+
                           f"{len(lab.list('sample'))} 份样品    /    {len(project['datasets'])} 条曲线")
        last = (project["history"] or [{}])[-1]
        stamp = last.get("at") or last.get("utc") or last.get("run_utc") or meta.get("updated_utc")
        self.revision.setText("最近修改  "+str(stamp)[:19].replace("T"," ")+" UTC" if stamp else "尚无编辑记录")
        self._filter()
        self.work.clear()
        items = _recent(project,records)
        self.target = None
        for event in reversed(project["history"]):
            if event.get("run_id"):
                self.target = ("run",event["run_id"])
            elif event.get("dataset_ids"):
                self.target = ("dataset",event["dataset_ids"][-1])
            elif event.get("object_id") and event.get("kind") in NAMES:
                self.target = (event["kind"],event["object_id"])
            if self.target:
                break
        if not self.target:
            self.target = items[0][1] if items else (("plan",plans[-1]["id"]) if plans else None)
        self.resume.setText("继续上次工作" if self.target else "设计首个计划")
        if self.target and self.target[0] in NAMES and self.target not in [v for _,v in items]:
            k,oid = self.target
            obj = lab.get(k,oid)
            items.insert(0,(NAMES[k]+"    "+caption(obj),self.target))
        add_reports(self.work,items)
        if items:
            self.work.setCurrentRow(0)
        else:
            self.work.addItem("实验、导入和分析记录将在这里显示。")
        self.recent.clear()
        for path in self.host.recent():
            self.recent.addItem(item(Path(path).name+"  ·  "+str(Path(path).parent),("file",path)))
        if self.recent.count():
            self.recent.setCurrentRow(0)
        else:
            self.recent.addItem("保存或打开工程后，路径将出现在这里。")
        self._buttons()


def export_rows(kind,data):
    """A tidy sheet; no names from live references are injected into frozen evidence."""
    identity = {"对象":NAMES[kind], "内部ID":data.get("id"), "名称":data.get("name"), "编号":data.get("code")}
    rows = []
    for key,value in data.items():
        if key in ("matrix","id","name","code"):
            continue
        rendered = display(value)
        # Keep each cell well below the Excel 32,767 UTF-16-unit limit.
        for pos in range(0,max(1,len(rendered)),14000):
            rows.append({**identity,"字段":CAPTIONS.get(key,key),"字段键":key,
                         "分段":pos//14000+1,"登记值":rendered[pos:pos+14000]})
    for i,trial in enumerate(data.get("matrix") or [],1):
        rows.append({**identity,"字段":"实验矩阵","矩阵行":i,"样品编号":trial.get("sample_code"),
                     "分组":trial.get("group"), **{"变量 · "+k:v for k,v in trial.get("levels",{}).items()},
                     "重复编号":trial.get("replicate"),"状态":trial.get("status")})
    return rows



class LabPage52(QWidget):
    """The editor stages incomplete fields, debounces valid edits, and flushes on navigation."""
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.lab = host.service.lab
        self.kind, self.oid = "project",""
        self._context = None
        self._dirty = self._committing = False
        self._generation = -1
        self.tabs = None
        self.fields = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(1150)
        self._timer.timeout.connect(lambda:self.flush(automatic=True))
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(125)
        self._search_timer.timeout.connect(self._list)
        self.setMinimumWidth(690)
        self.setStyleSheet("QTabBar::tab {padding:6px 8px;} QTabBar QToolButton {padding:0;margin:0;min-height:14px;width:17px;}")
        layout = vertical(self,10,9)
        self.sections = QTabBar()
        self.sections.setObjectName("labSections52")
        self.sections.setExpanding(False)
        self.sections.setUsesScrollButtons(True)
        self.sections.setDrawBase(False)
        for k,name in NAMES.items():
            i = self.sections.addTab(name)
            self.sections.setTabData(i,k)
        self.sections.currentChanged.connect(self._switch)
        layout.addWidget(self.sections)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(5)
        layout.addWidget(self.splitter,1)
        left, box = panel(11)
        self.list_title = label("","section")
        self.total = label("","tag")
        self.add = action("labNew52","新建", self._new, "new","primary")
        box.addLayout(row(self.list_title,self.total,None,self.add))
        self.search = QLineEdit()
        self.search.setObjectName("labSearch52")
        self.search.setPlaceholderText("名称、编号、日期、标签…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda *_:self._search_timer.start())
        self.search.returnPressed.connect(self._list)
        box.addWidget(self.search)
        self.stage = combo("labStatusFilter52")
        self.stage.currentIndexChanged.connect(self._list)
        box.addLayout(row(self.stage,action("labClear52","清除筛选",self._clear,role="ghost")))
        self.records = listbox("experimentList")
        self.records.setStyleSheet("QListWidget::item {padding:7px 8px;min-height:31px;}")
        self.records.currentItemChanged.connect(self._selected)
        box.addWidget(self.records,1)
        self.find = action("labTraceSearch52","全项目检索与追溯", lambda:host.show_trace("record",""),"data")
        box.addWidget(self.find)
        self.splitter.addWidget(left)
        right, self.right = panel(11)
        self.title = ElideLabel("","title")
        self.title.setMinimumWidth(82)
        self.start = action("labStart52","开始实验",self.start_plan,"play","primary")
        self.start.setToolTip("冻结当前计划，生成新的执行记录；实际材料与样品待确认。")
        self.attach = action("labTrace52","附件与追溯",self.trace,"folder")
        self.importer = action("experimentImport","导入文件",self._import,"import")
        self.save = action("labSave52","保存记录",self.save_form,"save","primary")
        self.save.setToolTip("登记到当前工程；Ctrl+S 才会写入正式文件。")
        header = row(self.title,self.start,self.attach,self.importer,self.save,gap=6)
        header.setStretch(0,1)
        self.right.addLayout(header)
        self.identity = ElideLabel("","muted")
        self.right.addWidget(self.identity)
        self.bottom = QWidget()
        foot = vertical(self.bottom,0,6)
        self.template = action("labTemplate52","存为模板",self.save_template,"workflow")
        self.follow = action("labFollowup52","后续实验",self.followup)
        self.export = action("labExport52","导出",self.export_form,"export")
        self.data = action("experimentData","关联数据",self.open_data,"data")
        self.reset = action("labReset52","撤销未登记",self.reset,role="ghost")
        self.next = action("labNext52","新建计划",self.next_object,"new")
        self.note = ElideLabel("","muted")
        foot.addLayout(row(self.template,self.follow,self.export,self.data,self.next,None,self.reset,gap=5))
        foot.addWidget(self.note)
        self.right.addWidget(self.bottom)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(1,1)
        self.splitter.setSizes([248,790])

    def ensure_context(self):
        if self._context is self.host.service.project:
            return False
        self._timer.stop()
        self._search_timer.stop()
        self._context = self.host.service.project
        self._dirty = False
        self.kind, self.oid = "project", self._context["id"]
        self._generation = -1
        self._set_kind(self.kind)
        return True

    def refresh(self):
        if self._committing:
            return
        switched = self.ensure_context()
        if self._dirty:
            return
        if switched or self._generation != self.host.service.generation or not self.tabs:
            oid = self.oid
            if self.kind=="record" and self.host.current_eid:
                oid = self.host.current_eid
            self._show(self.kind,oid)

    def _set_kind(self, kind):
        self.kind = kind
        with QSignalBlocker(self.sections):
            self.sections.setCurrentIndex(list(NAMES).index(kind))
        self.list_title.setText(NAMES[kind])
        with QSignalBlocker(self.search), QSignalBlocker(self.stage):
            self.search.clear()
            self.stage.clear()
            self.stage.addItem("全部状态","")
            statuses = [*STATUS.get(kind,())]
            for obj in self.lab.list(kind):
                if obj.get("status") and obj["status"] not in statuses:
                    statuses.append(obj["status"])
            for v in statuses:
                self.stage.addItem(v,v)
        self.add.setVisible(kind not in ("project","template"))
        self.add.setToolTip("新建"+NAMES[kind])

    def _clear(self):
        with QSignalBlocker(self.search), QSignalBlocker(self.stage):
            self.search.clear()
            self.stage.setCurrentIndex(0)
        self._list()

    def _list(self):
        self._search_timer.stop()
        text, status = self.search.text().strip(), self.stage.currentData() or ""
        objects = self.lab.search(text,self.kind,status) if text else self.lab.list(self.kind)
        if status:
            objects = [o for o in objects if o.get("status")==status]
        with QSignalBlocker(self.records):
            self.records.clear()
            self.total.setText(str(len(objects)))
            selected = -1
            for i,obj in enumerate(reversed(objects)):
                brief = obj.get("code") or obj.get("date") or obj["id"][-6:]
                stage = NAMES.get(obj.get("template_kind")) or obj.get("status") or "未标状态"
                name = obj["name"]+"\n"+str(brief)+"   ·   "+stage
                self.records.addItem(item(name,obj["id"]))
                if obj["id"]==self.oid:
                    selected = i
            if not objects:
                hint = ("没有匹配项，试试清除筛选。" if text or status else
                        "请在计划、记录或批次中\n使用「存为模板」。" if self.kind=="template" else
                        "还没有"+NAMES[self.kind]+"。\n在右侧填写后保存。")
                self.records.addItem(hint)
            self.records.setCurrentRow(selected)
        if self.oid and selected<0:
            self.note.setText("当前编辑对象不在筛选结果中。请在左侧选择另一条记录，或清除筛选。")

    def _selected(self, current, previous):
        oid = current.data(ROLE) if current else None
        if not oid or oid==self.oid:
            return
        if not self.flush():
            self._list()
            return
        self._show(self.kind,oid,keep_list=True)

    def _switch(self, index):
        kind = self.sections.tabData(index)
        if kind and kind!=self.kind and not self.show_kind(kind):
            with QSignalBlocker(self.sections):
                self.sections.setCurrentIndex(list(NAMES).index(self.kind))

    def _enter(self):
        if self.host.busy:
            return False
        if self.host.space!="lab":
            self.host.navigate("lab")
        self.ensure_context()
        return self.flush()

    def show_kind(self, kind):
        if not self._enter():
            return False
        objects = self.lab.list(kind)
        oid = objects[-1]["id"] if objects else ""
        if kind=="record" and self.host.current_eid:
            oid = self.host.current_eid
        self._show(kind,oid,clear=True)
        return True

    def open_object(self, kind, id=""):
        if kind=="dataset":
            ds = next((d for d in self.host.service.datasets if d["id"]==id),None)
            if ds and self.flush():
                self.host.data.set_experiment(ds.get("experiment_id"))
                self.host.navigate("data")
                for i,obj in enumerate(self.host.data.filtered):
                    if obj["id"]==id:
                        self.host.data.records.selectRow(i)
                        break
            return
        if kind=="workflow":
            if self.flush():
                self.host.navigate("workflow")
                methods = self.host.workflow.methods
                for i in range(methods.count()):
                    if methods.item(i).data(ROLE)==id:
                        methods.setCurrentRow(i)
                        break
            return
        if kind not in NAMES:
            self.host.show_trace(kind,id)
            return
        if self._enter():
            self._show(kind,id,clear=True)

    def new_object(self, kind, values=None):
        if self._enter():
            self._show(kind,"",values,clear=True)
            if "name" in self.fields:
                self.fields["name"].setFocus()

    def _new(self):
        self.new_object(self.kind)

    def _show(self, kind, oid, values=None, clear=False, keep_list=False):
        if kind=="project":
            oid = self.host.service.project["id"]
        try:
            data = self.lab.get(kind,oid) if oid else dict(values or {})
            tabs = Editor(self.host,kind,data) if kind!="template" else self._template_view(data)
        except (KeyError, TypeError, ValueError) as exc:
            self.host.status("无法打开："+str(exc),True)
            return
        self._timer.stop()
        self._generation = self.host.service.generation
        if self.tabs:
            self.right.removeWidget(self.tabs)
            self.tabs.hide()
            self.tabs.setParent(None)
            self.tabs.deleteLater()
        if kind!=self.kind or clear:
            self._set_kind(kind)
        self.oid, self.tabs = oid,tabs
        self.fields = getattr(tabs,"fields",{})
        self._dirty = bool(values and values.get("name"))
        if kind=="record" and oid:
            self.host.current_eid = oid
        self.right.insertWidget(2,tabs,1)
        if isinstance(tabs,Editor):
            tabs.edited.connect(self._edit)
        self._extras()
        self._summary(data)
        if not keep_list or not self.records.currentItem() or self.records.currentItem().data(ROLE)!=oid:
            self._list()

    def _template_view(self, data):
        tabs = QTabWidget()
        box = page(tabs,"方法模板")
        if data:
            box.addWidget(label("仅复用方法字段，不沿用实际身份、数据、观察或结论。请复核自由文本。","muted",True))
            box.addWidget(read_panel(readable(data["values"])),1)
            kind = data["template_kind"]
            box.addLayout(row(None,action("labUseTemplate52","以此新建"+NAMES[kind],
                             lambda:self.new_object(kind,self.lab.template_values(data["id"])),"new","primary")))
        else:
            box.addWidget(label("尚无方法模板","section"))
            box.addWidget(label("从实验计划、实验记录或制备批次中选取可复用方法，再点「存为模板」。数据分析方法在左侧「流程」管理。","muted",True))
            box.addStretch()
        return tabs

    def _summary(self, data):
        k, saved = self.kind, bool(self.oid)
        template = k=="template"
        self.title.setText(data.get("name") or ("实验方法模板" if template else "新建"+NAMES[k]))
        self.save.setVisible(not template)
        self.save.setText("保存"+("记录" if k=="record" else NAMES[k][-2:]))
        self.start.setVisible(k=="plan")
        self.importer.setVisible(k=="record")
        self.attach.setVisible(k in TRACEABLE)
        self.template.setVisible(k in USABLE_TEMPLATES)
        self.follow.setVisible(k=="record")
        self.export.setVisible(not template)
        self.data.setVisible(k=="record")
        self.reset.setEnabled(self._dirty)
        nxt = {"project":"plan","material":"batch","batch":"sample","sample":"electrode","electrode":"acquisition"}
        self.next_kind = nxt.get(k)
        self.next.setVisible(bool(self.next_kind))
        if self.next_kind:
            self.next.setText("新建"+NAMES[self.next_kind])
        ident = data.get("code") or "未编实验室编号"
        self.identity.setText((f"{NAMES[k]}    /    {ident}    /    ID  {self.oid}" if saved else
                              ("模板不存储实验对象身份" if template else "仅名称必填。没有采集文件也能登记。")))
        self.note.setText("编辑后自动生成恢复草稿，Ctrl+S 保存正式文件。" if not template else
                          "模板仅复用方法；数据分析工作流在左侧「流程」管理。")

    def _extras(self):
        if self.kind=="template":
            return
        self.related = listbox("labRelated52")
        self.related.itemActivated.connect(lambda it:self._jump(it.data(ROLE)))
        block = page(self.tabs,"关联对象")
        block.addWidget(label("双击可查看登记对象。缺少明确关联的对象不作推断。","muted",True))
        block.addWidget(self.related,1)
        if self.kind=="record":
            block.addLayout(row(action("labRegisterCapture52","新建采集",lambda:self._acquisition(),"new"),
                                action("labAllData52","浏览已有数据",self._all_data,"data"),None))
        self.history = read_panel("")
        self.tabs.addTab(self.history,"修改历史")
        self.tabs.currentChanged.connect(self._fill_extra)
        self._fill_extra()

    def _fill_extra(self,*_):
        if self.kind=="template":
            return
        if self.tabs.currentWidget() is self.history:
            history = [e for e in reversed(self.host.service.project["history"]) if e.get("object_id")==self.oid
                       and e.get("kind")==self.kind]
            self.history.setPlainText("\n\n".join(
                f"{e.get('at','')}   {e.get('event','')}\n"+readable({k:e[k] for k in
                ("fields","before","after") if e.get(k)}) for e in history) or "暂无该对象的修改历史。")
        if self.tabs.tabText(self.tabs.currentIndex())!="关联对象":
            return
        self.related.clear()
        groups = self.lab.related(self.kind,self.oid) if self.oid else {}
        for key, ids in groups.items():
            kind = {"batches":"batch","followups":"record"}.get(key,key.removesuffix("s"))
            for oid in ids:
                if kind in NAMES:
                    obj = self.lab.get(kind,oid)
                    title = "后续实验" if key=="followups" else NAMES[kind]
                    desc = title+"    "+caption(obj)
                elif kind=="dataset":
                    ds = next((d for d in self.host.service.datasets if d["id"]==oid),{})
                    desc = "关联数据    "+str(ds.get("name", oid))
                else:
                    continue
                self.related.addItem(item(desc,(kind,oid)))
        if not self.related.count():
            self.related.addItem("暂无明确关联。")

    def _jump(self, target):
        if target:
            self.open_object(*target)


    def _edit(self):
        if self.sender() is not self.tabs:
            return
        self._dirty = True
        self.reset.setEnabled(True)
        self.note.setText("正在编辑 · 有效字段将自动登记，未完整的条目请先补齐。")
        self._timer.start()

    def _changed(self, message):
        self._generation = self.host.service.generation
        self._committing = True
        try:
            self.host.changed(message)
        finally:
            self._committing = False

    def flush(self, automatic=False, force=False):
        """Return False on invalid input. Never let Save silently serialize the old form."""
        if self._committing or self.tabs is None or self._context is not self.host.service.project:
            return True
        focus = QApplication.focusWidget()
        if not automatic and isinstance(focus,QLineEdit) and any(
                isinstance(w,Sheet) and w.isAncestorOf(focus) for w in self.fields.values()):
            focus.clearFocus()  # Ctrl+S while editing a table cell must commit the delegate.
        if not self._dirty and not force:
            return True
        if not isinstance(self.tabs,Editor):
            return True
        if self.host.busy:
            self._timer.start()
            return False
        self._timer.stop()
        try:
            changes = self.tabs.changes()
            if not self.oid and not str(changes.get("name","")).strip():
                raise ValueError("请先填写名称；如不登记，请点「撤销未登记」。")
            active = self.host.service.project["settings"].get("active_run")
            oid = self.lab.save(self.kind, changes, self.oid or None)
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            message = "未登记："+str(exc)
            self.note.setText(message)
            if not automatic:
                self.host.status(message,True)
            return False
        self.oid = oid
        self._dirty = False
        if self.kind=="record":
            self.host.current_eid = self.oid
        data = self.lab.get(self.kind,self.oid)
        self.tabs.data = data
        self.tabs.original = self.tabs.values()
        self._summary(data)
        self._list()
        self._fill_extra()
        retired = active and not self.host.service.project["settings"].get("active_run")
        msg = ("关键条件已变化，旧分析已转为历史，请重新计算。" if retired else
               NAMES[self.kind]+"已登记。Ctrl+S 保存正式工程。")
        if changes:
            self._changed(msg)
        elif force:
            self.host.status("登记内容已同步，Ctrl+S 保存正式工程。")
        return True

    def save_form(self):
        return self.flush(force=True)

    def reset(self):
        if not self._dirty:
            return
        answer = QMessageBox.question(self,"撤销未登记的编辑",
            "放弃本页尚未登记的输入？已自动登记的修改将保留。",QMessageBox.StandardButton.Yes|
            QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer==QMessageBox.StandardButton.Yes:
            self._dirty = False
            self._show(self.kind,self.oid)
            self.host.status("已恢复最近登记内容。")

    def start_plan(self):
        if not self.save_form():
            return
        try:
            eid = self.lab.start(self.oid)
        except (ValueError, TypeError) as exc:
            self.host.status(str(exc),True)
            return
        self._show("record",eid,clear=True)
        self._changed("已冻结计划。请填实际时间、条件和用料，若有偏离请写明原因。")

    def trace(self):
        if self.save_form():
            self.host.show_trace(self.kind,self.oid)

    def _import(self):
        if self.save_form():
            self.host.choose_import()

    def open_data(self):
        if self.save_form():
            self.host.data.set_experiment(self.oid)
            self.host.navigate("data")

    def _all_data(self):
        if self.save_form():
            self.host.data.set_experiment(None)
            self.host.navigate("data")
            self.host.status("已显示全部数据。选中曲线，使用「修订所选归属」关联到已有实验。")

    def _acquisition(self):
        if self.save_form():
            self.new_object("acquisition",{"experiment_id":self.oid})

    def followup(self):
        if self.save_form():
            self.new_object("record",{"followup_of":self.oid})
            self.note.setText("已关联前序实验。填写新实验名称后登记；原实验及其结果不变。")

    def next_object(self):
        if not self.save_form():
            return
        values = {}
        if self.kind=="material":
            values = {"material_ids":[self.oid]}
        elif self.kind=="batch":
            values = {"batch_id":self.oid}
        elif self.kind=="sample":
            values = {"sample_id":self.oid}
        elif self.kind=="electrode":
            values = {"electrode_id":self.oid}
        self.new_object(self.next_kind,values)

    def save_template(self):
        if not self.save_form():
            return
        name, ok = QInputDialog.getText(self,"保存方法模板",
            "模板名称（不继承对象身份、结果、附件；请检查自由文本）")
        if ok:
            try:
                oid = self.lab.save_template(self.kind,self.oid,name.strip())
            except ValueError as exc:
                self.host.status(str(exc),True)
                return
            self._show("template",oid,clear=True)
            self._changed("方法模板已登记；复用时需另行选择实际对象。")

    def export_form(self):
        if not self.save_form():
            return
        from ..desktop.exporter import export_table
        from .lab_trace import guard_output
        filename, chosen = QFileDialog.getSaveFileName(self,"导出"+NAMES[self.kind],"",
                                                        "Excel 表格 (*.xlsx);;CSV 表格 (*.csv)")
        if not filename:
            return
        path = Path(filename)
        if not path.suffix:
            path = path.with_suffix(".csv" if "csv" in chosen.lower() else ".xlsx")
        try:
            data = self.lab.get(self.kind,self.oid)
            guard_output(self.host.service.project,path)
            export_table(path,export_rows(self.kind,data))
        except (OSError, TypeError, ValueError) as exc:
            self.host.status(str(exc),True)
            return
        self.host.status("已导出登记内容："+str(path))

