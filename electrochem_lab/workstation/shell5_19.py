"""5.19: both Lab and Data enter the same explicit, atomic import review."""
from pathlib import Path

from PySide6.QtWidgets import QDialog, QFileDialog, QPlainTextEdit

from .analysis_page import prepare_display_traces
from .dialogs import sized_dialog
from .dialogs519 import ImportReview519, column_letter
from .profile5_19 import SUFFIX, VERSION, settings_dir
from .service5_19 import Workstation519
from .shell5_18 import MainWindow518
from .theme import action, row, vertical


def source_details(dataset, service):
    m=dataset.get("mapping") or {}
    src=dataset.get("source") or {}
    old="原映射未记录"
    sheet=m.get("sheet") or (old if str(src.get("path","")).lower().endswith(".xlsx") else "文本（不适用）")
    lines=["工作表："+str(sheet)]
    for k in ("x","y"):
        i=m.get(k)
        col=column_letter(i) if type(i) is int and i>=0 else "?"
        header=m.get(k+"_header") or ("原文件无表头" if m.get("mapping_version") else old)
        lines.append(f"{k.upper()} · {col} · {header}  |  "
                     f"{m.get(k+'_source_unit') or '源单位未记录'} → {m.get(k+'_unit') or '目标单位未记录'}")
    link=service.project.get("lab52",{}).get("dataset_links",{}).get(dataset["id"],{})
    lines+=["映射版本："+(m.get("mapping_version") or old),
            "来源路径："+str(src.get("path") or old),"SHA-256："+str(src.get("sha256") or old),
            "数据集 ID："+str(dataset["id"]),"实验 ID："+str(dataset.get("experiment_id") or "未绑定"),
            "当前正式采集 ID："+str(link.get("acquisition_id") or "未绑定正式采集")]
    return lines


# Inherit the existing workspace, including all filters, identity and analysis behavior.
class DataPage519(MainWindow518.spaces["data"][2]):
    def __init__(self,host):
        super().__init__(host)
        self.source_button=action("mappedSource519","工作表与原始列详情",self.show_mapping)
        self.source.parentWidget().layout().addWidget(self.source_button)
        self.source_button.setEnabled(False)

    def _select(self,index):
        super()._select(index)
        ds=self.model.ds
        if hasattr(self,"source_button"): self.source_button.setEnabled(bool(ds))
        if not ds:return
        lines=source_details(ds,self.host.service)
        self.meta.setText(f"{len(ds['x']):,} 点  |  "+lines[0]+"\n"+lines[1]+"\n"+lines[2])
        self.meta.setToolTip("\n".join(lines)+"\n"+"；".join(ds.get("warnings",[])))

    def show_mapping(self):
        ds=self.model.ds
        if not ds:return
        d=QDialog(self);d.setWindowTitle("工作表、原始列与来源（已存映射）")
        body=vertical(d)
        text=QPlainTextEdit();text.setObjectName("savedMapping519")
        text.setReadOnly(True);text.setPlainText("\n".join(source_details(ds,self.host.service)+
                                ["质量提示："+("；".join(ds.get("warnings",[])) or "无")]))
        body.addWidget(text)
        body.addLayout(row(None,action("closeSource519","关闭",d.accept)))
        sized_dialog(d,675,410);d.exec()


class MainWindow519(MainWindow518):
    version=VERSION
    project_suffix=SUFFIX
    project_filter="科研工作站 5.17–5.19 工程 (*.ecl5_17)"
    workstation_type=Workstation519
    spaces={**MainWindow518.spaces,"data":("数据","数据中心",DataPage519)}

    def __init__(self,state_dir=None,prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(),prompt_recovery=prompt_recovery)

    def choose_import(self):
        if self.busy or not self._lab_flush():return False
        if not self.service.experiments:
            self.navigate("lab");self.lab.new_object("record")
            self.status("请先登记本次实验，再核对文件和采集。");return False
        paths=QFileDialog.getOpenFileNames(self,"选择待核对的实验文件","",
            "可导入文件 (*.csv *.txt *.tsv *.xlsx);;Excel 工作簿 (*.xlsx);;仪器文本 (*.csv *.txt *.tsv)")[0]
        return self.open_import_review(paths) if paths else False

    def open_import_review(self,paths):
        if self.busy or not paths or not self._lab_flush():return False
        dlg=ImportReview519(self,list(paths),self.current_eid)
        if not dlg.exec() or not dlg.result_ids:return False
        ids=list(dlg.result_ids);eid=dlg.eid
        self.current_eid=eid
        self.data.set_experiment(eid)
        self.autosave_timer.start()
        def display(traces):
            self.analysis.chart.cache.update(traces)
            self.analysis.refresh(ids=ids)
            self._analysis_initialized=True
            self.navigate("data")
            self.status(f"已核对并导入 {len(ids)} 份；来源可在数据中心回查。")
        def failed(exc):
            self.navigate("data")
            self.status("数据已导入，但绘图缓存未完成："+str(exc),True)
        return self.run("准备已导入数据的显示",lambda:prepare_display_traces(self.service.project,ids),display,failed)
