"""Keep 5.4 routes and add one deliberate next-round planning route."""
from PySide6.QtWidgets import QFileDialog, QInputDialog, QPushButton

from .compare_adapter53 import CompareSource
from .followup54_view import HomePage54
from .lab_trace import guard_output
from .profile55 import SUFFIX, VERSION, settings_dir
from .research_view55 import CompareDialog55, PlanSourceDialog55, ResearchDialog55
from .service55 import Workstation55
from .shell54 import LabPage54, MainWindow54
from .theme import action


class HomePage55(HomePage54):
    def __init__(self, host):
        super().__init__(host)
        self.research = action("phase55HomeResearch", "研究待办", host.open_research, "lab")
        top = self.layout().itemAt(0).layout()
        top.insertWidget(top.count()-2, self.research)
        self.research.setToolTip("整理已保存比较的证据缺口与下一轮验证；不会替你生成结论。")


class LabPage55(LabPage54):
    def __init__(self, host):
        super().__init__(host)
        self.origin55 = action("phase55PlanSource", "后续计划来源", self._show_source, "folder")
        side = self.verify_conditions.parentWidget().layout()
        side.insertWidget(side.indexOf(self.review_reanalysis)+1, self.origin55)
        self.update_evidence_status()

    def update_evidence_status(self):
        super().update_evidence_status()
        if hasattr(self, "origin55"):
            has_origin = self.kind == "plan" and self.oid and self.host.service.source_for_plan(self.oid)
            self.origin55.setVisible(bool(has_origin))
            self.origin55.setEnabled(bool(has_origin))

    def _show_source(self):
        if self.kind=="plan" and self.oid:
            self.host.open_plan_source(self.oid)


class MainWindow55(MainWindow54):
    version = VERSION
    project_suffix = SUFFIX
    project_filter = "科研工作站 5.5 候选工程 (*.ecl55)"
    workstation_type = Workstation55
    spaces = {**MainWindow54.spaces, "lab":("实验", "实验管理", LabPage55),
              "home":("主页", "科研主页", HomePage55)}

    def __init__(self, state_dir=None, prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(), prompt_recovery=prompt_recovery)
        old = self.findChild(QPushButton, "phase52LegacyCopy")
        old.setText("从旧工程创建 5.5 副本")
        old.setToolTip("只读复制 .ecl54/.ecl531/.ecl53/.ecl52；另存 .ecl55，不覆盖旧文件。")

    def open_legacy_project(self, path=None):
        if self.busy:
            return False
        if not path:
            path = QFileDialog.getOpenFileName(self, "从旧版本建立独立的 5.5 工程", "",
                                               "旧工程 (*.ecl54 *.ecl531 *.ecl53 *.ecl52)")[0]
        if not path:
            return False
        def load():
            return self.run("只读复制旧工程", lambda:self.service.open_legacy_copy(path),
                            lambda _:self._loaded("独立副本已打开。旧证据原样保存，请另存 .ecl55。"))
        return load() if self._confirm_leave(load) else False

    def open_compare(self, *, entry_id=None):
        if self.busy or not self._lab_flush():
            return False
        project = self.service.project
        epoch = self.service.generation
        try:
            items = self.service.research_comparisons()
            dialog = CompareDialog55(CompareSource(self.service), self, history=items,
                                     save=self.service.save_comparison,
                                     export_safe=lambda output:guard_output(project, output),
                                     current_evidence=self.service.source_current_evidence,
                                     open_research=lambda key:self.open_research(key, navigate=False))
            if entry_id is not None:
                i = next((i for i, r in enumerate(items) if r["entry_id"]==entry_id), None)
                if i is None:
                    raise ValueError("找不到本项目的这条已保存比较。")
                index = dialog.history.findData(i)
                if index < 1 or dialog.history.itemData(index)!=i:
                    raise ValueError("显示的条目与保存的比较不一致。")
                dialog.history.setCurrentIndex(index)
            dialog.exec()
        except (ValueError, TypeError, KeyError, OSError) as error:
            self.status(f"无法打开比较：{error}", True)
            return False
        if epoch!=self.service.generation:
            self.changed("已追加本地记录。Ctrl+S 保存 .ecl55。")
        return True

    def open_research(self, comparison_id=None, *, navigate=True):
        if self.busy or not self._lab_flush():
            return False
        if comparison_id is None:
            entries = self.service.research_comparisons()
            if not entries:
                self.status("还没有可回查的比较。请在分析比较后先保存一条记录。")
                return False
            options = {f"比较 {i} · 浓度 {row['snapshot'].get('target_x','未填写')} · {row['entry_id']}":row["entry_id"]
                       for i, row in reversed(list(enumerate(entries,1)))}
            picked, okay = QInputDialog.getItem(self, "选择已保存的比较", "请选择准确的原比较；不会自动选最近一条。",
                                               ["请选择…", *options], 0, False)
            if not okay or picked not in options:
                return False
            comparison_id = options[picked]
        epoch = self.service.generation
        try:
            dialog = ResearchDialog55(self.service, self, comparison_id=comparison_id,
                                      open_comparison=lambda x:self.open_compare(entry_id=x))
            dialog.exec()
            if epoch!=self.service.generation:
                self.changed("已保存在工程内的研究记录。Ctrl+S 正式保存 .ecl55。")
            if dialog.outcome:
                if navigate:
                    self.lab.open_object("plan", dialog.outcome["plan_id"])
                self.status("后续计划已建，仍是计划。没有建立执行、关联样品或继承实际结果。")
        except (ValueError, TypeError, KeyError, OSError) as error:
            self.status(f"无法打开研究待办：{error}", True)
            return False
        return True

    def open_plan_source(self, plan_id):
        if self.busy or not self._lab_flush():
            return False
        try:
            dialog = PlanSourceDialog55(self.service, plan_id, self,
                                        open_comparison=lambda x:self.open_compare(entry_id=x))
            dialog.exec()
        except (ValueError, TypeError, KeyError, OSError) as error:
            self.status(f"无法打开后续计划来源：{error}",True)
            return False
        return True
