"""Expose exact C-plan continuation without changing existing 5.5 research routes."""
from PySide6.QtWidgets import QFileDialog, QInputDialog, QPushButton

from .profile56 import SUFFIX, VERSION, settings_dir
from .service56 import Workstation56
from .shell55 import HomePage55, LabPage55, MainWindow55
from .theme import action


class HomePage56(HomePage55):
    def __init__(self,host):
        super().__init__(host)
        self.continuation56 = action("phase56HomeContinuation","C 续做",host.choose_continuation,"folder")
        bar = self.layout().itemAt(0).layout()
        bar.insertWidget(bar.count()-2,self.continuation56)
        self._continuation_caption()

    def _continuation_caption(self):
        try:
            rows = self.host.service.list_continuations()
            self.continuation56.setText(f"C 续做（{len(rows)}）")
            self.continuation56.setToolTip(
                "定位后续计划与本次执行，不按名称猜，不自动开始。"
                if rows else "这个工程暂无尚需继续的 C 计划。")
            self.continuation56.setEnabled(bool(rows))
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self.continuation56.setText("C 续做 · 待核")
            self.continuation56.setToolTip(str(exc))
            self.continuation56.setEnabled(True)

    def refresh(self):
        super().refresh()
        if hasattr(self,"continuation56"):
            self._continuation_caption()


class LabPage56(LabPage55):
    def start_plan(self):
        plan_id = self.oid
        if self.kind=="plan" and plan_id and self.host.service.source_for_plan(plan_id):
            return self.host.open_continuation(plan_id)
        return super().start_plan()


class MainWindow56(MainWindow55):
    version = VERSION
    project_suffix = SUFFIX
    project_filter = "科研工作站 5.6 候选工程 (*.ecl56)"
    workstation_type = Workstation56
    spaces = {**MainWindow55.spaces, "home":("主页","科研主页",HomePage56),
              "lab":("实验","实验管理",LabPage56)}

    def __init__(self,state_dir=None,prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(),prompt_recovery=prompt_recovery)
        old = self.findChild(QPushButton,"phase52LegacyCopy")
        old.setText("从旧工程创建 5.6 副本")
        old.setToolTip("只读复制 .ecl55/.ecl54/.ecl531/.ecl53/.ecl52；另存 .ecl56，不覆盖旧工程。")

    def changed(self,message=""):
        if message in {"已追加本地记录。Ctrl+S 保存 .ecl55。",
                       "已保存在工程内的研究记录。Ctrl+S 正式保存 .ecl55。"}:
            message=message.replace(".ecl55",SUFFIX)
        return super().changed(message)

    def open_legacy_project(self,path=None):
        if self.busy:
            return False
        if not path:
            path=QFileDialog.getOpenFileName(self,"从旧版本建立独立的 5.6 工程","",
                         "旧工程 (*.ecl55 *.ecl54 *.ecl531 *.ecl53 *.ecl52)")[0]
        if not path:
            return False
        def load():
            return self.run("只读复制旧工程",lambda:self.service.open_legacy_copy(path),
                            lambda _:self._loaded("已打开独立副本；请另存 .ecl56，原工程不改。"))
        return load() if self._confirm_leave(load) else False

    def choose_continuation(self):
        if self.busy or not self._lab_flush():
            return False
        try:
            tasks = self.service.list_continuations()
            if not tasks:
                self.home.refresh()
                self.status("没有可定位的 C 待办。可以先从一个已保存的比较加入待验证项。")
                return False
            options={f"{item.title}  ·  {item.plan_id}":item.semantic_key for item in tasks}
            text,okay=QInputDialog.getItem(self,"选择确切的后续计划",
                    "同名计划按各自 ID 核对；查看不会创建实验。",
                    ["请选择…",*options],0,False)
            if not okay or text not in options:
                return False
            task=self.service.resolve_continuation(options[text])
            if not task:
                raise ValueError("该待办已经更新，请重新选择。")
            return self.open_continuation(task.plan_id)
        except (ValueError,TypeError,KeyError,OSError) as exc:
            self.home.refresh()
            self.status(f"未打开旧待办：{exc}",True)
            return False

    def open_continuation(self,plan_id):
        if self.busy or not self._lab_flush():
            return False
        from .continuation_view56 import ContinuationDialog56
        try:
            dialog=ContinuationDialog56(self.service,plan_id,self,
                            open_plan=lambda pid:self.lab.open_object("plan",pid),
                            open_comparison=lambda cid:self.open_compare(entry_id=cid),
                            open_record=lambda eid:self.lab.open_object("record",eid))
            dialog.exec()
            if dialog.outcome:
                self.changed("新执行已登记。实际条件和身份仍留空；Ctrl+S 保存 .ecl56。")
                self.lab.open_object("record",dialog.outcome["experiment_id"])
            return True
        except (ValueError,TypeError,KeyError,OSError) as exc:
            self.status(f"未登记新执行：{exc}",True)
            return False
