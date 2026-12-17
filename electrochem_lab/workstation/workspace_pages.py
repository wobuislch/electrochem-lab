"""Five workstation contexts around the central analytical workspace."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QAbstractTableModel, QModelIndex
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,QApplication,QCheckBox,QComboBox,QDoubleSpinBox,QFileDialog,QFrame,
    QGridLayout,QHBoxLayout,QHeaderView,QLabel,QLineEdit,QListWidget,QListWidgetItem,QMenu,
    QScrollArea,QSizePolicy,QSplitter,QTableView,QVBoxLayout,QWidget,
)
from . import VERSION
from .dialogs import combo
from .selection_scope import describe
from ..desktop import workflow
from .interactive_chart import COLORS
from .theme import CopyTable,ElideLabel,action,grid,label,panel,row,setrows,vertical


def _nonempty(value):
    return str(value) if value is not None and value!="" else "未填写"


def _conc(values):
    v=values.get("concentration")
    return "未填写" if v in ("",None) else f"{v} {values.get('concentration_unit') or '单位未填'}"


def _scope(host):
    ids=set(host.analysis.selected_ids())
    ds=[d for d in host.service.datasets if d["id"] in ids]
    groups={host.service.metadata(d["id"]).get("batch_id") or "批次未填" for d in ds}
    return f"已勾选 {len(ds)} 条 · 共 {sum(len(d['x']) for d in ds):,} 点\n"+("、".join(sorted(groups)) or "未选择目标曲线")


def _scroll(pad=14):
    s=QScrollArea()
    s.setWidgetResizable(True)
    contents=QWidget()
    layout=vertical(contents,pad,12)
    s.setWidget(contents)
    return s,layout


def _split(parent,layout):
    parent.splitter=QSplitter(Qt.Orientation.Horizontal)
    parent.splitter.setChildrenCollapsible(False)
    parent.splitter.setHandleWidth(5)
    layout.addWidget(parent.splitter,1)
    return parent.splitter


class HomePage(QWidget):
    def __init__(self,host):
        super().__init__()
        self.host=host
        layout=vertical(self,19,13)
        layout.addLayout(row(label("科研主页","title"),label(f"本地工程 · {VERSION}","muted"),None,
            action("homeProjectNew","新建研究项目",host.new_project,"new","primary"),
            action("homeProjectOpen","打开工程",host.open_project,"folder")))
        project,p=panel(17)
        self.name=ElideLabel("", "title")
        self.purpose=label("","muted",True)
        self.purpose.setMaximumHeight(44)
        self.purpose.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        self.count=label("","tag")
        p.addLayout(row(label("当前工程","muted"),None,action("projectEdit","编辑项目",host.edit_project,"edit","ghost")))
        p.addWidget(self.name)
        p.addWidget(self.purpose)
        p.addLayout(row(self.count,None,action("homeToLab","实验记录",lambda:host.navigate("lab"),"lab"),
              action("homeToAnalysis","进入分析",lambda:host.navigate("analysis"),"analysis","primary")))
        layout.addWidget(project)
        box=QGridLayout()
        box.setSpacing(13)
        recent,r=panel()
        r.addWidget(label("最近工程","section"))
        self.recent=QListWidget()
        self.recent.setObjectName("recentProjects")
        self.recent.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.recent.setMinimumHeight(64)
        self.recent.itemDoubleClicked.connect(self.open_recent)
        r.addWidget(self.recent,1)
        self.recent_button=action("recentOpen","打开所选工程",self.open_recent,"folder")
        r.addLayout(row(self.recent_button,None))
        box.addWidget(recent,0,0)
        history,h=panel()
        h.addWidget(label("本工程 · 操作记录","section"))
        self.log=grid("homeHistory",["时间（UTC）","事件"])
        h.addWidget(self.log,1)
        h.addLayout(row(action("homeWorkflow","工作流",lambda:host.navigate("workflow"),"workflow"),
                          action("homeStudio","科学绘图",lambda:host.navigate("studio"),"studio"),None))
        box.addWidget(history,0,1)
        box.setColumnStretch(0,1)
        box.setColumnStretch(1,1)
        layout.addLayout(box,1)
        layout.addWidget(label("预览工程使用独立的 .ecl51 文件。恢复草稿不是正式备份；旧版 .eclab 工程请继续在 0.4.7 打开。","muted",True))

    def open_recent(self,item=None):
        current=item or self.recent.currentItem()
        if current and current.data(Qt.ItemDataRole.UserRole):
            self.host.open_project(current.data(Qt.ItemDataRole.UserRole))
        else:
            self.host.status("请选择工程，或使用顶部“打开”。")

    def refresh(self):
        p=self.host.service.project
        self.name.setText(p["name"])
        self.name.setToolTip(p["name"])
        self.purpose.setText(p["purpose"] or p["plan"] or "从研究目的开始，在实验管理中先建计划，再关联数据。")
        self.purpose.setToolTip(p["purpose"]+"\n"+p["plan"])
        self.count.setText(f"{len(p['experiments'])} 项实验 / {len(p['datasets'])} 条曲线 / {len(p['workflows'])} 个方法")
        self.recent.clear()
        recent=self.host.recent()
        for path in recent:
            item=QListWidgetItem(Path(path).name+"  ·  "+str(Path(path).parent))
            item.setData(Qt.ItemDataRole.UserRole,path)
            item.setToolTip(path)
            self.recent.addItem(item)
        self.recent_button.setEnabled(bool(recent))
        if recent:
            self.recent.setCurrentRow(0)
        else:
            self.recent.addItem("保存或打开项目后，文件将出现在这里。")
        events=[[str(x.get("at") or x.get("utc") or "")[:19].replace("T"," "),
                  x.get("event") or x.get("action") or "分析记录"] for x in p["history"][-60:][::-1]]
        setrows(self.log,events or [["","暂无操作记录"]])


class LabPage(QWidget):
    def __init__(self,host):
        super().__init__()
        self.host=host
        split=_split(self,vertical(self,0,0))
        left,box=panel()
        box.addLayout(row(label("项目与实验","section"),None,
                          action("experimentAdd","新建实验",host.experiment_dialog,"new","primary")))
        self.plan=label("","muted",True)
        self.plan.setMaximumHeight(88)
        self.plan.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        box.addWidget(self.plan)
        self.records=QListWidget()
        self.records.setObjectName("experimentList")
        self.records.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.records.setMinimumWidth(170)
        self.records.currentRowChanged.connect(self._select)
        self.records.itemDoubleClicked.connect(lambda _item:self.host.experiment_dialog(True))
        box.addWidget(self.records,1)
        box.addWidget(action("labEditProject","编辑研究目的及计划",host.edit_project,"edit"))
        split.addWidget(left)
        frame=QWidget()
        layout=vertical(frame,16,12)
        self.name=ElideLabel("", "title")
        self.edit=action("experimentEdit","补充记录",lambda:host.experiment_dialog(True),"edit")
        self.go=action("experimentData","查看关联数据",self.open_data,"data","primary")
        layout.addLayout(row(self.name,None,self.edit,self.go))
        self.go.setToolTip("在数据中心查看所选实验的文件，或导入新采集。")
        self.details=grid("experimentDetails",["字段","登记值","字段","登记值"])
        self.details.setMaximumHeight(280)
        self.details.setMinimumHeight(94)
        layout.addWidget(self.details,2)
        summary,notes=_scroll(10)
        self.notes=label("","muted",True)
        self.notes.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        notes.addWidget(self.notes)
        notes.addStretch()
        layout.addWidget(summary,1)
        self.sources=grid("experimentFiles",["采集文件","样品","电极","批次","浓度","采集编号"])
        layout.addLayout(row(label("样品与原始采集","section"),None,
                              action("experimentImport","导入文件",host.choose_import,"import")))
        layout.addWidget(self.sources,2)
        split.addWidget(frame)
        split.setStretchFactor(1,1)
        split.setSizes([280,1000])

    def open_data(self):
        self.host.data.set_experiment(self.host.current_eid)
        self.host.navigate("data")

    def refresh(self):
        svc=self.host.service
        self.plan.setText(svc.project["plan"] or svc.project["purpose"] or "尚未填写项目计划")
        self.plan.setToolTip(svc.project["plan"]+"\n"+svc.project["purpose"])
        self.records.blockSignals(True)
        self.records.clear()
        focus=-1
        for i,e in enumerate(svc.experiments):
            item=QListWidgetItem(e["name"]+"\n"+(e.get("batch_id") or "批次未填写"))
            item.setToolTip(e["name"]+"\n"+(e.get("conditions") or "条件待补充"))
            self.records.addItem(item)
            if e["id"]==self.host.current_eid:
                focus=i
        if focus<0:
            focus=len(svc.experiments)-1
        self.records.setCurrentRow(focus)
        self.records.blockSignals(False)
        self._select(focus)

    def _select(self,index):
        svc=self.host.service
        selected=svc.experiments[index] if 0<=index<len(svc.experiments) else None
        self.edit.setEnabled(bool(selected))
        self.go.setEnabled(bool(selected))
        if not selected:
            self.name.setText("先建实验计划")
            self.notes.setText("不必先导入文件。点击左侧“新建实验”，填写实验名称、样品与条件，随后可以保存空实验。")
            setrows(self.details,[])
            setrows(self.sources,[])
            return
        e=selected
        self.host.current_eid=e["id"]
        self.host.data.set_experiment(e["id"])
        self.name.setText(e["name"])
        self.name.setToolTip(e["name"])
        get=lambda k:_nonempty(e.get(k))
        setrows(self.details,[
            ["实验编号",get("number"),"采集日期",get("date")],
            ["样品 ID",get("sample_id"),"电极 ID",get("electrode_id")],
            ["批次",get("batch_id"),"分组",get("group")],
            ["分析物",get("analyte"),"浓度",_conc(e)],
            ["测试方法",get("method"),"仪器",get("instrument")],
            ["重复类型",get("replicate_type"),"重复编号",get("replicate_id")],
        ])
        self.notes.setText("\n".join(f"{title}　{get(k)}" for title,k in (
            ("实验目的","purpose"),("实验计划","plan"),("实验条件","conditions"),("观察备注","notes"))))
        rows=[]
        for d in svc.datasets:
            if d["experiment_id"]==e["id"]:
                m=svc.metadata(d["id"])
                rows.append([d["name"],m.get("sample_id"),m.get("electrode_id"),m.get("batch_id"),
                             _conc(m),m.get("acquisition_id")])
        setrows(self.sources,rows or [["尚未关联采集",None,None,None,None,None]])


class RawModel(QAbstractTableModel):
    """Only visible rows are formatted. Never construct a widget per raw sample."""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.ds=None

    def set_data(self,ds):
        self.beginResetModel()
        self.ds=ds
        self.endResetModel()

    def rowCount(self,parent=QModelIndex()):
        return len(self.ds["x"]) if self.ds is not None and not parent.isValid() else 0

    def columnCount(self,parent=QModelIndex()):
        return 0 if parent.isValid() else 3

    def headerData(self,section,orientation,role):
        if orientation==Qt.Orientation.Horizontal and role==Qt.ItemDataRole.DisplayRole:
            if section==0:
                return "序号"
            a="x" if section==1 else "y"
            d=self.ds or {}
            return f"{d.get(a+'_label') or a.upper()} ({d.get(a+'_unit') or '单位未填'})"
        return None

    def data(self,index,role):
        if not self.ds or not index.isValid() or role not in (Qt.ItemDataRole.DisplayRole,Qt.ItemDataRole.ToolTipRole):
            return None
        if index.column()==0:
            return str(index.row()+1)
        v=self.ds["x" if index.column()==1 else "y"][index.row()]
        return "缺失" if v is None else repr(v)


class DataPage(QWidget):
    def __init__(self,host):
        super().__init__()
        self.host=host
        self.group=None
        self.filtered=[]
        self._project_id=None
        layout=vertical(self,12,10)
        self.filter=combo("dataFilter")
        self.filter.setMaximumWidth(290)
        self.filter.setMinimumWidth(125)
        self.filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.filter.setMinimumContentsLength(8)
        self.filter.currentIndexChanged.connect(self._filter)
        self.analyze=action("dataAnalyze","分析此组",self.open_analysis,"analysis","primary")
        self.analyze.setToolTip("将下方当前筛选出的全部曲线设为计算集合。预览行不等于计算集合。")
        layout.addLayout(row(label("数据中心","title"),self.filter,None,
                              action("dataImport","导入与关联",host.choose_import,"import"),self.analyze))
        split=_split(self,layout)
        left,body=panel(9)
        self.overview=label("","muted",True)
        self.overview.setObjectName("dataScope")
        self.overview.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        body.addWidget(self.overview)
        self.records=grid("dataFiles",["文件","样品","批次","电极","浓度","方法","点数","单位","质量提示"])
        self.records.currentCellChanged.connect(lambda r,*_:self._select(r))
        body.addWidget(self.records,1)
        self.associate=action("dataAssociate","修订所选归属",self.associate_selected,"edit")
        body.addLayout(row(self.associate,None))
        split.addWidget(left)
        right,body=panel(10)
        body.addLayout(row(label("映射数据预览","section"),None,label("只读","tag")))
        self.filename=ElideLabel("未选择文件","section")
        body.addWidget(self.filename)
        self.meta=label("", "muted", True)
        self.meta.setMaximumHeight(64)
        self.meta.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        self.meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.addWidget(self.meta)
        self.preview=CopyTable()
        self.preview.setObjectName("rawPreview")
        self.preview.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.preview.setSelectionMode(QAbstractItemView.SelectionMode.ContiguousSelection)
        self.preview.setToolTip("Ctrl+C 复制所选行；右键可复制单元格。")
        self.model=RawModel(self.preview)
        self.preview.setModel(self.model)
        self.preview.setAlternatingRowColors(True)
        self.preview.verticalHeader().hide()
        self.preview.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.preview.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.preview.setColumnWidth(0,72)
        self.preview.setColumnWidth(1,178)
        self.preview.setColumnWidth(2,190)
        self.preview.horizontalHeader().setStretchLastSection(True)
        body.addWidget(self.preview,1)
        self.source=label("","muted",True)
        self.source.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.source.setMaximumHeight(58)
        self.source.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.source.customContextMenuRequested.connect(self._copy_source)
        body.addWidget(self.source)
        split.addWidget(right)
        split.setStretchFactor(0,1)
        split.setSizes([760,440])

    def set_experiment(self,eid):
        self._project_id=self.host.service.project["id"]
        self.group=eid

    def _filter(self,index):
        self.group=self.filter.itemData(index)
        self.host.current_eid=self.group or self.host.current_eid
        self.refresh()

    def refresh(self):
        svc=self.host.service
        if self._project_id!=svc.project["id"]:
            self.set_experiment(self.host.current_eid)
        if self.group not in {e["id"] for e in svc.experiments}:
            self.group=None
        self.filter.blockSignals(True)
        self.filter.clear()
        self.filter.addItem("全部实验",None)
        for e in svc.experiments:
            self.filter.addItem(e["name"]+" · "+(e.get("batch_id") or "批次未填"),e["id"])
        self.filter.setCurrentIndex(max(0,self.filter.findData(self.group)))
        self.filter.blockSignals(False)
        self.filter.setToolTip(self.filter.currentText())
        prior=self.model.ds["id"] if self.model.ds else None
        self.filtered=[d for d in svc.datasets if not self.group or d["experiment_id"]==self.group]
        rows=[]
        selected=0
        for i,d in enumerate(self.filtered):
            if d["id"]==prior:
                selected=i
            m=svc.metadata(d["id"])
            rows.append([d["name"],m.get("sample_id"),m.get("batch_id"),m.get("electrode_id"),
                         _conc(m),d["method"],len(d["x"]),f"{d['x_unit']} / {d['y_unit']}",len(d["warnings"])])
        describe(svc,self.host.analysis.selected_ids(),self.group).display(self.overview)
        self.analyze.setToolTip("将当前筛选的全部曲线设为计算集合；选行只预览单条，不改变勾选。")
        self.records.blockSignals(True)
        setrows(self.records,rows)
        self.records.setColumnWidth(0,min(226,self.records.columnWidth(0)))
        if rows:
            self.records.setCurrentCell(selected,0)
        self.records.blockSignals(False)
        self.analyze.setEnabled(bool(rows))
        self.associate.setEnabled(bool(rows))
        self._select(selected if rows else -1)

    def _select(self,index):
        d=self.filtered[index] if 0<=index<len(self.filtered) else None
        self.model.set_data(d)
        self.preview.scrollToTop()
        if not d:
            self.filename.setText("未选择文件")
            self.meta.setText("暂无数据。可先登记实验，再导入 CSV、TXT 或 XLSX 文件。")
            self.source.clear()
            return
        self.filename.setText(d["name"])
        warnings="；".join(d["warnings"])
        mapping=d.get("mapping") or {}
        info=f"共 {len(d['x']):,} 点\n源列 {mapping.get('x',0)+1} / {mapping.get('y',1)+1}：" \
             f"{mapping.get('x_source_unit') or '?'} → {d['x_unit'] or '?'}，" \
             f"{mapping.get('y_source_unit') or '?'} → {d['y_unit'] or '?'}"
        if warnings:
            info+="\n提示："+warnings
        self.meta.setText(info)
        self.meta.setToolTip(info)
        source=d["source"]
        digest=source["sha256"]
        self.source.setText("SHA-256："+digest[:32]+"\n"+digest[32:])
        self.source.setToolTip(source["path"]+"\n"+source["sha256"])

    def _copy_source(self,point):
        if not self.model.ds:
            return
        source=self.model.ds["source"]
        menu=QMenu(self)
        for text,key in (("复制完整来源路径","path"),("复制完整 SHA-256","sha256")):
            menu.addAction(text,lambda checked=False,k=key:QApplication.clipboard().setText(source[k]))
        menu.exec(self.source.mapToGlobal(point))

    def associate_selected(self):
        r=self.records.currentRow()
        if 0<=r<len(self.filtered):
            self.host.associate(self.filtered[r])

    def open_analysis(self):
        self.host.navigate("analysis")
        self.host.analysis.refresh(ids=[d["id"] for d in self.filtered])
        self.host.status(f"已选 {len(self.filtered)} 条曲线。可见列管理显示，勾选决定计算。")


def _style_studio_series(series,style):
    colors=style.get("curve_colors",{})
    return [dict(item,color=colors[item["dataset_id"]]) if item.get("dataset_id") in colors
            else item for item in series]


def _publish_studio(service,filename,ids,options,style):
    # Legacy publication renderer; authenticate the complete series through the application service.
    from ..desktop import exporter,project
    from .lab_trace import guard_output
    target=project._local(filename)
    guard_output(service.project,target)
    series=service.series(ids,**options,verify=True)
    guard_output(service.project,target)
    return exporter.export_plot(target,_style_studio_series(series,style),style)


def _render_studio(series,style):
    """Render the same full series and physical axes as the publication exporter."""
    from io import BytesIO
    import matplotlib as mpl
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from ..desktop.exporter import draw
    with mpl.rc_context({"text.usetex":False}):
        fig=Figure(figsize=(style["width"],style["height"]),layout="constrained")
        FigureCanvasAgg(fig)
        draw(fig.subplots(),_style_studio_series(series,style),style)
        out=BytesIO()
        fig.savefig(out,dpi=172,format="png")
        fig.clear()
        return out.getvalue()


class _Paper(QLabel):
    def __init__(self):
        super().__init__()
        self.setObjectName("paperPreview")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
        self.setStyleSheet("background:#e9eef2; border:1px solid #dbe3eb; color:#536677; padding:8px;")
        self.source=None

    def reset(self,text):
        self.source=None
        self.clear()
        self.setText(text)

    def show_image(self,data):
        image=QPixmap()
        if not image.loadFromData(data,"PNG"):
            raise ValueError("预览图像不可读。")
        self.source=image
        self._scale()

    def _scale(self):
        if self.source is not None and self.width()>36 and self.height()>36:
            dpr=self.devicePixelRatioF()
            scaled=self.source.scaled(round((self.width()-34)*dpr),round((self.height()-34)*dpr),
                Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
            scaled.setDevicePixelRatio(dpr)
            self.setPixmap(scaled)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self._scale()


class StudioPage(QWidget):
    """Publication preview. Data scope is the explicitly checked set, not display decimation."""

    def __init__(self,host):
        super().__init__()
        self.host=host
        split=_split(self,vertical(self,0,0))
        left=QWidget()
        layout=vertical(left,16,12)
        layout.addLayout(row(label("科学绘图","title"),None,
                             action("studioAnalysis","返回分析选择曲线",lambda:host.navigate("analysis"),"analysis")))
        self.paper=_Paper()
        self._rendered=None
        layout.addWidget(self.paper,1)
        self.info=label("","muted",True)
        layout.addWidget(self.info)
        split.addWidget(left)
        pane,right=_scroll(14)
        pane.setMinimumWidth(240)
        right.addWidget(label("图稿设置","section"))
        self.kind=combo("studioKind")
        for title,key in (("原始曲线","curves"),("标准曲线","fit"),("标曲残差","residuals")):
            self.kind.addItem(title,key)
        right.addWidget(self.kind)
        self.scope=label("","muted",True)
        right.addWidget(self.scope)
        right.addWidget(label("图题与尺寸","section"))
        self.title=QLineEdit()
        self.title.setObjectName("studioTitle")
        self.title.setPlaceholderText("图题（可选）")
        right.addWidget(self.title)
        self.size_box=combo("studioSize")
        for name,mm in (("通栏  178 × 105 mm",(178,105)),("单栏  85 × 65 mm",(85,65)),
                        ("中幅  126 × 85 mm",(126,85))):
            self.size_box.addItem(name,mm)
        self.resolution=combo("studioDpi",("300 dpi","600 dpi"))
        right.addWidget(self.size_box)
        right.addWidget(self.resolution)
        right.addWidget(label("标注与线条","section"))
        self.width_box=QDoubleSpinBox()
        self.width_box.setRange(.2,6.0)
        self.width_box.setDecimals(1)
        self.width_box.setSingleStep(.1)
        self.width_box.setValue(1.3)
        self.width_box.setSuffix(" pt")
        self.font_box=combo("studioFont",("8 pt","9 pt","10 pt","11 pt","12 pt"))
        self.font_box.setCurrentIndex(2)
        right.addLayout(row(label("线宽"),self.width_box,None))
        right.addLayout(row(label("字号"),self.font_box,None))
        self.legend=QCheckBox("图例")
        self.legend.setChecked(True)
        self.show_grid=QCheckBox("网格")
        right.addLayout(row(self.legend,self.show_grid,None))
        right.addWidget(label("出图使用分析页勾选的曲线，含已隐藏但仍勾选的曲线。导出时再次核验数据和结果。","muted",True))
        self.preview=action("studioPreview","更新预览",self.refresh,"studio")
        self.export_button=action("studioExport","导出图片",self.export,"export","primary")
        right.addWidget(self.preview)
        right.addWidget(self.export_button)
        right.addStretch()
        split.addWidget(pane)
        split.setStretchFactor(0,1)
        split.setSizes([930,324])
        self.kind.currentIndexChanged.connect(self.refresh)
        for opt in (self.size_box,self.resolution,self.font_box):
            opt.currentIndexChanged.connect(self.stale)
        for opt in (self.legend,self.show_grid):
            opt.toggled.connect(self.stale)
        self.width_box.valueChanged.connect(self.stale)
        self.title.textChanged.connect(self.stale)

    def stale(self):
        self._rendered=None
        self.paper.reset("图稿设置已变更。点击右侧“更新预览”查看新版图稿。")
        self.export_button.setEnabled(False)

    def _request(self):
        a=self.host.analysis
        kind=self.kind.currentData()
        ids=a.selected_ids()
        if not ids:
            raise ValueError("先在分析工作区勾选需要绘图的数据。")
        if not a.can_publish(kind):
            raise ValueError("所选数据没有当前有效的拟合。请返回分析页计算并拟合。")
        width,height=self.size_box.currentData()
        style=dict(width=width/25.4,height=height/25.4,
                   dpi=int(self.resolution.currentText().split()[0]),
                   linewidth=self.width_box.value(),
                   fontsize=int(self.font_box.currentText().split()[0]),
                   title=self.title.text().strip(),grid=self.show_grid.isChecked(),
                   legend=self.legend.isChecked())
        options=dict(kind=kind)
        if kind!="curves":
            options.update(params=a.parameters(),model=a.model.currentData())
        else:
            selected=set(ids)
            style["curve_colors"]={d["id"]:COLORS[i%len(COLORS)]
                                   for i,d in enumerate(self.host.service.datasets) if d["id"] in selected}
        return ids,options,style

    def refresh(self):
        self.scope.setText(_scope(self.host))
        self.width_box.setEnabled(self.kind.currentData()!="residuals")
        self.width_box.setToolTip("残差散点不使用线宽。" if self.kind.currentData()=="residuals" else "绘图线宽（pt）")
        self.export_button.setEnabled(False)
        self.info.setText("预览按窗口等比例缩放。矢量格式：SVG / PDF；位图：PNG / TIFF。")
        try:
            ids,options,style=self._request()
        except Exception as exc:
            self.paper.reset(str(exc))
            self._rendered=None
            return
        request=(self.host.service.generation, ids, options, style)
        if self._rendered==request and self.paper.source is not None:
            self.export_button.setEnabled(True)
            return
        self.paper.reset("正在渲染图稿…")
        self._rendered=None
        def render():
            return _render_studio(self.host.service.series(ids,**options),style)
        def ready(data):
            self.paper.show_image(data)
            self._rendered=request
            self.export_button.setEnabled(True)
        self.host.run("绘图预览",render,ready,lambda err:self.paper.reset(str(err)))

    def export(self):
        try:
            ids,options,style=self._request()
        except Exception as exc:
            self.paper.reset(str(exc))
            self.host.status(str(exc),True)
            return
        filename,selected=QFileDialog.getSaveFileName(self,"导出独立图稿（使用新文件名）","",
            "SVG (*.svg);;PDF (*.pdf);;PNG (*.png);;TIFF (*.tiff)")
        if not filename:
            return
        if not Path(filename).suffix:
            filename+="."+(selected.split("*.")[-1].rstrip(")") if "*." in selected else "svg")
        self.host.run("导出图稿",lambda:_publish_studio(self.host.service,filename,ids,options,style),
                      lambda _r:self.host.status(f"图稿文件已导出（此入口未登记回执）：{filename}"))


class WorkflowPage(QWidget):
    def __init__(self,host):
        super().__init__()
        self.host=host
        split=_split(self,vertical(self,0,0))
        left,side=panel()
        side.addWidget(label("工程方法库","section"))
        self.methods=QListWidget()
        self.methods.setObjectName("workflowMethods")
        self.methods.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.methods.currentRowChanged.connect(self.select)
        side.addWidget(self.methods,1)
        if hasattr(host.service,"lab"):
            side.addWidget(action("labTemplates","实验计划与记录模板",lambda:host.lab.show_kind("template"),"lab"))
            side.addWidget(action("workflowRename52","重命名当前分析工作流",self.rename,"edit"))
        side.addWidget(action("workflowAnalyze","选择曲线与保存方法",lambda:host.navigate("analysis"),"analysis"))
        split.addWidget(left)
        frame=QWidget()
        body=vertical(frame,16,12)
        self.name=ElideLabel("", "title")
        body.addWidget(self.name)
        body.addWidget(label("只复用列映射要求、单位与分析参数。不会带入旧样品、电极、批次、浓度或采集文件。","muted",True))
        self.params=grid("workflowParameters",["步骤","参数","设置"])
        body.addWidget(self.params,1)
        target,scope=panel()
        scope.addWidget(label("执行目标 · 当前勾选","section"))
        self.summary=label("","muted",True)
        self.summary.setObjectName("workflowScope")
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        scope.addWidget(self.summary)
        self.apply=action("workflowApply","应用至当前勾选",self.execute,"play","primary")
        scope.addLayout(row(action("workflowData","到数据中心切换实验",lambda:host.navigate("data"),"data"),
                            None,self.apply))
        body.addWidget(target)
        split.addWidget(frame)
        split.setStretchFactor(1,1)
        split.setSizes([270,980])

    def refresh(self):
        scope=describe(self.host.service,self.host.analysis.selected_ids(),self.host.data.group)
        scope.display(self.summary)
        self.apply.setToolTip(scope.details)
        old=self.methods.currentItem()
        focus=old.data(Qt.ItemDataRole.UserRole) if old else None
        self.methods.blockSignals(True)
        self.methods.clear()
        current=-1
        for i,(k,template) in enumerate(self.host.service.workflows.items()):
            item=QListWidgetItem(template["name"]+"\n"+template["fields"].get("method",""))
            item.setToolTip(template["name"])
            item.setData(Qt.ItemDataRole.UserRole,k)
            self.methods.addItem(item)
            if k==focus:
                current=i
        if current<0:
            current=self.methods.count()-1
        self.methods.setCurrentRow(current)
        self.methods.blockSignals(False)
        self.select(current)

    def select(self,index):
        item=self.methods.item(index) if index>=0 else None
        self.wid=item.data(Qt.ItemDataRole.UserRole) if item else None
        template=self.host.service.workflows.get(self.wid)
        self.apply.setEnabled(bool(template and self.host.analysis.selected_ids()))
        self.apply.setToolTip(self.summary.toolTip())
        if not template:
            self.name.setText("从分析页保存第一个工作流")
            setrows(self.params,[["01","选择数据","在分析页勾选目标曲线"],
                                 ["02","设置参数","调整分析区间和处理方法"],
                                 ["03","保存方法","在分析页填写工作流名称并保存"]])
            return
        self.name.setText(template["name"])
        try:
            workflow._validated_recipe(template)
        except ValueError as exc:
            self.apply.setEnabled(False)
            self.apply.setToolTip(str(exc))
            self.name.setText("不可执行 · "+str(exc))
        f=template["fields"]
        p=template["analysis"]
        params=[["01 · 适用数据","方法",f["method"]],["","时间单位",f["x_unit"]],["","响应单位",f["y_unit"]]]
        for k,name in (("x","时间列"),("y","响应列"),("header_row","表头行")):
            if k in template["columns"]:
                params.append(["",name,str(template["columns"][k]+1)])
        titles={"start":"区间起点","end":"区间终点","closed":"边界","smooth":"平滑",
                "width":"窗口宽度","degree":"多项式阶数","baseline":"基线","read_time":"读点时间",
                "mean_floor":"均值下限","limit_unit":"判据响应单位","limit_time_unit":"判据时间单位",
                "max_abs_slope":"最大绝对斜率","max_noise_sd":"噪声 SD 上限","min_duration_s":"最短时长（s）"}
        values={"none":"无","mean":"滑动均值","median":"中位数","savgol":"Savitzky–Golay",
                "initial":"初始基线","both":"两端包含","right":"左开右闭"}
        for i,(k,v) in enumerate(p.items()):
            params.append(["02 · 分析参数" if i==0 else "",titles.get(k,k),values.get(str(v),str(v))])
        setrows(self.params,params)

    def rename(self):
        if not getattr(self,"wid",None):
            self.host.status("先选择一个分析工作流。",True)
            return
        from PySide6.QtWidgets import QInputDialog
        value, ok=QInputDialog.getText(self,"重命名工作流","新名称",text=self.wid)
        if not ok or value.strip()==self.wid:
            return
        try:
            self.host.changed("已重命名："+self.host.service.rename_workflow(self.wid,value))
        except ValueError as exc:
            self.host.status(str(exc),True)

    def execute(self):
        self.host.navigate("analysis")
        if self.host.space=="analysis":
            self.host.analysis.apply_workflow(self.wid)

