"""5.18 presents the same 5.17 attachments without implicitly selecting one."""
from .profile5_18 import SUFFIX, VERSION, settings_dir
from .service5_18 import Workstation518
from .shell5_17 import MainWindow517


class MainWindow518(MainWindow517):
    version = VERSION
    project_suffix = SUFFIX
    project_filter = "科研工作站 5.17 / 5.18 工程 (*.ecl5_17)"
    workstation_type = Workstation518

    def __init__(self, state_dir=None, prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(), prompt_recovery=prompt_recovery)

    def show_trace(self, kind="record", target_id=""):
        if self.busy or not self._lab_flush():
            return False
        from .handoff_view518 import TraceDialog518
        before = self.service.attachment_handoff_token()
        dialog = TraceDialog518(self.service, self, kind=kind, target_id=target_id)
        dialog.navigate.connect(lambda k, i: self._trace_jump(dialog, k, i))
        dialog.exec()
        if self.service.dirty and self.service.attachment_handoff_token() != before:
            self.changed()
        return True
