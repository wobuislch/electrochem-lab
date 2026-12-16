"""Route an explicit comparison handoff through the ordinary comparison authority."""
from copy import deepcopy
import math

from PySide6.QtWidgets import QFileDialog, QLabel, QPushButton

from .compare_adapter53 import CompareSource
from .lab_trace import guard_output
from .profile510 import SUFFIX, VERSION, settings_dir
from .research_view55 import CompareDialog55
from .service510 import Workstation510
from .shell59 import MainWindow59


class CompareDialog510(CompareDialog55):
    """An identifiable fresh comparison, not a replacement for the original history."""

    def __init__(self, service, parent=None, *, seed, history=(), save=None,
                 export_safe=None, current_evidence=None, open_research=None):
        self._seed = deepcopy(seed)
        super().__init__(service, parent, history=history, save=save, export_safe=export_safe,
                         current_evidence=current_evidence, open_research=open_research)
        if not seed["verified"] or not len(seed["ids"]) == 2 or seed["reference_id"] != seed["ids"][0]:
            raise ValueError("没有可用的有向比较交接。")
        ids = tuple(seed["ids"])
        ai, bi = self.a.findData(ids[0]), self.b.findData(ids[1])
        if (min(ai, bi) < 1 or ids[0] == ids[1] or
                [self._candidates[k]["fit_id"] for k in ids] != list(seed["fit_ids"]) or
                self._candidates[ids[0]]["x_unit"] != seed["x_unit"]):
            raise ValueError("新旧标曲或参照单位已变，未打开交接。")
        target = seed.get("target_x")
        if target is not None and (not isinstance(target, (int, float)) or isinstance(target, bool)
                                   or not math.isfinite(target)):
            raise ValueError("原比较浓度不是可恢复的有限值。")
        self.a.setObjectName("j510_seed_a")
        self.b.setObjectName("j510_seed_b")
        self.target.setObjectName("j510_seed_target")
        self.a.setCurrentIndex(ai)
        self.b.setCurrentIndex(bi)
        self.target.setText("" if target is None else repr(target))
        if self.snapshot or self.save_btn.isEnabled() or self.export_btn.isEnabled():
            raise ValueError("交接不能带入旧结果、保存或导出资格。")
        for widget in (self.a, self.b, self.target, self.history):
            widget.setEnabled(False)
        self.setWindowTitle("依据本次重算预开始新比较")
        self.banner.setText("A 参照、B 对比与原目标已准备。请主动生成本次比较（B − A）。")
        label = QLabel("已按这次交接准备 A 参照和 B 对比（B − A），尚未生成、保存或导出。"
                       "旧的解释和确认理由未带入；如要改组选项，请另开普通比较。")
        if seed.get("requires_confirmation"):
            label.setText(label.text() + " 该配对需要重新填写本次条件差异的依据。")
        label.setWordWrap(True)
        label.setStyleSheet("color:#214d63;background:#eaf4fa;padding:4px;")
        label.setObjectName("j510_normal_handoff")
        label.setToolTip("原已保存比较 ID："+seed["source_entry_id"]+"；重算记录 ID："+seed["reanalysis_id"])
        self.layout().insertWidget(1, label)

    def build(self):
        try:
            checked = self._research_service.recheck_comparison_revision_seed(self._seed)
            if (checked != self._seed or
                    [self.a.currentData(), self.b.currentData()] != list(checked["ids"])):
                raise ValueError("所选标曲或状态已变化，请重做交接预览。")
        except (ValueError, TypeError, KeyError, OSError) as error:
            self._clear(clear_notes=True)
            self._error(error)
            return
        return super().build()


class MainWindow510(MainWindow59):
    version = VERSION
    project_suffix = SUFFIX
    project_filter = "科研工作站 5.10 候选工程 (*.ecl510)"
    workstation_type = Workstation510

    def __init__(self, state_dir=None, prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(), prompt_recovery=prompt_recovery)
        old = self.findChild(QPushButton, "phase52LegacyCopy")
        old.setText("从旧工程创建 5.10 副本")
        old.setToolTip("显式只读复制 5.2–5.9 候选；另存 .ecl510，原件不改变。")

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
                self, "从旧版本建立独立的 5.10 工程","",
                "旧工程 (*.ecl59 *.ecl58 *.ecl57 *.ecl56 *.ecl55 *.ecl54 *.ecl531 *.ecl53 *.ecl52)")[0]
        if not path:
            return False

        def load():
            return self.run("只读复制旧工程", lambda: self.service.open_legacy_copy(path),
                            lambda _: self._loaded("已打开独立副本；请另存 .ecl510，原件未改变。"))
        return load() if self._confirm_leave(load) else False

    def open_revision_comparison(self, seed):
        if self.busy:
            return False
        service = self.service
        p, epoch = service.project, service.generation
        try:
            ready = service.recheck_comparison_revision_seed(seed)
            dialog = CompareDialog510(CompareSource(service), self, seed=ready,
                history=service.research_comparisons(), save=service.save_comparison,
                export_safe=lambda output:guard_output(p, output),
                current_evidence=service.source_current_evidence,
                open_research=lambda key:self.open_research(key, navigate=False))
            dialog.exec()
        except (ValueError, TypeError, KeyError, OSError) as error:
            self.status(f"未打开新比较：{error}", True)
            return False
        if epoch != service.generation:
            self.changed("已按普通流程追加本地记录；Ctrl+S 保存 .ecl510。")
        return True

    def open_execution_review(self, experiment_id):
        if self.busy or not self._lab_flush():
            return False
        from .compare_revision_view510 import ExecutionReviewDialog510

        try:
            if not self.service.is_execution_review(experiment_id):
                raise ValueError("当前不是有明确来路的后续执行。")
            requested = []
            staged = []
            changed = []
            computed = []

            def request(route):
                requested[:] = [route]
                dialog.accept()
                return True

            def request_revision(seed):
                staged[:] = [deepcopy(seed)]
                return True

            dialog = ExecutionReviewDialog510(
                self.service, experiment_id, self, navigate=request,
                on_change=lambda event: changed.append(event["id"]),
                on_reanalysis=lambda event: computed.append(event["id"]),
                open_revision=request_revision)
            dialog.exec()
            if computed:
                self.changed("已追加定向重算结果，旧结果仍保留；Ctrl+S 保存 .ecl510。")
            elif changed:
                self.changed("已追加关联更正，旧结果与原导出未覆盖；Ctrl+S 保存 .ecl510。")
            if requested and staged:
                raise ValueError("交接返回了多个目标。请重新明确选一项。")
            if staged:
                return self.open_revision_comparison(staged[0])
            if requested:
                return self._open_review_target(experiment_id, requested[0])
            return True
        except (ValueError, TypeError, KeyError, OSError) as error:
            self.status(f"未打开交接目标：{error}", True)
            return False
