"""Qt widget primitives. The palette and geometry follow the offline 5.0 prototype."""
from __future__ import annotations

from PySide6.QtCore import Qt, QSize, QByteArray, qRegisterResourceData
from PySide6.QtGui import QColor, QContextMenuEvent, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFrame, QHBoxLayout, QHeaderView, QLabel, QPushButton,
    QMenu, QSizePolicy, QTableView, QTableWidget, QToolTip, QTableWidgetItem, QVBoxLayout, QWidget,
)

# Compiled Qt resource containing one 11×8 SVG chevron; resolves in source and offline EXE.
# qrc prefix /workstation; <path d="M1.5 2l4 4 4-4" .../>.
_CHEVRON = (
    bytes.fromhex("00000000000200000001000000010000000000000000000000000002000000010000000200000000000000000000001c00000000000100000000000001a275623988"),
    bytes.fromhex("000b0a547e1e0077006f0072006b00730074006100740069006f006e000b09b2836700630068006500760072006f006e002e007300760067"),
    bytes.fromhex("000000d13c73766720786d6c6e733d22687474703a2f2f7777772e77332e6f72672f323030302f737667222077696474683d22313122206865696768743d2238222076696577426f783d223020302031312038223e3c7061746820643d224d312e3520326c34203420342d3422207374726f6b653d222333643633373422207374726f6b652d77696474683d22312e343522207374726f6b652d6c696e656361703d22726f756e6422207374726f6b652d6c696e656a6f696e3d22726f756e64222066696c6c3d226e6f6e65222f3e3c2f7376673e"))

qRegisterResourceData(3, *_CHEVRON)

STYLE = """
QWidget {color:#182c3d; font-family:"Microsoft YaHei UI","Segoe UI"; font-size:13px;
         selection-color:#0a565f; selection-background-color:#d8edee;}
QMainWindow, QWidget#body {background:#f2f5f8;}
QWidget#panel, QFrame#panel, QWidget#topbar, QDialog, QScrollArea > QWidget > QWidget {
  background:white;}
QFrame#panel {border-radius:7px; border:1px solid #dce5eb;}
QWidget#topbar {border-bottom:1px solid #dce5eb;}
QWidget#rail {background:#ecf1f4; border-right:1px solid #dce5eb;}
QWidget#foot {background:#edf3f5; border-top:1px solid #dce5eb;}
QLabel {background:transparent; border:none;}
QLabel[role="brand"] {font-weight:700; font-size:14px;}
QLabel[role="title"] {font-size:17px; font-weight:700;}
QLabel[role="section"] {font-weight:650; font-size:14px;}
QLabel[role="muted"] {font-size:12px; color:#566b7a;}
QLabel[role="tiny"] {font-size:11px; color:#486374;}
QLabel[role="tag"] {font-weight:600; color:#0a565f; background:#e6f3f3;
  padding:3px 7px; border-radius:4px; font-size:11px;}
QLabel[role="error"] {color:#9e393a; font-size:12px; background:#fff4f4; padding:4px 8px;}
QPushButton,QToolButton {border:1px solid #cddbe2; border-radius:5px; background:white;
  min-height:24px; padding:2px 9px; font-weight:500;}
QPushButton:hover,QToolButton:hover {border-color:#78a3ad; background:#f4fafb;}
QPushButton:checked, QToolButton:checked {color:#0a565f;background:#e6f3f3;border-color:#87b4be;}
QPushButton#primary, QPushButton[role="primary"] {background:#126c79; color:white;
  border:1px solid #126c79; font-weight:600;}
QPushButton#primary:hover,QPushButton[role="primary"]:hover {background:#0a565f;}
QPushButton[role="ghost"] {color:#126c79; border:1px solid transparent; background:transparent;}
QPushButton[role="ghost"]:hover {background:#eef6f6;}
QToolButton[role="nav"] {padding:5px 0; border:none; min-height:42px; border-radius:6px;
  color:#526978; font-size:11px; background:transparent;}
QToolButton[role="nav"][compact="true"] {padding:2px 0; min-height:30px;}
QToolButton[role="nav"]:hover {background:#e2eaef;}
QToolButton[role="nav"]:checked {color:#0b5f6c; background:#d9ebec; font-weight:700;}
QPushButton:disabled,QToolButton:disabled,QPushButton[role="primary"]:disabled {
  color:#8698a2; background:#f1f4f6; border-color:#dce5eb;}
QLineEdit,QComboBox,QDoubleSpinBox,QSpinBox,QPlainTextEdit,QTextEdit,QDateEdit {
  background:#fff; border:1px solid #cddbe2; padding:4px 7px;
  border-radius:5px; min-height:20px;}
QLineEdit:focus,QComboBox:focus,QDoubleSpinBox:focus,QSpinBox:focus,QPlainTextEdit:focus,
QTextEdit:focus,QPushButton:focus {border-color:#168494;}
QComboBox {padding-right:23px;}
QComboBox::drop-down {subcontrol-origin:padding; subcontrol-position:top right; width:21px; border:0;}
QComboBox::down-arrow {image:url(:/workstation/chevron.svg); width:11px; height:8px;}
QComboBox:disabled,QLineEdit:disabled,QPlainTextEdit:disabled {background:#f4f6f7; color:#61727c;}
QListWidget, QTreeView, QTableView, QTreeWidget, QTableWidget, QTabWidget::pane, QScrollArea {
  background:#fff; alternate-background-color:#f9fbfc; border:1px solid #dce5eb;
  gridline-color:#e8eef2;}
QScrollArea {border:0; background:transparent;}
QTableView,QTreeView {font-size:12px;}
QTableView::item,QTreeView::item,QListWidget::item {padding:4px 6px;border:none;}
QTableView::item:selected,QListWidget::item:selected,QTreeView::item:selected {
  color:#0a565f; background:#dcefee;}
QTableView::item:hover,QListWidget::item:hover,QTreeView::item:hover {background:#eff7f7;}
QListWidget::item { min-height:27px; }
QHeaderView::section {font-weight:600; font-size:12px; color:#436170;
  background:#f1f6f8; border:none; border-bottom:1px solid #dce5eb;
  border-right:1px solid #e4edf1; padding:6px 8px;}
QTableCornerButton::section {background:#f1f6f8; border:none;}
QTabBar::tab {padding:7px 12px; border:0; border-bottom:2px solid transparent;
  color:#566b7a; background:#fff;}
QTabBar::tab:selected {font-weight:600; border-bottom-color:#126c79;
  color:#0a565f; background:#f5fafb;}
QSplitter::handle {background:#dce5eb;}
QSplitter::handle:hover {background:#8cb6bf;}
QProgressBar {background:#e6eff3; border:0; border-radius:2px;}
QProgressBar::chunk {background:#126c79;border:0;}
QToolTip {color:#182c3d; background:white; border:1px solid #bed0d9;
  padding:4px 7px;}
"""
_PATHS = {
    "search": "M15.5 15.5L21 21 M18 10.5A7.5 7.5 0 1 1 3 10.5A7.5 7.5 0 1 1 18 10.5",
    "wave":"M2 12h4l3-7 4 14 3-7h6",
    "home":"M3 10l9-7 9 7v10H3z M9 20v-6h6v6",
    "lab":"M9 3h6 M10 3v7L5 19q-1 2 2 2h10q3 0 2-2l-5-9V3 M8 16h8",
    "data":"M4 5a8 2 0 0 1 16 0v14a8 2 0 0 1-16 0z M4 5a8 2 0 0 0 16 0 M4 12a8 2 0 0 0 16 0",
    "analysis":"M3 4v16h18 M6 16l4-5 4 2 6-7",
    "studio":"M4 6h16v13H4z M7 15l4-5 3 3 2-2 2 4 M8 8h.01",
    "workflow":"M3 3h6v5H3z M15 3h6v5h-6z M9 16h6v5H9z M6 8v4h12V8 M12 12v4",
    "folder":"M3 6h7l2 2h9v12H3z",
    "new":"M4 12h16 M12 4v16",
    "edit":"M4 16l11-11 4 4L8 20H4z M15 5l2-2 4 4-2 2",
    "save":"M4 4h13l3 3v13H4z M8 4v6h8V4 M8 20v-6h8v6",
    "import":"M4 17v3h16v-3 M12 3v12 M7 10l5 5 5-5",
    "export":"M4 17v3h16v-3 M12 15V3 M7 8l5-5 5 5",
    "play":"M8 4v16l12-8z",
}


def symbol(key, color="#516b7b", size=18):
    raw = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           '<path d="%s" fill="none" stroke="%s" stroke-width="1.7" '
           'stroke-linejoin="round" stroke-linecap="round"/></svg>') % (_PATHS[key],color)
    pix = QPixmap(size*3,size*3)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    try:
        QSvgRenderer(QByteArray(raw.encode())).render(painter)
    finally:
        painter.end()
    pix.setDevicePixelRatio(3)
    return QIcon(pix)



class ElideLabel(QLabel):
    """Preserve full text for tooltip/copy context, without imposing its width."""
    def __init__(self, text="", role=None):
        super().__init__()
        self._full = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        if role:
            self.setProperty("role", role)
        self.setText(text)

    def setText(self, text):
        self._full = str(text)
        self.setToolTip(self._full)
        self._refresh_elision()

    def _refresh_elision(self):
        shown = " ".join(self._full.splitlines())
        super().setText(self.fontMetrics().elidedText(shown, Qt.TextElideMode.ElideMiddle,
                                                      max(1, self.contentsRect().width()-3)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh_elision()


class _CopyCells:
    def _copy_cells(self, current=False):
        from csv import writer
        from io import StringIO
        model = self.model()
        ix = self.currentIndex()
        if current and not ix.isValid():
            return
        cells = [ix] if current else list(self.selectedIndexes())
        if not cells and ix.isValid():
            cells = [ix]
        if not cells:
            return
        # Limit by *selected* cells only; the table can be a million-point model.
        if len(cells) > 25_000:
            self.setToolTip("选择过多。请用数据导出保存完整内容。")
            QToolTip.showText(self.mapToGlobal(self.rect().center()), self.toolTip(), self)
            return
        source = {}
        for cell in cells:
            v = model.data(cell, Qt.ItemDataRole.DisplayRole)
            source.setdefault(cell.row(), {})[cell.column()] = "" if v is None else str(v)
        columns = sorted({col for row_data in source.values() for col in row_data})
        stream = StringIO()
        csv = writer(stream, delimiter="\t", lineterminator="\r\n")
        for r in sorted(source):
            csv.writerow([source[r].get(c, "") for c in columns])
        text = stream.getvalue()
        QApplication.clipboard().setText(text[:-2] if text.endswith("\r\n") else text)

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Copy):
            self._copy_cells()
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        if not self.currentIndex().isValid():
            return
        # Right click follows the cell under the cursor; keyboard invocation keeps focus.
        ix = self.indexAt(self.viewport().mapFromGlobal(event.globalPos()))
        if ix.isValid() and event.reason() != QContextMenuEvent.Reason.Keyboard:
            self.setCurrentIndex(ix)
        menu = QMenu(self)
        menu.addAction("复制当前单元格", lambda: self._copy_cells(True))
        menu.addAction("复制所选行 · TSV    Ctrl+C", self._copy_cells)
        menu.exec(event.globalPos())


class CopyGrid(_CopyCells, QTableWidget):
    pass


class CopyTable(_CopyCells, QTableView):
    pass


def label(text="",role=None,wrap=False):
    w = QLabel()
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setText(text)
    w.setWordWrap(wrap)
    if role:
        w.setProperty("role",role)
    return w


def action(name,text,fn,icon=None,role=None):
    w = QPushButton(text)
    w.setObjectName(name)
    if role:
        w.setProperty("role",role)
    if icon:
        w.setIcon(symbol(icon,"#ffffff" if role=="primary" else "#126c79",16))
    w.clicked.connect(lambda checked=False:fn())
    w.setAutoDefault(False)
    return w


def vertical(parent,pad=12,gap=8):
    lay=QVBoxLayout(parent)
    lay.setContentsMargins(pad,pad,pad,pad)
    lay.setSpacing(gap)
    return lay


def panel(pad=14):
    w=QFrame()
    w.setObjectName("panel")
    return w, vertical(w,pad)


def row(*items,gap=8):
    lay=QHBoxLayout()
    lay.setSpacing(gap)
    lay.setContentsMargins(0,0,0,0)
    for item in items:
        if item is None:
            lay.addStretch()
        elif isinstance(item, QWidget):
            lay.addWidget(item)
        else:
            lay.addLayout(item)
    return lay


def grid(name,headers,*,edit=False):
    w=(QTableWidget if edit else CopyGrid)(0,len(headers))
    w.setObjectName(name)
    w.setHorizontalHeaderLabels(headers)
    w.setAlternatingRowColors(True)
    w.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    w.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    if not edit:
        w.setToolTip('Ctrl+C 复制所选行；右键可复制单元格。')
    w.setWordWrap(False)
    w.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    w.setMinimumSize(110,75)
    w.verticalHeader().setVisible(False)
    w.verticalHeader().setDefaultSectionSize(31)
    w.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft)
    w.horizontalHeader().setMinimumSectionSize(55)
    w.horizontalHeader().setStretchLastSection(True)
    if not edit:
        w.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    return w


def setrows(w,rows):
    w.setRowCount(len(rows))
    for i,values in enumerate(rows):
        for j,value in enumerate(values):
            s="—" if value is None or value=="" else str(value)
            cell=QTableWidgetItem(s)
            cell.setToolTip(s)
            w.setItem(i,j,cell)
    w.resizeColumnsToContents()
    for j in range(w.columnCount()):
        if w.columnWidth(j)>450:
            w.setColumnWidth(j,450)


def combo_set(w,data):
    w.blockSignals(True)
    index=w.findData(data)
    if index<0 and w.count():
        index=0
    w.setCurrentIndex(index)
    w.blockSignals(False)

