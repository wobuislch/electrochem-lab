"""A dedicated saved-comparison workspace alongside ordinary Studio."""
from PySide6.QtWidgets import QFileDialog, QPushButton

from .profile5_13 import SUFFIX, VERSION, settings_dir
from .service5_13 import Workstation513
from .shell5_12 import MainWindow512


class MainWindow513(MainWindow512):
    version = VERSION
    project_suffix = SUFFIX
    project_filter = "科研工作站 5.13 候选工程 (*.ecl5_13)"
    workstation_type = Workstation513

    def __init__(self, state_dir=None, prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(), prompt_recovery=prompt_recovery)
        legacy = self.findChild(QPushButton, "phase52LegacyCopy")
        legacy.setText("从 5.12 工程创建 5.13 副本")
        legacy.setToolTip("显式只读建立 .ecl5_12 副本；另存 .ecl5_13，不补猜旧图稿。")
        self.comparison_figures_button = QPushButton("已保存比较图稿…", self.studio)
        self.comparison_figures_button.setObjectName("studio513_saved_comparison_figures")
        self.comparison_figures_button.setToolTip("只使用明确选择并已经保存的确切 A/B 比较，不使用分析页当前勾选。")
        self.comparison_figures_button.clicked.connect(self.open_figure_studio)
        self.studio.layout().insertWidget(0, self.comparison_figures_button)

    def open_figure_studio(self):
        if self.busy:
            return False
        from .comparison_figure_view513 import ComparisonFigureStudio513
        epoch = self.service.generation
        dialog = ComparisonFigureStudio513(self.service, self)
        dialog.exec()
        if self.service.generation != epoch:
            # Figure revisions do not change the legacy Studio selection or
            # its rendering. Do not start another foreground paint on close;
            # the user must be able to save the project immediately.
            self.autosave_timer.start()
            self.status("已记录本地图稿／SVG 回执；Ctrl+S 后才随 .ecl5_13 保存。")
        return True

    def changed(self, message=""):
        return super().changed(str(message).replace(".ecl5_11", SUFFIX).replace(".ecl5_12", SUFFIX))

    def open_legacy_project(self, path=None):
        if self.busy:
            return False
        if not path:
            path = QFileDialog.getOpenFileName(self, "从 5.12 建立独立副本", "", "5.12 工程 (*.ecl5_12)")[0]
        if not path:
            return False

        def load():
            return self.run("只读复制 5.12 工程", lambda: self.service.open_legacy_copy(path),
                            lambda _: self._loaded("已建立独立副本；请另存 .ecl5_13，原件未改。"))
        return load() if self._confirm_leave(load) else False
