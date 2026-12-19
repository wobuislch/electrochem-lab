"""Local, explicit file/sheet/acquisition review. Jobs never touch a QWidget off-thread."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event

from PySide6.QtCore import QObject, Qt, Signal, Slot, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFormLayout, QGridLayout,
    QHeaderView, QInputDialog, QMessageBox, QLineEdit, QPlainTextEdit, QScrollArea, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget)
from . import import519 as api
from .dialogs import FILE_FIELDS, combo, parse_c, sized_dialog, textfield
from .theme import action, grid, label, row, vertical

_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ECL-import-review")


def column_letter(index):
    value = int(index) + 1
    out = ""
    while value > 0:
        value, rem = divmod(value - 1, 26)
        out = chr(65 + rem) + out
    return out


def _name(obj):
    return str(obj.get("code") or obj.get("name") or "未命名")


def _identity(obj, peers=()):
    ident=str(obj["id"]); n=min(len(ident),10)
    other=[str(x["id"]) for x in peers if x["id"]!=obj["id"] and _name(x)==_name(obj)]
    while n<len(ident) and any(x.startswith(ident[:n]) for x in other): n+=1
    return _name(obj) + " · " + ident[:n]


def _set_combo(box, choices, value):
    box.clear()
    for title, data in choices:
        box.addItem(str(title), data)
    box.setCurrentIndex(box.findData(value))


class _Relay(QObject):
    ready = Signal(object, object, object)


@dataclass
class FileReview:
    path: str
    cat: dict | None = None
    mapping: dict = field(default_factory=dict)
    metadata: dict = field(default_factory=dict)
    autofill: dict = field(default_factory=dict)
    aid: object = None
    preview: dict | None = None
    columns: list = field(default_factory=list)
    locked_chi: bool = False
    token: object = None
    revision: int = 0
    task: object = None
    pending: str = ""
    error: str = ""
    bad_sheets: set = field(default_factory=set)


class ImportReview519(QDialog):
    """One row per file; selection never implies verification or scientific inclusion."""
    def __init__(self, host, paths, eid):
        super().__init__(host)
        self.setWindowTitle("导入前核对 · 工作表与采集")
        self.setObjectName("ImportReview519")
        self.host = host
        self.service = host.service
        self.entries = [FileReview(str(p)) for p in paths]
        self.eid = eid
        self.context = None
        self.result_ids = []
        self.loading = False
        self.closed = False
        self.committing = False
        self.cancel_event = Event()
        self.relay = _Relay(self)
        self.relay.ready.connect(self._received, Qt.ConnectionType.QueuedConnection)
        self.active_row = -1
        self.body = vertical(self, 12, 5)
        self.experiment = combo("experiment519")
        for e in self.service.experiments:
            self.experiment.addItem(_identity(e,self.service.experiments), e["id"])
            self.experiment.setItemData(self.experiment.count()-1,_name(e)+" · "+e["id"],Qt.ItemDataRole.ToolTipRole)
        self.experiment.setCurrentIndex(self.experiment.findData(eid))
        self.body.addLayout(row(label("逐份核对导入","title"), None, label("实验"), self.experiment))
        self.table = grid("files519", ["文件", "工作表", "原始 X / Y", "采集 · 样品 / 电极", "核对状态"])
        self.table.setRowCount(len(paths))
        self.table.setSortingEnabled(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setMinimumHeight(66)
        self.table.setMaximumHeight(min(155, max(70, 35+len(paths)*27)))
        for j, width in enumerate((130,100,160,184,140)):
            self.table.setColumnWidth(j,width)
        self.body.addWidget(self.table)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("tabs519")
        self.body.addWidget(self.tabs,1)
        page = self._page("工作表和列")
        self.sheet = combo("sheet519")
        self.method = combo("method519", ["", "i-t","OCP"])
        self.method.setEditable(True)
        page.addLayout(row(label("工作表"),self.sheet,label("方法"),self.method,
                           action("reread519","重读本文件",self.reread)))
        ax = QGridLayout()
        for j,s in enumerate(("轴","原始列","来源单位","目标单位")):
            ax.addWidget(label(s,"muted"),0,j)
        self.axes = {}
        for r,k in enumerate("xy",1):
            K = k.upper()
            col=combo("axis"+K+"519")
            src=textfield("source"+K+"519")
            tgt=textfield("target"+K+"519")
            self.axes[k]=(col,src,tgt)
            for j,w in enumerate((label(K),col,src,tgt)):
                ax.addWidget(w,r,j)
            col.currentIndexChanged.connect(lambda n,k=k:self._column(k))
            src.textChanged.connect(lambda s,k=k:self._unit(k+"_source_unit",s))
            tgt.textChanged.connect(lambda s,k=k:self._unit(k+"_unit",s))
        ax.setColumnStretch(1,3); ax.setColumnStretch(2,1); ax.setColumnStretch(3,1)
        page.addLayout(ax)
        self.sample=grid("sample519",["预览（未核对）"])
        self.sample.setMinimumHeight(92); self.sample.setMaximumHeight(154)
        page.addWidget(self.sample)
        self.metrics=label("","muted",True)
        self.metrics.setObjectName("counts519")
        page.addWidget(self.metrics)
        self.warnings=label("","muted",True)
        self.warnings.setObjectName("warnings519")
        self.warnings.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        page.addWidget(self.warnings)
        page.addStretch()
        page=self._page("采集与元数据")
        self.acq=combo("acquisition519")
        page.addWidget(label("按当前实验的登记编号关联。可不绑定作探索；不等于已确认独立重复。","muted",True))
        form=QFormLayout(); form.addRow("正式采集", self.acq)
        self.fields={}
        for k,caption in zip(FILE_FIELDS,("手填采集编号","样品编号","电极编号","浓度","浓度单位")):
            w=textfield("field519_"+k)
            w.textChanged.connect(lambda v,k=k:self._meta(k,v))
            self.fields[k]=w
            form.addRow(caption,w)
        page.addLayout(form)
        page.addWidget(action("batchMetadata519","批量填写所选行的共用字段…",self._fill_batch))
        page.addStretch()
        page=self._page("来源详情")
        self.details=QPlainTextEdit()
        self.details.setObjectName("details519");self.details.setReadOnly(True)
        page.addWidget(self.details,1)
        self.row_status=label("","muted",True); self.row_status.setObjectName("rowStatus519")
        self.body.addWidget(self.row_status)
        self.batch_status=label("","section",True);self.batch_status.setObjectName("batchStatus519")
        self.body.addWidget(self.batch_status)
        self.cancel_button=action("cancel519","取消",self.reject)
        self.review_button=action("reviewRow519","核对本文件",self.review_current)
        self.commit_button=action("importCommit519","确认整批导入",self.commit,role="primary")
        self.body.addLayout(row(self.cancel_button,None,self.review_button,self.commit_button))
        self.table.currentCellChanged.connect(self._select)
        self.sheet.currentIndexChanged.connect(self._sheet)
        self.method.currentTextChanged.connect(self._method)
        self.acq.currentIndexChanged.connect(self._acq)
        self.experiment.currentIndexChanged.connect(self._switch_experiment)
        self._bind_context()
        if self.context is not None:
            for i in range(len(self.entries)):
                self._catalog(i)
        if self.entries:
            self.table.setCurrentCell(0,0)
        self._paint()
        sized_dialog(self,960,700)

    def _page(self,name):
        area=QScrollArea(); area.setWidgetResizable(True)
        widget=QWidget(); area.setWidget(widget)
        self.tabs.addTab(area,name)
        return vertical(widget,7,6)

    def _bind_context(self):
        e = self.experiment.currentData()
        self.eid=e
        self.context=None
        self.context_error=""
        if not e:
            self.context_error="请选择关联实验。"
            return
        try:
            self.context=api.batch_context(self.service,e,[entry.path for entry in self.entries])
        except Exception as exc:
            self.context_error=str(exc)

    def _switch_experiment(self,*_):
        if self.loading or self.committing:
            return
        self._bind_context()
        self.commit_error=''
        for i,ent in enumerate(self.entries):
            ent.aid=None;ent.metadata.clear();ent.autofill.clear();ent.token=None
            if ent.cat is not None:
                sheet=ent.mapping.get('sheet'); ent.mapping={'method': self._default_method()}
                if sheet: ent.mapping['sheet']=sheet
                ent.columns=[];ent.locked_chi=False
                self._schedule_preview(i)
        self._paint()

    def _job(self,key,fn):
        future=_POOL.submit(fn)
        relay=self.relay
        def finished(f):
            if f.cancelled(): return
            try: value,err=f.result(),None
            except Exception as exc: value,err=None,str(exc)
            try: relay.ready.emit(key,value,err)
            except RuntimeError: pass  # The receiving dialog was already destroyed.
        future.add_done_callback(finished)
        return future

    def _invalidate(self,r):
        ent=self.entries[r]
        if self.context and ent.token is not None:
            try: api.invalidate_row(self.service,self.context,ent.path)
            except ValueError as exc:self.context_error=str(exc)
        ent.revision+=1
        if ent.task is not None: ent.task.cancel()
        ent.task=None;ent.pending="";ent.token=None;ent.error=""
        return ent

    def _catalog(self,r):
        ent=self._invalidate(r)
        ent.cat=None;ent.mapping.clear();ent.preview=None;ent.columns.clear()
        ent.bad_sheets.clear();ent.locked_chi=False
        ent.pending="catalog"
        path=ent.path
        ent.task=self._job((r,ent.revision,"catalog"),lambda:api.catalog(path))

    def reread(self):
        if self.active_row>=0 and not self.committing:
            self._catalog(self.active_row)
            self._paint()

    def _schedule_preview(self,r,delay=0):
        ent=self._invalidate(r)
        ent.preview=None
        if ent.cat is None: return
        if ent.cat["kind"]=="xlsx" and not ent.mapping.get("sheet"):
            self._paint();return
        ent.pending="preview"
        revision=ent.revision
        def start():
            if self.closed or ent.revision!=revision: return
            cat=ent.cat; mapping=dict(ent.mapping)
            ent.task=self._job((r,revision,"preview"),lambda:api.preview(cat,mapping))
        if delay: QTimer.singleShot(delay,start)
        else: start()
        self._paint()
    @Slot(object,object,object)
    def _received(self,key,value,err):
        if self.closed: return
        r,revision,stage=key
        if stage=="commit":
            self.committing=False
            if err:
                # No authorization is reused after failed final verification.
                for ent in self.entries: ent.token=None
                self.commit_error=err
                failed_row=None
                for i,entry in enumerate(self.entries):
                    exact=(entry.cat or {}).get("path")
                    # Match only a full service-qualified path followed by its separator.
                    if exact and err.startswith(str(exact)+"："):
                        failed_row=i;entry.error=err[len(str(exact))+1:]
                        if any(w in entry.error for w in ("文件已改变","来源改变","无法读取","文件缺失","文件大小已变化")):
                            entry.cat=None;entry.preview=None;entry.columns=[];entry.mapping={}
                            entry.locked_chi=False;entry.aid=None;entry.metadata.clear();entry.autofill.clear()
                            entry.error+=" 请点「重读本文件」，重新选表并确认采集。"
                        break
                self.tabs.setEnabled(True);self.experiment.setEnabled(True);self.table.setEnabled(True)
                if failed_row is not None:
                    self.table.setCurrentCell(failed_row,0)
                    self.tabs.setCurrentIndex(0)
                self.cancel_button.setText("取消")
                self._paint()
            else:
                self.result_ids=list(value)
                self.closed=True
                self.accept()
            return
        ent=self.entries[r]
        if revision!=ent.revision or ent.pending!=stage: return
        ent.pending="";ent.task=None
        if err:
            ent.error=err
            if stage=="preview" and not ent.columns and ent.mapping.get("sheet"):
                ent.bad_sheets.add(ent.mapping["sheet"])
        elif stage=="catalog":
            ent.cat=value
            m=self._default_method()
            ent.mapping={"method":m} if m else {}
            sheets=value.get("sheets",[])
            if len(sheets)==1 and sheets[0].get("state","visible")=="visible":
                ent.mapping["sheet"]=sheets[0]["name"]
            self._schedule_preview(r)
        elif stage=="preview":
            ent.preview=value
            ent.columns=list(value["columns"])
            ent.locked_chi=bool(value.get("chi"))
            ent.error=""
            for k in ("x","y","x_source_unit","y_source_unit","x_unit","y_unit","method"):
                if value.get(k) not in (None,""): ent.mapping[k]=value[k]
            if value.get("sheet"):
                ent.bad_sheets.discard(value["sheet"])
        elif stage=="review":
            ent.token=value; ent.error=""
        self._paint()

    def _default_method(self):
        e=next((x for x in self.service.experiments if x["id"]==self.eid),{})
        return str(e.get("method") or "")

    def _select(self,r,*_):
        if self.loading: return
        self.active_row=r
        self._paint()

    def _sheet(self,*_):
        if self.loading or self.active_row<0 or self.committing: return
        ent=self.entries[self.active_row]
        if ent.cat is None:return
        name=self.sheet.currentData()
        m=self._default_method()
        ent.mapping={"method":m} if m else {}
        if name: ent.mapping["sheet"]=name
        ent.columns=[];ent.locked_chi=False
        self.commit_error=""
        self._schedule_preview(self.active_row)

    def _column(self,k):
        if self.loading or self.active_row<0 or self.committing: return
        ent=self.entries[self.active_row]
        idx=self.axes[k][0].currentData()
        if idx is None:return
        ent.mapping[k]=idx
        for side in ("_unit","_source_unit"):
            ent.mapping.pop(k+side,None)
        self.commit_error=""
        self._schedule_preview(self.active_row)

    def _unit(self,key,value):
        if self.loading or self.active_row<0 or self.committing: return
        ent=self.entries[self.active_row]
        ent.mapping[key]=value
        self.commit_error=""
        self._schedule_preview(self.active_row,180)

    def _method(self,method):
        if self.loading or self.active_row<0 or self.committing:return
        ent=self.entries[self.active_row];ent.mapping["method"]=method
        self.commit_error=""
        self._schedule_preview(self.active_row,160)

    def _metadata_changed(self,ent):
        if ent.pending=="review":
            self._invalidate(self.active_row)
        if self.context and ent.token is not None:
            try: api.invalidate_row(self.service,self.context,ent.path)
            except ValueError as exc: self.context_error=str(exc)
        ent.token=None
        if ent.preview is not None: ent.error=""
        self.commit_error=""

    def _meta(self,key,value):
        if self.loading or self.active_row<0 or self.committing:return
        ent=self.entries[self.active_row]
        self._metadata_changed(ent)
        ent.metadata[key]=value
        ent.autofill.pop(key,None)
        self._paint()

    def _fill_batch(self):
        if self.committing:return
        indices=sorted({idx.row() for idx in self.table.selectionModel().selectedRows()})
        if not indices:return
        keys={"浓度":"concentration","浓度单位":"concentration_unit","样品编号":"sample_id","电极编号":"electrode_id"}
        chosen,ok=QInputDialog.getItem(self,"批量填写共用字段",f"仅更新选中的 {len(indices)} 行（Ctrl / Shift 可多选）：",list(keys),0,False)
        if not ok:return
        val,ok=QInputDialog.getText(self,"批量填写共用字段",chosen+"（不会复制工作表、正式采集或核对授权）")
        if not ok:return
        if QMessageBox.question(self,"核对更新范围",f"将 {len(indices)} 行的{chosen}设为：{val or '空'}？这些行须重新核对。",
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        self.apply_shared_metadata(indices,keys[chosen],val)
    
    def apply_shared_metadata(self,indices,key,value):
        if self.committing or key not in {"concentration","concentration_unit","sample_id","electrode_id"}:return
        for idx in set(indices):
            if not 0<=idx<len(self.entries):continue
            ent=self.entries[idx]
            self._metadata_changed(ent);ent.metadata[key]=str(value);ent.autofill.pop(key,None)
        self._paint()

    def _acq(self,*_):
        if self.loading or self.active_row<0 or self.committing:return
        ent=self.entries[self.active_row]
        self._metadata_changed(ent)
        for k,v in ent.autofill.items():
            if ent.metadata.get(k)==v: ent.metadata.pop(k,None)
        ent.autofill.clear();ent.aid=self.acq.currentData()
        if ent.aid:
            try:
                a=self.service.lab.get("acquisition",ent.aid)
                values={"acquisition_id":str(a.get("code") or ent.aid)}
                for k in ("sample","electrode"):
                    obj_id=a.get(k+"_id")
                    if obj_id:
                        obj=self.service.lab.get(k,obj_id)
                        values[k+"_id"]=str(obj.get("code") or obj_id)
                for k,v in values.items():
                    if not ent.metadata.get(k):
                        ent.metadata[k]=v;ent.autofill[k]=v
            except Exception as exc:
                ent.error=str(exc)
        self._paint()

    def review_current(self):
        r=self.active_row
        if r<0 or self.committing:return
        ent=self.entries[r]
        if ent.pending or ent.preview is None or not self.context:return
        ent.token=None
        try:
            # A displayed registration label is an expectation, not manual input.
            # Ownership is event-tracked (_acq / _meta), never guessed by string equality.
            md={k:v.strip() for k,v in ent.metadata.items() if v.strip() and k not in ent.autofill}
            if "concentration" in md:
                md["concentration"]=parse_c(md["concentration"])
            ctx=self.context; svc=self.service; prev=ent.preview; aid=ent.aid
            ent.error="";self.commit_error=""
            ent.token=api.review(svc,ctx,prev,md,aid,displayed_labels=ent.autofill)
        except Exception as exc: ent.pending="";ent.error=str(exc)
        self._paint()

    def _conflict(self):
        if len(self.entries)<2:return ""
        reference=None
        for ent in self.entries:
            p=ent.preview
            if p is None:continue
            k=(p["x"],p["y"],*p["source_headers"],*(p.get(key) for key in ("x_source_unit","y_source_unit","x_unit","y_unit","method")))
            if reference is None:reference=k
            elif k!=reference:
                return Path(ent.path).name+" 的 X/Y 列位置、原始表头、单位或方法不同；请核对或分批导入。"
        return ""

    def commit(self):
        if self.committing or self.closed:return
        if not self.entries or not self.context or self._conflict() or any(e.token is None or e.pending for e in self.entries):
            return
        try: api.validate_batch(self.service,self.context,[e.token for e in self.entries])
        except ValueError as exc:
            self.commit_error=str(exc);self._paint();return
        self.committing=True; self.cancel_event.clear()
        self.tabs.setEnabled(False);self.experiment.setEnabled(False);self.table.setEnabled(False)
        self.cancel_button.setText("取消提交")
        self._paint()
        svc=self.service;ctx=self.context;tokens=[e.token for e in self.entries]
        stop=self.cancel_event
        self._job((-1,0,"commit"),lambda:api.confirm(svc,ctx,tokens,should_cancel=stop.is_set))

    def reject(self):
        if self.committing:
            self.cancel_event.set()
            self.batch_status.setText("已请求取消，正在等待事务返回。")
            return
        self.closed=True
        if self.context: api.cancel_context(self.service,self.context)
        for ent in self.entries:
            if ent.task is not None:ent.task.cancel()
        super().reject()

    def _title(self,e):
        if e.pending=="catalog":return "读取目录…"
        if e.pending=="preview":return "更新预览…"
        if e.pending=="review":return "核对中…"
        if e.error:return "阻断："+e.error
        if e.cat is None:return "无可用目录"
        if e.cat["kind"]=="xlsx" and not e.mapping.get("sheet"):return "待选表"
        if e.token is not None:return "已核对" if e.aid else "已核对 · 探索"
        return "待核对" if e.preview is not None else "待映射"

    @staticmethod
    def _set_text(widget, value):
        if widget.text()!=str(value): widget.setText(str(value))

    def _paint(self):
        if self.closed: return
        self.loading=True
        try:
            n_ok=0;selected_sheets=0
            for i,e in enumerate(self.entries):
                p=e.preview
                if e.token is not None:n_ok+=1
                name=e.mapping.get("sheet")
                if name:selected_sheets+=1
                rawcol=" / ".join(column_letter(p[k])+" "+p["columns"][p[k]] for k in ("x","y")) if p else "—"
                av=e.metadata.get("acquisition_id") or ""
                av=(av+" · "+str(e.aid)[:8]) if e.aid else "待核 · 未绑定"
                identity=av+" / "+(e.metadata.get("sample_id") or "—")+" / "+(e.metadata.get("electrode_id") or "—")
                status=self._title(e)
                for j,s in enumerate((Path(e.path).name, name or ("文本" if e.cat and e.cat["kind"]!="xlsx" else "—"),
                                      rawcol,identity,status)):
                    cell=self.table.item(i,j)
                    if cell is None:
                        cell=QTableWidgetItem()
                        self.table.setItem(i,j,cell)
                    cell.setText(str(s));cell.setToolTip(e.path if j==0 else str(s))
            missing=sum(e.aid is None for e in self.entries)
            issue=self.context_error or self._conflict() or getattr(self,"commit_error","")
            if n_ok==len(self.entries) and n_ok and not self.committing and not issue:
                try: api.validate_batch(self.service,self.context,[e.token for e in self.entries])
                except ValueError as exc: issue=str(exc)
            self.commit_button.setEnabled(not issue and bool(self.entries) and not self.committing and not self.context_error and
                        n_ok==len(self.entries) and not self._conflict() and self.context is not None)
            self.batch_status.setText("提交中：重新核对每份文件与采集…" if self.committing else
                       f"共 {len(self.entries)} 份 · 已选工作表 {selected_sheets} · 已核对 {n_ok}/{len(self.entries)} · 未绑定正式采集 {missing}"
                       +("  ｜  "+issue if issue else ""))
            r=self.active_row
            if not 0<=r<len(self.entries):
                self.review_button.setEnabled(False);return
            e=self.entries[r];p=e.preview
            self.row_status.setText("本文件："+self._title(e))
            self.row_status.setToolTip(self.row_status.text())
            self.review_button.setEnabled(bool(p is not None and self.context is not None and not e.pending and not self.committing))
            self.review_button.setText("重新核对本文件" if e.token is not None else "核对本文件")
            if e.cat and e.cat["kind"]=="xlsx":
                opts=[("请选择工作表",None)]
                for item in e.cat["sheets"]:
                    title=item["name"]
                    extra=[]
                    if item.get("state")=="nonworksheet":extra.append("非数据工作表 · 不可导入")
                    elif item.get("state","visible")!="visible":extra.append("隐藏")
                    if title in e.bad_sheets:extra.append("无可用预览")
                    opts.append((title+("（"+"、".join(extra)+"）" if extra else ""),title))
                self.sheet.setEnabled(True)
            else:
                opts=[("文本：无工作表" if e.cat else "读取文件目录后可选",None)]
                self.sheet.setEnabled(False)
            _set_combo(self.sheet,opts,e.mapping.get("sheet"))
            for item in (e.cat or {}).get("sheets",[]):
                if item.get("state")=="nonworksheet":
                    option=self.sheet.model().item(self.sheet.findData(item["name"]))
                    if option: option.setEnabled(False)
            self.method.setEnabled(not e.locked_chi)
            method=str(e.mapping.get("method") or "")
            if self.method.currentText()!=method: self.method.setCurrentText(method)
            for k,(col,src,tgt) in self.axes.items():
                _set_combo(col,[(column_letter(j)+" · "+str(c),j) for j,c in enumerate(e.columns)],e.mapping.get(k))
                col.setEnabled(bool(e.columns) and not e.locked_chi)
                self._set_text(src,e.mapping.get(k+"_source_unit",""))
                self._set_text(tgt,e.mapping.get(k+"_unit",""))
                src.setEnabled(bool(e.columns) and not e.locked_chi);tgt.setEnabled(bool(e.columns))
            records=[a for a in self.service.lab.list("acquisition") if a.get("experiment_id")==self.eid]
            _set_combo(self.acq,[("未绑定正式采集 · 仅供探索",None)]+[(_identity(a,records),a["id"]) for a in records],e.aid)
            for j,a in enumerate(records,1): self.acq.setItemData(j,_name(a)+" · "+a["id"],Qt.ItemDataRole.ToolTipRole)
            for k,w in self.fields.items():
                self._set_text(w,e.metadata.get(k,""))
                if k in ("acquisition_id","sample_id","electrode_id"):
                    w.setToolTip("由所选采集自动填写" if k in e.autofill else
                                 ("手动填写，不能在更正时自动替换" if e.metadata.get(k) else "未填写"))
            self.sample.clearContents();self.sample.setRowCount(0)
            self.sample.setColumnCount(2)
            if p:
                cols=p["columns"]; ix=p["x"];iy=p["y"]
                self.sample.setHorizontalHeaderLabels(["原值 "+column_letter(ix)+" · "+cols[ix],"原值 "+column_letter(iy)+" · "+cols[iy]])
                sample=p.get("rows",[])[:4]
                self.sample.setRowCount(len(sample))
                for n,vals in enumerate(sample):
                    for j,c in enumerate((ix,iy)):
                        val=vals[c] if c<len(vals) and vals[c] not in (None,"") else "缺失"
                        cell=QTableWidgetItem(str(val));cell.setToolTip(str(val));self.sample.setItem(n,j,cell)
                self.sample.setColumnWidth(0,180)
                def pair(v):return " / ".join(str(i) if i is not None else "缺失" for i in v) if isinstance(v,(tuple,list)) else str(v)
                self.metrics.setText(f"数据行 {p.get('row_count','—')} · 有效数值对 {p.get('usable_count','—')}　"
                    f"首 / 末有效对（映射后 {p.get('x_unit') or '?'} / {p.get('y_unit') or '?'}）：{pair(p.get('first_pair','—'))}；{pair(p.get('last_pair','—'))}")
                self.warnings.setText("；".join(p.get("warnings") or []))
            else:
                self.sample.setHorizontalHeaderLabels(["X 预览","Y 预览"])
                self.metrics.setText("未获得当前映射的有效预览。")
                self.warnings.setText("")
            src=e.cat or {}
            target=next((x for x in self.service.experiments if x["id"]==self.eid),{})
            bound=next((a for a in records if a["id"]==e.aid),{})
            unit_info="；".join(k.upper()+" "+str(e.mapping.get(k+"_source_unit") or "?")+" → "+str(e.mapping.get(k+"_unit") or "?") for k in ("x","y"))
            self.details.setPlainText("来源路径："+e.path+"\nSHA-256："+str(src.get("sha256") or "未读取")+
                "\n文件字节："+str(src.get("size_bytes","—"))+"\n当前实验："+str(target.get("name") or "—")+
                "\n实验 ID："+str(self.eid or "未选")+"\n正式采集 ID："+str(e.aid or "未绑定")+
                "\n样品 ID："+str(bound.get("sample_id") or "未记录")+"\n电极 ID："+str(bound.get("electrode_id") or "未记录")+
                "\n来源 / 目标单位："+unit_info+"\n核对状态："+self._title(e))
        finally: self.loading=False
