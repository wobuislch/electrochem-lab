"""R6 native Studio output review and explicit, local-only handoff dialogs."""
from concurrent.futures import CancelledError
from hashlib import sha256
from pathlib import Path
from threading import Event

from PySide6.QtCore import Qt,QTimer,QUrl
from PySide6.QtWidgets import (QComboBox,QDialog,QFileDialog,QFormLayout,QHBoxLayout,QHeaderView,
                              QPlainTextEdit,QTabWidget,QTableWidget,QTableWidgetItem,QVBoxLayout,QWidget)
from shiboken6 import isValid

from .r6_outputs import RegisteredOutputs
from .r6_handoff import OfflineHandoff,HandoffChoice,ReviewConsent,HandoffCancelled,verify_package
from ..workstation.research_view55 import _bounded_dialog,_button,_label
from ..workstation.resume_view520 import stamp

_ID=Qt.ItemDataRole.UserRole
_UNCHECKED="not_checked"
_ERROR=(ValueError,TypeError,KeyError,IndexError,AttributeError,OSError,RuntimeError)
_REG={"saved":"已随工程保存","session":"会话登记，未正式保存","unknown":"登记待核"}
_BYTES={"not_checked":"未核对所选文件","match":"字节与该回执一致","mismatch":"字节不匹配",
        "missing":"所选文件缺失","unavailable":"所选文件不可核","ambiguous":"同一字节对应多个正式回执",
        "cancelled":"已取消"}
_SCI={"not_checked":"未核对科研依据","current":"当前科研依据可核","historical":"历史或事实已更正",
      "unknown":"科研依据待核"}
_ORDER={"not_selected":"未选更正","before":"更正前登记","after":"更正后登记","unknown":"登记先后待核"}
_INV={**_REG,"add":"待存入，非正式内档","remove":"待移除，不携带","external":"仅外链，当前未查",
      "draft":"恢复草稿，非正式内档","save_as":"待另存","verify":"身份或内档待核","missing":"已核实缺失"}


def _label_for(table,key,default="待核"):
    return table.get(key,default)


def _choice(name,prompt):
    w=QComboBox()
    w.setObjectName(name)
    w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    w.setMinimumContentsLength(13)
    w.addItem(prompt,None)
    return w


def _table(name,head,widths=()):
    w=QTableWidget(0,len(head))
    w.setObjectName(name)
    w.setHorizontalHeaderLabels(head)
    w.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    w.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    w.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    w.verticalHeader().setVisible(False)
    w.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    w.horizontalHeader().setStretchLastSection(True)
    w.setAlternatingRowColors(True)
    for i,width in enumerate(widths):
        w.setColumnWidth(i,width)
    return w


def _row(w,cells,key):
    i=w.rowCount()
    w.insertRow(i)
    for col,value in enumerate(cells):
        item=QTableWidgetItem(str(value or "—"))
        if col==0:
            item.setData(_ID,key)
        w.setItem(i,col,item)


def _selected(w):
    cell=w.item(w.currentRow(),0) if w.currentRow()>=0 else None
    return cell.data(_ID) if cell is not None and cell.isSelected() else None


def _readout(name):
    w=QPlainTextEdit()
    w.setObjectName(name)
    w.setReadOnly(True)
    return w


def _read_path(parent,title,kind):
    kind=kind.lower().lstrip(".")
    p=QFileDialog.getOpenFileName(parent,title,"",f"{kind.upper()} (*.{kind})")[0]
    return Path(p) if p else None


def _receipt_text(report):
    rid=report.get("receipt_id")
    a=report.get("anchor") or {}
    outcome=(("是" if report["correction_affects"] is True else "否（仅本次更正）")
             if report.get("correction_affects") is not None else "待核或未选")
    lines=[
        "登记："+_label_for(_REG,report.get("registration")),
        "文件字节："+_label_for(_BYTES,report.get("bytes_state")),
        "科研依据："+_label_for(_SCI,report.get("science_state")),
        "更正顺序："+_label_for(_ORDER,report.get("order_state"))+"｜本次更正是否涉及："+outcome,
    ]
    for field in ("bytes_reason","science_reason","order_reason","reason"):
        if report.get(field) and report[field] not in lines:
            lines.append(str(report[field]))
    if rid:
        lines.extend(("",f"回执 {rid} · {str(report.get('format') or '').upper()}",
                      f"登记 SHA-256：{report.get('sha256') or '待核'}",
                      f"选中文件大小：{report.get('actual_size') if report.get('actual_size') is not None else '未核'}",
                      f"登记大小：{report.get('size_bytes') or '待核'} 字节"))
    if a:
        lines.extend(("", "冻结比较 "+str(a.get("entry_id") or ""),
                      "冻结快照 "+str(a.get("snapshot_id") or ""),
                      "原参照 "+str(a.get("reference_id") or "未核")))
        lines.extend(("原参照" if side["role"]=="reference" else "确切对照")+
                     f'：运行 {side["run_id"]} · 拟合 {side["fit_id"]}' for side in a.get("sides",()))
        if not a.get("plan_id"):
            lines.append("未找到可核对的确切原问题绑定；不会猜测。")
    lines.append("归档、字节相符与当前有效性彼此独立。不会改旧记录、重出旧图或上传。")
    return "\n".join(lines)


class _LocalDialog(QDialog):
    def __init__(self,host):
        super().__init__(host)
        self.host=host
        self.born=stamp(host.service)
        self.window_epoch=host.r1_home.epoch
        self._closed=False
        self._serial=0
        self._task=None
        self._stop=None
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.finished.connect(self._finish)

    def _alive_window(self):
        return (not self._closed and isValid(self.host) and
                self.host.r1_home.window_active(self.window_epoch))

    def _fresh(self):
        return self._alive_window() and self.born==stamp(self.host.service)

    def _finish(self,*_):
        self._serial+=1
        self._closed=True
        if self._stop:
            self._stop.set()

    def reject(self):
        if self._task=="publish":
            self.cancel()
        else:
            super().reject()

    def closeEvent(self,event):
        if self._task=="publish":
            self.cancel()
            event.ignore()
        else:
            super().closeEvent(event)

    def _status(self,text):
        self.note.setText(text)
        self.note.setToolTip(text)

    def cancel(self,*_):
        if self._task=="publish":
            if self.host.request_cancel():
                self._status("已请求停止发布。若排他发布已完成，将提供真实结果，不自动撤回文件。")
        elif self._stop:
            self._stop.set()
            self._status("已请求停止读取；未发布或改写。")

    def _read(self,label,operation,success,failed=None):
        if not self._fresh() or self.host.busy or self._task is not None:
            self._status("工程已变化或另有工作，请重新打开并选择。")
            return False
        self._serial+=1
        seq=self._serial
        self._task=label
        self._stop=stop=Event()
        self._sync()
        def done(value,exc):
            if not isValid(self) or not self._alive_window() or seq!=self._serial:
                return
            self._task=self._stop=None
            if not self._fresh():
                self._status("工程或正式保存状态已变；旧读取结果已废弃，请重新打开。")
            elif stop.is_set() or isinstance(exc,(CancelledError,HandoffCancelled)):
                self._status("本次读取已取消，未发布。")
            elif exc:
                (failed or self._status)("未取得本次结果："+str(exc))
            else:
                try:
                    success(value)
                except _ERROR as error:
                    (failed or self._status)("结果身份或内容待核："+str(error))
            self._sync()
        self.host._submit(lambda:operation(stop.is_set),done)
        return True


class RegisteredOutputsDialog(_LocalDialog):
    def __init__(self,host,*,api=None):
        super().__init__(host)
        self.api=api or RegisteredOutputs(host.service)
        self.report=None
        self._catalog=()
        self._report_key=None
        self.setObjectName("r6_outputs_dialog")
        _bounded_dialog(self,"Studio · 登记产物与回查",920,650)
        b=QVBoxLayout(self)
        b.addWidget(_label("只看本工程登记的比较 CSV／Studio SVG。物理字节、正式保存、科研资格、更正顺序分别核对。"))
        f=QFormLayout()
        self.entry=_choice("r6_output_source","请选择确切比较（默认不选）")
        self.kind=_choice("r6_output_format","目录显示全部格式")
        self.kind.addItem("CSV","csv")
        self.kind.addItem("SVG","svg")
        self.correction=_choice("r6_output_correction","未选更正")
        f.addRow("确切比较",self.entry)
        f.addRow("格式筛选",self.kind)
        f.addRow("指定更正（可选）",self.correction)
        b.addLayout(f)
        self.rows=_table("r6_output_rows",["回执编号","格式","正式登记","字节","科研依据"],(172,58,128,130))
        b.addWidget(self.rows,1)
        tools=QHBoxLayout()
        self.inspect=_button("核对所选回执","r6_inspect_receipt",self.inspect_receipt)
        self.compare_file=_button("选择文件与该回执核对…","r6_match_selected_file",self.match_selected)
        self.reverse_csv=_button("从本机 CSV 回查…","r6_reverse_csv",lambda:self.reverse("csv"))
        self.reverse_svg=_button("从本机 SVG 回查…","r6_reverse_svg",lambda:self.reverse("svg"))
        for w in (self.inspect,self.compare_file,self.reverse_csv,self.reverse_svg):
            tools.addWidget(w)
        b.addLayout(tools)
        self.details=_readout("r6_output_details")
        self.details.setPlainText("请明确选择回执或一份本机文件。不会读取旧位置。")
        b.addWidget(self.details,2)
        self.note=_label("正在读取正式比较和更正的可选身份…",name="r6_output_status")
        b.addWidget(self.note)
        foot=QHBoxLayout()
        self.backlink=_button("转到确切原问题与证据","r6_open_frozen_evidence",self.open_evidence)
        self.handoff=_button("交接此比较的登记产物…","r6_output_handoff",self.open_comparison_handoff)
        self.stop=_button("停止核对","r6_output_cancel",self.cancel)
        self.close_btn=_button("关闭","r6_output_close",self.reject)
        foot.addWidget(self.backlink)
        foot.addWidget(self.handoff)
        foot.addStretch(1)
        foot.addWidget(self.stop)
        foot.addWidget(self.close_btn)
        b.addLayout(foot)
        self.entry.currentIndexChanged.connect(self._browse)
        self.kind.currentIndexChanged.connect(self._draw)
        self.correction.currentIndexChanged.connect(self._clear_report)
        self.rows.itemSelectionChanged.connect(self._clear_report)
        self._sync()
        self._read("listing",lambda _:(host.service.list_figure_sources(),self.api.corrections()),self._choices)

    def _choices(self,result):
        entries,corrections=result
        for row in entries:
            key=(row["entry_id"],row["snapshot_id"],row["snapshot_digest"])
            label=(row.get("title") or "比较")+" · …"+key[0][-10:]
            self.entry.addItem(label,key)
            self.entry.setItemData(self.entry.count()-1,key[0],Qt.ItemDataRole.ToolTipRole)
        for row in corrections:
            key=row["key"]
            prefix="采集" if row["kind"]=="identity" else "条件"
            self.correction.addItem(f"{prefix} · …{row['event_id'][-10:]}",key)
            self.correction.setItemData(self.correction.count()-1,row["event_id"],Qt.ItemDataRole.ToolTipRole)
        self._status("请手选确切比较，或明确选择一份本机文件进行反查。")

    def _clear_report(self,*_):
        self.report=self._report_key=None
        self.details.setPlainText("未核对当前选择。请点击核对或明确选择文件。")
        self._sync()

    def _browse(self,*_):
        key=self.entry.currentData()
        self._catalog=()
        self._draw()
        if not key:
            return
        def show(value):
            if self.entry.currentData()!=key or any(
                 (r["key"].entry_id,r["key"].snapshot_id,r["key"].snapshot_digest)!=key for r in value):
                raise ValueError("回应不是确切选中比较")
            self._catalog=value
            self._draw()
            self._status("请选确切回执；表中未核不表示缺失或失效。" if value else "此条目没有支持的登记回执。")
        self._read("catalog",lambda _:self.api.catalog(*key),show)

    def _draw(self,*_):
        kind=self.kind.currentData()
        self.rows.blockSignals(True)
        try:
            self.rows.setRowCount(0)
            for r in self._catalog:
                if kind and kind!=r["format"]:
                    continue
                _row(self.rows,("…"+r["receipt_id"][-13:],r["format"].upper(),
                     _label_for(_REG,r["registration"]),_label_for(_BYTES,r["bytes_state"]),
                     _label_for(_SCI,r["science_state"])),r["key"])
        finally:
            self.rows.blockSignals(False)
        self._clear_report()

    def _sync(self):
        on=self._fresh() and self._task is None and not self.host.busy
        row=_selected(self.rows)
        for w in (self.entry,self.kind,self.correction,self.rows,self.reverse_csv,self.reverse_svg):
            w.setEnabled(on)
        self.inspect.setEnabled(on and row is not None)
        self.compare_file.setEnabled(on and row is not None)
        anchor=(self.report or {}).get("anchor") or {}
        self.backlink.setEnabled(bool(on and self._report_key and anchor.get("plan_id")))
        self.handoff.setEnabled(bool(on and self.entry.currentData() is not None))
        self.stop.setEnabled(self._task is not None)

    def _failed(self,message):
        self.report=self._report_key=None
        self.details.setPlainText(message)
        self._status(message)

    def _show(self,report,expected=None):
        key=report.get("key")
        if expected is not None and key is not None and key!=expected:
            raise ValueError("所选回执身份不相同；未以其它回执替代。")
        self.report=report
        self._report_key=key
        self.details.setPlainText(_receipt_text(report))
        self._status("各项结果只适用于此确切记录及本次核对。")

    def inspect_receipt(self,*_,path=None):
        key=_selected(self.rows)
        correction=self.correction.currentData()
        if key is None:
            return
        self._clear_report()
        self._status("正在核对此回执和当前科研依据…")
        self._read("inspect",lambda cancel:self.api.inspect(key,path,correction,cancelled=cancel),
                   lambda report:self._show(report,key),self._failed)

    def match_selected(self,*_):
        key=_selected(self.rows)
        if key:
            path=_read_path(self,"选择与当前确切回执核对的本机文件",key.format)
            if path is not None:
                self.inspect_receipt(path=path)

    def reverse(self,kind,*,path=None):
        if path is None:
            path=_read_path(self,"选择一份本机文件进行反查",kind)
        if path is None:
            return
        self._clear_report()
        self._status("正在按所选文件实际字节反查正式登记…")
        self._read("reverse",lambda cancel:self.api.reverse(kind,path,cancelled=cancel),
                   self._show,self._failed)

    def open_comparison_handoff(self,*_):
        key=self.entry.currentData()
        if not self._fresh() or key is None or not self.handoff.isEnabled():
            return
        w=self.host
        self.hide()
        if not w.r6_controller.handoff("project",exact_entry=key):
            self.show()
            return
        d=w.r6_handoff_dialog
        def restore(*_):
            if isValid(self) and self._fresh():
                self.show()
                self._sync()
            elif isValid(self):
                self.reject()
        d.finished.connect(restore)

    def open_evidence(self,*_):
        r=self.report or {}
        a=r.get("anchor") or {}
        key=self._report_key
        pid=a.get("plan_id")
        if not self._fresh() or not pid or key is None:
            return
        self.hide()
        self.host.open_marked_question(pid)
        d=getattr(self.host,"explorer60",None)
        if d is None or not isValid(d) or not d.isVisible():
            self.show()
            self._status("无法打开确切原问题。请重新核对回执。")
            return
        t=QTimer(d)
        t.setInterval(30)
        remaining=[350]
        def check():
            if not self._fresh() or not isValid(d) or d._closed:
                t.stop()
                return
            remaining[0]-=1
            view=d.shown
            if view and (view.project_id,view.plan_id)==(key.project_id,pid):
                rows=[e for e in view.comparisons if (e.entry_id,e.entry_digest,e.snapshot_id,e.snapshot_digest)
                       ==(key.entry_id,key.entry_digest,key.snapshot_id,key.snapshot_digest)]
                if len(rows)!=1:
                    d.panel.clear_projection("所选回执的冻结比较与当前可查列表不一致。不会猜测其它条目。")
                elif len(a.get("review_ids") or ())==1 and (a["review_ids"][0],key.entry_id) in view.review_links:
                    scope="/".join((key.project_id,pid,key.entry_id,a["review_ids"][0]))
                    d.panel._link(QUrl("ecl-evidence:"+scope))
                else:
                    d.panel.select_entry(key.entry_id)
                t.stop()
            elif not remaining[0]:
                t.stop()
                d.panel.clear_projection("等待确切比较超时，不自动选择其他记录。")
        t.timeout.connect(check)
        t.start()
        def return_to_studio(*_):
            if isValid(self) and self._fresh():
                self.show()
                self._sync()
            elif isValid(self):
                self.reject()
        d.finished.connect(return_to_studio)


class HandoffDialog(_LocalDialog):
    def __init__(self,host,kind="project",target_id=None,*,exact_entry=None,api=None):
        super().__init__(host)
        self.api=api or OfflineHandoff(host.service)
        self.preview=None
        self.outcome=None
        self._inventory=None
        self._choices=[]
        self._approvals=[]
        self._current_review=None
        self.target=None
        self.setObjectName("r6_handoff_dialog")
        _bounded_dialog(self,"本机离线交接 · 逐件核对与确认",925,690)
        b=QVBoxLayout(self)
        b.addWidget(_label("只处理明确选中、可信且可交接的确切字节。不会自动读取外链、包含项目/配置/书签，或发送文件。"))
        scope={"record":"实验","sample":"样品","batch":"批次"}.get(kind)
        caption=_label("范围："+(scope+" …"+target_id[-10:] if scope and target_id else "本工程登记附件")
                       +("；并列指定比较的正式登记产物" if exact_entry else ""))
        caption.setToolTip((target_id or "本工程")+"\n"+("比较 "+exact_entry[0] if exact_entry else "无指定比较"))
        b.addWidget(caption)
        self.tabs=QTabWidget()
        self.tabs.setObjectName("r6_handoff_tabs")
        b.addWidget(self.tabs,1)
        pick=QWidget()
        p=QVBoxLayout(pick)
        self.inventory=_table("r6_handoff_inventory",["登记项","类型","登记状态","原因"],(260,76,163))
        p.addWidget(self.inventory,2)
        edits=QHBoxLayout()
        self.add_button=_button("选择这一件…","r6_handoff_add",self.choose)
        self.remove_button=_button("从本次选择移除","r6_handoff_remove",self.remove)
        edits.addWidget(self.add_button)
        edits.addWidget(self.remove_button)
        p.addLayout(edits)
        self.chosen=_readout("r6_handoff_chosen")
        self.chosen.setMaximumHeight(104)
        p.addWidget(self.chosen,1)
        dest=QHBoxLayout()
        self.dest_button=_button("明确选择新本机 ZIP…","r6_handoff_destination",self.pick_destination)
        self.destination_hint=_label("尚未选定。",name="r6_handoff_destination_text")
        dest.addWidget(self.dest_button)
        dest.addWidget(self.destination_hint,1)
        p.addLayout(dest)
        self.tabs.addTab(pick,"① 清单、逐件选择与新目标")

        view=QWidget()
        v=QVBoxLayout(view)
        selector=QHBoxLayout()
        self.review_items=_choice("r6_handoff_review_item","请选择并审阅一件（默认无选）")
        self.read_button=_button("查看同一已核字节／摘要","r6_handoff_review_bytes",self.read_review)
        selector.addWidget(self.review_items,1)
        selector.addWidget(self.read_button)
        v.addLayout(selector)
        self.review_text=_readout("r6_handoff_review_text")
        v.addWidget(self.review_text,1)
        self.consent=_button("确认这一件已审查且适合交接","r6_handoff_consent_one",self.approve)
        v.addWidget(self.consent)
        self.receipt=_readout("r6_handoff_receipt")
        self.receipt.setMaximumHeight(100)
        v.addWidget(self.receipt)
        self.tabs.addTab(view,"② 审查、明示确认与发布")
        self.tabs.setTabEnabled(1,False)
        self.note=_label("正在读取本工程明确登记的交接清单…",name="r6_handoff_status")
        b.addWidget(self.note)
        bar=QHBoxLayout()
        self.prepare_button=_button("预检所选（不写 ZIP）","r6_handoff_prepare",self.prepare_pack)
        self.back=_button("返回调整并撤销旧确认","r6_handoff_back",self.reset_plan)
        self.publish_button=_button("确认创建本机交接包","r6_handoff_publish",self.publish)
        self.verify_button=_button("核验选中的已有 ZIP…","r6_handoff_verify",self.verify)
        self.stop=_button("请求停止","r6_handoff_cancel",self.cancel)
        self.close_btn=_button("关闭","r6_handoff_close",self.reject)
        for w in (self.prepare_button,self.back,self.publish_button,self.verify_button,self.stop,self.close_btn):
            bar.addWidget(w)
        b.addLayout(bar)
        self.inventory.itemSelectionChanged.connect(self._sync)
        self.review_items.currentIndexChanged.connect(self._change_review)
        self.tabs.currentChanged.connect(self._sync)
        self._sync()
        self._read("inventory",lambda _:self.api.inventory(kind,target_id,exact_entry),self._show_inventory)

    def _finish(self,*_):
        p=self.preview
        super()._finish()
        if p is not None:
            self.api.discard(p)
        self.preview=self._current_review=None
        self._approvals=[]

    def _show_inventory(self,inv):
        self._inventory=inv
        for r in inv.rows:
            _row(self.inventory,(r.title,r.format.upper(),_label_for(_INV,r.status),r.reason),r)
        self._status("请逐件明确选择。未登记、未核、仅外链和待移除不随包携带。")

    def _checked(self,row):
        return any(c.row.key==row.key for c in self._choices) if row else False

    def _sync(self):
        on=self._fresh() and self._task is None and not self.host.busy
        reviewing=self.tabs.currentIndex()==1
        row=_selected(self.inventory)
        a=self._item()
        self.inventory.setEnabled(on)
        self.dest_button.setEnabled(on and not reviewing)
        self.add_button.setEnabled(on and not reviewing and bool(row and row.selectable and not self._checked(row)))
        self.remove_button.setEnabled(on and not reviewing and self._checked(row))
        self.prepare_button.setVisible(not reviewing)
        self.prepare_button.setEnabled(on and not reviewing and bool(self.target and self._choices))
        self.back.setVisible(reviewing)
        self.back.setEnabled(on and reviewing)
        self.publish_button.setVisible(reviewing)
        self.publish_button.setEnabled(bool(on and reviewing and self.preview and self.preview.items and
             len(self._approvals)==len(self.preview.items)))
        self.review_items.setEnabled(on)
        self.read_button.setEnabled(on and a is not None)
        self.consent.setEnabled(bool(on and a is not None and self._current_review is a and not self._approved(a)))
        self.verify_button.setEnabled(on)
        self.stop.setEnabled(self._task is not None)
        self.close_btn.setEnabled(self._task!="publish")

    def _show_chosen(self):
        self.chosen.setPlainText("\n".join(c.row.title+" · "+c.row.format.upper() for c in self._choices)
             or "还没有逐件选择的材料。")
        self._sync()

    def choose(self,*_,path=None):
        row=_selected(self.inventory)
        if not self.add_button.isEnabled() or row is None:
            return
        if row.requires_file and path is None:
            path=_read_path(self,"为这件已登记产物明确选择一个本机文件",row.format.lower())
        if row.requires_file and path is None:
            return
        self._choices.append(HandoffChoice(row,path))
        self._show_chosen()

    def remove(self,*_):
        row=_selected(self.inventory)
        if row is not None and self.remove_button.isEnabled():
            self._choices=[c for c in self._choices if c.row.key!=row.key]
            self._show_chosen()

    def pick_destination(self,*_,path=None):
        if path is None:
            got=QFileDialog.getSaveFileName(self,"选择新本机 ZIP，不能覆盖","","ZIP (*.zip)",
                                            options=QFileDialog.Option.DontConfirmOverwrite)[0]
            path=Path(got) if got else None
        if path is None:
            return
        path=Path(path)
        if path.suffix.lower()!=".zip":
            self._status("请明确选择扩展名为 .zip 的新文件名。未写入。")
            return
        if path.exists() or path.is_symlink():
            self._status("此目标已存在，会保留旧文件。请另选空闲的新 ZIP 名称。")
            return
        self.target=path
        self.destination_hint.setText(path.name+"（写入前再次核对新目标）")
        self.destination_hint.setToolTip(str(path))
        self._sync()

    def reset_plan(self,*_):
        if self.preview is not None:
            self.api.discard(self.preview)
        self.preview=self.outcome=self._current_review=None
        self._approvals=[]
        self.review_items.clear()
        self.review_text.clear()
        self.receipt.clear()
        self.tabs.setCurrentIndex(0)
        self.tabs.setTabEnabled(1,False)
        self._sync()

    def prepare_pack(self,*_):
        if not self.prepare_button.isEnabled() or not self.api.delivery_current(self._inventory):
            self._status("本机清单或工程已变化；未采用旧选择。请重新打开。")
            return
        choices,target=tuple(self._choices),self.target
        self.reset_plan()
        self._status("正在复查确切内档和明确选中文件。不写目标。")
        def show(p):
            if (Path(p.target_zip)!=target or not p.items or len(p.items)!=len(choices)
                    or not self.api.delivery_current(p)):
                raise ValueError("预检不属于同一次范围或目标；未准备发布。")
            self.preview=p
            self.review_items.addItem("请选择并审阅一件（默认无选）",None)
            for a in p.items:
                self.review_items.addItem(f"{a.alias} · {a.title}",a.review_key)
            self.review_items.setCurrentIndex(0)
            self.tabs.setTabEnabled(1,True)
            self.tabs.setCurrentIndex(1)
            self._status("预检没写 ZIP。逐件审查后才可确认发布，无法审清请返回移除。")
        self._read("prepare",lambda cancel:self.api.prepare(choices,target,cancelled=cancel),show)

    def _item(self):
        rkey=self.review_items.currentData()
        if not self.preview or rkey is None:
            return None
        rows=[a for a in self.preview.items if a.review_key==rkey]
        return rows[0] if len(rows)==1 else None

    def _approved(self,a):
        return any(x.review_key==a.review_key for x in self._approvals)

    def _change_review(self,*_):
        self._current_review=None
        a=self._item()
        if a:
            state="已逐件确认" if self._approved(a) else "未确认"
            self.review_text.setPlainText(f"{a.alias} · {a.title} · {state}\n大小 {a.size} 字节\nSHA-256 {a.sha256}\n"
                                          +str(a.reason or a.status))
        else:
            self.review_text.clear()
        self._sync()

    def read_review(self,*_):
        a,p=self._item(),self.preview
        if a is None or not self.read_button.isEnabled():
            return
        self._current_review=None
        def work(cancel):
            if cancel():
                raise CancelledError()
            raw=self.api.review_bytes(p,a.review_key)
            if len(raw)!=a.size or sha256(raw).hexdigest()!=a.sha256:
                raise ValueError("审查字节与逐件摘要不符")
            kind=a.format.lower().lstrip(".")
            if kind in ("csv","svg","txt") and len(raw)<=128*1024:
                try:
                    return "完整原字节的文字视图（不执行内容）\n\n"+raw.decode("utf-8-sig")
                except UnicodeError:
                    pass
            return ("本窗口仅核对这件完整字节的 SHA-256，不能检查其完整正文、嵌入内容或元数据。"
                    "只有已在本机按同一摘要审查内容且明确可交接时才确认；否则返回移除。")
        def show(text):
            if self._item() is not a or self.preview is not p or not self.api.delivery_current(p):
                raise ValueError("已审查的材料或预览已变化")
            self._current_review=a
            self.review_text.setPlainText(f"{a.alias} · {a.title}\nSHA-256 {a.sha256} · {a.size} 字节\n"
                 +str(a.reason or a.status)+"\n\n"+text)
            self._status("本次只审查这一件。摘要正确不表示内容没有隐私或科研有效。")
        self._read("review",work,show)

    def approve(self,*_):
        a=self._item()
        if not self.consent.isEnabled() or a is None or self._current_review is not a:
            return
        self._approvals.append(ReviewConsent(a.review_key,a.sha256,a.size,confirmed=True))
        self._status(f"已确认 {len(self._approvals)} / {len(self.preview.items)} 件。要撤销请返回调整。")
        self._sync()

    def _package_text(self,result,*,created):
        rows=[("已创建新本机交接包；未发送。" if created else "所选 ZIP 通过本次包内清单核验；未解包。"),
              f"{result.path.name} · SHA-256 {result.sha256} · {result.size} 字节 · {len(result.items)} 件",
              "不证明科学资格、内容隐私或已送交接收方。"]
        states={"archived":"正式内档","historical":"历史产物","current":"核对时科研依据可核","review":"科研状态待核"}
        rows.extend(f"{item.member} · {states.get(item.status,'状态待核')} · {item.sha256}" for item in result.items)
        rows.extend(map(str,result.warnings))
        return "\n".join(rows)

    def publish(self,*_):
        if not self.publish_button.isEnabled() or not self.api.delivery_current(self.preview):
            self.reset_plan()
            self._status("预检、成员或工程已变化，未创建包。")
            return
        p,approved=self.preview,tuple(self._approvals)
        self.outcome=None
        self.receipt.clear()
        self._task="publish"
        self._status("正核对每件及新目标，准备排他发布…")
        self._sync()
        def work(cancel,_):
            try:
                return self.api.publish(p,approved,cancelled=cancel)
            except (CancelledError,HandoffCancelled):
                return None
        def done(result,exc=None):
            if not isValid(self) or not self._alive_window():
                return
            self._task=None
            if exc or result is None:
                self.reset_plan()
                self._status("本次未发布；旧结果不可沿用。"+(str(exc) if exc else "已停止。"))
            else:
                self.outcome=result
                self.preview=self._current_review=None
                self._approvals=[]
                self.receipt.setPlainText(self._package_text(result,created=True))
                self._status("已生成明确选中的本机 ZIP；没有上传。")
            self._sync()
        if not self.host.run_cancelable("创建新的本机交接包",work,done,lambda exc:done(None,exc)):
            self._task=None
            self._sync()

    def verify(self,*_,path=None):
        if path is None:
            path=_read_path(self,"选择已存在的本机离线交接包","zip")
        if path is None:
            return
        self.outcome=None
        self.receipt.clear()
        self._status("正在核验明确选中的 ZIP；不会解包。")
        def show(result):
            text=self._package_text(result,created=False)
            self.receipt.setPlainText(text)
            self._status(text)
        self._read("verify",lambda cancel:verify_package(path,cancelled=cancel),show)


class R6Controller:
    def __init__(self,win):
        self.win=win
        self.outputs_button=_button("登记产物与回查…","r6_studio_outputs",self.outputs)
        self.outputs_button.setToolTip("在 Studio 查确切 CSV／SVG 回执；不改变出件资格。")
        win.studio.layout().insertWidget(0,self.outputs_button)
        self.data_button=_button("本机离线交接…","r6_data_handoff",lambda:self.handoff("project"))
        win.data.layout().insertWidget(0,self.data_button)
        self.lab_button=_button("本机离线交接…","r6_lab_handoff",self.lab_handoff)
        side=win.lab.find.parentWidget().layout()
        side.insertWidget(side.indexOf(win.lab.find),self.lab_button)

    def _open(self,slot,make):
        w=self.win
        if w.busy or not w.r1_home.window_active():
            return False
        old=getattr(w,slot,None)
        if old is not None and isValid(old) and not old._closed:
            if old.isVisible():
                old.raise_()
            return True
        d=make()
        setattr(w,slot,d)
        d.finished.connect(d.deleteLater)
        d.open()
        return True

    def outputs(self):
        return self._open("r6_outputs_dialog",lambda:RegisteredOutputsDialog(self.win))

    def handoff(self,kind,target_id=None,*,exact_entry=None):
        return self._open("r6_handoff_dialog",lambda:HandoffDialog(self.win,kind,target_id,exact_entry=exact_entry))

    def lab_handoff(self):
        page=self.win.lab
        if page._dirty:
            self.win.status("请先处理实验页尚未登记的输入；交接不会替你登记。",True)
            return False
        return self.handoff(page.kind,page.oid) if page.kind in ("record","batch","sample") and page.oid else self.handoff("project")


def install_r6(win):
    c=getattr(win,"r6_controller",None)
    if c is None:
        c=win.r6_controller=R6Controller(win)
    return c
