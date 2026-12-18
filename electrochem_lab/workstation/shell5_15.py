"""Separate C result review route, including completed C executions."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout

from .continuation_view56 import ContinuationDialog56
from .profile5_15 import SUFFIX, VERSION, settings_dir
from .service5_15 import Workstation515
from .shell5_14 import MainWindow514

_ERRORS = (ValueError, TypeError, KeyError, OSError, RuntimeError)


class _ReviewPlans515(QDialog):
    """A completed C has left the old resume queue; identity is still selectable."""
    def __init__(self, rows, parent=None):
        super().__init__(parent)
        self.setObjectName("p515_plan_picker")
        self.setWindowTitle("选择要复核的准确 C 计划")
        self.resize(660, 390)
        self.picked = None
        layout = QVBoxLayout(self)
        text = QLabel("选择一条明确的 C 计划。执行状态与研究判断独立；不按同名计划自动选择。")
        text.setWordWrap(True)
        layout.addWidget(text)
        self.rows = QListWidget()
        self.rows.setObjectName("p515_plans")
        layout.addWidget(self.rows, 1)
        for row in rows:
            name = " ".join(str(row["name"]).split())[:96]
            hint = "已关联执行" if row["started"] else "没有确切执行"
            item = QListWidgetItem(f'{name} · {hint}\n计划 ID：{row["id"]}')
            item.setData(Qt.ItemDataRole.UserRole, row["id"])
            self.rows.addItem(item)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.open_button = QPushButton("查看这条计划的复核")
        self.open_button.setObjectName("p515_open_plan_review")
        self.open_button.setEnabled(False)
        self.open_button.setAutoDefault(False)
        self.open_button.clicked.connect(self._open)
        buttons.addWidget(self.open_button)
        cancel = QPushButton("关闭")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        cancel.setFocus()
        self.rows.currentItemChanged.connect(lambda *_: self._clear())
        self.rows.itemClicked.connect(self._select)
        self.rows.itemActivated.connect(self._activate)

    def _clear(self):
        self.picked = None
        self.open_button.setEnabled(False)

    def _select(self, item):
        self.picked = item.data(Qt.ItemDataRole.UserRole)
        self.open_button.setEnabled(bool(self.picked))

    def _activate(self, item):
        self._select(item)
        self._open()

    def _open(self):
        current = self.rows.currentItem()
        if current and current.data(Qt.ItemDataRole.UserRole) == self.picked:
            self.accept()


class _ContinuationDialog515(ContinuationDialog56):
    def __init__(self, service, plan_id, parent, *, open_plan, open_comparison, open_record, review):
        super().__init__(service, plan_id, parent, open_plan=open_plan,
                         open_comparison=open_comparison, open_record=open_record)
        button = QPushButton("复核原问题…", self)
        button.setObjectName("p515_continuation_review")
        button.setAutoDefault(False)
        # Keep the older first-execution confirmation separate from review.
        button.clicked.connect(lambda: review(plan_id, self) if self._proposal is None and not self._committing else None)
        self.layout().insertWidget(self.layout().count()-1, button)


class MainWindow515(MainWindow514):
    version = VERSION
    project_suffix = SUFFIX
    project_filter = "科研工作站 5.15 候选工程 (*.ecl5_15)"
    workstation_type = Workstation515

    def __init__(self, state_dir=None, prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(), prompt_recovery=prompt_recovery)
        old = self.findChild(QPushButton, "phase52LegacyCopy")
        old.setText("从 5.13 / 5.14 工程创建副本")
        old.setToolTip("只读选择一个 .ecl5_13；另存 .ecl5_15，原工程和历史出件保持原样。")
        self.followup_review_button = QPushButton("C 结果复核…", self.home)
        self.followup_review_button.setObjectName("p515_home_reviews")
        self.followup_review_button.setToolTip("从已经执行的 C 回到确切原问题。不会自动写科研判断、改任务或修改数据。")
        self.followup_review_button.clicked.connect(self.choose_followup_review)
        # A short separate row avoids resizing the existing high-DPI Home toolbar.
        self.home.layout().insertWidget(1, self.followup_review_button)

    def changed(self, message=""):
        # Older inherited actions report a format name in the status footer.
        return super().changed(str(message).replace(".ecl56", SUFFIX).replace(".ecl5_13", SUFFIX))

    def _review_stamp(self):
        with self.service._lock:
            return (id(self.service.project), self.service.project["id"],
                    self.service.generation, self.service.draft_path.name)

    def choose_followup_review(self):
        if self.busy or self.service.path is None:
            self.status("先打开或正式保存本地工程，再选择一个确切 C 计划。", True)
            return False
        before = self._review_stamp()
        rows = self.service.followup_review_plans()
        if not rows:
            self.status("本工程还没有来自原待办的 C 计划。")
            return False
        dialog = _ReviewPlans515(rows, self)
        if not dialog.exec():
            return False
        if self._review_stamp() != before:
            self.status("工程或内容已变化，请重新选择确切 C 计划。", True)
            return False
        return self.open_followup_review(dialog.picked)

    def open_followup_review(self, plan_id, parent=None):
        if self.busy:
            return False
        from .followup_review_view515 import FollowupReviewDialog515
        try:
            before = self.service.generation
            dialog = FollowupReviewDialog515(self.service, plan_id, parent or self)
            dialog.exec()
            if dialog.outcome and before != self.service.generation:
                self.autosave_timer.start()
                self.status("已记录人工复核；Ctrl+S 后才随 .ecl5_15 工程保存。")
            return True
        except _ERRORS as e:
            self.status(f"无法查看这条复核：{e}", True)
            return False

    def open_continuation(self, plan_id):
        if self.busy or not self._lab_flush():
            return False
        try:
            dialog = _ContinuationDialog515(
                self.service, plan_id, self,
                open_plan=lambda pid: self.lab.open_object("plan", pid),
                open_comparison=lambda cid: self.open_compare(entry_id=cid),
                open_record=lambda eid: self.lab.open_object("record", eid),
                review=self.open_followup_review)
            dialog.exec()
            if dialog.outcome:
                self.changed("新执行已登记。实际条件和身份仍留空；Ctrl+S 保存 .ecl5_15。")
                self.lab.open_object("record", dialog.outcome["experiment_id"])
            return True
        except _ERRORS as e:
            self.status(f"未登记新执行：{e}", True)
            return False

    def open_legacy_project(self, path=None):
        if self.busy:
            return False
        if not path:
            path = QFileDialog.getOpenFileName(
                self, "从 5.13 / 5.14 工程建立副本", "", "旧预览工程 (*.ecl5_13)")[0]
        if not path:
            return False

        def load():
            return self.run("只读复制旧工程", lambda: self.service.open_legacy_copy(path),
                            lambda _: self._loaded("已建立独立副本；请另存 .ecl5_15，原件未改。"))

        return load() if self._confirm_leave(load) else False
