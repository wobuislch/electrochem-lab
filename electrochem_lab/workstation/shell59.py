"""Offer an exact stored-cohort rerun from the existing correction history."""
from PySide6.QtWidgets import QFileDialog, QPushButton

from .profile59 import SUFFIX, VERSION, settings_dir
from .service59 import Workstation59
from .shell58 import MainWindow58


class MainWindow59(MainWindow58):
    version = VERSION
    project_suffix = SUFFIX
    project_filter = "科研工作站 5.9 候选工程 (*.ecl59)"
    workstation_type = Workstation59

    def __init__(self, state_dir=None, prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(), prompt_recovery=prompt_recovery)
        old = self.findChild(QPushButton, "phase52LegacyCopy")
        old.setText("从旧工程创建 5.9 副本")
        old.setToolTip("显式只读复制 5.2–5.8 候选；另存 .ecl59，原件不改变。")

    def changed(self, message=""):
        if message in {"新执行已登记。实际条件和身份仍留空；Ctrl+S 保存 .ecl56。",
                       "已追加本地记录。Ctrl+S 保存 .ecl55。",
                       "已保存在工程内的研究记录。Ctrl+S 正式保存 .ecl55。"}:
            message = message.replace(".ecl56", SUFFIX).replace(".ecl55", SUFFIX)
        return super().changed(message)

    def open_legacy_project(self, path=None):
        if self.busy:
            return False
        if not path:
            path = QFileDialog.getOpenFileName(
                self, "从旧版本建立独立的 5.9 工程", "",
                "旧工程 (*.ecl58 *.ecl57 *.ecl56 *.ecl55 *.ecl54 *.ecl531 *.ecl53 *.ecl52)")[0]
        if not path:
            return False

        def load():
            return self.run("只读复制旧工程", lambda: self.service.open_legacy_copy(path),
                            lambda _: self._loaded("已打开独立副本；请另存 .ecl59，原件未改变。"))
        return load() if self._confirm_leave(load) else False

    def open_execution_review(self, experiment_id):
        if self.busy or not self._lab_flush():
            return False
        from .identity_reanalysis_view59 import ExecutionReviewDialog59

        try:
            if not self.service.is_execution_review(experiment_id):
                raise ValueError("当前不是有明确来路的后续执行。")
            requested = []
            changed = []
            computed = []

            def request(route):
                requested[:] = [route]
                dialog.accept()
                return True

            dialog = ExecutionReviewDialog59(
                self.service, experiment_id, self, navigate=request,
                on_change=lambda event: changed.append(event["id"]),
                on_reanalysis=lambda event: computed.append(event["id"]))
            dialog.exec()
            if computed:
                self.changed("已追加定向重算结果。旧结果保留，也未自动切换对象或导出；Ctrl+S 保存 .ecl59。")
            elif changed:
                self.changed("已追加关联更正，旧结果与原有导出未覆盖。Ctrl+S 保存 .ecl59。")
            if requested:
                return self._open_review_target(experiment_id, requested[0])
            return True
        except (ValueError, TypeError, KeyError, OSError) as error:
            self.status(f"未打开交接目标：{error}", True)
            return False
