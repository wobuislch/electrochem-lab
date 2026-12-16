"""Read the recorded origin of a saved comparison without changing its status."""
from __future__ import annotations

from copy import deepcopy
import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QVBoxLayout

from .compare_view53 import CompareDialog
from .execution_review_view57 import _box, _lines, _small
from .research_view55 import _bounded_dialog, _button, _label


_ERRORS = (ValueError, KeyError, TypeError, OSError)
_UNRECORDED = "这条比较未登记修订来路。不会按相同的拟合、名称、数值或时间推断。"
_FROZEN = "仅查看当时保存的记录，不启动重算、新比较、确认、导出或改写。"


def _target(snapshot):
    target = snapshot.get("target_x")
    unit = snapshot.get("x_unit")
    return "未设置" if target is None else f'{target!s} {unit or "（单位未登记）"}'


def _source_name(side):
    label = " · ".join(dict.fromkeys(x for x in (side.get("batch"), side.get("label")) if x))
    return f'{_small(label or "未登记名称", 43)} ｜ 标曲 …{side["fit_id"][-10:]}'


class _FrozenSource:
    """The old result itself is authoritative for playback, not a fresh fit list."""
    comparison_policy = 2

    def __init__(self, project_id):
        self.project_id = project_id

    def comparison_records(self):
        return ()


class FrozenComparison511(CompareDialog):
    """Use the existing frozen plot and point reader; no surface can publish or write."""

    def __init__(self, entry, parent=None):
        super().__init__(_FrozenSource(entry["project_id"]), parent, history=(deepcopy(entry),))
        self.setObjectName("k511_frozen_compare")
        self.setWindowTitle("原比较 · 冻结记录（只读）")
        mark = _label("历史条目 ID：" + entry["entry_id"] + "\n"
                      + "这里不检查当前候选或发布资格。", name="k511_parent_entry")
        self.layout().insertWidget(1, mark)
        idx = self.history.findData(0)
        if idx != 1:
            raise ValueError("无法准确找到要看的原比较。")
        self.history.setCurrentIndex(idx)
        self.history.setEnabled(False)
        self.build_btn.hide()
        self.rationale.hide()
        self.save_btn.hide()
        self.export_btn.hide()
        self._set_actions(False)
        self.message.setText("此页仅显示原冻结比较。")

    def _open_history(self, index):
        if index == 1:
            super()._open_history(index)

    def _set_actions(self, active):
        super()._set_actions(False)

    def build(self):
        return None

    def save_record(self):
        return None

    def choose_export(self):
        return None


class FrozenRerunReceipt511(QDialog):
    def __init__(self, receipt, parent=None):
        super().__init__(parent)
        self.setObjectName("k511_frozen_rerun")
        self.receipt_id = receipt["id"]
        _bounded_dialog(self, "重算回执 · 冻结记录（只读）", 840, 630)
        box = QVBoxLayout(self)
        box.addWidget(_label(_FROZEN))
        log = _box("k511_receipt_text", _lines(
            "重算回执 ID：" + receipt["id"],
            "关联更正 ID：" + receipt["correction_id"],
            "所更正曲线 ID：" + receipt["corrected_dataset_id"],
            "原运行 ID：" + receipt["source_run_id"],
            "原标曲 ID：" + receipt["source_fit_id"],
            "新运行 ID：" + receipt["run_id"],
            "新标曲 ID：" + receipt["fit_id"],
            "记录时间：" + (receipt.get("at") or "未登记"),
            "冻结模型：" + (receipt.get("model") or "未登记"),
            "输入顺序：",
            *[f'  {i}. {key}' for i, key in enumerate(receipt.get("dataset_ids", ()), 1)],
            "冻结参数：", json.dumps(receipt.get("params") or {}, ensure_ascii=False, sort_keys=True, indent=2),
            "原标曲摘要：" + (receipt.get("source_fit_sha256") or "未登记"),
            "新标曲摘要：" + (receipt.get("fit_sha256") or "未登记"),
        ))
        box.addWidget(log, 1)
        row = QHBoxLayout()
        row.addStretch()
        self.close_btn = _button("关闭", "k511_receipt_close", self.reject)
        row.addWidget(self.close_btn)
        box.addLayout(row)
        self.close_btn.setFocus(Qt.FocusReason.OtherFocusReason)


class ComparisonLineageDialog511(QDialog):
    """One deliberately checked edge, not a reconstructed or editable graph."""

    def __init__(self, service, entry_id, bundle, parent=None):
        super().__init__(parent)
        self.service = service
        self.entry_id = entry_id
        self.setObjectName("k511_lineage_dialog")
        self._bundle = deepcopy(bundle)
        if bundle["entry_id"] != entry_id:
            raise ValueError("来路与当前所选比较不一致，未打开。")
        status = bundle["status"]
        if status not in ("linked", "unrecorded"):
            raise ValueError("未能核对这条比较的来路状态。")
        linked = status == "linked"
        _bounded_dialog(self, "比较来路 · 只读", 880 if linked else 680, 660 if linked else 365)
        layout = QVBoxLayout(self)
        layout.addWidget(_label("已保存来路与当前科学资格是两回事。旧值仅供回查。" if linked else _UNRECORDED,
                                name="k511_state"))
        self.summary = _box("k511_summary")
        layout.addWidget(self.summary, 1)
        self.status = _label(name="k511_status")
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.old_btn = _button("查看原比较（只读）", "k511_old", self._open_old)
        self.receipt_btn = _button("查看重算回执（只读）", "k511_receipt", self._open_receipt)
        self.close_btn = _button("关闭", "k511_close", self.reject)
        for widget in (self.old_btn, self.receipt_btn, self.close_btn):
            buttons.addWidget(widget)
        layout.addLayout(buttons)
        self.old_btn.setVisible(linked)
        self.receipt_btn.setVisible(linked)
        if linked:
            self._show_linked()
        else:
            self.summary.setPlainText("所选比较条目 ID：" + entry_id + "\n" + _UNRECORDED)
        self.close_btn.setFocus(Qt.FocusReason.OtherFocusReason)

    def _show_linked(self):
        edge, child, original, receipt = (self._bundle[k] for k in
                                           ("incoming", "child", "parent", "reanalysis"))
        if (child["entry_id"], original["entry_id"], receipt["id"], receipt["correction_id"]) != (
            self.entry_id, edge["parent_entry_id"], edge["reanalysis_id"], edge["correction_id"]
        ) or (child["entry_id"], child["digest"], original["digest"], receipt["digest"]) != (
            edge["child_entry_id"], edge["child_entry_digest"], edge["parent_entry_digest"],
            edge["reanalysis_digest"]
        ):
            raise ValueError("原比较或重算回执与登记的来路不一致。")
        replacement = edge["replaced_role"]
        if replacement not in ("A", "B"):
            raise ValueError("无法识别来路中的更新侧。")
        old, new = original["snapshot"], child["snapshot"]
        rows = [
            f'方向：B − A ｜ 保留原目标浓度：{_target(old)}',
            "只替换 " + replacement + " 组；另一侧保持原标曲及参照顺序。",
        ]
        for role, was, now in zip("AB", old["series"], new["series"], strict=True):
            rows.append(role + "  原比较：" + _source_name(was))
            rows.append(role + "  已保存新版：" + _source_name(now))
        rows.extend((
            "原比较条目 ID：" + original["entry_id"],
            "新比较条目 ID：" + child["entry_id"],
            "重算回执 ID：" + receipt["id"],
            "关联更正 ID：" + receipt["correction_id"],
            "—— 可复制的冻结编号和摘要 ——",
            "原比较条目摘要：" + original["digest"],
            "新比较条目摘要：" + child["digest"],
            "重算回执摘要：" + receipt["digest"],
            "来路登记摘要：" + edge["digest"],
        ))
        self.summary.setPlainText(_lines(*rows))

    def _notice(self, error):
        self.status.setText(_small(error, 185))
        self.status.setToolTip(str(error))

    def _open_old(self):
        if self._bundle["status"] == "linked":
            try:
                FrozenComparison511(self._bundle["parent"], self).exec()
            except _ERRORS as exc:
                self._notice(exc)

    def _open_receipt(self):
        if self._bundle["status"] == "linked":
            try:
                FrozenRerunReceipt511(self._bundle["reanalysis"], self).exec()
            except _ERRORS as exc:
                self._notice(exc)


class ComparisonLineageMixin511:
    """Installed before the existing Compare dialog class in the method order."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.lineage_btn = _button("查看比较来路", "k511_lineage", self._open_lineage511)
        footer = self.layout().itemAt(self.layout().count() - 1).layout()
        footer.insertWidget(1, self.lineage_btn)
        self._sync_lineage511()

    def _update_research(self, *_):
        super()._update_research()
        self._sync_lineage511()

    def _sync_lineage511(self):
        if hasattr(self, "lineage_btn"):
            self.lineage_btn.setEnabled(self._entry() is not None)
            self.lineage_btn.setToolTip("仅按所选已存条目查看；没有登记时不会推断。"
                                       if self.lineage_btn.isEnabled()
                                       else "请先保存本次比较，或选择确切的历史记录。")

    def _open_lineage511(self):
        entry_id = self._entry()
        if not entry_id:
            return
        try:
            service = self._research_service
            data = service.comparison_lineage(entry_id)
            ComparisonLineageDialog511(service, entry_id, data, self).exec()
        except _ERRORS as exc:
            self.message.setText(_small(exc, 185))
            self.message.setToolTip(str(exc))
