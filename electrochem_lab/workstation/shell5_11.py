"""Wire revision lineage into the existing comparison workspace."""
from PySide6.QtWidgets import QFileDialog, QLabel, QPushButton

from .compare_adapter53 import CompareSource
from .comparison_lineage_view511 import ComparisonLineageMixin511
from .lab_trace import guard_output
from .profile5_11 import SUFFIX, VERSION, settings_dir
from .research_view55 import CompareDialog55
from .service5_11 import Workstation511
from .source_copy_view5_11_3 import SourceCopyMixin
from .shell510 import CompareDialog510, MainWindow510


class CompareDialog511(SourceCopyMixin, ComparisonLineageMixin511, CompareDialog55):
    """Ordinary comparison and history; no revisions are inferred."""


class RevisionCompareDialog511(ComparisonLineageMixin511, CompareDialog510):
    """Only the explicit save of the exact handoff can record lineage."""

    def __init__(self, *args, **kwargs):
        self._revision_saved = False
        super().__init__(*args, **kwargs)
        # This label explains the handoff, not current scientific or output state.
        self.findChild(QLabel, "j510_normal_handoff").setText(
            "A 为参照，B 为对比（B − A）。旧说明未带入；当前状态见下方结果栏。"
        )
        self.save_btn.setText("保存带来路的比较")
        self.save_btn.setToolTip("同时记录本次比较和确切的原比较及重算来路。请另存工程以保留。")

    def _set_actions(self, active):
        super()._set_actions(active)
        if self._revision_saved:
            self.save_btn.setEnabled(False)

    def save_record(self):
        if self._revision_saved:
            return
        super().save_record()
        if self._entry() and self._saved_receipt:
            self._revision_saved = True
            self.save_btn.setEnabled(False)
            self.build_btn.setEnabled(False)
            for widget in (*self.notes.values(), self.rationale):
                widget.setReadOnly(True)
            self.message.setText("本次比较和确切来路已一同登记。请保存工程；原记录未改动。")


class MainWindow511(MainWindow510):
    version = VERSION
    project_suffix = SUFFIX
    project_filter = "科研工作站 5.11 候选工程 (*.ecl5_11)"
    workstation_type = Workstation511
    comparison_dialog_type = CompareDialog511
    revision_comparison_dialog_type = RevisionCompareDialog511

    def __init__(self, state_dir=None, prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(), prompt_recovery=prompt_recovery)
        old = self.findChild(QPushButton, "phase52LegacyCopy")
        old.setText("从旧工程创建 5.11 副本")
        old.setToolTip("显式只读复制 5.2–5.10 候选；另存 .ecl5_11，不推定旧比较来路。")

    def changed(self, message=""):
        if message.startswith("已"):
            for old in (".ecl510", ".ecl59", ".ecl58", ".ecl57", ".ecl56", ".ecl55"):
                message = message.replace(old, SUFFIX)
        return super().changed(message)

    def open_legacy_project(self, path=None):
        if self.busy:
            return False
        if not path:
            path = QFileDialog.getOpenFileName(
                self, "从旧版本建立独立的 5.11 工程", "",
                "旧工程 (*.ecl510 *.ecl59 *.ecl58 *.ecl57 *.ecl56 *.ecl55 *.ecl54 *.ecl531 *.ecl53 *.ecl52)")[0]
        if not path:
            return False

        def load():
            return self.run("只读复制旧工程", lambda: self.service.open_legacy_copy(path),
                            lambda _: self._loaded("已打开独立副本；请另存 .ecl5_11，原件未改变。"))
        return load() if self._confirm_leave(load) else False

    def open_compare(self, *, entry_id=None):
        if self.busy or not self._lab_flush():
            return False
        service = self.service
        project, epoch = service.project, service.generation
        try:
            items = service.research_comparisons()
            dialog = self.comparison_dialog_type(CompareSource(service), self, history=items,
                save=service.save_comparison, export_safe=lambda output: guard_output(project, output),
                current_evidence=service.source_current_evidence,
                open_research=lambda key: self.open_research(key, navigate=False))
            if entry_id is not None:
                row = next((i for i, item in enumerate(items) if item["entry_id"] == entry_id), None)
                if row is None:
                    raise ValueError("找不到本项目的这条已保存比较。")
                index = dialog.history.findData(row)
                if index < 1 or dialog.history.itemData(index) != row:
                    raise ValueError("显示的条目与保存的比较不一致。")
                dialog.history.setCurrentIndex(index)
            dialog.exec()
        except (ValueError, TypeError, KeyError, OSError) as error:
            self.status(f"无法打开比较：{error}", True)
            return False
        if epoch != service.generation:
            self.changed("已追加本地比较。Ctrl+S 保存 .ecl5_11。")
        return True

    def open_revision_comparison(self, seed):
        if self.busy:
            return False
        service = self.service
        project, epoch = service.project, service.generation
        try:
            ready = service.recheck_comparison_revision_seed(seed)
            dialog = self.revision_comparison_dialog_type(CompareSource(service), self, seed=ready,
                history=service.research_comparisons(),
                save=lambda snap, notes: service.save_linked_comparison(ready, snap, notes),
                export_safe=lambda output: guard_output(project, output),
                current_evidence=service.source_current_evidence,
                open_research=lambda key: self.open_research(key, navigate=False))
            dialog.exec()
        except (ValueError, TypeError, KeyError, OSError) as error:
            self.status(f"未打开新比较：{error}", True)
            return False
        if epoch != service.generation:
            self.changed("已追加新比较和来路；Ctrl+S 保存 .ecl5_11。")
        return True
