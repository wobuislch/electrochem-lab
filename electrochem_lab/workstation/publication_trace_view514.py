"""Inspect one selected local SVG against this open project's saved evidence."""
from copy import deepcopy
from pathlib import PureWindowsPath
from threading import Event

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QVBoxLayout

from .compare_output53 import ordered_pair, source_facts
from .execution_review_view57 import _box
from .research_view55 import _bounded_dialog, _button, _label
from .source_copy_view5_11_3 import _Task


_ERRORS = (TypeError, ValueError, KeyError, AttributeError, OSError)
_PICK = "明确选择一份已有的本机 SVG；无需先知道图稿或回执编号。"
_LIMIT = "只回查本工程已正式保存的出件。不打开或描绘 SVG，不记录选择的文件名、位置或结果。"
_NONE = "本工程没有匹配的正式 SVG 回执。不要据此认定文件不存在、被修改，或属于另一工程。"
_ID_KEYS = ("entry_id", "entry_digest", "snapshot_id", "snapshot_digest")
_PROOF_KEYS = ("receipt", "draft", "entry", "comparison", "companion_csv",
               "companion_csv_state", "corrections", "corrections_state")
_STATE = {
    "current": "原比较的当前来源可核；这不是签名或可发表的结论。",
    "historical": "当前需要重审 · 历史或失效，只读，不恢复导出资格。",
    "unknown": "当前科研资格无法核定；原出件匹配并不改变这个状态。",
}


def _reference(row):
    return tuple(row[key] for key in _ID_KEYS)


def _flags(lines, label, flags):
    lines.extend(("", label + "："))
    lines.extend("  " + warning for warning in (flags or ["无已登记项"]))


def _match_details(result):
    receipt, draft, entry = (result[k] for k in ("receipt", "draft", "entry"))
    snap, current = entry["snapshot"], result["comparison"]
    exact = (entry["entry_id"], entry["digest"], snap["id"], snap["digest"])
    if (_reference(receipt) != exact or _reference(draft) != exact
            or (receipt["draft_id"], receipt["draft_digest"]) != (draft["id"], draft["digest"])
            or receipt["format"] != "svg" or receipt["project_id"] != entry["project_id"]
            or (receipt["sha256"], receipt["size_bytes"]) != (result["actual_sha256"], result["actual_size"])):
        raise ValueError("回查证明与确切保存记录不一致。")
    if current["state"] not in _STATE:
        raise ValueError("无法区分当前科研资格。")
    lines = [
        "所选文件的字节数和 SHA-256 与本工程的正式回执一致。",
        "SVG 出件回执 ID：" + receipt["id"],
        "回执摘要：" + receipt["digest"],
        "SVG SHA-256：" + receipt["sha256"],
        f'字节数：{receipt["size_bytes"]}；导出时间（UTC）：{receipt["exported_at"]}',
        "图稿版本 ID：" + draft["id"],
        "图稿版本摘要：" + draft["digest"],
        "比较条目 ID：" + entry["entry_id"],
        "比较条目摘要：" + entry["digest"],
        "快照 ID：" + snap["id"],
        "快照摘要：" + snap["digest"],
        "",
        "当前资格：" + _STATE[current["state"]],
        "",
        f'方向：A 参照，B 对比（B − A）；浓度单位 {snap["x_unit"]}，响应单位 {snap["y_unit"]}',
    ]
    if current.get("reason"):
        lines.append("当前核验说明：" + current["reason"])
    for role, series in zip(("A 参照", "B 对比"), ordered_pair(snap), strict=True):
        lines.extend(("", role + " · 当时的冻结依据",
                      f'实验：{series.get("experiment") or "未登记"}；批次：{series.get("batch") or "未登记"}',
                      "拟合 ID：" + series["fit_id"] + "；运行 ID：" + series["run_id"],
                      f'模型：{series["model"]}；窗口：{series["window"]}'))
        for item in series["sources"]:
            facts = source_facts(item)
            lines.extend((
                "数据 ID：" + item["dataset_id"] + "；采集 ID：" + (item.get("acquisition_id") or "未登记"),
                "当时实际条件：" + facts["condition_label"] + " · " + (facts["actual"] or "无已确认文字"),
                "当时实际方法：" + (facts["actual_protocol"] or "无已确认方法"),
            ))
            if facts["evidence_id"]:
                lines.append("条件证据 ID：" + facts["evidence_id"])
    _flags(lines, "当时的冻结警告", snap.get("warnings"))
    _flags(lines, "当时要求说明的事项", snap.get("requires_confirmation"))
    lines.append("当时确认理由：" + (snap.get("confirmation") or "无已登记项"))
    _flags(lines, "当前来源核验警告", current.get("warnings"))
    _corrections(lines, result)
    _companion_csv(lines, result, exact)
    return "\n".join(lines)


def _corrections(lines, result):
    lines.extend(("", "确切关联的曲线身份更正："))
    corrections = result.get("corrections")
    if corrections is None or result.get("corrections_state") != "known":
        lines.append("暂无法核对确切的更正，不能视作没有。")
        return
    if not corrections:
        lines.append("未找到确切关联的已登记身份更正；不代表没有其它变更。")
        return
    for row in corrections:
        ident = row.get("id") or row["event_id"]
        lines.extend((
            "更正事件 ID：" + ident,
            "更正时间：" + (row.get("confirmed_at") or "未登记"),
            "更正依据：" + (row.get("reason") or "未登记"),
            "涉及曲线 ID：" + (row.get("dataset_id") or "未登记"),
        ))
        for caption, direction in (("更正前", "before"), ("更正后", "after")):
            ids = row.get(direction) or {}
            if ids:
                lines.append(caption + "：采集 " + (ids.get("acquisition_id") or "未登记")
                             + "；样品 " + (ids.get("sample_id") or "未登记")
                             + "；电极 " + (ids.get("electrode_id") or "未登记"))


def _companion_csv(lines, result, exact):
    lines.extend(("", "同条比较的正式 CSV 回执 · 只读元数据",
                  "未选择或核验 CSV 实体，不说明表格与这份图曾一起使用。"))
    companions = result.get("companion_csv")
    if companions is None or result.get("companion_csv_state") != "known":
        lines.append("暂无法核对同条 CSV 回执，不能视作没有。")
        return
    if not companions:
        lines.append("本工程无确切同条比较的已保存 CSV 回执；不代表外部目录中没有文件。")
        return
    for row in companions:
        if all(k in row for k in _ID_KEYS) and _reference(row) != exact:
            raise ValueError("辅助表格与所选比较的引用不符。")
        lines.extend(("CSV 回执 ID：" + row["id"],
                      "CSV SHA-256：" + row["sha256"],
                      f'字节数：{row["size_bytes"]}；导出时间（UTC）：{row["exported_at"]}'))


class FigurePublicationReview514(QDialog):
    """Pick one file explicitly; after a project change the old result cannot paint."""

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self._job = self._job_stamp = self._cancel = None
        self._picking = self._closing = self._stale = False
        self.outcome = None
        self._origin = self._stamp()
        self.setObjectName("fig514_review_dialog")
        _bounded_dialog(self, "从手头 SVG 回查来源 · 只读", 960, 660)
        outer = QVBoxLayout(self)
        outer.addWidget(_label(_LIMIT))
        self.status = _label(_PICK, name="fig514_review_status")
        outer.addWidget(self.status)
        self.authority = _label("当前科研资格：尚无匹配的出件可核对。", name="fig514_review_authority")
        outer.addWidget(self.authority)
        self.details = _box("fig514_review_details", "这里显示回执、图稿、比较和更正的确切编号及限制。")
        outer.addWidget(self.details, 1)
        actions = QHBoxLayout()
        self.choose_btn = _button("选择已有 SVG…", "fig514_choose_svg", self._pick)
        self.cancel_btn = _button("取消回查", "fig514_cancel_review", self._request_cancel)
        self.close_btn = _button("关闭", "fig514_review_close", self.reject)
        actions.addWidget(self.choose_btn)
        actions.addWidget(self.cancel_btn)
        actions.addStretch()
        actions.addWidget(self.close_btn)
        outer.addLayout(actions)
        self.close_btn.setFocus(Qt.FocusReason.OtherFocusReason)
        self._watch = QTimer(self)
        self._watch.setInterval(250)
        self._watch.timeout.connect(self._context)
        self.finished.connect(self._watch.stop)
        self._watch.start()
        self._sync()

    def _stamp(self):
        try:
            svc = self.service
            project = svc.project
            if not project["id"]:
                return None
            return (id(project), project["id"], svc.draft_path.name, svc.generation,
                    getattr(svc, "_durable_figure_export_ids", ()),
                    getattr(svc, "_durable_figure_draft_ids", ()),
                    getattr(svc, "_durable_comparison_ids", ()),
                    getattr(svc, "_durable_receipt_ids", ()))
        except _ERRORS:
            return None

    def _sync(self):
        active = self._job is not None
        self.choose_btn.setEnabled(self._origin is not None and not
                                   (self._closing or self._picking or self._stale or active))
        self.cancel_btn.setVisible(active)
        self.cancel_btn.setEnabled(active and not self._cancel.is_set())
        self.close_btn.setEnabled(not self._closing)

    def _note(self, message, *, body="", authority="当前科研资格：尚无匹配的出件可核对。"):
        self.status.setText(message)
        self.authority.setText(authority)
        self.details.setPlainText(body)

    def _context(self):
        if self._stale:
            return False
        if self._origin is not None and self._stamp() == self._origin:
            return True
        self._stale = True
        self.outcome = None
        if self._cancel is not None:
            self._cancel.set()
        self._note("无法核对。当前工程或正式保存状态已变化，请关闭后重新打开回查。")
        self._watch.stop()
        self._sync()
        return False

    def _pick(self):
        if not self.choose_btn.isEnabled() or not self._context():
            return
        origin = self._stamp()
        self.outcome = None
        self._note(_PICK)
        self._picking = True
        self._sync()
        try:
            filename, _ = QFileDialog.getOpenFileName(
                self, "选择一份已有的本机 SVG", "", "SVG 文件 (*.svg)",
                options=QFileDialog.Option.DontUseNativeDialog | QFileDialog.Option.DontUseCustomDirectoryIcons,
            )
        finally:
            self._picking = False
        if self._closing or not self._context():
            return
        if not filename:
            self._note("已取消选择，未读取文件。")
        elif PureWindowsPath(filename).suffix.lower() != ".svg":
            self._note("无法核对。请选择一份本机普通 SVG 文件。")
        else:
            self._note("正在核对所选文件的字节及工程内登记……")
            stop = Event()
            srv = self.service
            self._job_stamp, self._cancel = origin, stop
            self._job = _Task(lambda: srv.review_saved_svg(filename, cancelled=lambda:
                              stop.is_set() or self._stamp() != origin), self)
            self._job.finished.connect(self._finish)
            self._job.start()
        self._sync()

    def _request_cancel(self):
        if self._cancel is not None:
            self._cancel.set()
            self.outcome = None
            self._note("已请求取消，等待只读核对结束……")
            self._sync()

    def _finish(self):
        job, self._job = self._job, None
        origin, self._job_stamp = self._job_stamp, None
        stop, self._cancel = self._cancel, None
        job.deleteLater()
        if self._closing:
            super().reject()
            return
        if not self._context():
            self._sync()
            return
        try:
            result = job.result
            if self._stamp() != origin:
                self._note("无法核对。工程状态已变化，没有沿用旧结果。")
            elif stop.is_set() or isinstance(result, dict) and result.get("status") == "cancelled":
                self._note("已取消回查，未记录文件或结果。")
            elif job.error:
                self._note("无法核对。可重新选择一份可读的本机普通 SVG。")
            elif result["status"] == "matched":
                detail = _match_details(result)
                if self._stamp() != origin:
                    self._context()
                    return
                matched = result["receipt"]
                authority = result["comparison"]["state"]
                self._note("匹配原出件：所选文件与此工程的正式回执字节一致。",
                           body=detail, authority="当前资格：" + _STATE[authority])
                self.outcome = dict(status="matched", receipt_id=matched["id"],
                                    draft_id=matched["draft_id"], entry_id=matched["entry_id"],
                                    authority=authority,
                                    **{key:deepcopy(result[key]) for key in _PROOF_KEYS})
            elif result["status"] == "unmatched":
                self._note(_NONE)
                self.outcome = {"status": "unmatched"}
            elif result["status"] == "ambiguous":
                self._note("无法核对。有不止一条正式回执符合字节证据，不选择任何条目。")
                self.outcome = {"status": "ambiguous"}
            else:
                self._note("无法核对。所选 SVG 不可读取、不符合本机文件要求，或核对期间已变化。")
        except _ERRORS:
            self.outcome = None
            self._note("无法核对。记录的身份或证据不完整，没有定位来源。")
        self._sync()

    def reject(self):
        self._closing = True
        self._watch.stop()
        if self._job is not None:
            self._request_cancel()
        else:
            super().reject()

    def closeEvent(self, event):
        if self._job is not None:
            self.reject()
            event.ignore()
        else:
            self._closing = True
            super().closeEvent(event)
