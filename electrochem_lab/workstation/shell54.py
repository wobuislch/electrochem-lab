"""5.4 narrow consent-based routes for a daily local researcher."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QInputDialog, QLabel, QMessageBox, QPushButton

from .compare_adapter53 import CompareSource
from .compare_view54 import CompareDialog54
from .followup54 import resolve_followup
from .followup54_view import HomePage54
from .lab_trace import guard_output
from .matrix_adapter53 import commit_samples, prepare_context
from .profile54 import SUFFIX, VERSION, settings_dir
from .service54 import Workstation54
from .shell531 import LabPage531, MainWindow531
from .theme import action
from .workflow521 import is_cancelled
from .workflow521_view import MatrixDialog, _PAGE


class LabPage54(LabPage531):
    def __init__(self, host):
        super().__init__(host)
        self.review_reanalysis = action("phase54Reanalysis", "查看更正与定向重算",
                                        host.open_reanalysis, "analysis")
        side = self.verify_conditions.parentWidget().layout()
        side.insertWidget(side.indexOf(self.verified_conditions)+1, self.review_reanalysis)
        self.update_evidence_status()

    def update_evidence_status(self):
        super().update_evidence_status()
        eid = self.oid if self.kind == "record" else None
        fact = self.host.service.condition_evidence(eid) if eid else None
        self.verify_conditions.setText("登记更正" if fact else "确认实际条件")
        if hasattr(self, "review_reanalysis"):
            choices = self.host.service.condition_corrections(eid) if eid else []
            self.review_reanalysis.setVisible(bool(choices))
            self.review_reanalysis.setEnabled(bool(choices))
            if choices:
                self.verified_conditions.setText(
                    self.verified_conditions.text() + f" · 已有 {len(choices)} 条更正，旧结果不覆盖。")


class MainWindow54(MainWindow531):
    version = VERSION
    project_suffix = SUFFIX
    project_filter = "科研工作站 5.4 候选工程 (*.ecl54)"
    workstation_type = Workstation54
    spaces = {**MainWindow531.spaces, "lab": ("实验", "实验管理", LabPage54),
              "home": ("主页", "科研主页", HomePage54)}

    def __init__(self, state_dir=None, prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(), prompt_recovery=prompt_recovery)
        for label in self.home.findChildren(QLabel):
            if ".ecl531" in label.text():
                label.setText(label.text().replace(".ecl531", SUFFIX))
        legacy = self.findChild(QPushButton, "phase52LegacyCopy")
        legacy.setText("从旧工程创建 5.4 副本")
        legacy.setToolTip("只读打开 .ecl531/.ecl53/.ecl52；另存 .ecl54，不覆盖旧工程。")

    def open_condition_confirmation(self, *, focus_field=None):
        if self.busy or not self._lab_flush():
            return False
        eid = self.lab.oid
        if self.lab.kind != "record" or not eid:
            self.status("先打开已登记的实验记录。", True)
            return False
        existing=self.service.condition_evidence(eid)
        if existing:
            from .correction_view54 import CorrectionDialog
            dialog=CorrectionDialog(self.service,eid,self)
        else:
            from .actual_conditions_view531 import ConditionDialog
            dialog=ConditionDialog(self.service,eid,self)
        if focus_field in {"conditions","parameters","protocol"}:
            focus=getattr(dialog, {"conditions":"free","parameters":"parameters","protocol":"protocol"}[focus_field])
            name={"conditions":"实际条件","parameters":"实际参数","protocol":"实际方法"}[focus_field]
            dialog.setProperty("phase54TargetField",focus_field)
            dialog.setWindowTitle(dialog.windowTitle()+" · 待核："+name)
            def direct():
                if dialog.mode.currentData() in {"actual","partial"}:
                    dialog.tabs.setCurrentIndex(2)
                    focus.setFocus()
                    dialog.tabs.widget(2).ensureWidgetVisible(focus)
            dialog.tabs.setCurrentIndex(2)
            dialog.mode.currentIndexChanged.connect(direct)
        dialog.exec()
        if not (dialog.outcome if existing else dialog.evidence):
            return False
        self.lab.update_evidence_status()
        self.changed("更正已登记。旧记录保留，请复核影响并选择是否重算。" if existing
                     else "实际条件依据已登记。过去分析不会被倒填。")
        return True

    def open_followup(self, task):
        if self.busy or not self._lab_flush():
            return False
        try:
            current = resolve_followup(self.service, task.semantic_key)
            if current is None:
                self.home.refresh()
                self.status("该待办已处理或已变化，未执行旧操作。")
                return False
            if current.kind == "deferred_matrix":
                return self._open_pending_matrix(current)
            if current.kind == "pending_conditions":
                self.navigate("lab")
                self.lab.open_object("record", current.experiment_id)
                return self.open_condition_confirmation(focus_field=current.focus_field)
            if current.kind == "unconfirmed_import":
                if current.acquisition_id:
                    self.navigate("lab")
                    self.lab.open_object("acquisition", current.acquisition_id)
                    self.status("请核对这次采集。没有自动修改任何关联。")
                    return True
                row=next(d for d in self.service.datasets if d["id"]==current.curve_id)
                self.current_eid=row.get("experiment_id")
                self.data.set_experiment(self.current_eid)
                self.navigate("data")
                # Keep data identity exact even when names repeat.
                self.analysis.refresh(ids=[row["id"]])
                self.show_trace("dataset", row["id"])
                self.status("已打开原始来源；采集关联未被自动填写。")
                return True
            if current.kind == "stale_comparison":
                self.navigate("analysis")
                return self.open_compare(entry_id=current.entry_id)
            raise ValueError("不识别的待办类型。")
        except (ValueError, KeyError, TypeError, OSError, StopIteration) as exc:
            self.status("无法直达待办：" + str(exc), True)
            return False

    def _open_pending_matrix(self, task):
        self.navigate("lab")
        self.lab.open_object("record",task.experiment_id)
        ctx=prepare_context(self.service,task.experiment_id,task.batch_id)
        dialog=MatrixDialog(ctx,lambda p:commit_samples(self.service,task.experiment_id,task.batch_id,p),self)
        state=dialog.states.get(task.row_id, {})
        if state.get("action")!="defer" or state.get("batch_id")!=task.batch_id:
            raise ValueError("该行不再是这批的暂缓项。")
        dialog.setObjectName("phase54FocusedMatrix")
        dialog.setProperty("phase54TargetRowId",task.row_id)
        pending=[r for r in dialog.ctx.rows if not is_cancelled(r)
                 and dialog.states.get(r["row_id"],{}).get("action") in (None,"defer")]
        pos=next((i for i,r in enumerate(pending) if r["row_id"]==task.row_id),None)
        if pos is None:
            raise ValueError("该行已不在待登记范围。")
        dialog.pending.setChecked(True)
        dialog._show(pos//_PAGE)
        column=dialog.table.item(pos%_PAGE,0)
        if column is None or column.data(Qt.ItemDataRole.UserRole)!=task.row_id:
            raise ValueError("未能定位准确的计划行，未发起登记。")
        dialog.table.setCurrentItem(column)
        dialog.table.scrollToItem(column)
        if dialog.exec():
            self.lab.open_object("record",task.experiment_id)
            self.changed("已登记所确认反馈；请核对后续电极和采集归属。")
        return True

    def open_compare(self, *, entry_id=None):
        if self.busy or not self._lab_flush():
            return False
        p=self.service.project
        epoch=self.service.generation
        try:
            items=p["extra53"]["comparisons"]
            dialog=CompareDialog54(CompareSource(self.service),self,history=items,
                                  save=self.service.save_comparison,
                                  export_safe=lambda path:guard_output(p,path),
                                  current_evidence=self.service.source_current_evidence)
            if entry_id is not None:
                index=next((i for i,x in enumerate(items) if x["entry_id"]==entry_id),None)
                if index is None:
                    raise ValueError("找不到该条比较记录。")
                display_index = dialog.history.findData(index)
                if display_index < 1 or dialog.history.itemData(display_index) != index:
                    raise ValueError("历史选择与保存的条目不一致。")
                dialog.history.setCurrentIndex(display_index)
            dialog.exec()
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self.status(f"无法打开比较：{exc}",True)
            return False
        if epoch!=self.service.generation:
            self.changed("比较记录已追加。Ctrl+S 保存 .ecl54。")
        return True

    def open_reanalysis(self):
        from .reanalysis54 import reanalysis_candidates, preview_reanalysis, apply_reanalysis
        if self.busy or not self._lab_flush() or self.lab.kind!="record" or not self.lab.oid:
            return False
        changes=self.service.condition_corrections(self.lab.oid)
        if not changes:
            self.status("尚无可复核的条件更正。",True)
            return False
        change=changes[-1]
        try:
            options=reanalysis_candidates(self.service,change["id"])
            enabled=[x for x in options if x["can_apply"]]
            if not enabled:
                detail=next((str(x.get("blockers") or x.get("reason")) for x in options
                             if x.get("blockers") or x.get("reason")), "")
                QMessageBox.information(self,"没有可定向重算的原拟合",
                     "没有可用的单一执行记录完整拟合。窗口、数据或来源不明确时请回到分析页人工核对。"+detail)
                return False
            options_by_label={f"运行 {x['run_id'][:12]} · 拟合 {x['fit_id'][:12]}":x for x in enabled}
            label,accepted=QInputDialog.getItem(self,"选择确切的旧标曲 / 重算",
                 "只取本次更正所影响的完整数据集；不自动发布、覆盖或补写旧分析。",
                 ["请选择…",*options_by_label],0,False)
            if not accepted or label not in options_by_label:
                return False
            target=options_by_label[label]
            plan=preview_reanalysis(self.service,change["id"],target["run_id"],target["fit_id"])
            choice=QMessageBox.question(self,"明确启动新的计算",
                label+"\n保留历史运行和拟合。仅按冻结参数和已核当前证据生成新运行；比较仍须单独核对。",
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
            if choice!=QMessageBox.StandardButton.Yes:
                return False

            def complete(result):
                self.changed("定向重算已生成新运行。先核对来源和残差，需要时新建对照；原记录未改。")

            return self.run("按更正证据定向重算",lambda:apply_reanalysis(self.service,plan),complete)
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self.status("不能定向重算：" + str(exc), True)
            return False

    def open_legacy_project(self, path=None):
        if self.busy:
            return False
        if not path:
            path=QFileDialog.getOpenFileName(self,"从旧版本建立独立的 5.4 工程","",
                                        "旧工程 (*.ecl531 *.ecl53 *.ecl52)")[0]
        if not path:
            return False
        def load():
            return self.run("只读复制旧工程",lambda:self.service.open_legacy_copy(path),
                            lambda _:self._loaded("独立副本已打开。旧证据原样保存，请另存为 .ecl54。"))
        return load() if self._confirm_leave(load) else False

