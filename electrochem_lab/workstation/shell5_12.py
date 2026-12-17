"""Use the familiar comparison/correction UI with an independent project profile."""
from PySide6.QtWidgets import QFileDialog, QPushButton

from .comparison_export_receipt_view512 import ComparisonCsvReceiptMixin
from .profile5_12 import SUFFIX, VERSION, settings_dir
from .service5_12 import Workstation512
from .shell5_11 import CompareDialog511, MainWindow511, RevisionCompareDialog511


class CompareDialog512(ComparisonCsvReceiptMixin, CompareDialog511):
    pass


class RevisionCompareDialog512(ComparisonCsvReceiptMixin, RevisionCompareDialog511):
    pass


class MainWindow512(MainWindow511):
    version = VERSION
    project_suffix = SUFFIX
    project_filter = "科研工作站 5.12 候选工程 (*.ecl5_12)"
    workstation_type = Workstation512
    comparison_dialog_type = CompareDialog512
    revision_comparison_dialog_type = RevisionCompareDialog512

    def __init__(self, state_dir=None, prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(), prompt_recovery=prompt_recovery)
        button = self.findChild(QPushButton, "phase52LegacyCopy")
        button.setText("从 5.11 工程创建 5.12 副本")
        button.setToolTip("只读复制选定的 .ecl5_11 工程，另存 .ecl5_12；不补登记旧导出。")

    def changed(self, message=""):
        if message.startswith("已"):
            message = message.replace(".ecl5_11", SUFFIX)
        return super().changed(message)

    def open_legacy_project(self, path=None):
        if self.busy:
            return False
        if not path:
            path = QFileDialog.getOpenFileName(
                self, "从 5.11 建立独立副本", "", "5.11 工程 (*.ecl5_11)")[0]
        if not path:
            return False
        def load():
            return self.run("只读复制 5.11 工程", lambda: self.service.open_legacy_copy(path),
                            lambda _: self._loaded("已打开独立副本；请另存 .ecl5_12，原件未改变。"))
        return load() if self._confirm_leave(load) else False
