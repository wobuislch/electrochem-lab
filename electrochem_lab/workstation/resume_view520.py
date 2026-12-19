"""Focused next-day review. A bookmark is navigation, never authority to write."""
from pathlib import PureWindowsPath
from math import isfinite

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QHBoxLayout,
    QHeaderView, QLineEdit, QTabWidget, QVBoxLayout, QWidget)

from . import resume520
from .followup_evidence515 import target_scope
from .compare_output53 import NOTES, evidence, fmt, metric_rows, ordered_pair
from .compare_view53 import _table, _append
from .execution_review_view57 import _box, _lines
from .followup_review_view515 import FollowupReviewDialog515
from .research_view55 import _bounded_dialog, _button, _label

ERRORS = (ValueError, TypeError, KeyError, IndexError, RuntimeError, OSError)
STAGES = {"plan":"计划待执行","handoff":"执行交接待核","fit":"待选曲线与拟合",
          "prepare":"可准备 A/C 比较","pending":"有会话比较，待正式保存",
          "formal":"已有正式 A/C，可明确选择复核","blocked":"当前证据待核"}

def stage_text(ctx):
    formal=ctx.get("formal_entries",[])
    if ctx["state"]=="formal" and formal and all(e.get("evidence_state")!="current" for e in formal):
        return "仅有历史或待核 A/C；查看旧记录"
    return STAGES.get(ctx["state"],"待核")

def _scope_text(scope):
    unit=scope["unit"]
    def point(x):
        return (fmt(x)+" "+unit) if x is not None else "未指定"
    levels=scope["levels"]
    span=(f'{point(levels[0])} 至 {point(levels[-1])}，{len(levels)} 个共同实测水平'
          if levels else "无可核的共同实测范围")
    met=scope["planned_target_met"]
    return _lines("原计划目标："+point(scope["planned"])+"；本条实际对照浓度："+point(scope["selected"]),
                  "所选浓度双方共同实测："+("有" if scope["common_observed"] else "无（不插值、不外推）")+
                  "；原目标点实测要求："+("已核对" if met else "未满足" if met is False else "原计划未指定"),
                  "整条标曲适用范围："+span+"；仅作描述性对照，不把整曲线当成指定点实测。")


def _term(value):
    return str(value) if value is not None and value != "" else "未登记"

def stamp(service):
    # Path and saved baseline also change on a formal save without a generation bump.
    return (id(service.project), service.project.get("id"), str(service.path), service.generation,
            str(service.draft_path), getattr(service.project,"_origin",None), bool(service.dirty))

def _side_text(side):
    if not side:return "原参照无法唯一核对。未用同名或同值拟合替代。"
    return _lines("实验："+_term(side.get("experiment_id")), "分析运行："+_term(side.get("run_id")),
                  "拟合："+_term(side.get("fit_id")), "比较候选编号："+_term(side.get("id")),
                  "窗口："+_term(side.get("window"))+"   浓度范围："+_term(side.get("span"))+
                  " "+_term(side.get("x_unit"))+"   响应单位："+_term(side.get("y_unit")))

class PointTrace520(QWidget):
    """Read-only frozen point and corresponding exact dataset's import mapping."""
    def __init__(self, service):
        super().__init__()
        self.service=service
        lay=QVBoxLayout(self)
        self.pick=QComboBox(); self.pick.setObjectName("p520_point")
        self.pick.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.text=_box("p520_point_source")
        lay.addWidget(self.pick); lay.addWidget(self.text,1)
        self.snap=None
        self.pick.currentIndexChanged.connect(self._read)
        self.set_snapshot(None)

    def set_snapshot(self, snap):
        self.snap=snap
        self.pick.blockSignals(True)
        try:
            self.pick.clear(); self.pick.addItem("请选择要回查的观测点…",None)
            if snap:
                for si,side in enumerate(ordered_pair(snap)):
                    for pi,p in enumerate(side["points"]):
                        self.pick.addItem(f'{"AC"[si]} · {fmt(p["x"])} {side["x_unit"]}  |  '
                                          f'观测 {fmt(p["y"])} {side["y_unit"]}', (si,pi))
            self.pick.setCurrentIndex(0)
        finally: self.pick.blockSignals(False)
        self._read()

    def _read(self, *_):
        pair=self.pick.currentData()
        if not self.snap or not pair:
            self.text.setPlainText("先明确选择观测点。显示冻结的样品与采集身份；文件、工作表和原始列以当时冻结的映射为准。")
            return
        si,pi=pair
        side=ordered_pair(self.snap)[si]; p=side["points"][pi]
        lines=[f'{"AC"[si]} · {fmt(p["x"])} {side["x_unit"]}   观测 {fmt(p["y"])} {side["y_unit"]}',
               "分析运行："+side["run_id"],"拟合："+side["fit_id"],"统计窗口："+str(side["window"])]
        ds={d["id"]:d for d in self.service.project["datasets"]}
        for source in evidence(side,p):
            lines.extend(("", "数据："+source["dataset_id"],"样品："+_term(source.get("sample"))+"  "+_term(source.get("sample_id")),
                "采集："+_term(source.get("acquisition_id")),"SHA-256："+_term(source.get("sha256"))))
            # A file hash identifies the workbook bytes, not which sheet/columns were used.
            # Never backfill an old mapping from the current project, even for equal hashes.
            d=ds.get(source["dataset_id"]); m=source.get("mapping")
            name=source.get("filename") or ""
            sha,trace=source.get("sha256"),source.get("trace_sha256")
            current=bool(d and sha and trace and isinstance(m,dict) and m and
                         (d.get("source") or {}).get("sha256")==sha and
                         d.get("trace_sha256")==trace and d.get("mapping")==m)
            lines.extend(("冻结文件："+(PureWindowsPath(name).name if name else "未记载"),
                          "冻结曲线 SHA-256："+_term(trace),
                          "当前登记与冻结的文件、曲线、映射一致。" if current else
                          "当前来源与冻结记录不一致或信息不足；仅展示当时冻结的来源。"))
            if not isinstance(m,dict) or not m:
                lines.append("冻结映射未记载；不猜工作表和原始列。");continue
            sheet=m.get("sheet") or ("文本（不适用）" if name.lower().endswith((".csv",".txt",".tsv")) else "未记载")
            lines.append("工作表："+sheet)
            from .dialogs519 import column_letter
            for key in ("x","y"):
                col=m.get(key); letter=column_letter(col) if type(col) is int and col>=0 else "?"
                lines.append(f'{key.upper()} 列：{letter}  {_term(m.get(key+"_header"))}'
                             f'   {_term(m.get(key+"_source_unit"))} → {_term(m.get(key+"_unit"))}')
        self.text.setPlainText("\n".join(lines))


class Review520(FollowupReviewDialog515):
    """Retain all existing explicit choice, preview, consent and durable-entry checks."""
    def __init__(self, service, plan_id, parent, suffix):
        self._save_message=f"关闭复核与原问题窗口后按 Ctrl+S，才会随 {suffix} 正式保存。"
        super().__init__(service,plan_id,parent)
        self.point_trace=PointTrace520(service)
        self.tabs.addTab(self.point_trace,"所选比较 · 逐点来源")

    def _result_text(self):
        if hasattr(self,"point_trace"):
            self.point_trace.set_snapshot(self._result["entry"]["snapshot"])
        scoped=target_scope(self._result["origin"],self._result["entry"])
        return _lines(_scope_text(scoped), super()._result_text())

    def _sync(self,*args):
        super()._sync(*args)
        # The choices remain visible (no preselected human judgement), but a
        # curve-only record cannot be presented as support/refutation at the
        # original target. The same restriction is enforced before commit.
        selected=self._result if self._selected() else None
        missing=bool(selected and target_scope(selected["origin"],selected["entry"])["planned_target_met"] is False)
        for key in ("tentative_support","tentative_no_support"):
            item=self.judgment.model().item(self.judgment.findData(key))
            if item is not None:
                item.setEnabled(not missing)
                item.setToolTip("原目标共同实测尚未核对，仅可记仍缺证据。" if missing else "")

    def _candidate_highlight(self,*args):
        if hasattr(self,"point_trace"):self.point_trace.set_snapshot(None)
        super()._candidate_highlight(*args)

    def _fresh(self):
        ok=super()._fresh()
        if not ok and hasattr(self,"point_trace") and self.point_trace.snap is not None:
            self.point_trace.set_snapshot(None)
        return ok


class ScopedCompare520(QDialog):
    """Prepare an ordinary comparison in a fixed scientific frame, never a fabricated revision."""
    def __init__(self, host, plan_id, ctx, parent):
        super().__init__(parent)
        self.setObjectName("p520_compare")
        self.host,self.s,self.plan_id,self.ctx=host,host.service,plan_id,ctx
        self.stamp=stamp(self.s); self.proposal=None; self.saved_entry=None
        _bounded_dialog(self,"准备 A/C 比较 · 固定原 A，明确选择本次 C",950,640)
        lay=QVBoxLayout(self)
        lay.addWidget(_label("方向：C − A。本窗口的 A 就是原问题的参照；普通比较的 B 槽在这里仅代表本次 C 执行。",name="p520_direction"))
        form=QFormLayout()
        ref=ctx.get("reference") or {}
        ref_line=_label("实验 …"+str(ref.get("experiment_id",""))[-10:]+"   运行 …"+str(ref.get("run_id",""))[-10:]+"   拟合 …"+str(ref.get("fit_id",""))[-10:],name="p520_A")
        ref_line.setToolTip(_side_text(ref))
        form.addRow("原 A（固定）",ref_line)
        self.c=QComboBox();self.c.setObjectName("p520_c")
        self.c.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.c.setMinimumContentsLength(15)
        self.c.addItem("请选择本次执行的一份拟合（不会自动选取）…",None)
        rows=ctx.get("candidates",[])
        for v in rows:
            self.c.addItem(f'拟合 …{str(v.get("fit_id",""))[-10:]} / 运行 …{str(v.get("run_id",""))[-10:]}'
                           f'  ·  {v.get("span","")} {v.get("x_unit","")}  ·  {v.get("y_unit","")}',v["id"])
            i=self.c.count()-1
            self.c.setItemData(i,_side_text(v)+"\n"+str(v.get("reason") or ""),Qt.ItemDataRole.ToolTipRole)
            if not v.get("eligible",False):
                item=self.c.model().item(i)
                if item:item.setEnabled(False)
        form.addRow("本次 C（对比）",self.c)
        self.target=QLineEdit();self.target.setObjectName("p520_target")
        self.target.setPlaceholderText(f'重新输入目标浓度 · 原参考 {fmt(ctx.get("target_x"))} {ref.get("x_unit","")}')
        self.rationale=QLineEdit();self.rationale.setObjectName("p520_rationale");self.rationale.setMaxLength(2000)
        self.rationale.setPlaceholderText("仅在普通准入要求说明条件差异时，由研究者自行填写")
        form.addRow("核对目标浓度",self.target);form.addRow("条件差异说明",self.rationale)
        lay.addLayout(form)
        self.tabs=QTabWidget();lay.addWidget(self.tabs,1)
        self.table=_table(["指标","单位","原 A","本次 C","C − A"]);self.table.setObjectName("p520_results")
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tabs.addTab(self.table,"比较结果")
        self.result=_box("p520_result");self.tabs.addTab(self.result,"身份、参数与准入")
        self.trace=PointTrace520(self.s);self.tabs.addTab(self.trace,"逐点来源")
        self.message=_label("",name="p520_compare_status");lay.addWidget(self.message)
        foot=QHBoxLayout()
        self.build=_button("生成 C − A 预览","p520_build",self.preview)
        self.record=_button("登记这份比较","p520_record",self.commit)
        self.close_btn=_button("关闭","p520_cmp_close",self.reject)
        for w in (self.build,self.record):foot.addWidget(w)
        foot.addStretch();foot.addWidget(self.close_btn);lay.addLayout(foot)
        self.c.currentIndexChanged.connect(self.reset);self.target.textChanged.connect(self.reset);self.rationale.textChanged.connect(self.reset)
        self.reset();self.close_btn.setFocus()
        self.watch=QTimer(self);self.watch.setInterval(300);self.watch.timeout.connect(self._fresh)
        self.finished.connect(self.watch.stop);self.watch.start()

    def _fresh(self):
        if self.saved_entry:return False
        if stamp(self.s)==self.stamp:return True
        self.proposal=None;self.table.setRowCount(0);self.trace.set_snapshot(None)
        self.result.clear();self.record.setEnabled(False);self.build.setEnabled(False)
        self.c.setEnabled(False);self.target.setEnabled(False);self.rationale.setEnabled(False)
        self.message.setText("工程、保存基线或数据已变。旧选择已撤销；关闭并从原问题重新核对。")
        self.watch.stop()
        return False

    def reset(self,*_):
        self.proposal=None;self.record.setEnabled(False);self.table.setRowCount(0);self.trace.set_snapshot(None)
        ref=self.ctx.get("reference") or {}
        selected=next((v for v in self.ctx.get("candidates",[]) if v["id"]==self.c.currentData()),None)
        self.result.setPlainText(_lines("原 A（固定）",_side_text(ref),
            "\n本次 C",_side_text(selected) if selected else "未选择，不采用最新或唯一候选。"))
        self.message.setText("这只是准备，还没有生成或登记比较。")
        self.build.setEnabled(bool(selected and selected.get("eligible") and self.target.text().strip() and not self.saved_entry))

    def preview(self):
        if not self._fresh() or not self.build.isEnabled():return
        self.reset()
        try:
            target=float(self.target.text().strip())
            if not isfinite(target):raise ValueError("请输入有限数值的目标浓度。")
            packet=resume520.preview(self.s,self.plan_id,self.ctx["token"],self.c.currentData(),
                                     target_x=target,confirmation=self.rationale.text().strip())
            snap=packet["snapshot"]
            for name,unit,a,c,delta in metric_rows(snap):_append(self.table,(name,unit,a,c,delta),signed=4)
            self.trace.set_snapshot(snap)
            details=[]
            for role,v in zip(("原 A · 固定","本次 C · 普通比较 B 槽"),ordered_pair(snap)):
                details.append(f'{role}：{v["run_id"]} / {v["fit_id"]}  窗口 {v["window"]}')
            notes=[*snap.get("blockers",()),*snap.get("requires_confirmation",()),*snap.get("warnings",())]
            planned={"snapshot":{"target_x":self.ctx.get("target_x"),"x_unit":self.ctx["reference"]["x_unit"]}}
            scope=_scope_text(target_scope(planned,{"snapshot":snap})) if snap.get("compatible") else ""
            self.result.setPlainText("\n".join([scope,*details,*notes]))
            if snap.get("publishable") and snap.get("eligibility")=="publishable" and snap.get("compatible"):
                self.proposal=packet;self.record.setEnabled(True);self.tabs.setCurrentIndex(0)
                self.message.setText("可登记；这是预览，不是正式证据。观测差与模型差分别显示。")
            else:
                self.tabs.setCurrentIndex(1)
                self.message.setText("证据未通过普通比较准入；见身份、参数与准入。")
        except ERRORS as exc:
            self.message.setText(str(exc));self.message.setToolTip(str(exc))

    def commit(self):
        if not self.proposal or not self._fresh():return
        packet,self.proposal=self.proposal,None
        self.record.setEnabled(False)
        try:
            self.saved_entry=resume520.commit(self.s,packet,{k:"" for k,_ in NOTES})
            if not self.saved_entry:raise ValueError("未获得比较记录的编号。请关闭并核对。")
            self.message.setText("比较已登记到本次会话，尚未正式保存。关闭窗口并 Ctrl+S 后再回到原问题。")
            self.build.setEnabled(False);self.target.setEnabled(False);self.c.setEnabled(False);self.rationale.setEnabled(False)
            self.watch.stop()
        except ERRORS as exc:
            self.reset();self.message.setText(str(exc));self.message.setToolTip(str(exc))

class Question520(QDialog):
    """One exact plan. Opening it only reads; decisions and formal saves are separate."""
    def __init__(self,host,plan_id,parent=None):
        super().__init__(parent or host)
        self.setObjectName("p520_question")
        self.host,self.s,self.plan_id=host,host.service,plan_id
        self.outcome=None; self.route=None;self.ctx=None;self.open_stamp=stamp(self.s)
        _bounded_dialog(self,"回到原问题 · 下一步与历史",830,515)
        lay=QVBoxLayout(self)
        self.title=_label("",name="p520_question_title");self.title.setProperty("role","section")
        self.question=_label("",name="p520_question_text")
        lay.addWidget(self.title);lay.addWidget(self.question)
        self.status=_label("",name="p520_progress");lay.addWidget(self.status)
        self.detail=_box("p520_question_details");lay.addWidget(self.detail,1)
        job=QHBoxLayout()
        self.prepare_btn=_button("准备 A/C 比较","p520_prepare",self.compare)
        self.review_btn=_button("选择正式条目并复核…","p520_review",self.review)
        self.action_btn=_button("查看对应执行","p520_stage_action",self.navigate)
        job.addWidget(self.prepare_btn);job.addWidget(self.review_btn);job.addWidget(self.action_btn)
        job.addStretch();lay.addLayout(job)
        self.message=_label("",name="p520_question_status");lay.addWidget(self.message)
        foot=QHBoxLayout()
        self.pin_btn=_button("下次从这里继续","p520_pin",self.pin)
        self.pin_btn.setToolTip("在本机把这份正式工程的续做位置设为当前计划；不会保存工程或改变研究记录。")
        foot.addWidget(self.pin_btn);foot.addStretch()
        self.close_btn=_button("关闭","p520_close",self.reject);foot.addWidget(self.close_btn);lay.addLayout(foot)
        self.refresh();self.close_btn.setFocus()
        self.watch=QTimer(self);self.watch.setInterval(300);self.watch.timeout.connect(self.check_stale)
        self.finished.connect(self.watch.stop);self.watch.start()

    def check_stale(self):
        if self.ctx is not None and stamp(self.s)!=self.open_stamp and self.isEnabled():
            self.ctx=None
            for button in (self.prepare_btn,self.action_btn,self.review_btn,self.pin_btn):button.setEnabled(False)
            self.status.setText("工程或保存状态已变化，旧入口已失效。")
            self.detail.clear();self.message.setText("请关闭后重新打开同一问题，不沿用先前选择。")
        return self.ctx is not None

    def refresh(self):
        self.open_stamp=stamp(self.s)
        # A background Home refresh may observe another window's newer choice.
        # Pin only against the version this dialog saw when it was populated.
        self._pin_revision=getattr(self.s,"_resume_observed",None)
        try:self.ctx=resume520.context(self.s,self.plan_id)
        except ERRORS as exc:
            self.ctx=None;self.detail.setPlainText(str(exc));self.title.setText("找不到这份原问题")
            self.question.clear();self.status.setText("只读，不猜测其他对象。")
            for b in (self.prepare_btn,self.review_btn,self.action_btn,self.pin_btn):b.setEnabled(False)
            return
        ctx=self.ctx
        self.title.setText("C 计划："+ctx["name"]+"  ·  …"+self.plan_id[-10:])
        self.title.setToolTip(self.plan_id)
        self.question.setText("原问题："+(ctx.get("question") or "未登记"))
        state=ctx["state"];self.status.setText("本次进度："+stage_text(ctx)+"。"+ctx["reason"])
        xp=ctx.get("experiment_id");ref=ctx.get("reference") or {}
        target=ctx.get("target_x")
        info=["原计划目标："+(fmt(target)+" "+ref.get("x_unit","") if target is not None else "未指定"),
              "所选计划："+self.plan_id, "确切执行："+(_term(ctx.get("execution_name"))+" / "+xp if xp else "尚无执行"),
              "来源待办："+_term(ctx.get("task_id")), "来源笔记："+_term(ctx.get("note_id")),
              "原 A/B 比较条目："+_term(ctx.get("origin_entry_id")),"原快照："+_term(ctx.get("origin_snapshot_id")),
              "原快照摘要："+_term(ctx.get("origin_snapshot_digest")),
              "\n原 A · 确切冻结参照",_side_text(ref)]
        for source in ref.get("sources",()):
            info.append("  数据 "+_term(source.get("dataset_id"))+" · 采集 "+_term(source.get("acquisition_id"))+
                        " · 来源 SHA-256 "+_term(source.get("sha256")))
        for row in ctx.get("candidates",[]):
            info.extend(("\n本次 C 拟合："+str(row["fit_id"]),_side_text(row),row.get("reason") or ""))
        for row in ctx.get("pending_entries",[]):
            info.append("待存会话条目："+row["entry_id"]+"（不是正式证据）")
            info.append(_scope_text(row["target_scope"]))
        for row in ctx.get("formal_entries",[]):
            current={"current":"当前可核","historical":"历史，需复核","unknown":"资格待核"}.get(row.get("evidence_state"),"资格待核")
            info.append("正式条目："+row["entry_id"]+"  ·  "+current)
            info.append(_scope_text(row["target_scope"]))
        review_n=ctx.get("review_count",0)
        info.append("\n人工判断："+(f'{review_n} 条；最新一条'+("已随工程保存" if ctx.get("latest_review_saved") else "仍待保存") if review_n else "尚未登记。比较可用不等于问题已回答。"))
        self.detail.setPlainText("\n".join(info))
        self.prepare_btn.setEnabled(state=="prepare")
        self.review_btn.setEnabled(bool(ctx.get("formal_entries") or review_n))
        self.review_btn.setText("选择正式条目并复核…" if ctx.get("formal_entries") else "复核历史…")
        self.action_btn.setVisible(state in {"fit","handoff","plan","blocked"})
        self.action_btn.setText({"plan":"查看这个计划","handoff":"执行交接与待核","fit":"查看本次执行的数据"}.get(state,"查看计划与来路"))
        self.action_btn.setEnabled(True);self.pin_btn.setEnabled(self.s.path is not None)
        self.message.setText("此处不会自动创建执行、保存比较或替你填写判断。")

    def pin(self):
        if not self.check_stale():return
        try:
            resume520.pin(self.s,self.plan_id,expected=self._pin_revision)
            self._pin_revision=getattr(self.s,"_resume_observed",None)
            self.message.setText("已设为本机续做位置。只定位当前计划，工程和科研历史未改。")
            self.host.home.reload_position()
        except ERRORS as exc:self.message.setText(str(exc))

    def compare(self):
        if not self.check_stale() or self.ctx["state"]!="prepare":return
        d=ScopedCompare520(self.host,self.plan_id,self.ctx,self); d.exec()
        if d.saved_entry:
            self.outcome=d.saved_entry
            self.host.autosave_timer.start()   # recovery only, never a formal save
        self.refresh()

    def review(self):
        if not self.check_stale() or not self.review_btn.isEnabled():return
        d=Review520(self.s,self.plan_id,self,self.host.project_suffix);d.exec()
        if d.outcome:
            self.outcome=d.outcome["id"];self.host.autosave_timer.start()
        self.refresh()

    def navigate(self):
        if not self.check_stale():return
        state=self.ctx["state"]
        self.route=("handoff",self.ctx["experiment_id"]) if state=="handoff" else (
            ("data",self.ctx["experiment_id"]) if state=="fit" else ("plan",self.plan_id))
        self.accept()
