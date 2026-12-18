"""Explicit local handoff of one closed analysis recipe; no curves or execution."""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt, Slot
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPlainTextEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)


from .source_copy_view5_11_3 import _Task


_TITLE = {
    "width": "平滑宽度（点）", "degree": "多项式阶数",
    "read_time": "指定读点时刻", "mean_floor": "RSD 均值下限",
    "max_abs_slope": "最大绝对斜率", "max_noise_sd": "噪声 SD 上限",
    "min_duration_s": "最短时长（s）", "limit_unit": "稳定性响应单位",
    "limit_time_unit": "稳定性时间单位",
}
_SMOOTH = {"none": "无", "mean": "滑动均值", "median": "中位数", "savgol": "Savitzky–Golay"}
_BASE = {"none": "无", "initial": "初始基线"}
_FILTER = "分析方法 (*.ecmethod)"


def _name(widget, name):
    widget.setObjectName("m516_" + name)
    return widget


def _label(text="", name=None):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setWordWrap(True)
    return _name(w, name) if name is not None else w


def _button(text, name):
    w = _name(QPushButton(text), name)
    w.setAutoDefault(False)
    return w


def _review(name, empty):
    w = _name(QPlainTextEdit(), name)
    w.setReadOnly(True)
    w.setPlaceholderText(empty)
    w.setMinimumHeight(90)
    return w


def _description(token):
    """Display only the same validated allowlisted fields used by the codec."""
    recipe = token["recipe"]
    fields, cols, opts = (recipe[key] for key in ("fields", "columns", "analysis"))
    ux, uy = fields["x_unit"], fields["y_unit"]
    bound = "[%s, %s]" if opts["closed"] == "both" else "(%s, %s]"
    lines = [
        f"方法：{fields['method']}　·　时间：{ux}　·　响应：{uy}",
        f"时间窗：{bound % (opts['start'], opts['end'])} {ux}"
        + ("（两端包含）" if opts["closed"] == "both" else "（左开右闭）"),
        f"列映射（从 1 起算）：时间 X = 第 {cols['x'] + 1} 列；响应 Y = 第 {cols['y'] + 1} 列",
        f"表头：第 {cols['header_row'] + 1} 行" if "header_row" in cols else "表头：方法未指定",
        f"预处理：{_SMOOTH[opts['smooth']]}；基线：{_BASE[opts['baseline']]}",
    ]
    for key, title in _TITLE.items():
        if key not in opts or opts[key] is None:
            continue
        if opts["smooth"] == "none" and key in ("width", "degree"):
            continue
        suffix = f" {ux}" if key == "read_time" else f" {uy}" if key == "mean_floor" else ""
        lines.append(f"{title}：{opts[key]}{suffix}")
    lines.extend((
        f"方法 SHA-256：{token['recipe_sha256']}",
        "摘要用于核对方法内容，不是签名、来源证明或适用性审核。",
        "在目标工程登记后仍须确认自己的数据、单位及列语义，手动勾选再应用。没有自动计算。",
    ))
    return "\n".join(lines)


class MethodTransferDialog516(QDialog):
    """Transfer only after two explicit distinct actions; UI context is not authority."""

    def __init__(self, host):
        super().__init__(host)
        _name(self, "dialog")
        self.setWindowTitle("方法交接 · 本地文件")
        available = self.screen().availableGeometry()
        self.resize(min(780, available.width() - 24), min(555, available.height() - 45))
        self.setMinimumWidth(475)
        self.service = host.service
        self.outcome = self.last_export = None
        self._source = self._export_token = self._import_token = None
        self._job = self._pending = None
        self._picking = self._leaving = False
        self._seen = self._context()
        root = QVBoxLayout(self)
        root.setSpacing(7)
        root.addWidget(_label("只交接一条方法设置，不带原名称、作者、工程、样品、数据或结果。"
                              "方法本身仍可能是科研资料；只在你明确选择的本地位置操作。"))
        self.tabs = _name(QTabWidget(), "tabs")
        root.addWidget(self.tabs, 1)
        self._make_export()
        self._make_import()
        self.status = _label("", "status")
        root.addWidget(self.status)
        foot = QHBoxLayout()
        foot.addStretch(1)
        self.close_btn = _button("关闭", "close")
        self.close_btn.clicked.connect(self.reject)
        foot.addWidget(self.close_btn)
        root.addLayout(foot)
        self._populate()
        self._sync()
        self.close_btn.setFocus()
        self._watch = QTimer(self)
        self._watch.setInterval(180)
        self._watch.timeout.connect(self._watch_context)
        self._watch.start()

    def _make_export(self):
        w = QWidget(self)
        self.tabs.addTab(w, "导出一条方法")
        layout = QVBoxLayout(w)
        layout.addWidget(_label("工程须已正式保存且没有未保存修改。请明确选择一条方法。"))
        line = QHBoxLayout()
        self.sources = _name(QListWidget(), "sources")
        self.sources.setMinimumHeight(50)
        self.sources.setMaximumHeight(110)
        line.addWidget(self.sources, 1)
        self.prepare = _button("预览所选方法", "prepare_export")
        line.addWidget(self.prepare, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(line)
        self.export_review = _review("export_review", "预览可核对单位、列映射、窗口和预处理。")
        layout.addWidget(self.export_review, 1)
        row = QHBoxLayout()
        self.ack_export = _name(QCheckBox("确认只导出所示方法"), "ack_export")
        row.addWidget(self.ack_export)
        row.addStretch(1)
        self.choose_export = _button("另存新 .ecmethod…", "choose_export")
        row.addWidget(self.choose_export)
        layout.addLayout(row)
        self.sources.currentItemChanged.connect(self._clear_source)
        self.sources.itemClicked.connect(self._select_source)
        self.sources.itemActivated.connect(self._select_source)
        self.prepare.clicked.connect(self._prepare_export)
        self.ack_export.toggled.connect(self._sync)
        self.choose_export.clicked.connect(self._save_export)

    def _make_import(self):
        w = QWidget(self)
        self.tabs.addTab(w, "登记收到的方法")
        layout = QVBoxLayout(w)
        a = QHBoxLayout()
        a.addWidget(_label("目的工程须尚未导入曲线；已有计划或方法可保留。"), 1)
        self.choose_import = _button("选择本地 .ecmethod…", "choose_import")
        a.addWidget(self.choose_import)
        layout.addLayout(a)
        self.import_review = _review("import_review", "选择后只核对方法；不会运行、登记或读取旧工程。")
        layout.addWidget(self.import_review, 1)
        row = QHBoxLayout()
        caption = _label("目的工程内的新方法名：")
        row.addWidget(caption)
        self.import_name = _name(QLineEdit(), "import_name")
        self.import_name.setAccessibleName("目的工程内的新方法名")
        self.import_name.setMaxLength(120)
        self.import_name.setPlaceholderText("请自行命名")
        row.addWidget(self.import_name, 1)
        layout.addLayout(row)
        bottom = QHBoxLayout()
        self.ack_import = _name(QCheckBox("确认只登记此方法，不运行"), "ack_import")
        bottom.addWidget(self.ack_import)
        bottom.addStretch(1)
        self.commit_import = _button("登记到本工程", "commit_import")
        bottom.addWidget(self.commit_import)
        layout.addLayout(bottom)
        self.choose_import.clicked.connect(self._open_import)
        self.import_name.textChanged.connect(self._edit_name)
        self.ack_import.toggled.connect(self._sync)
        self.commit_import.clicked.connect(self._save_import)

    def _context(self):
        s = self.service
        with s._lock:
            return (id(s.project), s.project["id"], s.draft_path.name,
                    s.generation, str(s.path) if s.path is not None else None,
                    s.dirty, not bool(s.project["datasets"]))

    def _populate(self):
        s = self.service
        with s._lock:
            rows = [(name, row["fields"]["method"]) for name, row in s.workflows.items()]
        self.sources.blockSignals(True)
        self.sources.clear()
        for name, method in rows:
            short = " ".join(name.split())[:75]
            item = QListWidgetItem(f"{short}　·　{method}")
            item.setToolTip(name)
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.sources.addItem(item)
        self.sources.setCurrentRow(-1)
        self.sources.blockSignals(False)

    def _say(self, message):
        self.status.setText(message)

    def _watch_context(self):
        if not self._leaving and not self._job and self._context() != self._seen:
            self._expire()

    def _expire(self):
        old = self._seen
        self._seen = self._context()
        if self._seen[:3] != old[:3]:
            self.outcome = self.last_export = None
        self._reset_export()
        self._clear_import()
        self._source = None
        self._populate()
        self._say("工程、保存状态或方法已变化。旧确认未使用，请重新明确选择。")
        self._sync()

    def _ok(self, stamp):
        return not self._leaving and self._context() == stamp

    def _ready(self):
        if self._job is not None or self._picking or self._leaving:
            return False
        if not self._ok(self._seen):
            self._expire()
            return False
        return True

    def _clear_source(self, *_):
        self._source = None
        self._reset_export()
        self._sync()

    def _select_source(self, item):
        if not self._ready() or item is not self.sources.currentItem():
            return
        picked = item.data(Qt.ItemDataRole.UserRole)
        if self._source != picked:
            self._reset_export()
            self._source = picked
            self._say("")
        self._sync()

    def _reset_export(self):
        self._export_token = None
        self.export_review.clear()
        self.ack_export.setChecked(False)

    def _clear_import(self):
        self._import_token = None
        self.import_review.clear()
        self.import_name.clear()
        self.ack_import.setChecked(False)

    def _edit_name(self, *_):
        self.ack_import.setChecked(False)
        self._sync()

    def _sync(self, *_):
        ready = not (self._job or self._picking or self._leaving)
        _, _, _, _, path, dirty, empty = self._seen
        can_export = ready and path and not dirty
        self.sources.setEnabled(bool(can_export))
        self.prepare.setEnabled(bool(can_export and self._source))
        self.ack_export.setEnabled(bool(can_export and self._export_token))
        self.choose_export.setEnabled(bool(self.ack_export.isEnabled() and self.ack_export.isChecked()))
        self.choose_import.setEnabled(bool(ready and empty))
        self.import_name.setEnabled(bool(ready and empty and self._import_token))
        self.ack_import.setEnabled(bool(self.import_name.isEnabled() and self.import_name.text().strip()))
        self.commit_import.setEnabled(bool(self.ack_import.isEnabled() and self.ack_import.isChecked()))
        self.close_btn.setEnabled(ready)
        self.tabs.tabBar().setEnabled(ready)

    def _launch(self, action, ok, fail, *, commit=False):
        if not self._ready():
            return
        self._pending = (self._seen, ok, fail, commit)
        self._job = _Task(action, self)
        self._job.finished.connect(self._finished)
        self._sync()
        self._job.start()

    @Slot()
    def _finished(self):
        stamp, ok, fail, commit = self._pending
        job = self._job
        error, result = job.error, job.result
        job.action = job.error = job.result = None
        job.deleteLater()
        self._job = self._pending = None
        if self._leaving:
            return
        now = self._context()
        # Only this successful exact commit can advance generation by one. Other
        # project/window/format changes may never take this path.
        if commit and not error and now[:3] == stamp[:3] and now[3] == stamp[3] + 1 and now[4:] == (stamp[4], True, stamp[6]):
            self._seen = now
        elif now != stamp:
            self._expire()
            return
        if error:
            fail(error)
        else:
            ok(result)
        self._sync()

    def _prepare_export(self):
        if not self._ready() or not self.prepare.isEnabled():
            return
        source = self._source
        self._reset_export()
        self._say("正在核对正式保存的来源方法…")

        def ready(token):
            self._export_token = token
            self.export_review.setPlainText(_description(token))
            self._say("已预览；未创建文件。")

        self._launch(lambda: self.service.preview_method_export(source), ready,
                     lambda error: self._fail("export_preview", error))

    def _pick(self, *, exporting, stamp):
        self._picking = True
        self._sync()
        try:
            if exporting:
                path, _ = QFileDialog.getSaveFileName(
                    self, "另存新分析方法", "analysis-method.ecmethod", _FILTER,
                    options=QFileDialog.Option.DontConfirmOverwrite,
                )
            else:
                path, _ = QFileDialog.getOpenFileName(self, "选择一份本地分析方法", "", _FILTER)
        finally:
            self._picking = False
            self._sync()
        if not self._ok(stamp):
            if not self._leaving:
                self._expire()
            return ""
        return path

    def _save_export(self):
        if not self._ready() or not self.choose_export.isEnabled():
            return
        stamp, token = self._seen, self._export_token
        self.ack_export.setChecked(False)
        path = self._pick(exporting=True, stamp=stamp)
        if not self._ok(stamp):
            return
        if not path:
            self._say("已取消选址；未创建文件。")
            return
        self._say("正在写入新的方法文件…")

        def sent(result):
            self.last_export = result
            self._reset_export()
            self._say(f"已另存方法文件 · {result['size_bytes']} 字节。源工程和方法未修改。")

        self._launch(lambda: self.service.write_method_export(token, path), sent,
                     lambda error: self._fail("export_write", error))

    def _open_import(self):
        if not self._ready() or not self.choose_import.isEnabled():
            return
        stamp = self._seen
        self._clear_import()
        path = self._pick(exporting=False, stamp=stamp)
        if not self._ok(stamp):
            return
        if not path:
            self._say("已取消选择；未读取新文件、未登记方法。")
            return
        self._say("正在严格核对这一份方法文件…")

        def ready(token):
            self._import_token = token
            self.import_review.setPlainText(_description(token))
            self._say("已核对文件结构和摘要。请自行命名，明确确认后才登记。")

        self._launch(lambda: self.service.preview_method_import(path), ready,
                     lambda error: self._fail("import_preview", error))

    def _save_import(self):
        if not self._ready() or not self.commit_import.isEnabled():
            return
        token, name = self._import_token, self.import_name.text()
        self.ack_import.setChecked(False)
        self._say("正在把方法登记到这个工程…")

        def received(result):
            self.outcome = result
            self._clear_import()
            self._source = None
            self._reset_export()
            self._populate()
            self._say("已登记一条方法，尚未保存工程。关闭后 Ctrl+S 正式保存；没有导入曲线或运行分析。")

        self._launch(lambda: self.service.commit_method_import(token, name), received,
                     lambda error: self._fail("import_commit", error), commit=True)

    def _fail(self, stage, error):
        # Never display file names, paths, JSON literals, tracebacks or OS errors
        # from the chosen file. Map only known classes/reasons to our own text.
        detail = str(error) if isinstance(error, ValueError) else ""
        if stage == "export_preview":
            message = ("无法核对正式源工程；请重新打开并核对，再预览这条方法。"
                       if "正式源工程" in detail else
                       "未能预览：请确认工程已正式保存，所选是受支持、列映射明确的 i‑t 或 OCP 方法。")
        elif stage == "export_write":
            if isinstance(error, FileExistsError) or detail.startswith("方法卡目标已存在"):
                message = "目标已存在，未覆盖。请重新确认并选一个新位置。"
            elif "正式源工程" in detail:
                self._reset_export()
                message = "无法核对正式源工程，未写文件；请重新打开并核对。"
            else:
                message = "未完成方法出件；请确认目标是可写的新本地 .ecmethod 文件。"
        elif stage == "import_preview":
            if "摘要" in detail:
                message = "方法内容与摘要不一致或缺少摘要，未登记。请重新选择可核对的原方法文件。"
            elif "重复 JSON" in detail or "NaN" in detail or "UTF-8" in detail:
                message = "方法文件格式不受支持，未登记。请重新导出一份合格的 .ecmethod。"
            else:
                message = "未读取为可登记的方法：只支持结构、单位与摘要均合格的本地 .ecmethod 普通文件。"
        elif "同名" in detail or "名称" in detail:
            message = "方法名不符合要求或已使用，未覆盖。请另取一个名称并重新确认。"
        elif "相同" in detail or "重复" in detail or "复用" in detail:
            message = "本工程已有相同方法；无需重复登记，可从工程方法库选择已有方法。"
        else:
            message = "没有登记。请重新选择文件，核对目的工程尚未导入曲线，并再次明确确认。"
            self._clear_import()
        self._say(message)

    def done(self, result):
        if self._job:
            self._say("正在处理所选方法；请等操作结束后关闭。")
            return
        self._leaving = True
        self._watch.stop()
        super().done(result)
