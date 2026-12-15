"""One-step Home navigator. Work remains in the existing owning workspace."""
from __future__ import annotations

from collections import Counter, defaultdict

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QLabel, QPlainTextEdit, QSizePolicy,
                               QTreeWidget, QTreeWidgetItem, QWidget)

from .followup54 import collect_followups
from .lab_page52 import HomePage52
from .theme import action, label, row, vertical

_ROLE = Qt.ItemDataRole.UserRole
_ACTION_LABEL = {
    "deferred_matrix": "定位待补样品",
    "pending_conditions": "定位待确认字段",
    "unconfirmed_import": "定位采集或曲线",
    "stale_comparison": "回看历史比较",
}


class FollowUpPanel(QWidget):
    """Untruncated, grouped, derived list. Navigation callback never auto-commits."""
    def __init__(self, open_item, parent=None):
        super().__init__(parent)
        self._open_item = open_item
        self._items = {}
        layout = vertical(self, 12, 6)
        self.tally = label("0", "tag")
        self.open_button = action("phase54FollowUpOpen", "打开所选", self.open_selected, "folder")
        layout.addLayout(row(label("科研续做", "section"), self.tally, None, self.open_button))
        self.tree = QTreeWidget()
        self.tree.setObjectName("phase54FollowUps")
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(1)
        self.tree.setRootIsDecorated(True)
        self.tree.setIndentation(16)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tree.setMinimumHeight(72)
        self.tree.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.tree.currentItemChanged.connect(lambda *_: self._sync())
        self.tree.itemActivated.connect(lambda item, _: self._activate(item))

        self.detail = QPlainTextEdit()
        self.detail.setObjectName("phase54FollowUpDetail")
        self.detail.setReadOnly(True)
        self.detail.setTabChangesFocus(True)
        self.detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.detail.setFixedHeight(self.detail.fontMetrics().lineSpacing() * 2 + 23)
        layout.addWidget(self.detail)
        layout.addWidget(self.tree, 1)
        self._sync()

    @staticmethod
    def _key(node):
        return tuple(node.data(0, _ROLE) or ()) if node else ()

    def _item(self, node=None):
        return self._items.get(self._key(node or self.tree.currentItem()))

    def _sync(self):
        task = self._item() if hasattr(self, "tree") else None
        self.open_button.setEnabled(task is not None)
        self.open_button.setText(_ACTION_LABEL[task.kind] if task else "打开所选")
        self.detail.setVisible(bool(task))
        self.detail.setPlainText(task.detail if task else "")
        self.detail.setToolTip(task.detail if task else "")

    def _activate(self, node):
        task = self._item(node)
        if task is not None:
            self._open_item(task)

    def open_selected(self):
        self._activate(self.tree.currentItem())

    def refresh(self, service):
        self.show_tasks(collect_followups(service))

    def show_tasks(self, tasks):
        selected = self._key(self.tree.currentItem())
        had_items = bool(self._items)
        collapsed = {str(self.tree.topLevelItem(i).data(0, _ROLE) or "")
                     for i in range(self.tree.topLevelItemCount())
                     if not self.tree.topLevelItem(i).isExpanded()}
        self._items = {v.semantic_key: v for v in tasks}
        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            def group_key(task):
                return task.experiment_id or (
                    "@compare" if task.kind == "stale_comparison" else "@unassigned")

            groups = {}
            group_names = defaultdict(set)
            for task in tasks:
                group_names[task.group_title].add(group_key(task))
            repeated = Counter((group_key(task), task.title) for task in tasks)
            first = target = None
            for task in tasks:
                group_id = group_key(task)
                if group_id not in groups:
                    caption = task.group_title
                    if task.experiment_id and len(group_names[caption]) > 1:
                        caption += f" · {task.experiment_id[-8:]}"
                    group = QTreeWidgetItem(self.tree, [caption])
                    group.setData(0, _ROLE, group_id)
                    group.setFlags(group.flags() & ~Qt.ItemFlag.ItemIsSelectable)
                    group.setToolTip(0, (task.group_title + "\n实验 ID：" + task.experiment_id)
                                     if task.experiment_id else task.group_title)
                    groups[group_id] = group
                display = task.title
                if repeated[group_id, task.title] > 1:
                    display += f" · {task.semantic_key[-1][-8:]}"
                item = QTreeWidgetItem(groups[group_id], [display])
                item.setData(0, _ROLE, list(task.semantic_key))
                item.setToolTip(0, task.title + "\n" + task.detail + "\n对象 ID：" + task.semantic_key[-1])
                first = first or item
                if task.semantic_key == selected:
                    target = item
            for group_id, node in groups.items():
                node.setText(0, node.text(0) + f"（{node.childCount()}）")
                node.setExpanded(group_id not in collapsed or node == (target.parent() if target else None))
            if not tasks:
                self.tree.addTopLevelItem(QTreeWidgetItem(["暂无可定位待办。"]))
            elif target is not None or not had_items:
                self.tree.setCurrentItem(target or first)
        finally:
            self.tree.blockSignals(False)
        self.tally.setText(str(len(tasks)))
        self._sync()


class HomePage54(HomePage52):
    def __init__(self, host):
        super().__init__(host)
        original = self.todo.parentWidget()
        updated = FollowUpPanel(host.open_followup, original.parentWidget())
        updated.setObjectName("phase54FollowUpPanel")
        for old_label in self.findChildren(QLabel):
            if "恢复草稿不能替代正式保存的 .ecl52 工程。" in old_label.text():
                old_label.setText(old_label.text().replace(".ecl52", getattr(host, "project_suffix", ".ecl54")))
        if self.layout().replaceWidget(original, updated) is None:
            raise RuntimeError("旧主页待办区未找到，无法挂接 5.4。")
        original.hide()
        # A researcher returning at high scale should see the precise queue
        # before the large project summary (the top New/Open controls remain).
        layout = self.layout()
        card = layout.itemAt(1)
        if card and card.widget():
            taken = layout.takeAt(1)
            layout.insertWidget(2, taken.widget())
        self.followups = updated

    def refresh(self):
        super().refresh()
        if hasattr(self, "followups"):
            self.followups.refresh(self.host.service)
