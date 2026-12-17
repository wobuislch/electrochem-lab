"""A fixed two-panel figure from one exact saved comparison, not Analysis's active fit."""
from copy import deepcopy
import json
from pathlib import PureWindowsPath
from threading import Event

from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QListWidget, QListWidgetItem,
    QSplitter, QVBoxLayout, QWidget,
)

from .execution_review_view57 import _box, _lines, _small
from .compare_output53 import ordered_pair, source_facts
from .research_view55 import _bounded_dialog, _button, _label
from .source_copy_view5_11_3 import _Task
from .workspace_pages import _Paper


_DEFAULT = dict(width_mm=178, font_pt=9, line_pt10=13, palette="blue_orange", grid=False)
_PERSIST = "关闭图稿窗口后按 Ctrl+S，才会随 .ecl5_13 保存。"
_ERRORS = (ValueError, TypeError, KeyError, AttributeError, OSError)
_REFS = ("entry_id", "entry_digest", "snapshot_id", "snapshot_digest")
_WRITE = {"save", "write"}


class _PaintRequest:
    def __init__(self, draw):
        self.draw = draw
        self.done = Event()
        self.abandoned = Event()
        self.value = self.error = None


class _ChartOnUi(QObject):
    """Marshal only the already prepared pure renderer, never the service call."""

    _requested = Signal(object)

    def __init__(self, parent):
        super().__init__(parent)
        self._requested.connect(self._draw, Qt.ConnectionType.QueuedConnection)

    def paint(self, draw):
        if QThread.currentThread() == self.thread():
            return draw()
        call = _PaintRequest(draw)
        self._requested.emit(call)
        if not call.done.wait(120):
            call.abandoned.set()
            raise TimeoutError("等待图稿绘制超时；此步骤未写出文件。")
        if call.error is not None:
            raise call.error
        return call.value

    @Slot(object)
    def _draw(self, call):
        try:
            if not call.abandoned.is_set():
                call.value = call.draw()
        except Exception as exc:
            call.error = exc
        finally:
            call.draw = None
            call.done.set()


def _choice(name, pairs):
    widget = QComboBox()
    widget.setObjectName("fig513_" + name)
    for label, key in pairs:
        widget.addItem(label, key)
    return widget


def _safe_label(value, length=82):
    return _small(" ".join(str(value or "").split()), length)


def _source_detail(source, draft):
    """Exact frozen facts plus separate current qualifications; no file lookup."""
    entry, status = source["entry"], source["status"]
    snap = entry["snapshot"]
    lines = [
        "比较条目 ID：" + entry["entry_id"],
        "比较条目摘要：" + entry["digest"],
        "快照 ID：" + snap["id"],
        "快照摘要：" + snap["digest"],
        f'轴单位：{snap["x_unit"]}、{snap["y_unit"]}；方向：A 参照，B 对比（B − A）',
    ]
    if draft:
        lines.extend(("图稿 ID：" + draft["id"], "图稿摘要：" + draft["digest"]))
    current = status.get("current") is True and status.get("publishable") is True
    lines.extend((
        "\n当前核验：" + ("所选比较的来源当前可核。" if current else "历史或失效，仅供回看，不可出件。"),
        "这里只展示当时登记的依据及当前资格，不替代科研判断。",
    ))
    for heading, flags in (
        ("当时的冻结警告", snap.get("warnings")),
        ("当时要求说明的事项", snap.get("requires_confirmation")),
        ("当前来源核验警告", status.get("warnings")),
    ):
        lines.extend(("\n" + heading + "：", *("- " + str(flag) for flag in (flags or ["无已登记项"]))))
    lines.append("\n当时确认理由：" + (snap.get("confirmation") or "无已登记项"))
    for role, series in zip(("A 参照", "B 对比"), ordered_pair(snap), strict=True):
        lines.extend((
            "\n" + role + " · 冻结来源",
            "拟合 ID：" + series["fit_id"] + "；运行 ID：" + series["run_id"],
            f'模型：{series["model"]}；窗口：{series["window"]}',
        ))
        for row in series["sources"]:
            facts = source_facts(row)
            lines.extend((
                "数据 ID：" + row["dataset_id"] + "；采集 ID：" + (row.get("acquisition_id") or "未登记"),
                "条件确认状态：" + facts["condition_label"],
                "当时确认的实际条件：" + (facts["actual"] or "没有已确认文字"),
                "当时确认的结构化参数：" + (json.dumps(facts["parameters"], ensure_ascii=False)
                                                if facts["parameters"] else "无"),
                "当时确认的实际方法：" + (facts["actual_protocol"] or "无"),
            ))
            if facts["evidence_id"]:
                lines.append("条件证据 ID：" + facts["evidence_id"])
    return "\n".join(lines)


class ComparisonFigureStudio513(QDialog):
    """Use explicit IDs for all selections and never put paths into a figure record."""

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self._chart = _ChartOnUi(self)
        self.setObjectName("studio513_dialog")
        self._baseline = self._stamp()
        self._source_rows, self._draft_rows = {}, {}
        self._source = self._draft = self._reuse = self._rendered = self._token = None
        self._job = self._job_kind = None
        self._closing = self._picker = self._stale = False
        self.outcome = None
        _bounded_dialog(self, "已保存比较图稿", 1170, 745)
        outer = QVBoxLayout(self)
        outer.addWidget(_label("选择确切比较或图稿。版式不改变 A/B 顺序、观测、拟合、残差、单位或确认记录。"))
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        outer.addWidget(split, 1)

        shelf, work = QWidget(), QWidget()
        left, right = QVBoxLayout(shelf), QVBoxLayout(work)
        left.setContentsMargins(0, 0, 0, 0)
        right.setContentsMargins(0, 0, 0, 0)
        shelf.setMinimumWidth(210)
        left.addWidget(_label("确切比较条目"))
        self.sources = QListWidget()
        self.sources.setObjectName("fig513_sources")
        self.sources.itemClicked.connect(lambda item: self._choose(item, draft=False))
        self.sources.itemActivated.connect(lambda item: self._choose(item, draft=False))
        left.addWidget(self.sources, 1)
        left.addWidget(_label("此工程图稿版本"))
        self.drafts = QListWidget()
        self.drafts.setObjectName("fig513_drafts")
        self.drafts.itemClicked.connect(lambda item: self._choose(item, draft=True))
        self.drafts.itemActivated.connect(lambda item: self._choose(item, draft=True))
        left.addWidget(self.drafts, 1)
        split.addWidget(shelf)
        split.addWidget(work)
        split.setStretchFactor(1, 1)
        split.setSizes([240, 795])

        self.source_label = _label("尚未选择比较或图稿。", name="fig513_source")
        self.source_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        source_bar = QHBoxLayout()
        source_bar.addWidget(self.source_label, 1)
        self.source_details_btn = _button("来源详情", "fig513_source_details", self._show_source_details)
        source_bar.addWidget(self.source_details_btn)
        right.addLayout(source_bar)
        self.paper = _Paper()
        self.paper.setObjectName("fig513_paper")
        self.paper.reset("请明确选择一条已随工程保存的比较，或选一份图稿回看。")
        right.addWidget(self.paper, 1)
        opts = QHBoxLayout()
        self.width_box = _choice("width", (("126 mm", 126), ("178 mm", 178)))
        self.font_box = _choice("font", (("9 pt", 9), ("11 pt", 11)))
        self.line_box = _choice("line", (("1.3 pt", 13), ("1.8 pt", 18)))
        self.palette_box = _choice("palette", (("蓝／橙", "blue_orange"), ("青／紫", "teal_plum")))
        self.grid = QCheckBox("网格")
        self.grid.setObjectName("fig513_grid")
        for caption, widget in (("宽度", self.width_box), ("字号", self.font_box), ("线宽", self.line_box),
                                ("色板", self.palette_box)):
            opts.addWidget(_label(caption, wrap=False))
            opts.addWidget(widget)
            widget.currentIndexChanged.connect(self._style_changed)
        self.grid.toggled.connect(self._style_changed)
        opts.addWidget(self.grid)
        opts.addStretch()
        right.addLayout(opts)

        self.status = _label("未选中条目。先点击某条记录，列表顺序不代表默认选择。", name="fig513_status")
        outer.addWidget(self.status)
        actions = QHBoxLayout()
        self.preview_btn = _button("更新预览", "fig513_preview", self._preview)
        self.save_btn = _button("保存新版图稿", "fig513_save", self._save)
        self.reuse_btn = _button("复用纯版式…", "fig513_reuse", self._begin_reuse)
        self.svg_btn = _button("核对 SVG 出件…", "fig513_svg", self._preview_svg)
        self.exports_btn = _button("查看出件回执", "fig513_exports", self._show_exports)
        self.close_btn = _button("关闭", "fig513_close", self.reject)
        for button in (self.preview_btn, self.save_btn, self.reuse_btn, self.svg_btn,
                       self.exports_btn, self.close_btn):
            actions.addWidget(button)
        actions.addStretch()
        outer.addLayout(actions)

        self._svg_row = QWidget()
        svg_line = QHBoxLayout(self._svg_row)
        svg_line.setContentsMargins(0, 0, 0, 0)
        self.svg_confirm = QCheckBox("确认图稿、来源和警告；只另存一个新文件")
        self.svg_confirm.setObjectName("fig513_svg_confirm")
        self.svg_confirm.toggled.connect(self._sync)
        self.svg_choose = _button("选择新 SVG 文件…", "fig513_svg_choose", self._write_svg)
        self.svg_details = _button("核对详情", "fig513_svg_details", self._show_svg_review)
        svg_line.addWidget(self.svg_confirm, 1)
        svg_line.addWidget(self.svg_details)
        svg_line.addWidget(self.svg_choose)
        outer.addWidget(self._svg_row)
        self._fill_style(_DEFAULT)
        self._load_lists()
        self.sources.currentItemChanged.connect(self._sync)
        self.drafts.currentItemChanged.connect(self._sync)
        self._sync()
        self.close_btn.setFocus(Qt.FocusReason.OtherFocusReason)
        self._watch = QTimer(self)
        self._watch.setInterval(275)
        self._watch.timeout.connect(self._context)
        self.finished.connect(self._watch.stop)
        self._watch.start()

    def _stamp(self):
        project = self.service.project
        return (id(project), project["id"], self.service.draft_path.name, self.service.generation)

    def _notice(self, message):
        self.status.setText(_safe_label(message, 245))

    def _load_lists(self, *, draft_id=None):
        try:
            source = {r["entry_id"]: r for r in self.service.list_figure_sources()}
            drafts = {r["id"]: r for r in self.service.list_figure_drafts()}
            for widget, mapping, fmt in (
                (self.sources, source, lambda r: f'{_safe_label(r.get("title") or "比较", 20)} · …{r["entry_id"][-10:]}\n'
                 + ("已随工程保存" if r["project_saved"] else "待保存工程")),
                (self.drafts, drafts, lambda r: f'图稿 …{r["id"][-10:]} · 来源 …{r["entry_id"][-8:]}\n'
                 + ("已随工程保存" if r["project_saved"] else "待保存工程")),
            ):
                widget.clear()
                for ident, record in reversed(tuple(mapping.items())):
                    item = QListWidgetItem(fmt(record))
                    item.setData(Qt.ItemDataRole.UserRole, ident)
                    item.setToolTip(ident)
                    widget.addItem(item)
                    if widget is self.drafts and ident == draft_id:
                        widget.setCurrentItem(item)
            self._source_rows, self._draft_rows = source, drafts
        except _ERRORS:
            self._source_rows, self._draft_rows = {}, {}
            self.sources.clear()
            self.drafts.clear()
            self._notice("无法读取图稿与比较登记。不用同名或数值猜测来源。")

    def _context(self):
        if self._stale or self._job_kind in _WRITE:
            return not self._stale
        if self._stamp() == self._baseline:
            return True
        self._stale = True
        self._rendered = None
        self._clear_token()
        self.paper.reset("工程已变化，旧图不作为当前图稿。")
        self._notice("工程或窗口已变化，请关闭并重新打开图稿。")
        self._sync()
        return False

    def _style_widgets(self):
        return (self.width_box, self.font_box, self.line_box, self.palette_box, self.grid)

    def _style(self):
        return dict(zip(_DEFAULT, (w.currentData() for w in self._style_widgets()[:4])),
                    grid=self.grid.isChecked())

    def _fill_style(self, style):
        for key, widget in zip(_DEFAULT, self._style_widgets(), strict=True):
            widget.blockSignals(True)
            try:
                if key == "grid":
                    widget.setChecked(style[key])
                else:
                    widget.setCurrentIndex(widget.findData(style[key]))
            finally:
                widget.blockSignals(False)

    def _current(self):
        status = self._source["status"] if self._source else {}
        return status.get("current") is True and status.get("publishable") is True

    def _style_changed(self, *_):
        self._rendered = None
        self._clear_token()
        self.paper.reset("版式已变化。更新预览，不会修改科学结果。")
        self._notice("更新预览后才能保存新版图稿。原图稿不被覆盖。")
        self._sync()

    def _clear_token(self):
        self._token = None
        self.svg_confirm.setChecked(False)
        self._svg_row.hide()

    def _selection_current(self):
        if not self._source:
            return False
        item = (self.drafts if self._draft else self.sources).currentItem()
        ident = self._draft["id"] if self._draft else self._source["entry"]["entry_id"]
        return item is not None and item.data(Qt.ItemDataRole.UserRole) == ident

    def _sync(self, *_):
        free = self._job is None and not self._picker and not self._stale and not self._closing
        selected = self._selection_current()
        current = self._current()
        style = self._style()
        loaded = self._draft
        same = bool(loaded and loaded["style"] == style)
        preview = bool(self._rendered and self._rendered == self._render_scope())
        ready = free and selected and current and preview
        self.sources.setEnabled(free)
        self.drafts.setEnabled(free)
        self.source_details_btn.setEnabled(bool(selected and not self._stale and not self._closing
                                                and not self._picker and self._job_kind not in _WRITE))
        self.preview_btn.setEnabled(bool(free and selected))
        self.save_btn.setEnabled(bool(ready and not same))
        self.reuse_btn.setEnabled(bool(free and (self._reuse or (selected and loaded and loaded["project_saved"]))))
        self.reuse_btn.setText("取消复用" if self._reuse else "复用纯版式…")
        self.svg_btn.setEnabled(bool(ready and same and loaded["project_saved"] and not self._token))
        self.exports_btn.setEnabled(bool(free and selected and loaded))
        self.close_btn.setEnabled(not self._closing)
        self._svg_row.setVisible(bool(self._token))
        self.svg_confirm.setEnabled(bool(self._token and free and selected))
        self.svg_details.setEnabled(bool(self._token and free and selected))
        self.svg_choose.setEnabled(bool(self._token and free and selected and self.svg_confirm.isChecked()))
        for widget in self._style_widgets():
            widget.setEnabled(bool(free and selected and current and not self._reuse))

    def _choose(self, item, *, draft):
        if self._job or self._picker or not self._context():
            return
        ident = item.data(Qt.ItemDataRole.UserRole)
        loaded = self._draft_rows[ident] if draft else None
        source = self._source_rows.get(loaded["entry_id"] if loaded else ident)
        self._source = self._draft = self._rendered = None
        self._clear_token()
        self.source_label.setText("未打开比较或图稿。")
        self.source_label.setToolTip("")
        other = self.sources if draft else self.drafts
        other.setCurrentRow(-1)
        if draft:
            self._reuse = None
        if not source or source["project_saved"] is not True:
            self.paper.reset("比较尚未随本工程保存，不能建立图稿。")
            self._notice("请在主窗口正式保存工程后，重新选择比较。")
            self._sync()
            return
        if self._reuse and source["entry_id"] == self._reuse["entry_id"]:
            self.paper.reset("复用只接受明确选择的另一条比较，旧数据不会带入。")
            self._notice("请选择另一个比较条目，或取消复用。")
            self._sync()
            return
        self.paper.reset("正在核对确切比较及冻结来源……")
        self._notice("正在核对所选条目；不会重新拟合。")
        def done(result):
            item = (self.drafts if draft else self.sources).currentItem()
            if item is None or item.data(Qt.ItemDataRole.UserRole) != ident:
                raise ValueError("所选比较或图稿已变化，未打开。")
            entry, snap = result["entry"], result["entry"]["snapshot"]
            exact = (entry["entry_id"], entry["digest"], snap["id"], snap["digest"])
            if exact != tuple(source[k] for k in _REFS) or (loaded and exact != tuple(loaded[k] for k in _REFS)):
                raise ValueError("所选比较或图稿与其冻结登记不一致。")
            self._source, self._draft = result, loaded
            if self._reuse and not self._current():
                self._source = self._draft = None
                raise ValueError("此来源已是历史，只供回看，不能作为纯版式复用目标。")
            self._fill_style((loaded or self._reuse or {"style":_DEFAULT})["style"])
            self._caption()
            self.paper.reset("请先更新预览。当前分析页勾选不会进入此图。")
            state = "历史或失效 · 只读回看，不能出件。" if not self._current() else "当前来源可核；更新预览后处理图稿。"
            if loaded and not loaded["project_saved"]:
                state = "已登记图稿，待保存工程。" + _PERSIST
            elif self._reuse:
                state = "仅带入纯版式。不会带入供体数据、样品、备注或出件。"
            self._notice(state)
        self._start("read", lambda: self.service.read_figure_source(source["entry_id"]), done)

    def _caption(self):
        entry = self._source["entry"]
        row = self._source_rows[entry["entry_id"]]
        view = f'A 参照：{_safe_label(row.get("a_label"), 34)}   B 对比：{_safe_label(row.get("b_label"), 34)}'
        key = "比较条目 ID：" + entry["entry_id"]
        if self._draft:
            key += f'   图稿 …{self._draft["id"][-10:]}'
        self.source_label.setText(view + "\n" + key + (" · 历史／只读" if not self._current() else ""))
        self.source_label.setToolTip(_lines(
            entry["entry_id"], entry["digest"], row["snapshot_id"], row["snapshot_digest"],
            self._draft["id"] if self._draft else "", self._draft["digest"] if self._draft else "",
        ))

    def _render_scope(self):
        if not self._source:
            return None
        entry = self._source["entry"]
        return entry["entry_id"], entry["digest"], self._draft["id"] if self._draft else None, self._style()

    def _show_source_details(self):
        if not self.source_details_btn.isEnabled() or not self._context() or not self._selection_current():
            return
        try:
            text = _source_detail(self._source, self._draft)
        except _ERRORS:
            self._notice("无法核对此条来源与限制，不能视作没有警告。")
            return
        dialog = QDialog(self)
        dialog.setObjectName("fig513_source_detail_dialog")
        _bounded_dialog(dialog, "确切比较的来源与限制 · 只读", 870, 625)
        layout = QVBoxLayout(dialog)
        layout.addWidget(_box("fig513_source_detail_text", text), 1)
        layout.addWidget(_button("关闭", "fig513_source_detail_close", dialog.reject))
        dialog.exec()

    def _begin_reuse(self):
        if not self.reuse_btn.isEnabled() or not self._context():
            return
        self._reuse = None if self._reuse else deepcopy(self._draft)
        self._source = self._draft = self._rendered = None
        self.sources.setCurrentRow(-1)
        self.drafts.setCurrentRow(-1)
        self._clear_token()
        self.source_label.setText("未选择目标比较。")
        self.source_label.setToolTip("")
        self._fill_style(self._reuse["style"] if self._reuse else _DEFAULT)
        self.paper.reset("请明确选择另一条已保存、当前合格的比较。" if self._reuse else "已取消纯版式复用。")
        self._notice("复用只带尺寸、字体、线宽、色板和网格。" if self._reuse else "请选择比较或图稿。")
        self._sync()

    def _start(self, kind, action, finish):
        self._job_kind, self._on_finish = kind, finish
        self._job = _Task(action, self)
        self._job.finished.connect(self._finish)
        self._sync()
        self._job.start()

    def _finish(self):
        job, self._job = self._job, None
        kind, self._job_kind = self._job_kind, None
        job.deleteLater()
        if self._closing:
            super().reject()
            return
        try:
            if kind in _WRITE and not job.error and self._stamp()[:3] == self._baseline[:3]:
                self._baseline = self._stamp()
            if not self._context():
                return
            if kind not in _WRITE | {"read"} and not self._selection_current():
                self._rendered = None
                self._clear_token()
                self.paper.reset("所选明确条目已改变。")
                self._notice("请选择具体条目，再更新预览。")
                self._sync()
                return
            if job.error:
                if kind == "read":
                    self.paper.reset("没有打开可确定的来源。")
                if isinstance(job.error, _ERRORS) and kind != "write":
                    self._notice(str(job.error) or "未完成核对，未输出文件。")
                else:
                    self._notice("操作未完成。若已开始写出，请查看所选位置；没有恢复旧文件的操作。")
            else:
                self._on_finish(job.result)
        except _ERRORS:
            if kind == "read":
                self._source = self._draft = None
                self.paper.reset("没有打开可确定的来源。")
                self._notice("所选比较或图稿不匹配，或不能作为纯版式复用目标。")
            else:
                self._notice("未能确认操作结果。若已开始写出，请先核对所选位置，不要立即重试。")
        self._sync()

    def _preview(self):
        if not self.preview_btn.isEnabled() or not self._context():
            return
        scope = self._render_scope()
        render_draft_id = scope[2] if self._draft and self._draft["style"] == scope[3] else None
        self._clear_token()
        self._rendered = None
        self.paper.reset("正在渲染冻结的观测、拟合和残差……")
        self._notice("正在绘制预览，不重新分析。")
        def done(result):
            if (result["entry_id"], result["entry_digest"], result["draft_id"]) != (
                    scope[0], scope[1], render_draft_id):
                raise ValueError()
            self._source["status"] = result["status"]
            self._caption()
            self.paper.show_image(result["png"])
            self._rendered = scope
            self._notice("预览就绪。旧比较导出权限未更改。" if self._current()
                         else "明显历史预览 · 只读，不可出件。")
        painter = self._chart.paint
        self._start("preview", lambda: self.service.render_figure_preview(
            scope[0], scope[3], draft_id=render_draft_id, render_on_ui=painter), done)

    def _save(self):
        if not self.save_btn.isEnabled() or not self._context():
            return
        scope = self._render_scope()
        donor = self._reuse["id"] if self._reuse else None
        self._clear_token()
        self._notice("正在核对并登记一个新图稿版本……")
        def done(result):
            if (result["entry_id"], result["entry_digest"], result["style"]) != (
                    scope[0], scope[1], scope[3]) or result["project_saved"] is not False:
                raise ValueError()
            self.outcome = deepcopy(result)
            self._reuse = self._rendered = None
            self._load_lists(draft_id=result["id"])
            self._draft = self._draft_rows[result["id"]]
            self._caption()
            self.paper.reset("新版本已登记。关闭并保存工程后，可按此图稿 ID 重开。")
            self._notice("新图稿已登记，待保存工程。" + _PERSIST)
        generation = self._baseline[3]
        self._start("save", lambda: self.service.save_figure_draft(
            scope[0], scope[3], reuse_from=donor, expected_generation=generation), done)

    def _preview_svg(self):
        if not self.svg_btn.isEnabled() or not self._context():
            return
        draft = deepcopy(self._draft)
        self._notice("正在重新核对图稿与当时的分析来源……")
        def done(token):
            if (token["draft_id"], token["draft_digest"], *[token[k] for k in _REFS]) != (
                    draft["id"], draft["digest"], *[draft[k] for k in _REFS]):
                raise ValueError()
            self._token = deepcopy(token)
            self.svg_confirm.setChecked(False)
            warns = self._source["entry"]["snapshot"].get("warnings") or []
            warnings = "；".join(map(str, warns)) or "无冻结警告"
            self._notice(f'图稿 …{draft["id"][-10:]} ／ 比较 …{draft["entry_id"][-10:]}。'
                         + f'确认 B−A、警告（{_safe_label(warnings, 116)}）后选择新文件；原记录不改。')
        self._start("prepare", lambda: self.service.prepare_figure_svg(draft["id"]), done)

    def _show_svg_review(self):
        if not self.svg_details.isEnabled() or not self._context():
            return
        token = self._token
        snap = self._source["entry"]["snapshot"]
        warnings = dict.fromkeys([*snap.get("warnings", ()), *snap.get("requires_confirmation", ()),
                                  *self._source["status"].get("warnings", ())])
        dialog = QDialog(self)
        _bounded_dialog(dialog, "核对新出件的具体来源与警告", 800, 520)
        layout = QVBoxLayout(dialog)
        layout.addWidget(_box("fig513_svg_review_text", _lines(
            "方向：A 参照，B 对比（B − A）。图只表达已保存结果。",
            f'轴单位：{snap["x_unit"]}、{snap["y_unit"]}',
            "图稿 ID：" + token["draft_id"], "图稿摘要：" + token["draft_digest"],
            "比较条目 ID：" + token["entry_id"], "比较条目摘要：" + token["entry_digest"],
            "快照 ID：" + token["snapshot_id"], "快照摘要：" + token["snapshot_digest"],
            "警告及确认事项：" + ("；".join(warnings) or "无"),
            "当时确认理由：" + (snap.get("confirmation") or "无需确认"),
        )), 1)
        layout.addWidget(_button("关闭", "fig513_svg_review_close", dialog.reject))
        dialog.exec()

    def _write_svg(self):
        if not self.svg_choose.isEnabled() or not self._context():
            return
        token = deepcopy(self._token)
        self._picker = True
        self._sync()
        try:
            filename, _ = QFileDialog.getSaveFileName(self, "选择尚不存在的本机 SVG",
                "比较图稿.svg", "所有文件 (*)", options=QFileDialog.Option.DontConfirmOverwrite)
        finally:
            self._picker = False
        self._clear_token()
        if self._closing or not self._context() or not self._selection_current():
            return
        if not filename or PureWindowsPath(filename).suffix.lower() != ".svg":
            self._notice("已取消，没有写出或登记。" if not filename else "仅保存 .svg，没有改名或写出。")
            self._sync()
            return
        self._notice("正在复核并写出新 SVG。请等到结果确认……")
        def done(result):
            if result["status"] == "registered":
                receipt = result["receipt"]
                if ((receipt["id"], receipt["draft_id"], receipt["entry_id"])
                        != (token["id"], token["draft_id"], token["entry_id"])
                        or result["project_saved"] is not False):
                    raise ValueError()
                self._notice("SVG 已写出，出件回执已登记。" + _PERSIST)
            elif result["status"] == "exported_unregistered" and result["receipt"] is None:
                self._notice("SVG 已写出，但未登记回执。旧文件未改，保存工程也不会补登这份。")
            else:
                raise ValueError()
            self.outcome = {"status":result["status"], "receipt":deepcopy(result["receipt"])}
        painter = self._chart.paint
        self._start("write", lambda: self.service.write_figure_svg(
            token, filename, render_on_ui=painter), done)

    def _show_exports(self):
        if not self.exports_btn.isEnabled() or not self._context():
            return
        try:
            rows = self.service.figure_exports_for(self._draft["id"])
            if any((r["draft_id"], r["draft_digest"], r["entry_id"]) !=
                   (self._draft["id"], self._draft["digest"], self._draft["entry_id"]) for r in rows):
                raise ValueError()
        except _ERRORS:
            self._notice("无法核对这份图稿的出件回执，不能视作没有。")
            return
        dialog = QDialog(self)
        dialog.setObjectName("fig513_receipt_dialog")
        _bounded_dialog(dialog, "此图稿的 SVG 出件回执 · 只读", 780, 545)
        layout = QVBoxLayout(dialog)
        layout.addWidget(_label("只看写出时登记，不检查现有文件，不恢复导出权限。"))
        text = ["图稿 ID：" + self._draft["id"]]
        if not rows:
            text.append("这份图稿尚无出件回执。")
        for row in reversed(rows):
            text.extend((f'\n回执 ID：{row["id"]}', f'UTC：{row["exported_at"]}',
                         "已随工程保存" if row["project_saved"] else "已登记，待保存工程",
                         f'SVG SHA-256：{row["sha256"]}', f'字节数：{row["size_bytes"]}'))
        layout.addWidget(_box("fig513_receipt_text", "\n".join(text)), 1)
        layout.addWidget(_button("关闭", "fig513_receipt_close", dialog.reject))
        dialog.exec()

    def reject(self):
        if self._job_kind in _WRITE:
            self._notice("已开始登记或写出，请等候结果。")
            return
        self._closing = True
        self._sync()
        if self._job is None:
            super().reject()
        else:
            self._notice("等候只读任务结束后关闭，不会写出文件。")

    def closeEvent(self, event):
        if self._job is not None or self._picker:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)
