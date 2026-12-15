"""Tabbed forms for the 5.2 notebook. All durable writes go through LabRecords."""
from __future__ import annotations

from datetime import datetime
import json

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QGridLayout, QLineEdit, QListWidget, QListWidgetItem,
    QPlainTextEdit, QScrollArea, QSizePolicy, QTabWidget, QWidget)

from .dialogs import combo, textfield
from .theme import action, label, row, vertical
from .lab_matrix52 import MatrixPanel, StructuredTable, joined, terms

NAMES = dict(project="研究项目", plan="实验计划", record="实验记录", material="材料",
             batch="制备批次", sample="样品", electrode="电极", acquisition="采集", template="模板")
STATUS = {
    "project": ["筹备中", "进行中", "已暂停", "已完成", "已归档"],
    "plan": ["已计划", "待复核", "已暂停", "已完成", "已取消"],
    "record": ["进行中", "已完成", "待复核", "失败", "已暂停", "已归档"],
    "material": ["待确认", "可用", "已用完", "已停用"],
    "batch": ["制备中", "已完成", "待复核", "失败"],
    "sample": ["计划中", "已制备", "使用中", "已耗尽", "已归档"],
    "electrode": ["待确认", "已制备", "使用中", "已停用"],
    "acquisition": ["待确认", "已确认", "无效", "待复核"],
}
REPEAT = ["待确认", "独立样品", "独立制备批次", "独立电极", "同一电极多次测试",
          "技术重复", "独立采集", "同一采集不同导出", "同一曲线不同分析区间"]
# Third item is either a text mode or a typed reference to another object.
FIELDS = {
    "project": [
        ("研究概况", [("field", "研究方向"), ("start_date", "开始日期"), ("purpose", "研究目的", "+"),
                    ("hypothesis", "研究假设", "+")]),
        ("背景与目标", [("background", "研究背景", "+"), ("question", "科学问题", "+"),
                       ("expected", "预期结果", "+"), ("plan", "研究安排", "+")]),
    ],
    "plan": [
        ("实验设计", [("date", "计划日期"), ("method", "实验方法"), ("purpose", "实验目的", "+"),
                     ("hypothesis", "待验假设", "+"), ("conditions", "计划条件", "+")]),
        ("步骤与预期", [("steps", "计划步骤", "+"), ("precautions", "注意事项", "+"),
                       ("expected", "预期结果", "+")]),
        ("计划用料", [("material_ids", "计划材料", "*material"), ("sample_ids", "计划样品", "*sample")]),
    ],
    "record": [
        ("执行记录", [("date", "实际时间"), ("instrument", "使用仪器"),
                      ("protocol", "实验方法", "-"), ("purpose", "实验目的", "+"), ("conditions", "实际条件", "+"),
                      ("change_reason", "变更原因", "+"), ("steps", "操作步骤", "+")]),
        ("观察与结论", [("observations", "观察现象", "+"), ("anomalies", "异常 / 失败", "+"),
                       ("preliminary", "初步结果", "+"), ("conclusion", "实验结论", "+"),
                       ("next_step", "下一步计划", "+")]),
        ("材料与样品", [("material_ids", "实际材料", "*material"), ("sample_ids", "实际样品", "*sample"),
                       ("followup_of", "前序实验", "@record")]),
    ],
    "material": [
        ("材料信息", [("specification", "规格"), ("purity", "纯度"), ("source", "来源"), ("lot", "批号")])],
    "batch": [
        ("制备记录", [("date", "制备日期"), ("method", "制备方法"),
                     ("material_ids", "使用材料", "*material"), ("conditions", "制备条件", "+"), ("steps", "操作记录", "+"),
                     ("anomalies", "异常现象", "+")])],
    "sample": [
        ("样品信息", [("type", "样品类型"), ("date", "制备时间"), ("batch_id", "来源批次", "@batch"),
                     ("conditions", "处理条件", "+")])],
    "electrode": [
        ("电极信息", [("sample_id", "所属样品", "@sample"), ("batch_id", "制备批次", "@batch"),
                     ("substrate", "电极基底"), ("modification", "修饰信息"),
                     ("area", "几何面积"), ("area_unit", "面积单位"), ("use_log", "使用记录", "+")])],
    "acquisition": [
        ("采集身份", [("experiment_id", "实际实验", "@record"), ("date", "采集时间"),
                     ("sample_id", "样品", "@sample"), ("electrode_id", "电极", "@electrode"),
                     ("batch_id", "制备批次", "@batch"), ("method", "测试方法"),
                     ("repeat_type", "重复类型", "?"), ("replicate_id", "重复编号"),
                     ("instrument", "采集仪器", "-"), ("conditions", "采集条件", "+")])],
}
CAPTIONS = {k: v for sections in FIELDS.values() for _, fields in sections for k,v,*_ in fields}
CAPTIONS.update(protocol="实验方法", replicate_id="重复编号", name="名称", code="自定义编号", tags="标签", status="状态", notes="备注",
                id="内部 ID", plan_id="来源计划", planned_snapshot="启动时计划", parameters="参数",
                properties="属性", matrix="样品矩阵", groups="分组", variables="实验变量",
                updated_utc="修改时间（UTC）", created_utc="新建时间（UTC）", levels="水平",
                role="角色", value="值", unit="单位", sample_code="计划样品编号", group="组别",
                replicate="重复编号", template_kind="模板类型", values="复用内容")

def caption(d):
    return " · ".join(str(t) for t in (d.get("code"), d.get("name"), str(d.get("id", ""))[-6:]) if t)


def timestamp():
    return datetime.now().astimezone().isoformat(sep=" ", timespec="seconds")


def display(value):
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, indent=2)
    return str(value) if value is not None else ""


def readable(data):
    return "\n\n".join(CAPTIONS.get(k, k)+"\n"+display(v) for k,v in data.items() if v not in ("",None,[],{}))


def read_panel(text):
    w = QPlainTextEdit()
    w.setReadOnly(True)
    w.setPlainText(text)
    return w


def page(tabs, title):
    area = QScrollArea()
    area.setWidgetResizable(True)
    w = QWidget()
    area.setWidget(w)
    tabs.addTab(area, title)
    return vertical(w, 15, 10)


class RefList(QListWidget):
    """Display names are mutable. Only explicit checked IDs are serialized."""
    def __init__(self, rows, ids):
        super().__init__()
        self.setMinimumHeight(93)
        self.setMaximumHeight(155)
        self.setUniformItemSizes(True)
        ids = set(ids or [])
        for obj in rows:
            item = QListWidgetItem(caption(obj))
            item.setData(Qt.ItemDataRole.UserRole, obj["id"])
            item.setToolTip(caption(obj))
            item.setCheckState(Qt.CheckState.Checked if obj["id"] in ids else Qt.CheckState.Unchecked)
            self.addItem(item)
            ids.discard(obj["id"])
        for oid in ids:
            item = QListWidgetItem(f"待核对 · {oid}")
            item.setData(Qt.ItemDataRole.UserRole, oid)
            item.setCheckState(Qt.CheckState.Checked)
            self.addItem(item)
        if not self.count():
            item = QListWidgetItem("暂无登记，可稍后补充。")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.addItem(item)

    def values(self):
        return [self.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.count())
                if self.item(i).checkState()==Qt.CheckState.Checked]


class Editor(QTabWidget):
    edited = Signal()

    def __init__(self, host, kind, data):
        super().__init__()
        self.host, self.lab, self.kind, self.data = host, host.service.lab, kind, data
        self.fields = {}
        self.setObjectName("labTabs52")
        self.setUsesScrollButtons(True)
        self.tabBar().setExpanding(False)
        self.setMinimumHeight(225)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        for i,(title, definitions) in enumerate(FIELDS[kind]):
            box = page(self, title)
            if not i:
                self.form(box, [("name", NAMES[kind]+"名称 *", "-"), ("code", "自定义编号"),
                                ("status", "状态", "?")])
                if kind=="record" and data.get("planned_snapshot"):
                    plan = data["planned_snapshot"]
                    tip = label("源于计划："+caption(plan)+"。请核实实际执行条件；修改不会回写原计划。", "muted", True)
                    box.addWidget(tip)
                if kind=="acquisition":
                    box.addWidget(label("重复类型由研究者确认；文件数、分析区间数都不等于独立样本量。", "muted", True))
            if title in ("计划用料", "材料与样品"):
                box.addWidget(label("勾选登记对象以关联。计划用料和实际用料分别保存，不自动绑定。", "muted", True))
            self.form(box, definitions)
            box.addStretch()
            if kind=="plan" and not i:
                self.plan_tabs()
            if kind=="record" and i==1:
                self.param_tab("parameters", "实验参数")
        if kind in ("plan","acquisition"):
            self.param_tab("parameters", "计划参数" if kind=="plan" else "采集参数")
        if kind=="batch":
            self.param_tab("parameters", "制备参数")
        if kind=="sample":
            self.param_tab("properties", "自定义属性")
        box = page(self, "标签与备注")
        self.form(box, [("tags", "标签", "-"), ("notes", "备注", "+")])
        box.addStretch()
        if data.get("planned_snapshot"):
            box = page(self, "原始计划")
            box.addWidget(label("实验开始时的只读快照，不随计划后续修改而变。", "tag"))
            box.addWidget(read_panel(readable(data["planned_snapshot"])),1)
        self.original = self.values()

    def form(self, box, definitions):
        layout = QGridLayout()
        layout.setHorizontalSpacing(11)
        layout.setVerticalSpacing(10)
        layout.setColumnMinimumWidth(0, 90)
        layout.setColumnStretch(1, 1)
        layout.setColumnStretch(3, 1)
        box.addLayout(layout)
        pos = 0
        for key, title, *style in definitions:
            mode = style[0] if style else ""
            wide = mode in ("+", "-") or mode.startswith("*") or key=="followup_of"
            if wide and pos%2:
                pos += 1
            field = self.field(key, mode)
            field.setAccessibleName(title)
            lab = label(title, "muted")
            lab.setBuddy(field)
            idx, col = pos//2, 2*(pos%2)
            layout.addWidget(lab, idx, col, alignment=Qt.AlignmentFlag.AlignVCenter)
            layout.addWidget(field, idx, col+1, 1, 3 if wide else 1)
            pos += 2 if wide else 1

            if key=="steps":
                def stamp(w=field):
                    w.appendPlainText(f"[{timestamp()}] ")
                    w.setFocus()
                box.addLayout(row(action("labTime52","填入当前时间",lambda:self.fields["date"].setText(timestamp()),role="ghost"),
                                  None,action("labStamp52","步骤追加时间戳",stamp,role="ghost")))

    def field(self, key, mode):
        value = self.data.get(key)
        objname = "labField_"+key
        if mode.startswith("*"):
            w = RefList(self.lab.list(mode[1:]), value)
            w.itemChanged.connect(lambda *_:self.edited.emit())
        elif mode.startswith("@"):
            w = combo(objname)
            w.addItem("未关联", "")
            for other in self.lab.list(mode[1:]):
                if not (self.kind==mode[1:] and other["id"]==self.data.get("id")):
                    w.addItem(caption(other),other["id"])
            if value and w.findData(value)<0:
                w.addItem(f"待核对 · {value}", value)
            w.setCurrentIndex(max(0,w.findData(value)))
            w.currentIndexChanged.connect(lambda *_:self.edited.emit())
        elif mode=="?":
            choices = STATUS[self.kind] if key=="status" else REPEAT
            w = combo(objname, ["", *choices])
            w.setEditable(True)
            w.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            w.setCurrentText(value or ("" if self.data.get("id") else choices[0]))
            w.currentTextChanged.connect(lambda *_:self.edited.emit())
        else:
            w = textfield(objname, joined(value), mode=="+")
            hints = dict(tags="多个标签用逗号分隔", name="只需填写名称，其余信息可后补",
                         groups="如：实验组，对照组，空白组", date="年-月-日，可附时间",
                         start_date="年-月-日", code="可选，区别于内部 ID",
                         change_reason="实际条件与计划不同时，请写明原因",
                         observations="只记观察到的事实，解释请填入下方结论")
            w.setPlaceholderText(hints.get(key, ""))
            if isinstance(w,QPlainTextEdit):
                w.setTabChangesFocus(True)
                w.setFixedHeight(98 if key in ("notes","steps","observations","conclusion") else 68)
            else:
                w.setMaxLength(max(32767, len(joined(value))*2))
            w.textChanged.connect(lambda *_:self.edited.emit())
        w.setObjectName(objname)
        w.setMinimumWidth(96)
        self.fields[key] = w
        return w

    def param_tab(self, key, title):
        box = page(self, title)
        table = StructuredTable(key, self.data.get(key) or [])
        self.fields[key] = table
        table.edited.connect(self.edited.emit)
        box.addLayout(table.bar(key))
        box.addWidget(table,1)

    def plan_tabs(self):
        box = page(self, "变量与分组")
        self.form(box,[("groups", "实验分组", "-")])
        box.addWidget(label("填写自变量、因变量、控制变量；多个水平用逗号分隔。请在「实验矩阵」预览组合。", "muted", True))
        table = StructuredTable("variables", self.data.get("variables") or [])
        self.fields["variables"] = table
        table.edited.connect(self.edited.emit)
        box.addLayout(table.bar("variables"))
        box.addWidget(table,1)
        box = page(self, "实验矩阵")
        self.matrix = MatrixPanel(table, self.fields["groups"], self.data.get("matrix") or [], self.host.status)
        self.fields["matrix"] = self.matrix.table
        self.matrix.table.edited.connect(self.edited.emit)
        box.addWidget(self.matrix,1)

    def values(self):
        out = {}
        for key, w in self.fields.items():
            if isinstance(w, QPlainTextEdit):
                value = w.toPlainText().strip()
            elif isinstance(w,QComboBox):
                value = w.currentText().strip() if w.isEditable() else w.currentData()
            elif isinstance(w,QLineEdit):
                value = w.text().strip()
                if key in ("groups","tags"):
                    value = terms(value)
            else:
                value = w.values()
            out[key] = value
        return out

    def changes(self):
        new = self.values()
        # Never rewrite typed fields, historic notes or structured numbers untouched by this edit.
        return {k:v for k,v in new.items() if v!=self.original.get(k)} if self.data.get("id") else new

