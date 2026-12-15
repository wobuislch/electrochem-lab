"""Native analysis workbench. No science or project mutation lives in a widget."""
from __future__ import annotations

import csv
from collections import Counter
from io import StringIO
import math
import re
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QSplitter, QTableView, QTableWidget, QTableWidgetItem,
    QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..desktop import analysis, units, workflow
from ..science.signal import SAVGOL_MAX_DEGREE
from .selection_scope import describe
from .calibration_report import CONDITION_WARNING
from .interactive_chart import InteractiveChart, Trace, COLORS, number, unit_text

CHECK = Qt.CheckState.Checked
CLEAR = Qt.CheckState.Unchecked
ROLE = Qt.ItemDataRole.UserRole


def _initial_selection(project):
    """Share the exact first-view selection with the optional worker preview."""
    params = project['settings']
    last_fit = params.get('fit') or {}
    last = [r['dataset_id'] for r in project['results']
            if r.get('run_id') == params.get('active_run') and 'dataset_id' in r]
    return set(last_fit.get('dataset_ids') or last or (d['id'] for d in project['datasets']))


def prepare_display_traces(project, ids=None):
    """Worker-only display copies; no Qt object or scientific data is mutated.

    The GUI still checks identity of BOTH raw arrays before using a cached
    trace. A display optimization must not turn a completed file operation
    into a false import/open failure.
    """
    try:
        selected = _initial_selection(project) if ids is None else set(ids)
        shown = [d for d in project['datasets'] if d['id'] in selected]
        if sum(len(d['x']) for d in shown) < 100_000:
            return {}
        return {d['id']: (d['x'], d['y'], Trace(d)) for d in shown}
    except (ArithmeticError, KeyError, MemoryError, TypeError, ValueError):
        return {}  # fall back to the chart's usual display path


def label(text, role='muted', wrap=False):
    item = QLabel()
    item.setProperty('role', role)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setWordWrap(wrap)
    item.setText(text)
    return item


def button(name, text, callback, role=''):
    item = QPushButton(text)
    item.setObjectName(name)
    item.setProperty('role', role)
    item.clicked.connect(lambda checked=False: callback())
    return item


def entry(name, placeholder=''):
    item = QLineEdit()
    item.setObjectName(name)
    item.setPlaceholderText(placeholder)
    item.setMinimumWidth(35)
    item.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    return item


def combo(name, options=()):
    item = QComboBox()
    item.setObjectName(name)
    item.setMinimumWidth(50)
    item.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    for text, key in options:
        item.addItem(text, key)
    return item


def panel():
    w = QFrame()
    w.setObjectName('panel')
    box = QVBoxLayout(w)
    box.setContentsMargins(10, 10, 10, 10)
    box.setSpacing(7)
    return w, box


def row(*widgets):
    box = QHBoxLayout()
    box.setSpacing(5)
    for w in widgets:
        if w is None:
            box.addStretch(1)
        else:
            box.addWidget(w)
    return box


COPY_ROLE = Qt.ItemDataRole.UserRole + 9
COPY_LIMIT = 20000


def _safe_clip(value):
    # Values carry their original type: preserve negative numeric observations;
    # only strings can be spreadsheet formulas.
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + value
    return value


class _CopyCells:
    def copy_cells(self):
        selection = self.selectionModel().selection()
        if not selection:
            return
        if sum(r.width()*r.height() for r in selection) > COPY_LIMIT:
            self.clipboard_note.emit(f'复制上限 {COPY_LIMIT:,} 个单元格；请用文件导出。')
            return
        picked = {(idx.row(), idx.column()): idx for idx in self.selectionModel().selectedIndexes()}
        rows, columns = sorted({r for r,c in picked}), sorted({c for r,c in picked})
        if len(rows)*len(columns) > COPY_LIMIT:
            self.clipboard_note.emit('选区过大，请选择连续区间或使用文件导出。')
            return
        buf = StringIO(newline='')
        writer = csv.writer(buf, dialect='excel-tab')
        writer.writerow(_safe_clip(str(self.model().headerData(c, Qt.Orientation.Horizontal) or '')) for c in columns)
        for r in rows:
            writer.writerow(_safe_clip(picked[(r,c)].data(COPY_ROLE)) if (r,c) in picked else '' for c in columns)
        QApplication.clipboard().setText(buf.getvalue())
        self.clipboard_note.emit('已按列名及原数值复制选区。')

    def keyPressEvent(self,event):
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy_cells()
            event.accept()
        else:
            super().keyPressEvent(event)


class CopyTable(_CopyCells, QTableWidget):
    clipboard_note=Signal(str)


class CopyRawTable(_CopyCells, QTableView):
    clipboard_note=Signal(str)


def table(name, columns):
    w = CopyTable(0, len(columns))
    w.setObjectName(name)
    w.setHorizontalHeaderLabels(columns)
    w.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    w.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
    w.setToolTip('Ctrl+C 复制选区及列名；表内显示可四舍五入，复制保留原数值。')
    w.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    w.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    w.setAlternatingRowColors(True)
    w.verticalHeader().hide()
    w.verticalHeader().setDefaultSectionSize(27)
    w.horizontalHeader().setStretchLastSection(False)
    w.horizontalHeader().setResizeContentsPrecision(-1)
    return w


def display_equation(text):
    return re.sub(r'(?<![A-Za-z])u[AMV](?![A-Za-z])',lambda m: unit_text(m.group()),text)


def _cap_curve_name(w,compact):
    w.setProperty('curveNameCap',144 if compact else 240)
    w.resizeColumnToContents(0)
    w.setColumnWidth(0,min(w.property('curveNameCap'),w.columnWidth(0)+12))


def populate(w, rows):
    w.setUpdatesEnabled(False)
    try:
        w.setRowCount(0)
        w.setRowCount(len(rows))
        for i, values in enumerate(rows):
            for j, v in enumerate(values):
                text = '—' if v is None else number(v, 10) if isinstance(v, float) else str(v)
                item = QTableWidgetItem(text)
                item.setData(COPY_ROLE, v)
                item.setToolTip('—' if v is None else str(v))
                if isinstance(v, (int, float)):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                w.setItem(i, j, item)
        w.resizeColumnsToContents()
        for j in range(w.columnCount()):
            # Keep precision-dependent numeric widths independent of curve names.
            cap=w.property('curveNameCap') if j==0 else None
            natural=w.columnWidth(j)+12
            w.setColumnWidth(j,min(cap,natural) if cap is not None else natural)
    finally:
        w.setUpdatesEnabled(True)


class RawTable(QAbstractTableModel):
    """One linked, unprocessed dataset at a time. No per-sample GUI objects."""
    source = None

    def show_source(self, data):
        self.beginResetModel()
        self.source = data
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() or not self.source else len(self.source['x'])

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 2

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if self.source and index.isValid():
            raw = self.source[('x', 'y')[index.column()]][index.row()]
            if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
                return '—' if raw is None else str(raw)
            if role == COPY_ROLE:
                return raw

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Vertical:
            return str(section + 1) if role == Qt.ItemDataRole.DisplayRole else None
        key = ('x', 'y')[section]
        src = self.source or {}
        if role == Qt.ItemDataRole.ToolTipRole:
            return '文件列：' + str(src.get(key + '_label') or '未注明') + '；表中为映射后的数值。'
        if role == Qt.ItemDataRole.DisplayRole:
            return key.upper() + ' / ' + unit_text(src.get(key + '_unit') or '未注明')


class AnalysisPage(QWidget):
    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self._project = None
        self._loading = True
        self._task_busy = False
        self._items = {}
        self._data = {}
        self._rows = []
        self._fit = None
        self._extras = {}
        self._limit_unit = 'uA'
        self._sizes = {}
        self._compact = None
        self._wide_sides = [220,264]
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.vertical = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setObjectName('analysisSplit')
        self.vertical.setObjectName('resultSplit')
        self.setMinimumSize(455,250)
        self.splitter.setMinimumSize(455,250)
        self.splitter.addWidget(self._tree_panel())
        self.vertical.addWidget(self._canvas_panel())
        self.vertical.addWidget(self._results_panel())
        self.splitter.addWidget(self.vertical)
        self.splitter.addWidget(self._parameters_panel())
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setCollapsible(1, False)
        self.vertical.setStretchFactor(0, 1)
        self.vertical.setCollapsible(0, False)
        self.vertical.setMinimumSize(240,243)
        self.splitter.setSizes([220, 690, 264])
        self.vertical.setSizes([420, 213])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.splitter)
        self.chart.intervalChanged.connect(self._dragged)
        self.chart.feedback.connect(lambda message: self.shell.status(message))
        self._loading = False

    def resizeEvent(self,event):
        super().resizeEvent(event)
        # Below this size one side panel at a time keeps the chart usable and
        # avoids forcing the containing window wider than a high-DPI monitor.
        compact=self.width()<820
        short=self.height()<350
        if self._compact == compact and getattr(self,'_short', None)==short:
            return
        compact_changed=self._compact!=compact
        self._short=short
        self._compact_results(short)
        if short:
            self.vertical.setSizes([max(171,int((self.height()-5)*.60)),
                                    max(87,int((self.height()-5)*.40))])
        if not compact_changed:
            return
        sizes=self.splitter.sizes()
        if compact:
            if self._compact is False and sizes[0] and sizes[2]:
                self._wide_sides=[sizes[0],sizes[2]]
            self.splitter.setSizes([0,max(260,self.width()-212),208])
        elif self._compact is True:
            a,b=self._wide_sides
            self.splitter.setSizes([a,max(360,self.width()-a-b-10),b])
        self._compact=compact
        for i,(short,long) in enumerate((('统计','统计结果'),('原始','原始数据'),
                                        ('标曲','标曲与残差'),('历史','历史'))):
            self.tabs.setTabText(i,short if compact else long)
        self.tree_explanation.setVisible(not compact)
        for result in (self.stats,self.fit_table):
            _cap_curve_name(result,compact)
        self._tab_changed()

    def _compact_results(self, short):
        # Keep an actual data row under the equation even at 200% DPI.
        self.tabs.setStyleSheet(
            'QTabBar::tab {padding:3px 8px;} QHeaderView::section {padding:2px 6px;}'
            if short else '')
        for widget in (self.stats,self.fit_table,self.history,self.raw):
            widget.verticalHeader().setDefaultSectionSize(21 if short else 27)
        self.fit_layout.setSpacing(2 if short else 7)
        self.fit_layout.setContentsMargins(4,2 if short else 5,4,0)

    @property
    def service(self):
        return self.shell.service

    def _tree_panel(self):
        pane, box = panel()
        pane.setMinimumWidth(136)
        box.setContentsMargins(7,7,7,7)
        box.addWidget(label('数据资源', 'section'))
        view=button('showSelection', '仅显所选', self._show_selection)
        view.setToolTip('只显示参与计算的曲线，不改变参与计算的选择。')
        box.addLayout(row(button('selectAllCurves', '全选', lambda: self._toggle_all(True)),
                          button('clearCurves', '清空', lambda: self._toggle_all(False))))
        box.addWidget(view)
        self.tree = QTreeWidget()
        self.tree.setObjectName('treeCurves')
        self.tree.setHeaderLabels(['参与计算', '可见'])
        self.tree.setIndentation(13)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.setColumnWidth(1, 48)
        self.tree.itemChanged.connect(self._check_changed)
        self.tree.currentItemChanged.connect(self._inspect)
        box.addWidget(self.tree, 1)
        self.count = label('', wrap=True)
        self.count.setObjectName('selectionSummary')
        box.addWidget(self.count)
        self.tree_explanation=label('隐藏不取消计算。点名称可查原始数据。', wrap=True)
        box.addWidget(self.tree_explanation)
        return pane

    def eventFilter(self, watched, event):
        if watched is getattr(self,'_chart_pane',None) and event.type()==QEvent.Type.Resize:
            self._fit_hint(watched,event.size().width(),event.size().height())
        return super().eventFilter(watched,event)

    def _fit_hint(self,pane,width,height):
        layout=pane.layout()
        margin=layout.contentsMargins()
        hint_h=max(self.hint.sizeHint().height(),
                   self.hint.heightForWidth(max(1,width-margin.left()-margin.right())))
        required=(margin.top()+margin.bottom()+layout.itemAt(0).sizeHint().height()
                  + self.chart.minimumHeight()+hint_h+2*layout.spacing()+4)
        # A splitter may compress just the chart even when the page is tall.
        # Reserve the full chart minimum for axis labels, not the action hint.
        self.hint.setVisible(height>=required)

    def _canvas_panel(self):
        pane, box = panel()
        self._chart_pane=pane
        pane.setMinimumSize(240,171)
        box.setContentsMargins(5, 5, 5, 5)
        box.setSpacing(4)
        self.caption = label('原始曲线', 'section')
        self.reset = button('resetZoom', '全图', lambda: self.chart.reset_zoom())
        self.reset.setToolTip('滚轮缩放（局部自动纵轴）· 右键拖动平移 · 双击复位\n键盘：+ / − 缩放、← / → 平移、Home 全图、Esc 取消拖动')
        self.panel_buttons = [
            button('toggleTree', '资源', lambda: self._toggle(self.splitter, 0)),
            button('toggleResults', '结果', lambda: self._toggle(self.vertical, 1)),
            button('toggleParams', '参数', lambda: self._toggle(self.splitter, 2))]
        box.addLayout(row(self.caption, None, self.reset, *self.panel_buttons))
        self.chart = InteractiveChart()
        box.addWidget(self.chart, 1)
        self.hint = label('拖动选窗，Shift 新建，滚轮缩放，右键平移。', wrap=True)
        box.addWidget(self.hint)
        pane.installEventFilter(self)
        return pane

    def _results_panel(self):
        self.tabs = QTabWidget()
        self.tabs.setObjectName('resultTabs')
        self.tabs.setMinimumSize(225,82)
        self.stats = table('statsTable', ['曲线', '均值', 'SD', '单位', '稳定性¹', '点数', '起点', '终点',
                                          'X 单位', '斜率', '斜率单位', '噪声 SD', '类型', '提示'])
        _cap_curve_name(self.stats,False)
        self.stats.horizontalHeaderItem(4).setToolTip('稳定性始终基于输入数据，不使用平滑值。')
        self.tabs.addTab(self.stats, '统计结果')
        raw_pane, layout = panel()
        layout.setContentsMargins(5, 4, 5, 0)
        self.raw_source = combo('rawSource')
        self.raw_source.currentIndexChanged.connect(self._raw_changed)
        self.raw = CopyRawTable()
        self.raw.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.raw.setToolTip('Ctrl+C 复制选区及映射单位；文件内容未改。')
        self.raw.setObjectName('rawTable')
        self.raw_model = RawTable(self.raw)
        self.raw.setModel(self.raw_model)
        self.raw.horizontalHeader().setDefaultSectionSize(215)
        self.raw.verticalHeader().setDefaultSectionSize(24)
        self.raw.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        layout.addLayout(row(label('未平滑 · 已映射'), self.raw_source))
        layout.addWidget(self.raw)
        self.tabs.addTab(raw_pane, '原始数据')
        fit_pane, layout = panel()
        self.fit_layout=layout
        layout.setContentsMargins(5, 5, 5, 0)
        self.equation = label('', 'muted', True)
        self.equation.setObjectName('fitEquation')
        self.equation.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                             Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.fit_table = table('fitTable', ['曲线', '浓度', '单位', '实测均值', '拟合值', '残差', '响应单位'])
        _cap_curve_name(self.fit_table,False)
        layout.addWidget(self.equation)
        layout.addWidget(self.fit_table, 1)
        self.tabs.addTab(fit_pane, '标曲与残差')
        # Keep the equation and first result row available even on short screens.
        self.fit_notes = button('fitWarnings', '', self._show_fit_notes)
        self.fit_notes.setStyleSheet('QPushButton {color:#834b0f; padding:1px 5px; min-height:16px;}')
        self.tabs.setCornerWidget(self.fit_notes)
        self.fit_notes.hide()
        self.history = table('historyTable', ['存档时间 UTC', '操作（历史）', '引用 / 摘要'])
        self.tabs.addTab(self.history, '历史')
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideNone)
        self.tabs.currentChanged.connect(self._tab_changed)
        for w in (self.stats,self.raw,self.fit_table,self.history):
            w.clipboard_note.connect(self.shell.status)
        return self.tabs

    def _parameters_panel(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(200)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        pane, box = panel()
        scroll.setWidget(pane)
        self.scope_note = label('', wrap=True)
        self.scope_note.setObjectName('analysisScope')
        self.scope_note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        box.addWidget(self.scope_note)
        self.range_title = label('分析区间', 'section')
        self.start = entry('rangeStart', '起点')
        self.end = entry('rangeEnd', '终点')
        self.closed = combo('intervalClosure', [('含两端', 'both'), ('左开右闭', 'right')])
        self.closed.setMinimumWidth(98)
        self.closed.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        self.closed.setToolTip('含两端 [a,b] 不可越界。左开右闭 (a,b] 另允许等间隔采样从 a 后一个采样周期开始；不补点。')
        self.snap = QCheckBox('吸附')
        self.snap.setObjectName('snapToPoints')
        self.snap.setChecked(True)
        self.snap.setMinimumWidth(52)
        self.chart.snap = True
        self.snap.toggled.connect(lambda enabled: setattr(self.chart, 'snap', enabled))
        box.addLayout(row(self.range_title, None, button('fullRange', '公共区间', self._common_range)))
        box.addLayout(row(self.start, label('至'), self.end))
        box.addLayout(row(self.closed, self.snap))
        self.smooth = combo('smoothingMethod', [('原始值', 'none'), ('移动平均', 'mean'), ('中位数', 'median'),
                                                ('Savitzky–Golay', 'savgol')])
        self.width_box = QSpinBox()
        self.width_box.setObjectName('smoothWidth')
        self.width_box.setRange(3, 1001)
        self.width_box.setSingleStep(2)
        self.width_box.setValue(11)
        self.width_box.setPrefix('窗 ')
        self.width_box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.degree = QSpinBox()
        self.degree.setObjectName('polyDegree')
        self.degree.setRange(0, SAVGOL_MAX_DEGREE)
        self.degree.setToolTip(f'Savitzky–Golay：0–{SAVGOL_MAX_DEGREE} 阶，且必须小于窗宽。')
        self.width_box.setToolTip('奇数窗宽，3–1001 点，且不超过选窗内实际点数。')
        self.degree.setValue(2)
        self.degree.setPrefix('阶 ')
        self.degree.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.smooth.setMinimumWidth(89)
        self.smooth.setToolTip('处理值用于描述统计，稳定性始终使用未平滑的输入值。')
        box.addLayout(row(label('处理'), self.smooth, self.width_box, self.degree))
        self.limit_unit = combo('limitUnit', [(v, v) for v in ('uA','mA','nA','pA','A','mV','V','uV','nV','pV')])
        self.limit_unit.setMinimumWidth(69)
        self.limit_unit.currentTextChanged.connect(self._unit_change)
        box.addSpacing(3)
        box.addLayout(row(label('输入稳定性', 'section'), self.limit_unit))
        self.limits = [entry('driftLimit', '可选'), entry('noiseLimit', '可选'), entry('minDuration', '可选')]
        grid = QGridLayout()
        self.limit_labels = [label('') for _ in self.limits]
        for i, (caption, field) in enumerate(zip(self.limit_labels, self.limits)):
            grid.addWidget(caption, i, 0)
            grid.addWidget(field, i, 1)
        grid.setColumnStretch(1, 1)
        box.addLayout(grid)
        self._units_label()
        self.submit = button('runAnalysis', '计算区间统计', self.run_analysis, 'primary')
        box.addWidget(self.submit)
        self.validity = label('等待数据', wrap=True)
        self.validity.setObjectName('analysisValidity')
        box.addWidget(self.validity)
        self.model = combo('fitModel', [('线性', 'linear'), ('对数', 'log10')])
        self.model.setToolTip('描述性 OLS；对数模型为响应对 log₁₀(浓度/单位)。')
        self.fit_button = button('runFit', '拟合标曲', self.run_fit)
        box.addLayout(row(self.model, self.fit_button))
        box.addSpacing(4)
        box.addWidget(label('按勾选导出 · CSV / XLSX', 'section'))
        self.csv = button('exportResults', '导出统计表', self.export_table)
        self.csv.setToolTip('导出所选曲线，保存时可选择 CSV 或 XLSX。')
        self.residuals_export = button('exportResiduals', '导出拟合残差表',
                                      lambda: self._export('residuals', False))
        self.residuals_export.setToolTip('逐条导出实测值、拟合值与残差（实测 − 拟合），保留单位、来源与拟合限制。')
        self.residuals_export.hide()
        self.image = button('exportFigure', '曲线图', self.export_figure)
        box.addLayout(row(self.csv, self.image))
        box.addWidget(self.residuals_export)
        box.addSpacing(4)
        box.addWidget(label('分析工作流', 'section'))
        self.workflow_name = entry('workflowName', '方法名')
        self.workflow_save = button('saveWorkflow', '保存', self.save_workflow)
        self.workflow_list = combo('workflowList')
        self.workflow_list.currentIndexChanged.connect(self._recipe_status)
        self.workflow_apply = button('applyWorkflow', '应用', self.apply_workflow)
        box.addLayout(row(self.workflow_name, self.workflow_save))
        box.addLayout(row(self.workflow_list, self.workflow_apply))
        box.addWidget(label('仅复用方法，不复制样品或批次身份。', wrap=True))
        box.addStretch(1)
        for field in [self.start, self.end, *self.limits]:
            field.textChanged.connect(self._edited)
        for field in [self.closed, self.smooth, self.model]:
            field.currentIndexChanged.connect(self._edited)
        for field in [self.width_box, self.degree]:
            field.valueChanged.connect(self._edited)
        return scroll

    def set_task_busy(self,busy):
        """Freeze scientific inputs, but keep chart painting and navigation interactive."""
        if self._task_busy==bool(busy):
            return
        self._task_busy=bool(busy)
        for w in (self.splitter.widget(0),self.splitter.widget(2),self.tabs,*self.panel_buttons):
            w.setEnabled(not busy)
        for splitter in (self.splitter,self.vertical):
            for i in range(1,splitter.count()):
                splitter.handle(i).setEnabled(not busy)
        self.chart.set_window_editable(not busy)

    def _toggle(self, splitter, index, force_open=False):
        sizes = splitter.sizes()
        key = (splitter.objectName(), index)
        if sizes[index]:
            if force_open:
                return
            self._sizes[key] = sizes[index]
            sizes[index] = 0
        else:
            sizes[index] = self._sizes.get(key, 225)
            if splitter is self.splitter and self._compact and index in (0,2):
                opposite=2-index
                if sizes[opposite]:
                    self._sizes[(splitter.objectName(),opposite)] = sizes[opposite]
                    sizes[opposite]=0
                wanted=max(150,min(215,sizes[index]))
                sizes[index]=wanted
                sizes[1]=max(245,self.width()-wanted-10)
        splitter.setSizes(sizes)

    def _tab(self, index):
        self._toggle(self.vertical, 1, True)
        self.tabs.setCurrentIndex(index)

    def selected_ids(self):
        return [key for key, item in self._items.items() if item.checkState(0) == CHECK]

    def visible_ids(self):
        return [key for key, item in self._items.items() if item.checkState(1) == CHECK]

    def refresh(self, ids=None):
        """Rebind on project changes, keeping live visibility distinct from computation."""
        s = self.service
        changed = self._project is not s.project
        self._project = s.project
        previous = set(self._items)
        self._data = {d['id']: d for d in s.datasets}
        if ids is not None:
            selected = visible = set(ids)
        elif changed or not previous:
            selected = visible = _initial_selection(s.project)
        else:
            added = set(self._data) - previous
            selected = set(self.selected_ids()) | added
            visible = set(self.visible_ids()) | added
        self._loading = True
        try:
            if changed:
                self._load_params(s.params)
                model = (s.project['settings'].get('fit') or {}).get('model', 'linear')
                self.model.setCurrentIndex(max(0, self.model.findData(model)))
                self.workflow_name.clear()
                self.tabs.setCurrentIndex(0)
            old_raw = self.raw_source.currentData()
            self._items.clear()
            self.tree.clear()
            self.raw_source.clear()
            experiments = {e['id']: e['name'] for e in s.experiments}
            duplicates=Counter(d['name'].casefold() for d in self._data.values())
            branches = {}
            for i, (key, d) in enumerate(self._data.items()):
                meta = s.metadata(key)
                experiment = d.get('experiment_id')
                batch = str(meta.get('batch_id') or meta.get('batch') or '批次未填')
                group = (experiment, batch)
                if group not in branches:
                    text = f'{experiments.get(experiment,"未关联")} · {batch}'
                    branch = branches[group] = QTreeWidgetItem(self.tree, [text, ''])
                    branch.setToolTip(0, text)
                    branch.setExpanded(True)
                    for col in (0, 1):
                        branch.setCheckState(col, CLEAR)
                item = QTreeWidgetItem(branches[group], [d['name'], ''])
                item.setData(0, ROLE, key)
                pix = QPixmap(10, 10)
                pix.fill(QColor(COLORS[i % len(COLORS)]))
                item.setIcon(0, QIcon(pix))
                item.setToolTip(0, '\n'.join((d['name'], '样品：' + str(meta.get('sample_id') or '未登记'),
                    '电极：' + str(meta.get('electrode_id') or '未登记'),
                    '浓度：' + str(meta.get('concentration', '未登记')) + ' ' + str(meta.get('concentration_unit') or ''),
                    f"{len(d['x']):,} 点 · {unit_text(d.get('x_unit'))} / {unit_text(d.get('y_unit'))}")))
                item.setToolTip(1, '仅影响叠图和吸附，不改变统计选择。')
                item.setCheckState(0, CHECK if key in selected else CLEAR)
                item.setCheckState(1, CHECK if key in visible else CLEAR)
                self._items[key] = item
                lookup = f"{key[:6]} · {batch} · {d['name']}" if duplicates[d['name'].casefold()]>1 else d['name']
                self.raw_source.addItem(lookup, key)
                self.raw_source.setItemData(self.raw_source.count()-1,item.toolTip(0)+'\n记录：'+key,Qt.ItemDataRole.ToolTipRole)
            if old_raw in self._data and (ids is None or old_raw in selected):
                self.raw_source.setCurrentIndex(self.raw_source.findData(old_raw))
            elif self.selected_ids():
                self.raw_source.setCurrentIndex(self.raw_source.findData(self.selected_ids()[0]))
            self._workflows()
            self._history()
            if not any(field.text() for field in self.limits):
                self._default_unit()
            if not s.params and not any(w.text() for w in (self.start, self.end)):
                self._common_range()
        finally:
            self._loading = False
        self._raw_changed()
        self._selection_changed()

    def _default_unit(self):
        axis = {units.normalize(self._data[key].get('y_unit')) for key in self.selected_ids()}
        if len(axis) == 1:
            self.limit_unit.setCurrentText(next(iter(axis)))
        self._limit_unit = self.limit_unit.currentText()
        self._units_label()

    def _inspect(self, item, *args):
        if self._loading or item is None:
            return
        key = item.data(0, ROLE)
        if key is not None:
            self.raw_source.setCurrentIndex(self.raw_source.findData(key))

    def _raw_changed(self, *args):
        if not self._loading:
            self.raw_model.show_source(self._data.get(self.raw_source.currentData()))
            self.raw_source.setToolTip(self.raw_source.currentData(Qt.ItemDataRole.ToolTipRole) or '')

    def _toggle_all(self, enabled):
        self._loading = True
        for item in self._items.values():
            item.setCheckState(0, CHECK if enabled else CLEAR)
        self._loading = False
        self._selection_changed()

    def _show_selection(self):
        self._loading = True
        for item in self._items.values():
            item.setCheckState(1, item.checkState(0))
        self._loading = False
        self._selection_changed()

    def _check_changed(self, item, col):
        if self._loading:
            return
        if item.childCount():
            self._loading = True
            for i in range(item.childCount()):
                item.child(i).setCheckState(col, item.checkState(col))
            self._loading = False
        self._selection_changed()

    def _selection_changed(self):
        self._loading = True
        try:
            for i in range(self.tree.topLevelItemCount()):
                parent = self.tree.topLevelItem(i)
                for col in (0, 1):
                    states = {parent.child(j).checkState(col) for j in range(parent.childCount())}
                    parent.setCheckState(col, states.pop() if len(states) == 1 else Qt.CheckState.PartiallyChecked)
            selected, visible = set(self.selected_ids()), set(self.visible_ids())
            n = sum(len(self._data[k]['x']) for k in selected)
            self.count.setText(f'计算 {len(selected)} 条 · 可见 {len(visible)} 条\n共 {n:,} 点 · 隐藏仍计算 {len(selected-visible)} 条')
            xu = {units.normalize(self._data[k].get('x_unit')) for k in selected}
            suffix = unit_text(next(iter(xu))) if len(xu) == 1 else '多单位' if xu else ''
            self.range_title.setText('选窗' + (' / ' + suffix if suffix else ''))
            if not any(field.text() for field in self.limits):
                self._default_unit()
        finally:
            self._loading = False
        self.refresh_scope()
        self._draw()
        self._sync()

    def refresh_scope(self):
        group = getattr(getattr(self.shell, 'data', None), 'group', None)
        scope = describe(self.service, self.selected_ids(), group)
        scope.display(self.scope_note, compact=True)
        self.submit.setToolTip(scope.details)

    def _draw(self):
        self.chart.set_data(list(self._data.values()), self.selected_ids(), self.visible_ids(), *self._visual_window())
        ref=self.chart.reference
        name=next((d['name'] for d,t,_,_ in self.chart.lines if t is ref),'无')
        self.snap.setToolTip('当前吸附基准（第一条同时可见且参与计算的曲线）：'+name)

    def _units_label(self):
        u = unit_text(self._limit_unit)
        for caption, text in zip(self.limit_labels, (f'|斜率| ≤ {u}/s', f'噪声 ≤ {u}', '时长 ≥ s')):
            caption.setText(text)

    def _unit_change(self, value):
        if self._loading:
            return
        self._loading = True
        try:
            mapped = [units.convert(v.text(), self._limit_unit, value) if v.text().strip() else None
                      for v in self.limits[:2]]
            for field, result in zip(self.limits, mapped):
                if result is not None:
                    field.setText(repr(result))
            self._limit_unit = value
            self._units_label()
        except ValueError as exc:
            self.limit_unit.setCurrentText(self._limit_unit)
            self.shell.status(str(exc) + '；请先清空判据。', True)
        finally:
            self._loading = False
        self._sync()

    @staticmethod
    def _value(field):
        text = field.text().strip()
        if not text:
            return None
        try:
            val = float(text)
            if math.isfinite(val):
                return val
        except ValueError:
            pass
        raise ValueError('请在区间及判据中填写有限数字。')

    def _visual_window(self):
        try:
            return self._value(self.start), self._value(self.end)
        except ValueError:
            return None, None

    def parameters(self):
        result = dict(self._extras, closed=self.closed.currentData(), smooth=self.smooth.currentData())
        if result['smooth'] != 'none':
            result['width'] = self.width_box.value()
            if result['width'] % 2 == 0:
                raise ValueError('平滑窗宽必须是奇数。')
            if result['smooth'] == 'savgol':
                result['degree'] = self.degree.value()
                if result['degree'] >= result['width']:
                    raise ValueError('Savitzky–Golay 阶数须小于平滑窗宽。')
        a, b = self._value(self.start), self._value(self.end)
        if a is not None and b is not None and a >= b:
            raise ValueError('区间终点必须大于起点。')
        if a is not None:
            result['start'] = a
        if b is not None:
            result['end'] = b
        vals = [self._value(v) for v in self.limits]
        if any(v is not None for v in vals):
            if any(v is None for v in vals):
                raise ValueError('请完整填写三项稳定性判据，或全部留空。')
            result.update(analysis.bind_limits(dict(zip(analysis.LIMIT_VALUES, vals)), self._limit_unit))
        if len({units.normalize(self._data[k].get('x_unit')) for k in self.selected_ids()}) > 1:
            raise ValueError('横轴单位不同，请按单位分别计算。')
        return result

    def _load_params(self, params):
        prev, self._loading = self._loading, True
        try:
            p = dict(params)
            for key, field in zip(('start', 'end', *analysis.LIMIT_VALUES), [self.start, self.end, *self.limits]):
                value = p.pop(key, None)
                field.setText('' if value is None else str(value))
            self.limit_unit.setCurrentText(units.normalize(p.pop('limit_unit', 'uA')))
            p.pop('limit_time_unit', None)
            self._limit_unit = self.limit_unit.currentText()
            self._units_label()
            for key, field in [('smooth', self.smooth), ('closed', self.closed)]:
                field.setCurrentIndex(max(0, field.findData(p.pop(key, None))))
            self.width_box.setValue(p.pop('width', 11))
            self.degree.setValue(p.pop('degree', 2))
            self._extras = p
        finally:
            self._loading = prev

    def _dragged(self, a, b):
        if self._task_busy:
            return
        old, self._loading = self._loading, True
        self.start.setText(repr(float(a)))
        self.end.setText(repr(float(b)))
        self._loading = old
        self._edited()

    def _common_range(self):
        inputs = [self._data[key]['x'] for key in self.selected_ids() if len(self._data[key]['x'])]
        if not inputs:
            return
        if any(x[0] is None or x[-1] is None for x in inputs):
            if not self._loading:
                self.shell.status('所选曲线首尾存在缺口，请先核对原始数据。', True)
            return
        a, b = max(x[0] for x in inputs), min(x[-1] for x in inputs)
        if a < b:
            self._dragged(a, b)
        elif not self._loading:
            self.shell.status('没有公共区间，请分组选择。', True)

    def _edited(self, *args):
        if self._loading or self._task_busy:
            return
        self.chart.set_window(*self._visual_window())
        self._sync()

    def _workflows(self, wid=None):
        selected = wid or self.workflow_list.currentData()
        self.workflow_list.clear()
        for key, template in self.service.workflows.items():
            self.workflow_list.addItem(template['name'], key)
        idx = self.workflow_list.findData(selected)
        if idx >= 0:
            self.workflow_list.setCurrentIndex(idx)

    def _recipe_status(self, *args):
        recipe = self.service.workflows.get(self.workflow_list.currentData())
        reason = ''
        if recipe:
            try:
                workflow._validated_recipe(recipe)
            except ValueError as exc:
                reason = str(exc)
        self.workflow_apply.setEnabled(bool(recipe and self.selected_ids() and not reason))
        self.workflow_apply.setToolTip(reason or '仅应用于参与计算的勾选曲线。')
        self.workflow_list.setToolTip(reason or self.workflow_list.currentText())

    def _history(self):
        rows = []
        for e in reversed(self.service.project['history']):
            f = e.get('fit') or {}
            text = e.get('workflow_name') or f.get('equation') or e.get('name') or e.get('run_id') or e.get('fit_id')
            rows.append((e.get('at'), e.get('event'), text))
        populate(self.history, rows)

    def _sync(self):
        ids, s = self.selected_ids(), self.service
        self.width_box.setVisible(self.smooth.currentData() != 'none')
        self.degree.setVisible(self.smooth.currentData() == 'savgol')
        self.submit.setEnabled(bool(ids))
        self._recipe_status()
        self.workflow_save.setEnabled(False)
        self.fit_button.setEnabled(False)
        msg = '未选择计算曲线' if not ids else '请更新统计'
        self._rows, self._fit = [], None
        self.validity.setToolTip('')
        if ids:
            try:
                p = self.parameters()
                self.workflow_save.setEnabled(True)
                self.fit_button.setEnabled(True)
                self._rows = s.current_rows(ids, params=p)
                msg = f'当前统计 · {len(self._rows)} 条'
                self._fit = s.current_fit(ids, params=p, model=self.model.currentData())
                msg += ' · 标曲有效'
                if CONDITION_WARNING in self._fit['warnings']:
                    msg += ' · 实验条件不同，请核对'
            except ValueError as exc:
                self.validity.setToolTip(str(exc))
                if not self.workflow_save.isEnabled():
                    msg = str(exc)
                if self._rows:
                    msg += ' · 无有效标曲'
        self.validity.setText(msg)
        data = []
        for r in self._rows:
            passes = r['stability'].get('passes')
            stability = {True: '达标', False: '未达标', None: '未判定'}[passes]
            data.append((r['name'], r['mean'], r['sd'], unit_text(r['unit']), stability, r['n'],
                         r['start'], r['end'], unit_text(r['x_unit']), r['slope'], r['slope_unit'],
                         r['noise_sd'], '输入' if r['kind'] == 'input' else '处理后',
                         '；'.join(map(str, r.get('warnings', ())))))
        populate(self.stats, data)
        fit = self._fit
        fit_rows = []
        equation = '无当前有效标曲。请完成统计并检查浓度与单位后重新拟合。'
        self.equation.setToolTip('')
        if fit:
            equation = f"{display_equation(fit['equation'])}    R² = {number(fit['r2'], 9)}"
            notes = fit.get('warnings', ())
            self.equation.setToolTip('\n'.join(map(str, notes)))
            self.fit_notes.setToolTip(self.equation.toolTip())
            prefix = '条件待核' if CONDITION_WARNING in notes else '拟合限制'
            self.fit_notes.setText(f'{prefix} · {len(notes)}')
            for i, r in enumerate(fit['row_snapshot']):
                fit_rows.append((r.get('name'), fit['concentrations'][i], unit_text(fit['concentration_unit']),
                                 fit['y'][i], fit['fitted'][i], fit['residuals'][i], unit_text(fit['unit'])))
        self.equation.setText(equation)
        populate(self.fit_table, fit_rows)
        self._tab_changed()

    def _show_fit_notes(self):
        if not self._fit:
            return
        box = QMessageBox(self)
        box.setWindowTitle('当前标曲 · 科研警告与限制')
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText('\n'.join(f'• {note}' for note in self._fit['warnings']))
        box.exec()

    def _tab_changed(self, *args):
        if self._loading:
            return
        index = self.tabs.currentIndex()
        fitting = index == 2
        self.fit_notes.setVisible(bool(fitting and self._fit and self._fit.get('warnings')))
        if fitting:
            self.chart.set_fit(self._fit)
        elif self.chart.fit is not None or getattr(self, '_was_fitting', False):
            self._draw()
        self._was_fitting = fitting
        self.caption.setText('标曲与残差' if fitting else '原始曲线')
        self.reset.setEnabled(not fitting)
        self.csv.setText(('导出统计表', '导出原始表', '导出标曲表', '历史不可导出')[index])
        self.residuals_export.setVisible(fitting)
        self.residuals_export.setEnabled(bool(fitting and self._fit))
        self.csv.setEnabled(bool((self._rows, self.selected_ids(), self._fit, False)[index]))
        self.image.setText('标曲图' if fitting else '原始曲线图')
        self.image.setEnabled(bool(self._fit if fitting else self.selected_ids()) and index != 3)
        if fitting:
            self.hint.setText('描述性拟合 · 残差 = 实测 − 拟合' if self._compact
                              else '残差 = 实测 − 拟合；描述性标曲，非独立样本推断。')
        else:
            self.hint.setText('Shift + 拖动新建选窗 · 全分辨率计算' if self._compact else
                              '拖动选窗 · Shift 新建 · 滚轮缩放 · 右键平移 · 全分辨率计算')
        hint=self.hint.text()
        self.hint.setToolTip(self.reset.toolTip())
        self.caption.setToolTip(hint if fitting else hint+'\n'+self.reset.toolTip())
        self._fit_hint(self._chart_pane,self._chart_pane.width(),self._chart_pane.height())

    def can_publish(self, kind):
        if kind in ('raw', 'curves'):
            return bool(self.selected_ids())
        try:
            if kind in ('fit', 'residual', 'residuals'):
                return bool(self.service.current_fit(self.selected_ids(), self.parameters(), self.model.currentData()))
            if kind in ('processed', 'derived', 'statistics', 'stats', 'results'):
                return bool(self.service.current_rows(self.selected_ids(), self.parameters()))
        except ValueError:
            pass
        return False

    def _done(self, message):
        self._history()
        self._sync()
        self.shell.changed(message)

    def _failed(self, exc):
        self._history()
        self._sync()
        if self.service.dirty:
            self.shell.changed()
        self.shell.status(str(exc), True)

    def _run_batch(self, label, job, done):
        cancelable = getattr(self.shell, 'run_cancelable', None)
        if callable(cancelable):
            return cancelable(label, job, done, self._failed)
        return self.shell.run(label, lambda: job(None, None), done, self._failed)

    def run_analysis(self):
        if self._task_busy:
            return
        ids = self.selected_ids()
        try:
            params = self.parameters()
        except ValueError as exc:
            self.shell.status(str(exc), True)
            return
        def done(rows):
            self._tab(0)
            self._done(f'已更新 {len(rows)} 条曲线的统计。稳定性以输入值判断。')
        return self._run_batch('按原始分辨率计算',
            lambda cancel, progress: self.service.analyze(ids, params, should_cancel=cancel, on_progress=progress), done)

    def run_fit(self):
        if self._task_busy:
            return
        ids, model = self.selected_ids(), self.model.currentData()
        self._tab(2)
        try:
            params = self.parameters()
        except ValueError as exc:
            self.shell.status(str(exc), True)
            return
        def done(fit):
            note = ('实验条件记录不同，请先核对可比性。' if CONDITION_WARNING in fit['warnings']
                    else '标曲拟合完成 · ' + display_equation(fit['equation']))
            self._done(note)
        return self.shell.run('校验当前统计并拟合', lambda: self.service.fit(ids, model, params), done, self._failed)

    def save_workflow(self):
        if self._task_busy:
            return
        ids, name = self.selected_ids(), self.workflow_name.text().strip()
        try:
            params = self.parameters()
        except ValueError as exc:
            self.shell.status(str(exc), True)
            return
        def done(wid):
            self._workflows(wid)
            self.workflow_name.clear()
            self._done('已保存方法：' + wid)
        return self.shell.run('保存工作流', lambda: self.service.save_workflow(name, ids, params), done, self._failed)

    def apply_workflow(self, wid=None):
        if self._task_busy:
            return
        ids, wid = self.selected_ids(), wid or self.workflow_list.currentData()
        def done(rows):
            self._load_params(self.service.params)
            self._workflows(wid)
            self._tab(0)
            self._draw()
            self._done(f'已将方法应用至 {len(rows)} 条曲线，保留目标样品与批次。')
        return self._run_batch('应用工作流',
            lambda cancel, progress: self.service.apply_workflow(wid, ids, should_cancel=cancel, on_progress=progress), done)

    def export_table(self):
        kind = ('statistics', 'raw', 'fit', None)[self.tabs.currentIndex()]
        return self._export(kind, False)

    def export_figure(self):
        kind = ('curves', 'curves', 'fit', None)[self.tabs.currentIndex()]
        return self._export(kind, True)

    def _export(self, kind, image):
        if self._task_busy:
            return
        if not self.can_publish(kind):
            self.shell.status('当前没有可导出的有效结果。', True)
            return
        ids = self.selected_ids()
        params = None if kind in ('curves', 'raw') else self.parameters()
        model = self.model.currentData()
        options = 'PNG (*.png);;SVG (*.svg);;PDF (*.pdf)' if image else 'CSV (*.csv);;XLSX (*.xlsx)'
        filename, fmt = QFileDialog.getSaveFileName(self, f'导出所选 {len(ids)} 条曲线', kind, options)
        if not filename:
            return
        path = Path(filename)
        if not path.suffix:
            ext = fmt.split('*.')[-1].split(')')[0] if '*.' in fmt else 'png' if image else 'csv'
            path = path.with_suffix('.' + ext)
        if path.suffix.lower() not in (('.png', '.svg', '.pdf') if image else ('.csv', '.xlsx')):
            self.shell.status('文件类型与导出内容不符。', True)
            return
        fn = self.service.export_plot if image else self.service.export_table
        return self.shell.run('验证并导出', lambda: fn(path, ids, kind=kind, params=params, model=model),
                              lambda _: (self.shell.export_finished(path) if hasattr(self.shell,'export_finished')
                                         else self.shell.status('已导出：' + str(path))))
