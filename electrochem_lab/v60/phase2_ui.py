"""Phase 2 task navigation composed onto the native workstation, not a new shell.

This layer only arranges widgets and delegates routes. The native owners still
validate Lab edits, resolve pins, read evidence, perform analyses and save.
"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout, QMenu, QPushButton, QSizePolicy, QToolButton,
    QVBoxLayout, QWidget,
)

from ..workstation.theme import ElideLabel, label, symbol

# Keys match the existing shell. Human tasks are descriptions, never identities.
_TASKS = {
    "home": ("回到科研主页", "查看研究问题，或回到自己标记的进度"),
    "lab": ("登记计划与实际实验", "记录计划、样品及实际实验条件"),
    "data": ("核对原始数据", "核对文件、工作表、原始列和采集关联"),
    "analysis": ("分析曲线与跨批比较", "选择参与计算的曲线；跨实验比较也在这里"),
    "studio": ("制作科研图片", "从现有结果制作图稿并核对来源"),
    "workflow": ("复用分析方法", "复用的是方法，不是样品、电极或批次身份"),
}


class TaskNavigation:
    """Reusable UI controller. No new scientific state or persistence keys."""
    def __init__(self, window):
        self.window = window
        self._screens = {window.screens[k]: k for k in window.spaces}
        if set(self._screens.values()) != set(_TASKS):
            raise ValueError("当前工作站的工作空间与此预览不一致。")
        self._make_navigation()
        self._organize_home()
        window.stack.currentChanged.connect(self._sync)
        self._sync()

    def _make_navigation(self):
        w = self.window
        bar = QWidget(w.topbar)
        bar.setObjectName("v62_task_bar")
        bar.setStyleSheet(
            "QWidget#v62_task_bar {background:#f0f6f5;border-bottom:1px solid #cfdfdf;}"
            "QToolButton#v62_task_menu {background:#fff;color:#1c555b;"
            "border:1px solid #aac8c8;border-radius:4px;padding:3px 14px 3px 8px;}"
            "QToolButton#v62_task_menu:focus {border:2px solid #177d87;}"
        )
        line = QHBoxLayout(bar)
        line.setContentsMargins(9, 3, 9, 3)
        line.setSpacing(9)
        self.menu_button = QToolButton(bar)
        self.menu_button.setObjectName("v62_task_menu")
        self.menu_button.setText("工作空间")
        self.menu_button.setAccessibleName("按科研任务切换工作空间")
        self.menu_button.setToolTip("按任务选择工作空间（Alt+0）；也可用 Alt+1 至 Alt+6 直接切换。")
        self.menu_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu = QMenu(self.menu_button)
        self.menu.setObjectName("v62_tasks")
        self.menu_button.setMenu(self.menu)
        self.actions = {}
        for i, (key, (_, full, _)) in enumerate(w.spaces.items(), 1):
            task, help_text = _TASKS[key]
            act = self.menu.addAction(symbol(key), f"{full}  ·  {task}\tAlt+{i}")
            act.setObjectName("v62_route_" + key)
            act.setData(key)
            act.setCheckable(True)
            act.setToolTip(help_text)
            act.triggered.connect(lambda checked=False, dest=key: self.go(dest))
            self.actions[key] = act
            # Icon-only compact mode retains the same identity and meaningful hint.
            w.nav[key].setAccessibleName(f"{full}：{task}")
            w.nav[key].setToolTip(f"{full} · {task}（Alt+{i}）\n{help_text}")
        self.menu.aboutToShow.connect(self._sync)
        self.menu_shortcut = QShortcut(QKeySequence("Alt+0"), self.menu_button)
        self.menu_shortcut.activated.connect(self.menu_button.showMenu)
        self.hint = ElideLabel("", "muted")
        self.hint.setObjectName("v62_task_hint")
        line.addWidget(self.menu_button)
        line.addWidget(self.hint, 1)
        w.topbar.layout().addWidget(bar)

    def go(self, key):
        # Do not set the stack directly: busy guards, validation/flush on leaving
        # Lab, Analysis refresh and Compare visibility all live in native navigate.
        # Opening a workspace does not imply selecting any plan or sample.
        if key in self.actions and not self.window.busy:
            if self.window.stack.currentWidget() is not self.window.screens[key]:
                self.window.navigate(key)
        self._sync()

    def _sync(self, *_):
        key = self._screens.get(self.window.stack.currentWidget())
        for name, act in self.actions.items():
            act.setChecked(name == key)
        if key is None:
            self.hint.setText("未识别的工作空间")
        else:
            full = self.window.spaces[key][1]
            self.hint.setText(full + "  /  " + _TASKS[key][1])
        self.hint.setAccessibleName(self.hint.toolTip())

    def _organize_home(self):
        home = self.window.home
        main = home.layout()
        explorer = home.findChild(QPushButton, "v60_home_question")
        plan = home.findChild(QPushButton, "homeNewPlan52")
        if explorer is None or plan is None or main.indexOf(home.position) < 0:
            raise ValueError("未找到原生问题总览、实验计划或本机续做入口。")
        header = main.itemAt(0).layout()
        if header is None:
            raise ValueError("无法识别当前科研主页布局。")
        main.removeWidget(explorer)
        main.removeWidget(home.position)
        # The first-day create/open controls remain in the original header.
        # Collect the other old header actions BEFORE reparents change layout indices.
        old_actions = [
            header.itemAt(i).widget() for i in range(header.count())
            if isinstance(header.itemAt(i).widget(), QPushButton)
            and header.itemAt(i).widget().objectName() not in ("homeProjectNew", "homeProjectOpen")
        ]
        details = QWidget(home)
        details.setObjectName("v62_home_more")
        detail = QVBoxLayout(details)
        detail.setContentsMargins(0, 2, 0, 0)
        detail.setSpacing(8)
        extra_actions = QHBoxLayout()
        for button in (*old_actions, self.window.followup_review_button):
            extra_actions.addWidget(button)
        extra_actions.addStretch(1)
        detail.addLayout(extra_actions)

        # All lower native views and their callbacks remain intact, including
        # recent files, research queue and the project editor, behind one fold.
        while main.count() > 1:
            item = main.takeAt(1)
            if item.widget() is not None:
                detail.addWidget(item.widget())
            elif item.layout() is not None:
                nested = item.layout()
                nested.setParent(None)
                detail.addLayout(nested)
            else:
                detail.addItem(item)
        home.setMinimumWidth(0)
        if hasattr(home, "open_pin"):
            home.open_pin.setText("继续标记的问题")
            home.open_pin.setToolTip("仅打开这个工程中已核实的本机书签；不会选择同名或最近的问题。")
        self.fold = QPushButton(home)
        self.fold.setObjectName("v62_home_details")
        self.fold.setCheckable(True)
        self.fold.setAutoDefault(False)
        self.fold.setToolTip("查看或收起科研待办、最近工作、项目详情及既有入口。")
        self.fold.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        def show_details(on):
            details.setVisible(on)
            self.fold.setText(("收起" if on else "展开") + "待办、最近工作与项目详情")
            self.fold.setAccessibleName(self.fold.text())
        self.fold.toggled.connect(show_details)
        show_details(False)

        card = QWidget(home)
        card.setObjectName("v62_home_question_card")
        card.setStyleSheet(
            "QWidget#v62_home_question_card {background:#f6faf9;border:1px solid #d0e1df;"
            "border-radius:6px;}"
        )
        box = QVBoxLayout(card)
        box.setContentsMargins(12, 8, 12, 8)
        box.setSpacing(5)
        project = QHBoxLayout()
        project.addWidget(label("当前工程", "muted"))
        project.addWidget(home.name, 1)
        box.addLayout(project)
        how = label("选择确切的研究问题，查看实验、证据和人工判断。没有问题时，可先建实验计划。", "muted", True)
        box.addWidget(how)
        primary = QHBoxLayout()
        explorer.setText("查看研究问题（只读）")
        explorer.setAccessibleName(explorer.text())
        explorer.setProperty("role", "primary")
        explorer.style().unpolish(explorer)
        explorer.style().polish(explorer)
        primary.addWidget(explorer)
        plan.setText("新建实验计划")
        plan.setToolTip("转到现有实验管理表单；计划条件不等于实际实验条件。")
        primary.addWidget(plan)
        primary.addStretch(1)
        box.addLayout(primary)
        main.addWidget(card)
        main.addWidget(home.position)
        main.addWidget(self.fold)
        main.addWidget(details, 1)
        main.addStretch(1)
        self.details = details


def install_phase2_ui(window):
    """Install once onto a verified Phase 1 window, preserving all native owners."""
    previous = getattr(window, "_phase2_task_navigation", None)
    if previous is not None:
        return previous
    controller = TaskNavigation(window)
    window._phase2_task_navigation = controller
    return controller
