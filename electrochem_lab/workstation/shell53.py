"""Desktop composition: extend 5.2 without changing its GUI or its launcher."""
from PySide6.QtWidgets import QFileDialog, QInputDialog, QLabel, QPushButton

from .lab_trace import guard_output
from .matrix_adapter53 import commit_samples, prepare_context
from .profile53 import SUFFIX, VERSION, settings_dir
from .service53 import Workstation53
from .shell52 import MainWindow52
from .theme import action


class MainWindow53(MainWindow52):
    version = VERSION
    project_suffix = SUFFIX
    project_filter = "科研工作站 5.3 工程 (*.ecl53)"
    workstation_type = Workstation53

    def __init__(self, state_dir=None, prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(), prompt_recovery=prompt_recovery)
        for label in self.home.findChildren(QLabel):
            if ".ecl52" in label.text():
                label.setText(label.text().replace(".ecl52", SUFFIX))
        legacy = self.findChild(QPushButton, "phase52LegacyCopy")
        legacy.setText("从 5.2 创建副本")
        legacy.setToolTip("只读打开 .ecl52；不覆盖原件，另存为 .ecl53。")
        self.matrix_button = action("phase53Matrix", "按计划登记样品", self.open_matrix, "edit")
        self.matrix_button.setToolTip("在由计划启动的实验记录中选择实际制备批次，逐行核对，再确认登记。")
        sidebar = self.lab.find.parentWidget().layout()
        sidebar.insertWidget(sidebar.indexOf(self.lab.find), self.matrix_button)
        self.compare_button = action("phase53Compare", "跨实验比较", self.open_compare, "analysis", "primary")
        self.compare_button.setToolTip("从同一工程的两组已保存标曲开始；不沿用当前曲线选择。")
        self.statusBar().insertPermanentWidget(0, self.compare_button)
        self.compare_button.setVisible(self.space == "analysis")

    def navigate(self, key):
        super().navigate(key)
        if hasattr(self, "compare_button"):
            self.compare_button.setVisible(self.space == "analysis")

    def open_legacy_project(self, path=None):
        if self.busy:
            return False
        if not path:
            path = QFileDialog.getOpenFileName(self, "从 5.2 创建独立副本", "", "旧工程 (*.ecl52)")[0]
        if not path:
            return False

        def load():
            return self.run("读取 5.2 副本", lambda: self.service.open_legacy_copy(path),
                            lambda _: self._loaded("副本已打开。请另存 .ecl53；旧文件不会改变。"))

        return load() if self._confirm_leave(load) else False

    def open_matrix(self):
        from .workflow521_view import MatrixDialog
        if self.busy or not self._lab_flush():
            return
        if self.lab.kind != "record" or not self.lab.oid:
            self.status("请在「实验记录」中打开由计划启动的实验，再按计划登记样品。", True)
            return
        eid = self.lab.oid
        record = self.service.project["lab52"]["records"].get(eid, {})
        if not (record.get("planned_snapshot") or {}).get("matrix"):
            self.status("本实验没有冻结矩阵。请在计划中设置矩阵并开始新实验。", True)
            return
        batches = self.service.lab.list("batch")
        if not batches:
            self.status("请先登记实际制备批次。", True)
            return
        choices = {f"{b.get('code') or '无编号'} · {b['name']} · {b['id']}": b["id"] for b in batches}
        selected, ok = QInputDialog.getItem(
            self, "选择实际制备批次", "先核对批次，再逐行登记。不要根据计划编号推测实际制备。",
            ["请选择…", *choices], 0, False)
        if not ok:
            return
        if selected not in choices:
            self.status("未选择实际制备批次，未登记。", True)
            return
        bid = choices[selected]
        try:
            ctx = prepare_context(self.service, eid, bid)
            dialog = MatrixDialog(ctx, lambda p: commit_samples(self.service, eid, bid, p), self)
            if dialog.exec():
                self.lab.open_object("record", eid)
                self.changed("执行记录已更新。请核对实物；电极、采集和文件仍须另行关联。")
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self.status(f"不能打开样品矩阵：{exc}", True)

    def open_compare(self):
        from .compare_adapter53 import CompareSource
        from .compare_view53 import CompareDialog
        if self.busy or not self._lab_flush():
            return
        project = self.service.project
        epoch = self.service.generation
        try:
            dialog = CompareDialog(CompareSource(self.service), self,
                                   history=project["extra53"]["comparisons"],
                                   save=self.service.save_comparison,
                                   export_safe=lambda path: guard_output(project, path))
            dialog.exec()
        except (ValueError, TypeError, KeyError, OSError) as exc:
            self.status(f"无法打开比较：{exc}", True)
        if epoch != self.service.generation:
            self.changed("比较记录已追加。Ctrl+S 保存工程。")
