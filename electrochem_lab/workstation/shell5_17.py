"""Use the ordinary Lab tracing route, the independent format, and isolated state."""
from PySide6.QtWidgets import QFileDialog, QPushButton

from .profile5_17 import SUFFIX, VERSION, settings_dir
from .service5_17 import Workstation517
from .shell5_16 import MainWindow516


class MainWindow517(MainWindow516):
    version = VERSION
    project_suffix = SUFFIX
    project_filter = "科研工作站 5.17 工程 (*.ecl5_17)"
    workstation_type = Workstation517

    def __init__(self, state_dir=None, prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(), prompt_recovery=prompt_recovery)
        b = self.findChild(QPushButton, "phase52LegacyCopy")
        b.setText("从 5.15 / 5.16 工程创建副本")
        b.setToolTip("只读打开明确选定的 .ecl5_15；另存 .ecl5_17。旧附件仍是外部引用。")

    def show_trace(self, kind="record", target_id=""):
        if self.busy or not self._lab_flush():
            return False
        from .attachment_archive_view517 import TraceDialog517
        d = TraceDialog517(self.service, self, kind=kind, target_id=target_id)
        d.navigate.connect(lambda k, i: self._trace_jump(d, k, i))
        d.exec()
        if self.service.dirty:
            self.changed()
        return True

    def open_legacy_project(self, path=None):
        if self.busy:
            return False
        if not path:
            path=QFileDialog.getOpenFileName(self, "从 5.15 / 5.16 工程创建副本", "",
                                             "旧研究工程 (*.ecl5_15)")[0]
        if not path:
            return False

        def load():
            return self.run("只读复制旧工程", lambda: self.service.open_legacy_copy(path),
                            lambda _: self._loaded("已建立独立副本；请另存 .ecl5_17，原件和外挂附件未改。"))

        return load() if self._confirm_leave(load) else False
