"""One execution at a time: registered, attested and archive-checked are distinct."""
from __future__ import annotations

from copy import deepcopy
import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QListWidget, QListWidgetItem, QPlainTextEdit,
    QSplitter, QTabWidget, QVBoxLayout, QWidget,
)

from .research_view55 import _bounded_dialog, _button, _label


_ACTUAL = {
    "unrecorded": "未登记可核实际",
    "legacy_text": "仅有旧文字，不能作为本次实际条件",
    "partial": "仅部分实际条件已确认",
    "as_planned": "已明确核对本次按计划执行",
    "actual": "本次实际值已明确确认",
    "conflict": "确认凭证与记录冲突，待核",
}
_ARCHIVE = {
    "unverified": "本次尚未核内部存档",
    "missing": "无可核内部存档",
    "mismatch": "内部摘要不一致，待核",
    "verified": "内部保存副本摘要一致",
}
_FACT_FIELDS = {
    "conditions": "实际条件", "parameters": "实际参数", "protocol": "实际方法",
}
_ORIGINAL = {
    "current": "原比较状态未变（只读参考）",
    "historical": "原比较历史／待复核",
    "method_unavailable": "原比较方法依据待核",
    "verification_failed": "原比较核验未通过",
    "unavailable": "原比较当前无法核对",
}
_FILE_SCOPE = ("登记了路径、文件名、采集编号或历史摘要，不等于核过文件。"
               "仅核当前项目内保存的副本及曲线摘要，不读取磁盘外部源文件，"
               "也不代表实际身份、独立重复、正式比较或发表资格。")


def _box(object_name, text=""):
    box = QPlainTextEdit()
    box.setObjectName(object_name)
    box.setReadOnly(True)
    box.setPlainText(text)
    return box


def _lines(*values):
    return "\n".join(str(x) for x in values if x)


def _field(name):
    return _FACT_FIELDS.get(name, str(name))


def _small(value, n=140):
    text = " ".join(str(value or "").split())
    return text if len(text)<=n else text[:n-1]+"…"


def _text(value):
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _issues(values):
    if isinstance(values, str):
        values = [values]
    items = []
    for val in values or ():
        if isinstance(val, dict):
            where = val.get("field") or ""
            msg = val.get("reason") or val.get("message") or _text(val)
            val = (_field(where) + "：" if where else "") + str(msg)
        items.append(str(val))
    return "\n".join("• " + val for val in dict.fromkeys(items) if val.strip())


def _list(object_name):
    control = QListWidget()
    control.setObjectName(object_name)
    control.setMinimumHeight(60)
    control.setWordWrap(True)
    return control


class ExecutionReviewDialog57(QDialog):
    """Read-only review. Navigation and archive verification require explicit selection."""

    def __init__(self, service, experiment_id, parent=None, *, navigate=None):
        super().__init__(parent)
        self.service, self.experiment_id = service, experiment_id
        self._navigate = navigate
        self._archive_receipts = {}
        self._review = deepcopy(service.inspect_execution_review(experiment_id))
        if self._review["experiment_id"] != experiment_id:
            raise ValueError("交接记录与所选执行不一致，未打开。")
        self._actions = {(r["kind"], r["object_id"]): r for r in self._review.get("actions", [])}
        _bounded_dialog(self, "C 执行交接核对 · 只读", 945, 704)
        layout = QVBoxLayout(self)
        actual = self._review["actual"]
        self.state = _label(name="x57_state")
        self.state.setStyleSheet("color:#1c516b;background:#e8f3f8;padding:5px;")
        ready = self._review.get("minimum_ready") is True
        self.state.setText(
            f'C 执行 {experiment_id[-8:]}  |  '
            + ("交接登记最低项已齐，文件与正式比较需分别核对" if ready else "交接登记有待核项")
            + "  |  " + _ACTUAL.get(actual.get("state"), "实际证据待核"))
        layout.addWidget(self.state)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("x57_tabs")
        layout.addWidget(self.tabs, 1)
        self._make_summary()
        self._make_acquisitions()
        self._make_datasets()
        self.status = _label(name="x57_status")
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(_button("关闭", "x57_close", self.reject))
        layout.addLayout(actions)

    def _make_summary(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        both = QSplitter(Qt.Orientation.Vertical)
        both.setChildrenCollapsible(False)
        layout.addWidget(both, 1)
        data = self._review
        orig = data.get("orig") or {}
        actual = data["actual"]
        acqs = data["acquisition"]
        task = data.get("source_task") or {}
        self.summary = _box("x57_summary", _lines(
            "本次执行 ID：" + self.experiment_id,
            "研究计划 ID：" + (data.get("plan_id") or "未登记"),
            "待验证问题：" + (data.get("research_question") or data.get("question") or "需回原计划核对"),
            ("原待办：" + task["text"]) if task.get("text") else "",
            "原 A/B：" + (orig.get("label") or "未能定位") + "（只读来路，不是本次 C 实测）",
            _ORIGINAL.get(orig.get("status"), "原比较状态待核"),
            orig.get("reason") or "",
            "登记采集：" + str(len(acqs.get("items", ()))),
            "需核对的项目：" if data.get("blockers") else "",
            _issues(data.get("blockers")),
            _issues(data.get("warnings")),
        ))
        both.addWidget(self.summary)
        shown_actual = actual.get("confirmed") or {}
        proof = actual.get("evidence") or {}
        state = actual.get("state")
        self.actual = _box("x57_actual", _lines(
            "实际状态：" + _ACTUAL.get(state, "情况待核"),
            ("确认范围仅为以下部分，其他条件和方法仍待核。" if state=="partial" else ""),
            "已确认实际条件：" + (shown_actual.get("conditions") or "未确认"),
            "已确认实际方法：" + (shown_actual.get("protocol") or "未确认"),
            "已确认参数：" + (_text(shown_actual.get("parameters")) or "未确认"),
            "确认凭证：" + (proof.get("evidence_id") or "无"),
            ("缺项：" + "、".join(_field(k) for k in actual["missing_fields"])) if actual.get("missing_fields") else "",
            _issues(actual.get("conflicts")),
            "启动时冻结计划仅供参照：" + (_text(actual.get("planned")) or "未登记"),
            ("旧输入文字（不是事实）：" + _text(actual["legacy"])) if actual.get("legacy") else "",
        ))
        both.addWidget(self.actual)
        both.setSizes([135, 175])
        row = QHBoxLayout()
        self.actual_btn = _button("定位本次实际确认", "x57_open_actual",
                                  lambda: self._open("actual", self.experiment_id))
        entry = orig.get("entry_id")
        self.orig_btn = _button("回看原 A/B 比较", "x57_open_orig", lambda: self._open("orig", entry))
        self.actual_btn.setEnabled(bool(self._navigate and ("actual", self.experiment_id) in self._actions))
        self.orig_btn.setEnabled(bool(self._navigate and entry and ("orig", entry) in self._actions))
        row.addWidget(self.actual_btn)
        row.addWidget(self.orig_btn)
        row.addStretch()
        layout.addLayout(row)
        self.tabs.addTab(page, "原问题与实际")

    def _make_acquisitions(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(_label("明确选一条本次采集。确认采集身份与核验归档是两件事。"))
        body = QSplitter(Qt.Orientation.Vertical)
        body.setChildrenCollapsible(False)
        self.acquisitions = _list("x57_acquisitions")
        self.acq_detail = _box("x57_acq_detail", "请选择要查看的确切采集；没有默认对象。")
        body.addWidget(self.acquisitions)
        body.addWidget(self.acq_detail)
        body.setSizes([105, 170])
        layout.addWidget(body, 1)
        row = QHBoxLayout()
        self.acq_btn = _button("打开所选采集", "x57_open_acquisition",
                               lambda: self._open("acquisition", self._choice(self.acquisitions)))
        row.addWidget(self.acq_btn)
        row.addStretch()
        layout.addLayout(row)
        self._acqs = {}
        for capture in self._review["acquisition"].get("items", ()):
            rid = capture["acquisition_id"]
            self._acqs[rid] = capture
            name = " · ".join(dict.fromkeys(s for s in (capture.get("code"), capture.get("name")) if s))
            label = f'{_small(name,65) or "采集"}  |  {capture.get("status") or "身份待确认"}  |  {rid[-8:]}'
            self._item(self.acquisitions, label, rid)
        self.acq_btn.setEnabled(False)
        self.acquisitions.currentItemChanged.connect(self._show_acquisition)
        self.tabs.addTab(page, "采集登记")

    def _make_datasets(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(_label(_FILE_SCOPE))
        body = QSplitter(Qt.Orientation.Vertical)
        body.setChildrenCollapsible(False)
        self.datasets = _list("x57_datasets")
        self.dataset_detail = _box("x57_dataset_detail", "请选择要核对的确切曲线；没有默认对象。")
        body.addWidget(self.datasets)
        body.addWidget(self.dataset_detail)
        body.setSizes([88, 160])
        layout.addWidget(body, 1)
        row = QHBoxLayout()
        self.dataset_btn = _button("打开所选曲线", "x57_open_dataset",
                                   lambda: self._open("dataset", self._choice(self.datasets)))
        self.verify_btn = _button("核所选内部归档", "x57_verify", self._verify)
        row.addWidget(self.dataset_btn)
        row.addWidget(self.verify_btn)
        row.addStretch()
        layout.addLayout(row)
        section = self._review["acquisition"]
        self._datasets = {}
        for curve in [*(d for a in self._acqs.values() for d in a.get("datasets", ())),
                      *section.get("unbound_datasets", ()), *section.get("conflicted_datasets", ())]:
            did = curve["dataset_id"]
            if did in self._datasets:
                continue
            self._datasets[did] = curve
            self._item(self.datasets, self._curve_label(curve), did)
        self.dataset_btn.setEnabled(False)
        self.verify_btn.setEnabled(False)
        self.datasets.currentItemChanged.connect(self._show_dataset)
        self.tabs.addTab(page, "曲线与内部归档")

    @staticmethod
    def _item(widget, label, stable_id):
        row = QListWidgetItem(label)
        row.setData(Qt.ItemDataRole.UserRole, stable_id)
        row.setToolTip(stable_id)
        widget.addItem(row)

    @staticmethod
    def _choice(widget):
        item = widget.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _curve_label(self, curve):
        did = curve["dataset_id"]
        archive = self._archive_receipts.get(did) or {}
        flag = _ARCHIVE.get(archive.get("archive_state", curve.get("archive_state")), "内档待核")
        if archive.get("archive_state") == "verified" and archive.get("verified") is not True:
            flag = "字节一致，曲线摘要未通过"
        link = "已登记关联" if curve.get("acquisition_id") else "尚未关联采集"
        if did in self._review["acquisition"].get("conflicted_dataset_ids", ()):
            link = "关联冲突待核"
        return f'{_small(curve.get("filename") or curve.get("name"), 55) or "曲线"}  |  {link}  |  {flag}  |  {did[-8:]}'

    def _show_acquisition(self, *_):
        rid = self._choice(self.acquisitions)
        a = self._acqs.get(rid)
        self.acq_btn.setEnabled(bool(self._navigate and ("acquisition", rid) in self._actions))
        if not a:
            self.acq_detail.setPlainText("请选择确切采集。")
            return
        self.acq_detail.setPlainText(_lines(
            "采集 ID：" + rid,
            "登记状态：" + (a.get("status") or "待确认"),
            f'重复层级：{a.get("repeat_type") or "待核"}  |  编号 {a.get("replicate_id") or "未登记"}',
            "采集登记方法（不是已确认实际）："+(a.get("method") or "未登记"),
            f'关联样品：{a.get("sample_id") or "未登记"}  |  电极 {a.get("electrode_id") or "未登记"}',
            "制备批次：" + (a.get("batch_id") or "未登记"),
            "登记关联曲线数：" + str(len(a.get("dataset_ids", ()))),
            _issues(a.get("issues")),
        ))

    def _show_dataset(self, *_):
        did = self._choice(self.datasets)
        curve = self._datasets.get(did)
        self.dataset_btn.setEnabled(bool(self._navigate and ("dataset", did) in self._actions))
        self.verify_btn.setEnabled(bool(curve and ("verify", did) in self._actions))
        if not curve:
            self.dataset_detail.setPlainText("请选择确切曲线。")
            return
        checked = self._archive_receipts.get(did) or {}
        storage = checked.get("archive_state", curve.get("archive_state"))
        trace = checked.get("trace_state")
        self.dataset_detail.setPlainText(_lines(
            "数据 ID：" + did,
            "登记文件名：" + (curve.get("filename") or "未登记"),
            "登记采集 ID：" + (curve.get("acquisition_id") or "无"),
            curve.get("binding_reason") or "",
            f'登记点数：{curve.get("n", "未登记")}  |  轴单位 {curve.get("x_unit") or "未登记"}、{curve.get("y_unit") or "未登记"}',
            "登记文件 SHA-256：" + (curve.get("sha256") or "未登记"),
            "登记曲线 SHA-256：" + (curve.get("trace_sha256") or "未登记"),
            "内部保存副本：" + _ARCHIVE.get(storage, "待核"),
            ("曲线摘要：" + {"verified":"一致", "missing":"缺失", "mismatch":"不一致"}.get(trace, str(trace))) if trace else "",
            checked.get("scope") or "",
            _issues(checked.get("reasons")),
            _FILE_SCOPE,
        ))

    def _notice(self, msg):
        self.status.setText(_small(msg, 210))
        self.status.setToolTip(str(msg))

    def _resolved(self, kind, obj):
        action = self._actions.get((kind, obj))
        if not action:
            raise ValueError("先明确选择一个仍可核对的对象。")
        info = self.service.resolve_review_action(action["key"])
        if (not info or info["object_id"] != obj or info["kind"] != kind
                or tuple(info["key"]) != tuple(action["key"])):
            raise ValueError("对象、关联或工程已变化。请重开交接核对，不按名称代选。")
        return info

    def _open(self, kind, obj):
        if not self._navigate:
            return
        try:
            info = self._resolved(kind, obj)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self._notice(exc)
            return
        if self._navigate(info) is not False and self.isVisible():
            self.accept()

    def _verify(self):
        did = self._choice(self.datasets)
        try:
            action = self._resolved("verify", did)
            receipt = self.service.verify_execution_archive(self.experiment_id, did, key=action["key"])
            if (receipt.get("dataset_id") != did or receipt.get("experiment_id") != self.experiment_id
                    or receipt.get("project_id") != self._review["project_id"]
                    or receipt.get("external_access") is not False or receipt.get("reparsed") is not False):
                raise ValueError("内档核查返回的曲线与所选不一致，结果未采用。")
            self._archive_receipts[did] = deepcopy(receipt)
            self.datasets.currentItem().setText(self._curve_label(self._datasets[did]))
            self._show_dataset()
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self._notice(exc)
            return
        self._notice("内部副本和曲线摘要一致；仍不证明身份、实际值或比较资格。"
                     if receipt.get("verified") is True else
                     "内部归档未通过核查，请看详细原因；未读取外部原件。")
