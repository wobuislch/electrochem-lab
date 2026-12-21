"""R5 compositional, explicit batch workflow controls. Existing science lives in the API."""
from concurrent.futures import CancelledError
from threading import Event

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox,QComboBox,QDialog,QFormLayout,QHBoxLayout,QHeaderView,
                               QPlainTextEdit,QTabWidget,QTableWidget,QTableWidgetItem,QVBoxLayout,QWidget)
from shiboken6 import isValid

from .r5_batches import BatchWorkflows
from ..workstation.interactive_chart import unit_text
from ..workstation.research_view55 import _bounded_dialog,_button,_label
from ..workstation.resume_view520 import stamp

_ID=Qt.ItemDataRole.UserRole
_CHECK=Qt.CheckState.Checked
_PENDING_SCOPE="r5:no-confirmed-batch"
_TITLES={
    "eligible":"可执行（尚未运行）", "failed":"不可执行", "duplicate":"疑似重复，先核对",
    "formal":"已有确切正式运行", "session":"本次会话已登记，未正式保存",
    "draft":"恢复草稿中，非正式运行", "historical":"历史记录，当前不可沿用",
    "unknown":"待核，不执行",
}


def _picker(name,accessible):
    box=QComboBox()
    box.setObjectName(name)
    box.setAccessibleName(accessible)
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(14)
    return box


def _table(name,heads):
    w=QTableWidget(0,len(heads))
    w.setObjectName(name)
    w.setHorizontalHeaderLabels(heads)
    w.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    w.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    w.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    w.verticalHeader().setVisible(False)
    w.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    w.horizontalHeader().setStretchLastSection(True)
    w.setAlternatingRowColors(True)
    return w


def _readout(name):
    w=QPlainTextEdit()
    w.setObjectName(name)
    w.setReadOnly(True)
    w.setMaximumHeight(111)
    return w


def _units(a,b):
    return " / ".join(unit_text(x) if x else "未记录" for x in (a,b))


def _identity(target):
    return (f"{target.name}｜数据 {target.dataset_id}\n"
            f"实验 {target.experiment or '未记录'}｜{target.experiment_id or '未绑定'}\n"
            f"批次 {target.batch or '未记录'}｜{target.batch_id or '未绑定'}\n"
            f"采集 {target.acquisition_id or '未绑定'}｜方法 {target.method or '未记录'}\n"
            f"样品 {target.sample_id or '未绑定'}｜电极 {target.electrode_id or '未绑定'}\n"
            f"原轴 {_units(target.source_x_unit,target.source_y_unit)} → "
            f"已映射轴 {_units(target.x_unit,target.y_unit)}")


def _cell(text,tip="",*,did=None,check=False,enabled=True):
    item=QTableWidgetItem(str(text))
    item.setToolTip(tip or str(text))
    flags=Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsSelectable
    if check:
        flags|=Qt.ItemFlag.ItemIsUserCheckable
        item.setCheckState(Qt.CheckState.Unchecked)
    if not enabled:
        flags &= ~Qt.ItemFlag.ItemIsEnabled
    item.setFlags(flags)
    if did is not None:
        item.setData(_ID,did)
    return item


def _fmt(value):
    return "未记录" if value is None else (format(value,".9g") if type(value) is float else str(value))


class BatchDialog(QDialog):
    def __init__(self,host,*,api=None):
        super().__init__(host)
        self.host,self.api=host,api or BatchWorkflows(host.service)
        self.project_id=host.service.project["id"]
        self._host_epoch=host.r1_home.epoch
        self._basis=stamp(host.service)
        self._closed=False
        self._serial=0
        self._task=None
        self._stop=None
        self._progress=None
        self._preview=None
        self._methods={}
        self._targets={}
        self._eligible=frozenset()
        self._run_ids=set()
        self.outcome=None
        self.setObjectName("r5_batch_workflow_dialog")
        _bounded_dialog(self,"跨批方法复用 · 先核对、再执行",925,670)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.finished.connect(self._finished)
        box=QVBoxLayout(self)
        box.addWidget(_label("只复用本工程已有方法。请选择目的批次和实际曲线；不会沿用旧样品、电极、源文件或结论。"))
        self.tabs=QTabWidget()
        self.tabs.setObjectName("r5_batch_tabs")
        box.addWidget(self.tabs,1)

        pick=QWidget()
        pick_layout=QVBoxLayout(pick)
        form=QFormLayout()
        self.method=_picker("r5_method","明确选择工作流")
        self.batch=_picker("r5_batch","明确选择目的制备批次")
        self.method.addItem("请选择方法（不自动代选）",None)
        self.batch.addItem("请选择批次（不自动代选）",None)
        form.addRow("方法",self.method)
        form.addRow("目的批次",self.batch)
        pick_layout.addLayout(form)
        pick_layout.addWidget(_label("数据中心筛选及分析页勾选不会替代本表的明确选择。"
                                     "同批不同实验分别计算，不合并为一个样品或拟合。"))
        self.targets=_table("r5_targets",["纳入预检","当前曲线 · 数据编号","实验 · 采集","原轴 → 已映射轴"])
        for i,w in enumerate((70,240,210)):
            self.targets.setColumnWidth(i,w)
        pick_layout.addWidget(self.targets,1)
        self.target_info=_readout("r5_target_details")
        pick_layout.addWidget(self.target_info)
        self.tabs.addTab(pick,"① 选方法、批次和曲线")

        review=QWidget()
        review_box=QVBoxLayout(review)
        self.review_caption=_label("预检只读取，不登记运行。",name="r5_review_caption")
        review_box.addWidget(self.review_caption)
        self.rows=_table("r5_preview_rows",["批准执行","确切曲线","预检状态","预检 n / 均值 / 读点","理由 · 运行"])
        for i,w in enumerate((70,190,165,155)):
            self.rows.setColumnWidth(i,w)
        review_box.addWidget(self.rows,1)
        self.row_info=_readout("r5_preview_details")
        review_box.addWidget(self.row_info)
        self.approve=QCheckBox("已核对本次精确对象、排除项和预检警告，确认仅执行勾选的合格项")
        self.approve.setObjectName("r5_approve")
        review_box.addWidget(self.approve)
        check=QHBoxLayout()
        self.receipt_pick=_picker("r5_run_receipt_choice","明确选择已有的运行编号")
        self.receipt_pick.addItem("请选择确切运行编号",None)
        self.receipt_button=_button("核对运行保存状态","r5_read_receipt",self.check_receipt)
        self.receipt_info=_readout("r5_receipt")
        self.receipt_info.setMaximumHeight(74)
        check.addWidget(self.receipt_pick,1)
        check.addWidget(self.receipt_button)
        review_box.addLayout(check)
        review_box.addWidget(self.receipt_info)
        self.tabs.addTab(review,"② 预检、确认和运行回执")
        self.tabs.setTabEnabled(1,False)

        self.message=_label("正在读取本工程的方法和批次清单…",name="r5_batch_status")
        box.addWidget(self.message)
        footer=QHBoxLayout()
        self.preview_button=_button("预检所选（不写入）","r5_preview",self.start_preview)
        self.back_button=_button("返回调整选择","r5_back",self.go_back)
        self.run_button=_button("执行确认的合格项","r5_execute",self.execute)
        self.stop_button=_button("停止当前任务","r5_cancel_task",self.cancel_task)
        self.close_button=_button("关闭","r5_close",self.reject)
        for b in (self.preview_button,self.back_button,self.run_button,self.stop_button):
            footer.addWidget(b)
        footer.addStretch()
        footer.addWidget(self.close_button)
        box.addLayout(footer)
        self.method.currentIndexChanged.connect(self._input_changed)
        self.batch.currentIndexChanged.connect(self._batch_changed)
        self.targets.itemChanged.connect(self._input_changed)
        self.targets.itemSelectionChanged.connect(self._target_details)
        self.rows.itemChanged.connect(self._subset_changed)
        self.rows.itemSelectionChanged.connect(self._row_details)
        self.approve.toggled.connect(self._sync)
        self.receipt_pick.currentIndexChanged.connect(self._clear_receipt)
        self.tabs.currentChanged.connect(self._sync)
        self.watch=QTimer(self)
        self.watch.setInterval(120)
        self.watch.timeout.connect(self._tick)
        self.watch.start()
        self._sync()
        self._read("listing",lambda:(self.api.methods(self.project_id),self.api.targets(self.project_id)),self._set_catalog)

    def _alive(self):
        return (not self._closed and isValid(self.host) and
                self.host.r1_home.window_active(self._host_epoch) and
                self.host.service.project["id"]==self.project_id)

    def _finished(self,*_):
        self._closed=True
        self._serial+=1
        if self._stop is not None:
            self._stop.set()
        self.watch.stop()

    def reject(self):
        if self._task=="run":
            self.cancel_task()
        else:
            super().reject()

    def closeEvent(self,event):
        if self._task=="run":
            self.cancel_task()
            event.ignore()
        else:
            super().closeEvent(event)

    def _set_status(self,text):
        self.message.setText(text)
        self.message.setToolTip(text)

    def _read(self,kind,work,done):
        if self._task is not None or not self._alive() or self.host.busy:
            return False
        self._serial+=1
        request=self._serial
        born=stamp(self.host.service)
        self._task=kind
        self._sync()
        def result(value,exc):
            if not isValid(self) or not self._alive() or request!=self._serial:
                return
            stopped=bool(self._stop and self._stop.is_set())
            self._task=self._stop=self._progress=None
            if isinstance(exc,CancelledError) or stopped:
                self._set_status("预检已取消；未登记分析运行或改变选择。")
            elif born!=stamp(self.host.service):
                self._set_status("工程在核对期间改变；未展示旧结果。请关闭后重新打开。")
            elif exc:
                self._set_status("未取得本次结果："+str(exc))
            else:
                try:
                    done(value)
                except (ValueError,TypeError,AttributeError,IndexError,KeyError) as error:
                    self._set_status("回应的身份或内容待核："+str(error))
            self._sync()
        self.host._submit(work,result)
        return True

    def _set_catalog(self,result):
        methods,targets=result
        m={v.workflow_id:v for v in methods}
        d={v.dataset_id:v for v in targets}
        if len(m)!=len(methods) or len(d)!=len(targets):
            raise ValueError("方法或数据标识不唯一。未使用名称代选。")
        batches={}
        for t in targets:
            if t.batch_id:
                batches.setdefault(t.batch_id,t.batch)
        self._methods,self._targets=m,d
        for v in methods:
            self.method.addItem(f"{v.name} · …{v.workflow_id[-9:]}",v.workflow_id)
            self.method.setItemData(self.method.count()-1,
                                    "方法 ID："+v.workflow_id+"\n配方 SHA-256："+v.recipe_sha256,
                                    Qt.ItemDataRole.ToolTipRole)
        for ident,label in sorted(batches.items(),key=lambda kv:((kv[1] or "").casefold(),kv[0])):
            self.batch.addItem(f"{label or '本工程批次'} · …{ident[-9:]}",ident)
            self.batch.setItemData(self.batch.count()-1,ident,Qt.ItemDataRole.ToolTipRole)
        if any(not t.batch_id for t in targets):
            self.batch.addItem("尚未绑定批次（仅查看）",_PENDING_SCOPE)
        self._set_status("先选确切方法和目的批次；未选曲线不会计算。"
                         if methods and batches else "暂无可选方法或已登记批次。请先在本工程准备方法及曲线关联。")

    def _batch_changed(self,*_):
        selected=self.batch.currentData()
        self.targets.blockSignals(True)
        try:
            self.targets.setRowCount(0)
            for t in self._targets.values():
                if selected is None or (t.batch_id or _PENDING_SCOPE)!=selected:
                    continue
                p=self.targets.rowCount()
                self.targets.insertRow(p)
                tip=_identity(t)
                self.targets.setItem(p,0,_cell("",tip,did=t.dataset_id,
                                               check=selected!=_PENDING_SCOPE,enabled=selected!=_PENDING_SCOPE))
                self.targets.setItem(p,1,_cell(f"{t.name} · …{t.dataset_id[-9:]}",tip))
                self.targets.setItem(p,2,_cell(f"{t.experiment or '未绑定'} · "
                                             f"…{t.acquisition_id[-9:]}" if t.acquisition_id
                                             else f"{t.experiment or '未绑定'} · 采集待核",tip))
                self.targets.setItem(p,3,_cell(_units(t.source_x_unit,t.source_y_unit)+" → "+
                                             _units(t.x_unit,t.y_unit),tip))
        finally:
            self.targets.blockSignals(False)
        self.target_info.clear()
        self._input_changed()

    def _checked_ids(self,table):
        return tuple(table.item(i,0).data(_ID) for i in range(table.rowCount())
                     if table.item(i,0) is not None and table.item(i,0).checkState()==_CHECK
                     and table.item(i,0).flags()&Qt.ItemFlag.ItemIsUserCheckable)

    def check_target(self,ident,on=True):
        return self._check_in(self.targets,ident,on)

    def approve_target(self,ident,on=True):
        return self._check_in(self.rows,ident,on)

    @staticmethod
    def _check_in(table,ident,on):
        for i in range(table.rowCount()):
            item=table.item(i,0)
            if item.data(_ID)==ident and item.flags()&Qt.ItemFlag.ItemIsUserCheckable:
                item.setCheckState(_CHECK if on else Qt.CheckState.Unchecked)
                return True
        return False

    def _target_details(self):
        i=self.targets.currentRow()
        if i>=0:
            self.target_info.setPlainText(self.targets.item(i,1).toolTip())

    def _row_details(self):
        i=self.rows.currentRow()
        if i>=0:
            self.row_info.setPlainText(self.rows.item(i,4).toolTip())

    def _input_changed(self,*_):
        if self._preview is not None:
            self._discard_preview()
        self._sync()

    def _subset_changed(self,*_):
        self.approve.setChecked(False)
        self._sync()

    def _discard_preview(self):
        self._preview=None
        self._eligible=frozenset()
        self.approve.setChecked(False)
        self.tabs.setCurrentIndex(0)
        self.tabs.setTabEnabled(1,False)

    def go_back(self,*_):
        if self._task is None:
            self._discard_preview()
            self._set_status("选择保留在本工作台。再次预检才会为当前输入建立新确认。")
            self._sync()

    def _tick(self):
        if not self._alive():
            if self._task!="run" and not self._closed:
                self.reject()
            return
        if self._task in ("run","preview") and self._progress is not None:
            n,total=self._progress
            self._set_status(("已请求停止；等待安全边界。"
                              if (self._stop and self._stop.is_set()) or
                              (self._task=="run" and self.host._active_job and self.host._active_job.cancel.is_set())
                              else f"已处理 {n} / {total} 条；尚无本轮提交回执。"))
        if self._task is None and self._basis!=stamp(self.host.service):
            self._sync()

    def _sync(self,*_):
        on=self._alive() and self._task is None and not self.host.busy
        bound=on and stamp(self.host.service)==self._basis
        review=self.tabs.currentIndex()==1
        inputs=bool(self.method.currentData() and self.batch.currentData() not in (None,_PENDING_SCOPE) and
                    self._checked_ids(self.targets))
        chosen=self._checked_ids(self.rows)
        valid_subset=bool(chosen and set(chosen)<=self._eligible)
        self.preview_button.setVisible(not review)
        self.preview_button.setEnabled(bool(bound and not review and inputs))
        self.back_button.setVisible(review)
        self.back_button.setEnabled(bool(bound and review))
        self.run_button.setVisible(review)
        self.run_button.setEnabled(bool(bound and review and self._preview is not None and
                                        valid_subset and self.approve.isChecked()))
        self.approve.setEnabled(bool(bound and review and self._preview is not None and valid_subset))
        self.receipt_button.setEnabled(bool(bound and self.receipt_pick.currentData()))
        self.stop_button.setVisible(self._task in ("preview","run"))
        self.stop_button.setEnabled(bool(self._task in ("preview","run")))
        self.close_button.setEnabled(self._task!="run")
        for widget in (self.method,self.batch,self.targets,self.rows,self.receipt_pick):
            widget.setEnabled(bool(bound))
        if on and not bound:
            self._set_status("本窗口的工程、保存或编辑世代已变化；旧预检不能执行。请重新打开。")

    def _progress_update(self,n,total):
        self._progress=(n,total)

    def start_preview(self,*_):
        if not self.preview_button.isEnabled():
            return
        method,batch=self.method.currentData(),self.batch.currentData()
        ids=self._checked_ids(self.targets)
        self._stop=Event()
        event=self._stop
        self._set_status("正在按冻结方法核对指定曲线；不写入工程。")
        def work():
            return self.api.preview(self.project_id,method,batch,ids,should_cancel=event.is_set,
                                    on_progress=self._progress_update)
        def show(p):
            if ((p.project_id,p.workflow_id,p.batch_id)!=(self.project_id,method,batch)
                    or {r.target.dataset_id for r in p.rows}!=set(ids) or len(p.rows)!=len(ids)):
                raise ValueError("返回的预检与明确选择不一致。")
            self._preview=p
            self._show_preview(p)
        if not self._read("preview",work,show):
            self._stop=None

    def _add_run(self,rid):
        if rid and rid not in self._run_ids:
            self._run_ids.add(rid)
            self.receipt_pick.addItem("运行 …"+rid[-12:],rid)
            self.receipt_pick.setItemData(self.receipt_pick.count()-1,rid,Qt.ItemDataRole.ToolTipRole)

    def _show_preview(self,p):
        self._eligible=frozenset(r.target.dataset_id for r in p.rows if r.status=="eligible")
        self.rows.blockSignals(True)
        self.receipt_pick.blockSignals(True)
        try:
            self.rows.setRowCount(0)
            self.receipt_pick.clear()
            self.receipt_pick.addItem("请选择确切运行编号",None)
            self._run_ids.clear()
            for r in p.rows:
                t=r.target
                row=self.rows.rowCount()
                self.rows.insertRow(row)
                status=_TITLES.get(r.status,"状态待核，不执行")
                detail=(_identity(t)+f"\n{status}｜{r.reason}\n精确预检：n={r.n!r}，"
                        f"均值={r.mean!r} {r.unit or ''}，读点={r.point!r}，采样间隔(s)={r.sampling_s!r}"+
                        ("\n既有运行 "+r.run_id if r.run_id else "")+
                        ("\n预检提醒："+'；'.join(r.warnings) if r.warnings else ""))
                self.rows.setItem(row,0,_cell("",detail,did=t.dataset_id,check=r.status=="eligible",
                                             enabled=r.status=="eligible"))
                self.rows.setItem(row,1,_cell(f"{t.name} · …{t.dataset_id[-9:]}",detail))
                self.rows.setItem(row,2,_cell(status,detail))
                self.rows.setItem(row,3,_cell(" / ".join((_fmt(r.n),_fmt(r.mean),_fmt(r.point))),detail))
                self.rows.setItem(row,4,_cell(r.reason or ("运行 "+r.run_id if r.run_id else "—"),detail))
                self._add_run(r.run_id)
        finally:
            self.rows.blockSignals(False)
            self.receipt_pick.blockSignals(False)
        self.approve.setChecked(False)
        self.row_info.clear()
        self.receipt_info.clear()
        self.review_caption.setText(f"预检无写入 · {len(self._eligible)} / {len(p.rows)} 可执行；"
                                    "结果列只是预检数值，不是已提交运行。")
        self.review_caption.setToolTip("配方 SHA-256："+p.recipe_sha256)
        self.tabs.setTabEnabled(1,True)
        self.tabs.setCurrentIndex(1)
        self._set_status("请再次勾选拟执行的合格项，并确认；无法确认、重复或既有项不会被自动重复运行。")

    def execute(self,*_):
        if not self.run_button.isEnabled():
            return
        preview=self._preview
        chosen=self._checked_ids(self.rows)
        self._task="run"
        self._set_status("准备运行确切选中的合格项；全部通过才登记本轮。")
        self._sync()
        def work(cancel,report):
            def progress(n,total):
                self._progress_update(n,total)
                report(n,total)
            try:
                return False,self.api.execute(preview,chosen,confirmed=True,should_cancel=cancel,on_progress=progress)
            except CancelledError:
                return True,None
        def settle(value,exc=None):
            if not isValid(self) or not self._alive():
                return
            stopped,receipt=value
            self._task=self._progress=self._preview=None
            self._eligible=frozenset()
            self.approve.setChecked(False)
            if exc is not None:
                self._set_status("本轮未登记："+str(exc)+"。重新预检后才能执行。")
            elif stopped:
                self._set_status("已取消；此次运行未登记任何结果。重试需要新预检。")
            elif (not receipt or receipt.state!="session" or not receipt.run_id or
                  set(receipt.dataset_ids)!=set(chosen) or len(receipt.dataset_ids)!=len(chosen)):
                self._set_status("收到的运行凭据不符合选中对象；未认定本轮成功，请核对工程。")
            else:
                self._basis=stamp(self.host.service)
                self.outcome=receipt
                self._add_run(receipt.run_id)
                self.receipt_info.setPlainText(f"确切运行 {receipt.run_id}\n"
                    "已登记到当前会话，Ctrl+S 后才可能正式保存。计算选择与实验身份仍以本批为准。")
                self.review_caption.setText("本轮已登记一个原子运行。预检数值不是正式回执；请核对确切运行。")
                self._set_status("已登记本轮。关闭后可用 Ctrl+S 正式保存；不会自动拟合、写判断或导出。")
                self.host.changed("已按明确选择运行本批；Ctrl+S 正式保存，原方法与来源未改。")
            self.rows.blockSignals(True)
            try:
                for i in range(self.rows.rowCount()):
                    cell=self.rows.item(i,0)
                    if self.outcome is receipt and receipt is not None and cell.data(_ID) in chosen:
                        self.rows.item(i,2).setText(_TITLES["session"])
                        self.rows.item(i,4).setText("本次确切运行 "+receipt.run_id)
                    cell.setCheckState(Qt.CheckState.Unchecked)
                    cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
            finally:
                self.rows.blockSignals(False)
            self._sync()
        if not self.host.run_cancelable("按明确目标运行批次方法",work,settle,lambda exc:settle((False,None),exc)):
            self._task=None
            self._sync()

    def cancel_task(self,*_):
        if self._task=="preview" and self._stop is not None:
            self._stop.set()
            self._set_status("已请求停止预检；不写入工程。")
        elif self._task=="run" and self.host.request_cancel():
            self._set_status("已请求停止；等待安全边界。若登记已完成，结果不会回滚。")

    def _clear_receipt(self,*_):
        self.receipt_info.clear()
        self._sync()

    def check_receipt(self,*_):
        rid=self.receipt_pick.currentData()
        if not self.receipt_button.isEnabled() or not rid:
            return
        self._set_status("正在核对确切运行的正式保存状态…")
        def show(receipt):
            if (receipt.project_id,receipt.run_id)!=(self.project_id,rid):
                raise ValueError("回应不是明确所选运行")
            self.receipt_info.setPlainText(f"确切运行 {rid}\n{_TITLES.get(receipt.state,'待核')} · "
                                           f"{receipt.reason}\n数据：{', '.join(receipt.dataset_ids)}")
            self._set_status("保存状态与科研证据当前有效性不同。核对不保存、不重跑。")
        self._read("receipt",lambda:self.api.receipt(self.project_id,rid),show)


class BatchController:
    def __init__(self,win):
        self.win=win
        line=QHBoxLayout()
        line.setContentsMargins(8,4,8,2)
        self.button=_button("按明确批次复用…","r5_open_batch",self.open)
        line.addWidget(self.button)
        line.addWidget(_label("先预检，确认后按目标批次执行。不会改变当前分析勾选。"),1)
        win.workflow.layout().insertLayout(0,line)

    def open(self,*_):
        w=self.win
        if w.busy or w.space!="workflow" or not w.r1_home.window_active():
            return False
        d=getattr(w,"r5_batch_dialog",None)
        if d is not None and isValid(d) and d.isVisible():
            d.raise_()
            return True
        d=BatchDialog(w)
        w.r5_batch_dialog=d
        d.finished.connect(d.deleteLater)
        d.open()
        return True


def install_r5(win):
    prior=getattr(win,"r5_batch_workflows",None)
    if prior is None:
        prior=win.r5_batch_workflows=BatchController(win)
    return prior
