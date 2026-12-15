"""Phase 5.2 desktop: full scientific workspace with an ELN-first Lab."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QInputDialog, QTableWidgetItem

from .analysis_page import prepare_display_traces
from .dialogs import ImportDialog, combo
from .lab_page52 import HomePage52, LabPage52
from .profile52 import SUFFIX, VERSION, settings_dir
from .service52 import Workstation52
from .shell import MainWindow, SPACES
from .theme import action, label, row


class ImportDialog52(ImportDialog):
    def __init__(self, host, paths, preview, eid):
        super().__init__(host,paths,preview,eid)
        self.lab=host.service.lab
        self.meta.setColumnCount(7)
        self.meta.setHorizontalHeaderItem(6,QTableWidgetItem("已登记采集（可选）"))
        self.meta.setColumnWidth(6,210)
        bulk=row(label("批量填写 · 先选中表中需要修改的行；未选则填写全部。","muted",True),None,
                 action("importBatchFill52","批量填写",self._fill_batch,"edit"))
        self.form.insertLayout(max(0,self.form.count()-1),bulk)
        self.experiment.currentIndexChanged.connect(self._refresh_context)
        self._refresh_context()
        self.setMinimumWidth(650)

    def _fill_batch(self):
        columns={"样品编号":2,"电极编号":3,"浓度":4,"浓度单位":5}
        key, ok=QInputDialog.getItem(self,"批量填写", "字段", list(columns),0,False)
        if not ok:
            return
        value,ok=QInputDialog.getText(self,"批量填写",f"{key}（仅更新导入预览，确认前可逐行改）")
        if ok:
            rows={i.row() for i in self.meta.selectedIndexes()} or set(range(len(self.paths)))
            for k in rows:
                self.meta.item(k,columns[key]).setText(value)

    def _refresh_context(self,*_):
        if hasattr(self,"contexts"):
            for i in range(len(self.paths)):
                self._prefill(i,None)
        records=[a for a in self.lab.list("acquisition") if a.get("experiment_id")==self.experiment.currentData()]
        self.contexts=[]
        for i in range(len(self.paths)):
            box=combo(f"labAcquisition{i}")
            box.addItem("未绑定正式采集",None)
            for a in records:
                box.addItem(a.get("code") or a.get("name") or a["id"],a["id"])
            box.currentIndexChanged.connect(lambda _i,r=i,w=box:self._prefill(r,w.currentData()))
            self.meta.setCellWidget(i,6,box)
            self.contexts.append(box)

    def _prefill(self,row,aid):
        for j in (1,2,3):
            cell=self.meta.item(row,j)
            previous=cell.data(Qt.ItemDataRole.UserRole)
            if previous and cell.text()==previous:
                cell.setText("")
            cell.setData(Qt.ItemDataRole.UserRole,None)
        if not aid:
            return
        acq=self.lab.get("acquisition",aid)
        values=[acq.get("code") or aid]
        for kind in ("sample","electrode"):
            identity=acq.get(kind+"_id")
            value=self.lab.get(kind,identity) if identity else {}
            values.append(value.get("code") or identity or "")
        for j,value in enumerate(values,1):
            if value:
                cell=self.meta.item(row,j)
                if not cell.text():
                    cell.setText(str(value))
                    cell.setData(Qt.ItemDataRole.UserRole,str(value))

    def validate(self):
        super().validate()
        self.acquisition_refs=[box.currentData() for box in self.contexts]
        for md,aid in zip(self.metadata,self.acquisition_refs):
            if aid:
                a=self.lab.get("acquisition",aid)
                for key in ("replicate_id","repeat_type"):
                    if a.get(key) not in (None,""):
                        md["replicate_type" if key=="repeat_type" else key]=a[key]


class MainWindow52(MainWindow):
    version=VERSION
    project_suffix=SUFFIX
    project_filter="科研工作站 5.2 工程 (*.ecl52)"
    workstation_type=Workstation52
    spaces={**SPACES, "home":("主页","科研主页",HomePage52), "lab":("实验","实验管理",LabPage52)}

    def __init__(self,state_dir=None,prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(),prompt_recovery=prompt_recovery)
        self.statusBar().addPermanentWidget(action("phase52Trace","结果来源",self.show_analysis_trace,"search"))
        self.statusBar().addPermanentWidget(action("phase52LegacyCopy","从旧预览创建副本",self.open_legacy_project,"folder"))

    def _lab_flush(self):
        page=getattr(self,"lab",None)
        return page is None or self.space!="lab" or page.flush()

    def navigate(self,key):
        if key!="lab" and not self.busy and not self._lab_flush():
            return
        return super().navigate(key)

    def _confirm_leave(self,follow=None):
        return self._lab_flush() and super()._confirm_leave(follow)

    def save_project(self,path=None,*,as_copy=False,after=None):
        if not self.busy and not self._lab_flush():
            return False
        return super().save_project(path,as_copy=as_copy,after=after)

    def open_legacy_project(self,path=None):
        if self.busy:
            return False
        if not path:
            path=QFileDialog.getOpenFileName(self,"从 5.1/5.1.1 工程创建新副本","","旧预览工程 (*.ecl51)")[0]
        if not path:
            return False
        def load():
            return self.run("读取旧工程副本",lambda:self.service.open_legacy_copy(path),
                            lambda _:self._loaded("已创建可编辑副本。旧文件未改变；请另存 .ecl52。"))
        if self._confirm_leave(load):
            return load()
        return False

    def choose_import(self):
        if not self._lab_flush() or self.busy:
            return False
        if not self.service.experiments:
            self.navigate("lab")
            self.lab.new_object("record")
            self.status("请先登记本次实验，再导入采集文件。")
            return False
        paths=QFileDialog.getOpenFileNames(self,"导入仪器导出文件","",
             "数据文件 (*.csv *.txt *.tsv *.xlsx);;CSV (*.csv);;工作表 (*.xlsx);;文本 (*.txt *.tsv)")[0]
        if not paths:
            return False
        def ready(preview):
            dialog=ImportDialog52(self,paths,preview,self.current_eid)
            if dialog.exec():
                self.import_paths(paths,dialog.eid,dialog.mapping,dialog.metadata,expected_columns=dialog.expected_columns,
                                  expected_first_sha256=preview["sha256"],acquisition_refs=dialog.acquisition_refs)
        return self.run("读取首份文件的表头与样例",lambda:self.service.preview_file(paths[0]),ready)

    def show_trace(self,kind="record",target_id=""):
        if self.busy or not self._lab_flush():
            return
        from .lab_trace_ui import TraceDialog
        dialog=TraceDialog(self.service,self,kind=kind,target_id=target_id)
        dialog.navigate.connect(lambda obj,i:self._trace_jump(dialog,obj,i))
        dialog.exec()
        if self.service.dirty:
            self.changed()

    def _trace_jump(self, dialog, kind, identity):
        dialog.accept()
        if kind=="dataset":
            ds=next((d for d in self.service.datasets if d["id"]==identity),None)
            if ds is not None:
                self.current_eid=ds.get("experiment_id")
                self.data.set_experiment(self.current_eid)
                self.navigate("data")
                self.analysis.refresh(ids=[identity])
                self.status("已定位数据。数据中心可查看来源，分析页可查看选中曲线。")
        else:
            self.lab.open_object(kind,identity)

    def export_finished(self,path):
        self.changed(f"已导出并登记：{path}")

    def show_analysis_trace(self):
        cfg=self.service.project["settings"]
        if self.space=="analysis":
            fit=cfg.get("fit") or {}
            if self.analysis.tabs.currentIndex()==2 and fit.get("fit_id"):
                return self.show_trace("fit",fit["fit_id"])
            if cfg.get("active_run"):
                return self.show_trace("run",cfg["active_run"])
        if self.current_eid:
            return self.show_trace("record",self.current_eid)
        return self.show_trace("project",self.service.project["id"])
