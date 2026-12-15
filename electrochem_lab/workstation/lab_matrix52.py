"""Editable plan tables; proposed sample codes are not registered identities."""
from __future__ import annotations

import re
from PySide6.QtCore import Qt, Signal, QSignalBlocker
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHeaderView, QInputDialog,
    QLineEdit, QSpinBox, QTableWidgetItem, QWidget)
from .theme import CopyGrid, action, label, row, vertical


def terms(value):
    if isinstance(value, list):
        return value
    return [x.strip() for x in re.split(r"[,，;；\n]", value or "") if x.strip()]


def joined(value):
    return "，".join(map(str, value)) if isinstance(value, list) else str(value if value is not None else "")


class Sheet(CopyGrid):
    edited = Signal()

    def __init__(self, key, headers):
        super().__init__(0, len(headers))
        self.setObjectName("labField_" + key)
        self.setHorizontalHeaderLabels(headers)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.verticalHeader().setDefaultSectionSize(34)
        self.horizontalHeader().setMinimumSectionSize(70)
        self.horizontalHeader().setDefaultSectionSize(112)
        self.horizontalHeader().setStretchLastSection(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setMinimumHeight(138)
        self.setToolTip("双击编辑，按 Ctrl / Shift 多选。Ctrl+C 复制选区。")
        self.itemChanged.connect(lambda _: self.edited.emit())

    def cell(self, i, j):
        item = self.item(i, j)
        return item.text().strip() if item is not None else ""

    def contents(self):
        return [[self.cell(i, j) for j in range(self.columnCount())] for i in range(self.rowCount())]

    def put(self, rows, *, replace=False, editing=True):
        first = 0 if replace else self.rowCount()
        with QSignalBlocker(self):
            if replace:
                self.setRowCount(0)
            self.setRowCount(first + len(rows))
            for i, values in enumerate(rows, first):
                for j, value in enumerate(values):
                    self.setItem(i, j, QTableWidgetItem(joined(value)))
        if editing:
            if rows:
                self.setCurrentCell(first, 0)
            self.edited.emit()

    def add(self):
        self.put([[""] * self.columnCount()])

    def selected_rows(self):
        return sorted({i.row() for i in self.selectedIndexes()})

    def remove(self):
        selected = self.selected_rows()
        if selected:
            with QSignalBlocker(self):
                for i in reversed(selected):
                    self.removeRow(i)
            self.edited.emit()

    def bar(self, key):
        return row(action(key+"Add", "增加行", self.add, "new"),
                   action(key+"Remove", "移除选中行", self.remove),
                   None, label("双击单元格编辑", "muted"))


class StructuredTable(Sheet):
    def __init__(self, key, rows):
        self.keys = ("name", "value", "unit")
        headers = ["参数名", "数值", "单位"]
        if key == "variables":
            self.keys = ("role", "name", "value", "unit", "levels")
            headers = ["变量类型", "变量名", "数值", "单位", "水平（逗号分隔）"]
        super().__init__(key, headers)
        if key == "variables":
            self.setColumnWidth(0, 92)
            self.setColumnWidth(2, 84)
            self.setColumnWidth(3, 80)
        self.put([[r.get(k, "") for k in self.keys] for r in rows], editing=False)

    def add(self):
        if "role" in self.keys:
            self.put([["自变量", "", "", "", ""]])
            self.setCurrentCell(self.rowCount()-1, 1)
        else:
            super().add()

    def values(self):
        result = []
        for row_ in self.contents():
            if not any(row_):
                continue
            data = dict(zip(self.keys, row_))
            if "levels" in data:
                data["levels"] = terms(data["levels"])
            if not data["name"]:
                raise ValueError("请给每个变量或参数填写名称，或移除未完成的行。")
            result.append(data)
        return result


class Matrix(Sheet):
    def __init__(self, rows):
        self.keys = list(dict.fromkeys(k for r in rows for k in (r.get("levels") or {})))
        super().__init__("matrix", self.headers())
        self.populate(rows, False)

    def headers(self):
        return ["样品编号", "分组", *self.keys, "重复编号", "状态"]

    def populate(self, rows, editing=True):
        self.keys = list(dict.fromkeys(k for r in rows for k in (r.get("levels") or {})))
        self.setColumnCount(4 + len(self.keys))
        self.setHorizontalHeaderLabels(self.headers())
        self.put([[v.get("sample_code"), v.get("group"), *[v.get("levels", {}).get(k) for k in self.keys],
                   v.get("replicate"), v.get("status")] for v in rows], replace=True, editing=editing)

    def values(self):
        return [dict(sample_code=r[0], group=r[1], levels=dict(zip(self.keys, r[2:-2])),
                     replicate=r[-2], status=r[-1]) for r in self.contents() if any(r)]

    def add_column(self, name):
        if not name or name in self.headers():
            raise ValueError("请使用尚未存在的变量名。")
        self.insertColumn(2+len(self.keys))
        self.keys.append(name)
        self.setHorizontalHeaderLabels(self.headers())
        if not self.rowCount():
            self.add()
        self.setCurrentCell(0, 1+len(self.keys))
        self.edited.emit()

    def duplicate(self):
        selected = self.selected_rows()
        if not selected:
            raise ValueError("请先选择需要复制的行。")
        rows = self.contents()
        self.put([["", *rows[i][1:]] for i in selected])

    def fill(self, value):
        cells = self.selectedIndexes()
        if not cells:
            raise ValueError("请先选择需要填充的单元格。")
        with QSignalBlocker(self):
            for ix in cells:
                self.setItem(ix.row(), ix.column(), QTableWidgetItem(value))
        self.edited.emit()

    def number(self, prefix, first=1):
        selected = self.selected_rows() or range(self.rowCount())
        with QSignalBlocker(self):
            for n, i in enumerate(selected, first):
                self.setItem(i, 0, QTableWidgetItem(f"{prefix}{n:03d}"))
        self.edited.emit()


class MatrixPanel(QWidget):
    """Only explicit confirmation replaces the working plan with a generated matrix."""
    def __init__(self, variables, groups, rows, on_error):
        super().__init__()
        self.variables, self.groups, self.on_error = variables, groups, on_error
        box = vertical(self, 0, 7)
        self.replicates = QSpinBox()
        self.replicates.setRange(1, 999)
        self.replicates.setObjectName("labReplicates52")
        self.prefix = QLineEdit("S")
        self.prefix.setObjectName("labPrefix52")
        self.prefix.setMaximumWidth(95)
        self.count = label("", "tag")
        self.table = Matrix(rows)
        box.addLayout(row(label("每组合重复"), self.replicates, label("编号前缀"), self.prefix,
                          None, self.count, action("labPreview52", "预览组合", self.preview, "play")))
        box.addWidget(label("组合来自「变量与分组」，不代表统计最优设计。编号仅用于规划，不会创建真实样品。", "muted", True))
        box.addWidget(self.table, 1)
        box.addLayout(row(action("matrixAdd", "增加行", self.table.add, "new"),
                          action("matrixColumn", "变量列", self.column, "new"),
                          action("matrixRemove", "移除行", self.table.remove), None,
                          action("matrixCopy", "复制行", lambda:self.try_edit(self.table.duplicate)),
                          action("matrixFill", "填充", self.fill),
                          action("matrixNumber", "连续编号", self.number), gap=5))
        self.replicates.valueChanged.connect(self.recount)
        self.variables.edited.connect(self.recount)
        self.groups.textChanged.connect(self.recount)
        self.recount()

    def args(self):
        return self.variables.values(), terms(self.groups.text()), self.replicates.value()

    def recount(self):
        from .lab_records import matrix_count
        try:
            self.count.setText(f"预计 {matrix_count(*self.args()):,} 行")
            self.count.setToolTip("")
        except (ValueError, TypeError) as e:
            self.count.setText("检查变量")
            self.count.setToolTip(str(e))

    def try_edit(self, fn):
        try:
            fn()
        except ValueError as e:
            self.on_error(str(e), True)

    def column(self):
        name, ok = QInputDialog.getText(self, "增加变量列", "变量名称（只添加到当前矩阵）")
        if ok:
            self.try_edit(lambda:self.table.add_column(name.strip()))

    def fill(self):
        value, ok = QInputDialog.getText(self, "批量填充", "替换全部选中单元格为")
        if ok:
            self.try_edit(lambda:self.table.fill(value))

    def number(self):
        start, ok = QInputDialog.getInt(self, "连续编号", "仅给选中行编号；未选行时覆盖整列。起始序号", 1, 0, 999999)
        if ok:
            self.table.number(self.prefix.text(), start)

    def preview(self):
        from .lab_records import generate_matrix
        try:
            values = generate_matrix(*self.args(), prefix=self.prefix.text().strip())
        except (TypeError, ValueError) as e:
            self.on_error(str(e), True)
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("实验矩阵预览")
        dlg.resize(min(840, self.screen().availableGeometry().width()-40),
                   min(500, self.screen().availableGeometry().height()-60))
        box = vertical(dlg)
        box.addWidget(label(f"{len(values):,} 行 · 双击可修改。确认后替换原有矩阵，取消则原样保留。", "section", True))
        preview = Matrix(values)
        preview.setObjectName("labMatrixPreview52")
        box.addWidget(preview)
        box.addLayout(row(action("previewCancel", "取消", dlg.reject), None,
                          action("previewAccept", "采用并替换矩阵", dlg.accept, "play", "primary")))
        if dlg.exec():
            self.table.populate(preview.values())
        dlg.deleteLater()

