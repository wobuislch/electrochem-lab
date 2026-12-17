"""A read-only manuscript-output review within the existing Studio workspace."""
from PySide6.QtWidgets import QHBoxLayout, QPushButton

from .profile5_14 import VERSION, settings_dir
from .service5_14 import Workstation514
from .shell5_13 import MainWindow513


class MainWindow514(MainWindow513):
    version = VERSION
    workstation_type = Workstation514

    def __init__(self, state_dir=None, prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(), prompt_recovery=prompt_recovery)
        self.publication_review_button = QPushButton("从手头 SVG 回查…", self.studio)
        self.publication_review_button.setObjectName("studio514_review_svg")
        self.publication_review_button.setToolTip(
            "只在当前工程中回查已经随工程保存的 SVG 出件。"
            "不会打开浏览器、画用户文件、保存路径或改变出件权限。")
        self.publication_review_button.clicked.connect(self.open_publication_review)
        layout = self.studio.layout()
        layout.removeWidget(self.comparison_figures_button)
        choices = QHBoxLayout()
        choices.addWidget(self.comparison_figures_button)
        choices.addWidget(self.publication_review_button)
        layout.insertLayout(0, choices)

    def open_publication_review(self):
        if self.busy:
            return False
        if self.service.path is None:
            self.status("请先打开保存 SVG 回执的本地工程。", True)
            return False
        from .publication_trace_view514 import FigurePublicationReview514

        dialog = FigurePublicationReview514(self.service, self)
        dialog.exec()
        return True
