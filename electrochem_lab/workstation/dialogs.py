"""Modal confirmation only for explicit project, record and file mapping changes."""
from __future__ import annotations

import math
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,QComboBox,QDialog,QFormLayout,QGridLayout,QLineEdit,QPlainTextEdit,
    QScrollArea,QTableWidgetItem,QWidget,
)
from .theme import action,grid,label,row,vertical,setrows


def textfield(name,value="", multiline=False):
    value="" if value is None else str(value)
    if multiline:
        field=QPlainTextEdit()
        field.setPlainText(value)
        field.setFixedHeight(74)
    else:
        field=QLineEdit(value)
        field.setClearButtonEnabled(True)
    field.setObjectName(name)
    return field


def text(w):
    return (w.toPlainText() if isinstance(w,QPlainTextEdit) else w.text()).strip()


def parse_c(value):
    if not value:
        return ""
    try:
        v=float(value)
        if math.isfinite(v) and v>=0:
            return v
    except ValueError:
        pass
    raise ValueError("浓度应为非负有限数；无法确认请留空。")


def combo(name,choices=()):
    w=QComboBox()
    w.setObjectName(name)
    w.setMinimumContentsLength(7)
    w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    w.currentTextChanged.connect(w.setToolTip)
    for a in choices:
        w.addItem(a)
    return w


def choice(w,value):
    w.setCurrentIndex(max(0,w.findData(value)))


def sized_dialog(dialog,width,height):
    screen=dialog.screen().availableGeometry()
    # Forms scroll; keep both confirmation buttons visible at high desktop scaling.
    p=dialog.parentWidget()
    bw=min(screen.width()-18, p.width()-12) if p else screen.width()-30
    bh=min(screen.height()-60, p.height()-10) if p else screen.height()-68
    dialog.resize(max(365,min(width,bw)),max(230,min(height,bh)))


class Sheet(QDialog):
    def __init__(self,host,title):
        super().__init__(host)
        self.host=host
        self.setWindowTitle(title)
        self.setObjectName(type(self).__name__)
        self.body=vertical(self,16,10)
        self.body.addWidget(label(title,"title"))
        scroller=QScrollArea()
        scroller.setWidgetResizable(True)
        frame=QWidget()
        self.form=vertical(frame,4,10)
        scroller.setWidget(frame)
        self.body.addWidget(scroller,1)
        self.err=label("","error",True)
        self.err.hide()
        self.body.addWidget(self.err)

    def finish(self, button_name,title):
        self.body.addLayout(row(None,action("cancel","取消",self.reject),
                                action(button_name,title,self.commit,role="primary")))

    def commit(self):
        try:
            self.validate()
        except Exception as exc:
            self.err.setText(str(exc))
            self.err.show()
            return
        self.accept()


class ProjectDialog(Sheet):
    def __init__(self,host,edit=False):
        super().__init__(host,"编辑项目" if edit else "新建研究项目")
        self.edit=edit
        p=host.service.project if edit else {}
        self.name=textfield("projectName",p.get("name",""))
        self.name.setPlaceholderText("输入研究项目名称")
        self.purpose=textfield("projectPurpose",p.get("purpose",""),True)
        self.purpose.setPlaceholderText("要回答哪个研究问题？")
        self.plan=textfield("projectPlan",p.get("plan",""),True)
        self.plan.setPlaceholderText("设计、测量方法、样本安排等；可稍后补充")
        for caption,field in (("项目名称 *",self.name),("研究目的",self.purpose),("实验计划",self.plan)):
            self.form.addWidget(label(caption,"section"))
            self.form.addWidget(field)
        self.form.addStretch()
        self.finish("projectCommit","更新项目" if edit else "创建项目")
        sized_dialog(self,570,460)

    def validate(self):
        name=text(self.name)
        if not name:
            raise ValueError("请输入项目名称。")
        self.values={"name":name,"purpose":text(self.purpose),"plan":text(self.plan)}


class ExperimentDialog(Sheet):
    def __init__(self,host,record=None):
        super().__init__(host,"补充实验记录" if record else "新建实验记录")
        self.record=record or {}
        self.fields={}
        self.form.addWidget(label("可以先保存实验计划，采集结束后再补充样品、条件和数据。未知信息请留空。","muted",True))
        layout=QGridLayout()
        layout.setColumnStretch(1,1)
        layout.setColumnStretch(3,1)
        groups=[
          [("name","实验名称 *"),("number","实验编号")],
          [("date","日期"),("batch_id","批次")],
          [("sample_id","样品 ID"),("electrode_id","电极 ID")],
          [("analyte","分析物"),("method","测试方法")],
          [("concentration","浓度"),("concentration_unit","浓度单位")],
          [("instrument","仪器"),("group","分组")],
          [("replicate_type","重复类型"),("replicate_id","重复编号")],
          [("purpose","实验目的")],
          [("plan","计划")],
          [("conditions","实验条件")],
          [("notes","观察 / 备注")],
        ]
        for i,pairs in enumerate(groups):
            for j,(key,title) in enumerate(pairs):
                field=textfield("exp_"+key,self.record.get(key),key in ("plan","conditions","notes"))
                field.setPlaceholderText({"date":"YYYY-MM-DD","method":"如 i-t 或 OCP",
                    "concentration_unit":"如 µM、mM","replicate_type":"技术重复 / 独立电极 / 未知",
                    "conditions":"工作电位、基质、温度等。请附单位。","name":"输入名称"}.get(key,""))
                self.fields[key]=field
                layout.addWidget(label(title),i,2*j)
                layout.addWidget(field,i,2*j+1,1,1 if len(pairs)==2 else 3)
        self.form.addLayout(layout)
        self.form.addWidget(label("导入时可为每条采集单独登记浓度与样品。单独登记值优先于本页的实验默认值。","muted",True))
        self.form.addStretch()
        self.finish("experimentCommit","保存记录")
        sized_dialog(self,750,745)

    def validate(self):
        d={k:text(w) for k,w in self.fields.items()}
        if not d["name"]:
            raise ValueError("请输入实验名称。")
        d["concentration"]=parse_c(d["concentration"])
        self.values=d


FILE_FIELDS=("acquisition_id","sample_id","electrode_id","concentration","concentration_unit")


class ImportDialog(Sheet):
    def __init__(self,host,paths,preview,eid):
        super().__init__(host,"导入与关联")
        self.paths=paths
        self.preview=preview
        self.experiment=combo("importExperiment")
        for e in host.service.experiments:
            self.experiment.addItem(e["name"]+" · "+(e.get("batch_id") or "批次未填"),e["id"])
        choice(self.experiment,eid)
        self.method=combo("importMethod",["","i-t","OCP"])
        self.method.setEditable(True)
        e=next((x for x in host.service.experiments if x["id"]==eid),{})
        self.method.setCurrentText(preview.get("method") or e.get("method") or "")
        self.method.setEnabled(not preview.get("chi"))
        self.form.addLayout(row(label("关联实验 *"),self.experiment,label("方法"),self.method))
        self.form.addWidget(label(f"原始预览 · {Path(paths[0]).name}  /  {preview['row_count']:,} 行。同批文件的所选列名必须完全相同（含单位）。列名不同请分别导入。","muted",True))
        self.sample=grid("importPreview",preview["columns"])
        setrows(self.sample,preview["rows"])
        self.sample.setMaximumHeight(117)
        self.form.addWidget(self.sample)
        axis=QGridLayout()
        for j,caption in enumerate(("位置","选择数据列","来源单位","目标单位")):
            axis.addWidget(label(caption,"muted"),0,j)
        self.axes={}
        for j,k in enumerate(("x","y"),1):
            w=combo("import"+k.upper(),preview["columns"])
            w.setCurrentIndex(preview[k])
            field=textfield("import"+k.upper()+"Source",preview[k+"_source_unit"])
            target=textfield("import"+k.upper()+"Unit",preview[k+"_unit"])
            w.setEnabled(not preview["chi"])
            field.setReadOnly(bool(preview["chi"]))
            w.currentIndexChanged.connect(lambda i,a=field,b=target:(a.clear(),b.clear()))
            self.axes[k]=(w,field,target)
            axis.addWidget(label(k.upper()),j,0)
            for col,part in enumerate(self.axes[k],1):
                axis.addWidget(part,j,col)
        self.form.addLayout(axis)
        self.form.addWidget(label("列名含单位时按原声明读取；更换列后请核对或重新填写单位。时间轴分析建议转为 s。","muted",True))
        if preview.get("warnings"):
            self.form.addWidget(label("；".join(preview["warnings"]),"muted",True))
        self.form.addWidget(label(f"采集归属 · 共 {len(paths)} 份　双击单元格填写，留空沿用实验默认值。","section",True))
        self.meta=grid("importMetadata",["文件（只读）","采集编号","样品 ID","电极 ID","浓度","浓度单位"],edit=True)
        self.meta.setRowCount(len(paths))
        for i,path in enumerate(paths):
            for j in range(6):
                item=QTableWidgetItem("" if j else Path(path).name)
                if not j:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    item.setToolTip(str(path))
                self.meta.setItem(i,j,item)
        self.meta.setMinimumHeight(130)
        self.meta.setColumnWidth(0,195)
        self.form.addWidget(self.meta,1)
        self.finish("importCommit","确认导入")
        sized_dialog(self,860,680)

    def validate(self):
        if not self.experiment.currentData():
            raise ValueError("请先选择实验。")
        self.eid=self.experiment.currentData()
        self.mapping={"method":self.method.currentText().strip()}
        if self.preview.get("sheet"):
            self.mapping["sheet"]=self.preview["sheet"]
        for k,(field,source,target) in self.axes.items():
            self.mapping[k]=field.currentIndex()
            if text(source):
                self.mapping[k+"_source_unit"]=text(source)
            if text(target):
                self.mapping[k+"_unit"]=text(target)
        if self.mapping["x"]==self.mapping["y"]:
            raise ValueError("请为 X、Y 选择不同的列。")
        self.expected_columns=(tuple(self.preview["columns"][self.mapping[k]] for k in ("x","y"))
                               if len(self.paths)>1 else None)
        self.metadata=[]
        for i in range(len(self.paths)):
            d={}
            for j,key in enumerate(FILE_FIELDS,1):
                value=self.meta.item(i,j).text().strip()
                if value:
                    d[key]=parse_c(value) if key=="concentration" else value
            self.metadata.append(d)


class AssociateDialog(Sheet):
    def __init__(self,host,ds):
        super().__init__(host,"编辑数据归属")
        self.experiment=combo("associateExperiment")
        for e in host.service.experiments:
            self.experiment.addItem(e["name"]+" · "+(e.get("batch_id") or "批次未填"),e["id"])
        choice(self.experiment,ds.get("experiment_id"))
        self.fields={}
        self.form.addWidget(label(ds["name"],"section",True))
        self.form.addWidget(label("此处修改单条采集的归属，不改原始点和来源文件。切换实验会清除下方旧覆盖值；留空继承目标实验的信息。","muted",True))
        form=QFormLayout()
        form.addRow("关联实验",self.experiment)
        for k,caption in zip(FILE_FIELDS,("采集编号","样品 ID","电极 ID","浓度","浓度单位")):
            w=textfield("associate_"+k,ds.get("metadata",{}).get(k))
            w.setPlaceholderText("留空按实验默认值")
            self.fields[k]=w
            form.addRow(caption,w)
        self.form.addLayout(form)
        self.form.addStretch()
        self.experiment.currentIndexChanged.connect(self.clear_overrides)
        self.finish("associateCommit","更新关联")
        sized_dialog(self,510,430)

    def clear_overrides(self):
        for w in self.fields.values():
            w.clear()

    def validate(self):
        self.values={k:text(w) or None for k,w in self.fields.items()}
        if self.values["concentration"] is not None:
            self.values["concentration"]=parse_c(self.values["concentration"])
        self.eid=self.experiment.currentData()

