"""Candidate user entry, conditioning controls without modifying old forms."""
from PySide6.QtWidgets import QFileDialog, QLabel, QPushButton

from .lab_page52 import LabPage52
from .profile531 import SUFFIX, VERSION, settings_dir
from .service531 import Workstation531
from .shell53 import MainWindow53
from .theme import action


class LabPage531(LabPage52):
    def __init__(self, host):
        super().__init__(host)
        self.verified_conditions = QLabel()
        self.verified_conditions.setObjectName("labEvidenceState531")
        self.verified_conditions.setWordWrap(True)
        self.verify_conditions = action(
            "phase531Conditions", "确认实际条件", host.open_condition_confirmation, "edit")
        layout = self.find.parentWidget().layout()
        pos = layout.indexOf(self.find)
        layout.insertWidget(pos, self.verify_conditions)
        layout.insertWidget(pos+1, self.verified_conditions)
        self.update_evidence_status()

    def _show(self, kind, oid, values=None, clear=False, keep_list=False):
        result = super()._show(kind, oid, values, clear, keep_list)
        # Old fields may include plan defaults. Keep the contents readable as
        # existing notes, but say plainly that these are not evidence in 531.
        if kind == "record" and self.tabs:
            for label in self.tabs.findChildren(QLabel):
                text = label.text()
                if text == "实际条件":
                    label.setText("旧条件文本（非确认凭证）")
                elif text == "实验方法":
                    label.setText("旧方法文本（非确认凭证）")
        if hasattr(self, "verified_conditions"):
            self.update_evidence_status()
        return result

    def update_evidence_status(self):
        record = self.kind == "record"
        self.verify_conditions.setVisible(record)
        self.verified_conditions.setVisible(record)
        if not record:
            return
        self.verify_conditions.setEnabled(bool(self.oid))
        if not self.oid:
            self.verified_conditions.setText("先登记这次实验，再确认实际条件。")
            return
        evidence = self.host.service.condition_evidence(self.oid)
        mode = (evidence or {}).get("mode")
        self.verified_conditions.setText({
            "as_planned": "证据：已明确确认按计划执行。确认后新分析才采用。",
            "actual": "证据：已明确登记实际条件。确认后新分析才采用。",
            "partial": "证据：只确认了一部分，可回查，暂不发布正式对照。",
        }.get(mode, "证据：待核。计划或旧文本不自动转成实际。"))


class MainWindow531(MainWindow53):
    version = VERSION
    project_suffix = SUFFIX
    project_filter = "科研工作站 5.3.1 候选工程 (*.ecl531)"
    workstation_type = Workstation531
    spaces = {**MainWindow53.spaces, "lab": ("实验", "实验管理", LabPage531)}

    def __init__(self, state_dir=None, prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(), prompt_recovery=prompt_recovery)
        for label in self.home.findChildren(QLabel):
            if ".ecl53" in label.text():
                label.setText(label.text().replace(".ecl53", SUFFIX))
        legacy = self.findChild(QPushButton, "phase52LegacyCopy")
        legacy.setText("从旧工程创建副本")
        legacy.setToolTip("只读打开 .ecl52/.ecl53；正式候选文件另存为 .ecl531。")

    def open_condition_confirmation(self):
        if self.busy or not self._lab_flush():
            return
        if self.lab.kind != "record" or not self.lab.oid:
            self.status("请先打开已登记的实验记录。", True)
            return
        from .actual_conditions_view531 import ConditionDialog
        generation = self.service.generation
        dialog = ConditionDialog(self.service, self.lab.oid, self)
        dialog.exec()
        if self.service.generation != generation:
            self.lab.update_evidence_status()
            self.changed("实际条件的确认依据已记录。旧分析不补证，请重新分析后比较。")

    def open_legacy_project(self, path=None):
        if self.busy:
            return False
        if not path:
            path = QFileDialog.getOpenFileName(self, "从旧工程创建独立副本", "",
                                               "旧工程 (*.ecl53 *.ecl52)")[0]
        if not path:
            return False

        def load():
            return self.run("读取旧工程副本", lambda: self.service.open_legacy_copy(path),
                            lambda _: self._loaded(
                                "副本已打开。旧结果只保留历史，不推断实际证据；请另存为 .ecl531。"))

        return load() if self._confirm_leave(load) else False

