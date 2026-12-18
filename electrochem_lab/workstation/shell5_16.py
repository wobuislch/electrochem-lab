"""Expose the single-method handoff through the ordinary Workflow workspace."""
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton

from .profile5_16 import SUFFIX, VERSION, settings_dir
from .service5_16 import Workstation516
from .shell5_15 import MainWindow515


class MainWindow516(MainWindow515):
    version = VERSION
    project_suffix = SUFFIX
    project_filter = "科研工作站 5.15 / 5.16 工程 (*.ecl5_15)"
    workstation_type = Workstation516

    def __init__(self, state_dir=None, prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(), prompt_recovery=prompt_recovery)
        row = QHBoxLayout()
        row.setContentsMargins(8, 4, 8, 2)
        self.method_transfer_button = QPushButton("方法交接…", self.workflow)
        self.method_transfer_button.setObjectName("m516_workflow_transfer")
        self.method_transfer_button.setToolTip("只带一条方法；先在没有曲线的目标工程里核对，再自行登记和应用。")
        self.method_transfer_button.clicked.connect(self.open_method_transfer)
        row.addWidget(self.method_transfer_button)
        hint = QLabel("把方法带到下一项研究，不带旧实验或数据。")
        hint.setWordWrap(True)
        row.addWidget(hint, 1)
        self.workflow.layout().insertLayout(0, row)

    def open_method_transfer(self):
        if self.busy or self.space != "workflow":
            return False
        from .method_transfer_view516 import MethodTransferDialog516
        popup = MethodTransferDialog516(self)
        popup.exec()
        if popup.outcome:
            self.changed("已登记这条方法。Ctrl+S 后才随工程留档；没有运行分析。")
            self.workflow.refresh()
        return True
