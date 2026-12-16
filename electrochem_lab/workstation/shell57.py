"""Add a scoped execution-handoff view; reuse the trusted registration screens."""
from PySide6.QtWidgets import QFileDialog, QPushButton

from .profile57 import SUFFIX, VERSION, settings_dir
from .service57 import Workstation57
from .shell56 import LabPage56, MainWindow56
from .theme import action


class LabPage57(LabPage56):
    def __init__(self,host):
        super().__init__(host)
        self.execution_review57=action("phase57ExecutionReview","执行交接与待核",self._review,"lab")
        side=self.origin55.parentWidget().layout()
        side.insertWidget(side.indexOf(self.origin55)+1,self.execution_review57)
        self.update_evidence_status()

    def update_evidence_status(self):
        super().update_evidence_status()
        if hasattr(self,"execution_review57"):
            active=self.kind=="record" and self.oid and self.host.service.is_execution_review(self.oid)
            self.execution_review57.setVisible(bool(active))
            self.execution_review57.setEnabled(bool(active))

    def _review(self):
        if self.kind=="record" and self.oid:
            return self.host.open_execution_review(self.oid)
        return False


class MainWindow57(MainWindow56):
    version=VERSION
    project_suffix=SUFFIX
    project_filter="科研工作站 5.7 候选工程 (*.ecl57)"
    workstation_type=Workstation57
    spaces={**MainWindow56.spaces,"lab":("实验","实验管理",LabPage57)}

    def __init__(self,state_dir=None,prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(),prompt_recovery=prompt_recovery)
        old=self.findChild(QPushButton,"phase52LegacyCopy")
        old.setText("从旧工程创建 5.7 副本")
        old.setToolTip("显式只读复制 5.2–5.6 候选；另存 .ecl57，原件不改变。")

    def changed(self,message=""):
        if message in {"新执行已登记。实际条件和身份仍留空；Ctrl+S 保存 .ecl56。",
                       "已追加本地记录。Ctrl+S 保存 .ecl55。",
                       "已保存在工程内的研究记录。Ctrl+S 正式保存 .ecl55。"}:
            message=message.replace(".ecl56",SUFFIX).replace(".ecl55",SUFFIX)
        return super().changed(message)

    def open_legacy_project(self,path=None):
        if self.busy:
            return False
        if not path:
            path=QFileDialog.getOpenFileName(self,"从旧版本建立独立的 5.7 工程","",
                    "旧工程 (*.ecl56 *.ecl55 *.ecl54 *.ecl531 *.ecl53 *.ecl52)")[0]
        if not path:
            return False
        def load():
            return self.run("只读复制旧工程",lambda:self.service.open_legacy_copy(path),
                            lambda _:self._loaded("已打开独立副本；请另存 .ecl57，原件未改变。"))
        return load() if self._confirm_leave(load) else False

    def open_execution_review(self,experiment_id):
        if self.busy or not self._lab_flush():
            return False
        from .execution_review_view57 import ExecutionReviewDialog57
        try:
            if not self.service.is_execution_review(experiment_id):
                raise ValueError("当前不是有明确来路的后续执行。")
            requested=[]
            def request(route):
                requested[:]=[route]
                dialog.accept()
                return True
            dialog=ExecutionReviewDialog57(self.service,experiment_id,self,navigate=request)
            dialog.exec()
            if requested:
                return self._open_review_target(experiment_id,requested[0])
            return True
        except (ValueError,TypeError,KeyError,OSError) as error:
            self.status(f"未打开交接目标：{error}",True)
            return False

    def _open_review_target(self,experiment_id,requested):
        if self.busy or not self._lab_flush():
            return False
        now=self.service.resolve_review_action(requested.get("key"))
        if not now or now.get("experiment_id")!=experiment_id:
            raise ValueError("交接所指向的对象已变化。未猜测其他目标，请重新打开交接。")
        kind,oid=now["kind"],now["object_id"]
        if kind=="actual" and oid==experiment_id:
            self.lab.open_object("record",experiment_id)
            if self.lab.kind!="record" or self.lab.oid!=experiment_id:
                raise ValueError("无法定位准确的实际条件记录。")
            state=self.service.inspect_execution_review(experiment_id)["actual"]
            missing=state.get("missing_fields") or state.get("missing") or ()
            first=next((x for x in missing if x in {"conditions","parameters","protocol"}),None)
            return self.open_condition_confirmation(focus_field=first)
        if kind in {"acquisition","dataset"}:
            self.lab.open_object(kind,oid)
            return True
        if kind in {"orig","comparison"}:
            return self.open_compare(entry_id=oid)
        raise ValueError("本页不能自动启动、写入或执行该操作。")
