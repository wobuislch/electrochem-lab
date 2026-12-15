"""Read-only Tk tables. Sorting and precision affect only the view, never inputs."""
from __future__ import annotations

import csv
from decimal import Decimal, InvalidOperation
import io
import math
import re
import tkinter as tk
from tkinter import simpledialog, ttk


_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?", re.ASCII)
_FORMATS = {"auto": "自动 (有效位)", "fixed": "小数 (小数位)", "scientific": "科学计数 (小数位)"}


def _numeric(value):
    return (type(value) in (float, int) or
            isinstance(value, str) and _NUMBER.fullmatch(value.strip()) is not None)


def display_value(value, mode="auto", precision=7, *, preview=False):
    """Avoid displaying a small nonzero as zero. Do not reinterpret IDs as floats."""
    if value is None:
        return "—"
    if preview and mode != "auto" and isinstance(value, str) and _numeric(value):
        try:
            value = Decimal(value.strip())
        except InvalidOperation:
            return value
    if not isinstance(value, (float, Decimal)):
        return str(value)
    if mode == "auto":
        return format(value, f".{precision}g")
    if mode == "fixed" and abs(value) < 1e20:
        fixed = format(value, f".{precision}f")
        if not value or any(ch in "123456789" for ch in fixed):
            return fixed
    return format(value, f".{precision}e")


def _clipboard_field(value):
    # TSV may be pasted into a spreadsheet: never activate imported formulas.
    text = "" if value is None else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")) and not _numeric(value):
        return "'" + text
    return text


class ScientificTable(ttk.Treeview):
    """Raw curve mode holds axis references and displays one page at a time.

    Other views use ordinary insert/delete with stable row IDs. Raw values remain
    independent of Tcl string conversions; selection and copy are page-local.
    """

    page_size = 256

    def __init__(self, parent, labels, widths=None, *, height=10, preview=False):
        box = ttk.Frame(parent)
        box.grid_columnconfigure(0, weight=1)
        box.grid_rowconfigure(0, weight=1)
        self.keys_ = tuple(f"c{i}" for i in range(len(labels)))
        super().__init__(box, show="headings", columns=self.keys_, height=height, selectmode="extended")
        self._rows = {}
        self._curve = self._order = None
        self._active = None
        self._show_header = tk.BooleanVar(self, False)
        self._mode = tk.StringVar(self, "auto")
        self.precision = 7
        self.preview = preview
        self._pending = None
        self._page = 0
        self._scope = "rows"
        initial = widths or [118] * len(labels)
        for i, (key, title) in enumerate(zip(self.keys_, labels)):
            self.heading(key, text=title, command=lambda c=i: self.select_column(c))
            self.column(key, width=initial[i], anchor="w", minwidth=42, stretch=False)
        y = ttk.Scrollbar(box, command=self.yview)
        x = ttk.Scrollbar(box, orient="horizontal", command=self.xview)
        self._safe = [0] * len(labels)
        self._guard_pending = None
        self._guards = [tk.Label(self, background="#eef4f9", foreground="#244d70", cursor="hand2")
                        for _ in range(2)]
        for mark in self._guards:
            mark.bind("<Button-1>", self._reveal_edge)
            mark.bind("<MouseWheel>", lambda e: self.yview_scroll(-1 if e.delta > 0 else 1, "units"))

        def scroll(a, b):
            x.set(a, b)
            self._queue_edge()

        self.configure(yscrollcommand=y.set, xscrollcommand=scroll)
        self.bind("<Configure>", self._queue_edge)
        self.grid(row=0, column=0, sticky="nsew")
        y.grid(row=0, column=1, sticky="ns")
        x.grid(row=1, column=0, sticky="ew")
        self._toolbar(box)
        box.pack(fill="both", expand=True)
        for event, action in [
            ("<Double-Button-1>", self._double), ("<Button-1>", self._left),
            ("<Button-3>", self._context), ("<Control-c>", self.copy),
            ("<Control-C>", self.copy), ("<Control-a>", self.select_page),
            ("<Control-A>", self.select_page), ("<Return>", self._detail),
        ]:
            self.bind(event, action)
        self.bind("<<TreeviewSelect>>", self._describe)
        self.bind("<Map>", self._queue_widths)
        self.bind("<<ThemeChanged>>", self._queue_widths)

    def _queue_edge(self, *args):
        if self._guard_pending is None:
            self._guard_pending = self.after_idle(self._guard_edges)

    def _guard_edges(self):
        """Do not expose a false number where even a full-width column meets a viewport edge."""
        self._guard_pending = None
        for mark in self._guards:
            mark.place_forget()
        if not self._rows or not self.winfo_ismapped():
            return
        first, last = self.xview()
        if first <= 0 and last >= 1:
            return
        row = self.get_children()[min(len(self._rows)-1, round(self.yview()[0]*len(self._rows)))]
        viewport = self.winfo_width() - 3
        for i, safe in enumerate(self._safe):
            if not safe:
                continue
            rect = self.bbox(row, self.keys_[i])
            if not rect:
                continue
            left, top, width, _ = rect
            right = left + width
            if left >= viewport or right <= 2:
                continue
            left_cut = left < 1 and right - safe < 1
            right_cut = right > viewport and last < 1
            if not (left_cut or right_cut):
                continue
            mark = self._guards[int(right_cut)]
            visible = min(right, viewport) - max(2, left)
            oversized = safe > viewport - 6
            mark.configure(text=("原值" if visible > 62 else "…") if oversized
                           else ("›" if right_cut else "‹"))
            mark.place(x=max(2, left), y=top, width=visible, relheight=1, height=-top)
            mark._edge = (i, right, oversized)

    def _reveal_edge(self, event):
        column, right, oversized = event.widget._edge
        if oversized:
            row = self.identify_row(event.y_root - self.winfo_rooty())
            if row in self._rows:
                self.focus(row)
                self._detail()
        else:
            span = sum(self.column(k, "width") for k in self.keys_)
            shift = right - self.winfo_width() + 7
            self.xview_moveto(max(0, self.xview()[0] + shift / span))
        return "break"

    def _toolbar(self, box):
        bar = ttk.Frame(box, padding=(2, 2))
        bar.grid(row=2, column=0, columnspan=2, sticky="ew")
        menu_btn = ttk.Menubutton(bar, text="表格", width=4)
        menu_btn.pack(side="left")
        self.menu = menu = tk.Menu(menu_btn, tearoff=False)
        menu_btn.config(menu=menu)
        menu.add_command(label="复制所选原值   Ctrl+C", command=self.copy)
        menu.add_checkbutton(label="复制时包含表头", variable=self._show_header)
        menu.add_command(label="选择当前单元格", command=self.select_cell)
        menu.add_command(label="选择当前行", command=self._select_row)
        menu.add_command(label="选择该列（本页）", command=self.select_column)
        menu.add_command(label="全选本页   Ctrl+A", command=self.select_page)
        menu.add_command(label="查看完整内容   Enter", command=self._detail)
        menu.add_separator()
        for mode, label in _FORMATS.items():
            menu.add_radiobutton(label=label, value=mode, variable=self._mode,
                                 command=lambda m=mode: self.set_format(m, self.precision))
        menu.add_command(label="设置显示位数…", command=self._digits)
        menu.add_command(label="各列适应内容", command=lambda: self.autofit())
        menu.add_separator()
        menu.add_command(label="按该列升序", command=lambda: self.sort_by(self._active))
        menu.add_command(label="按该列降序", command=lambda: self.sort_by(self._active, reverse=True))
        menu.add_command(label="恢复原始顺序", command=lambda: self.sort_by(None))
        self._pager = ttk.Frame(bar)
        self._entry = tk.StringVar(self)
        ttk.Button(self._pager, text="‹", width=1,
                   command=lambda: self.show_page(self._page-1)).pack(side="left")
        entry = ttk.Entry(self._pager, width=4, textvariable=self._entry, justify="right")
        entry.pack(side="left")
        entry.bind("<Return>", self._goto)
        self._maxpage = ttk.Label(self._pager)
        self._maxpage.pack(side="left")
        ttk.Button(self._pager, text="›", width=1,
                   command=lambda: self.show_page(self._page+1)).pack(side="left")
        self._status = ttk.Label(bar, text="右键选格 · 点表头选列", style="Hint.TLabel", width=1)
        self._status.pack(side="left", fill="x", expand=True, padx=5)
        self._status.bind("<Configure>", self._describe)

    def _goto(self, _):
        try:
            number = int(self._entry.get())
        except ValueError:
            number = self._page + 1
        self.show_page(number-1)
        self.focus_set()
        return "break"

    def _digits(self):
        digits = simpledialog.askinteger("显示位数", "1–17 位，仅影响显示。小数舍入为零时改用科学计数。",
                                         parent=self, initialvalue=self.precision, minvalue=1, maxvalue=17)
        if digits:
            self.set_format(self._mode.get(), digits)

    def _rendered(self, values):
        mode = self._mode.get()
        return [display_value(v, mode, self.precision, preview=self.preview) for v in values]

    def set_format(self, mode, precision):
        if mode not in _FORMATS or type(precision) is not int or not 1 <= precision <= 17:
            raise ValueError("请设置有效的显示方式和 1–17 位精度。")
        self.precision = precision
        self._mode.set(mode)
        for item, values in self._rows.items():
            self.item(item, values=self._rendered(values))
        self._widths(fit=True)
        self._describe()

    def insert(self, parent, index, iid=None, **kwargs):
        values = tuple(kwargs.pop("values", ()))[:len(self.keys_)]
        values += (None,) * (len(self.keys_) - len(values))
        item = super().insert(parent, index, iid=iid, values=self._rendered(values), **kwargs)
        self._rows[item] = values
        self._queue_widths()
        return item

    def delete(self, *items):
        super().delete(*items)
        for item in items:
            self._rows.pop(item, None)
        if not self._rows:
            self._scope, self._active = "rows", None
        self._queue_widths()

    def clear(self):
        self._curve = self._order = None
        self._pager.pack_forget()
        self.delete(*self.get_children())
        self._describe()

    def set_curve(self, x, y):
        if len(x) != len(y):
            raise ValueError("X 与 Y 长度不一致，不能截短显示。")
        self.clear()
        self._curve = x, y
        if len(x) > self.page_size:
            self._pager.pack(side="left", before=self._status, padx=2)
        self.show_page(0)

    def show_page(self, index):
        if self._curve is None:
            return
        x, y = self._curve
        total = max(1, math.ceil(len(x) / self.page_size))
        self._page = min(max(0, index), total-1)
        self._entry.set(str(self._page + 1))
        self._maxpage.config(text=f" / {total} ")
        self.delete(*self.get_children())
        start = self._page * self.page_size
        indices = range(len(x)) if self._order is None else self._order
        for i in indices[start:start+self.page_size]:
            quality = "缺失" if x[i] is None or y[i] is None else ""
            self.insert("", "end", iid=f"r{i}", values=(i+1, x[i], y[i], quality))
        self.yview_moveto(0)
        self._describe()

    def sort_by(self, index, reverse=False):
        """Sort a display permutation only. Missing values stay last."""
        if index is not None and not 0 <= index < len(self.keys_):
            raise IndexError(index)

        def ordered(items, lookup):
            present, missing = [], []
            for item in items:
                v = lookup(item)
                if v is None or v == "":
                    missing.append(item)
                else:
                    present.append(item)

            def key(item):
                v = lookup(item)
                if _numeric(v):
                    try:
                        number = Decimal(str(v))
                        if number.is_finite():
                            return 0, number
                    except InvalidOperation:
                        pass
                return 1, str(v).casefold()
            return sorted(present, key=key, reverse=reverse) + missing

        if self._curve is not None:
            x, y = self._curve
            lookup = (lambda i: i, x.__getitem__, y.__getitem__,
                      lambda i: "缺失" if x[i] is None or y[i] is None else "")
            self._order = None if index is None else ordered(range(len(x)), lookup[index])
            self.show_page(0)
        else:
            order = self._rows if index is None else ordered(self._rows, lambda k: self._rows[k][index])
            self.set_children("", *order)
        self._active = index
        if index is None:
            self._scope = "rows"
        self._describe()

    def _queue_widths(self, event=None):
        if self._pending is None:
            self._pending = self.after_idle(self._widths)

    def destroy(self):
        if self._pending is not None:
            self.after_cancel(self._pending)
            self._pending = None
        if self._guard_pending is not None:
            self.after_cancel(self._guard_pending)
        super().destroy()

    def _widths(self, *, fit=False, only=None):
        """The minimum width protects *every* visible numeric cell, including exponents."""
        if self._pending is not None:
            self.after_cancel(self._pending)
            self._pending = None
        style = ttk.Style(self)
        font = style.lookup("Treeview", "font") or "TkDefaultFont"
        titlefont = style.lookup("Treeview.Heading", "font") or font
        gap = max(16, round(float(self.tk.call("tk", "scaling")) * 12))
        n = len(self.keys_)
        minimum, desired, numeric = [42]*n, [42]*n, [False]*n
        lengths = {}
        for values in self._rows.values():
            for i, text in enumerate(self._rendered(values)):
                if text not in lengths:
                    lengths[text] = self.tk.call("font", "measure", font, text) + gap
                width = lengths[text]
                if _numeric(values[i]):
                    minimum[i] = max(minimum[i], width)
                    numeric[i] = True
                desired[i] = max(desired[i], min(360, width))
        for i, key in enumerate(self.keys_):
            if only is not None and i != only:
                continue
            self._safe[i] = minimum[i] if numeric[i] else 0
            title = self.heading(key, "text")
            heading = self.tk.call("font", "measure", titlefont, title) + gap + 10
            minimum[i] = max(minimum[i], min(heading, 360))
            preferred = max(minimum[i], desired[i])
            if not fit:
                preferred = max(preferred, self.column(key, "width"))
            self.column(key, minwidth=minimum[i], width=preferred, anchor="e" if numeric[i] else "w")

        self._queue_edge()

    def autofit(self, column=None):
        self._widths(fit=True, only=column)

    def _where(self, event):
        value = self.identify_column(event.x)
        return int(value[1:])-1 if value and value != "#0" else None

    def _left(self, event):
        if self.identify_region(event.x, event.y) == "cell":
            self._active = self._where(event)
            self._scope = "rows"
            self._describe()

    def _double(self, event):
        if self.identify_region(event.x, event.y) == "separator":
            self.autofit(self._where(event))
            return "break"

    def _context(self, event):
        self.focus_set()
        region = self.identify_region(event.x, event.y)
        c = self._where(event)
        if region == "cell":
            item = self.identify_row(event.y)
            self.focus(item)
            if item not in self.selection() or len(self.selection()) < 2:
                self.selection_set(item)
                self._scope = "cell"
            self._active = c
        elif region == "heading" and c is not None:
            self.select_column(c)
        self._describe()
        self.menu.tk_popup(event.x_root, event.y_root)
        return "break"

    def select_column(self, column=None):
        if column is not None:
            self._active = column
        if self._active is not None:
            self._scope = "column"
            self.focus_set()
            self.selection_set(self.get_children())
            self._describe()

    def select_cell(self):
        if self._active is not None and self.focus() in self._rows:
            self._scope = "cell"
            self.selection_set(self.focus())
            self._describe()

    def _select_row(self):
        if self.focus() in self._rows:
            self._scope = "rows"
            self.selection_set(self.focus())
            self._describe()

    def select_page(self, event=None):
        self._scope = "rows"
        self.selection_set(self.get_children())
        self._describe()
        return "break"

    def _describe(self, _=None):
        if self._active is not None and self._scope != "rows":
            title = self.heading(self.keys_[self._active], "text")
            label = ("选列" if self._scope == "column" else "选格") + f" · {title}"
        else:
            label = "选中 %d 行" % len(self.selection()) if self.selection() else "右键选格 · 点表头选列"
        font = ttk.Style(self).lookup("Hint.TLabel", "font") or "TkDefaultFont"
        width = self._status.winfo_width() - 6
        candidates = [label, {"rows": "行", "cell": "格", "column": "列"}[self._scope] if self.selection() else ""]
        text = next((s for s in candidates if self.tk.call("font", "measure", font, s) <= width), "")
        if self._status.cget("text") != text:
            self._status.configure(text=text)

    def _detail(self, event=None):
        row = self.focus() or next(iter(self.selection()), None)
        if row in self._rows:
            w = tk.Toplevel(self)
            w.title("完整内容 · 仅查看")
            w.transient(self.winfo_toplevel())
            text = tk.Text(w, wrap="char", width=65, height=15, padx=12, pady=10)
            y = ttk.Scrollbar(w, command=text.yview)
            text.configure(yscrollcommand=y.set)
            y.pack(side="right", fill="y")
            text.pack(fill="both", expand=True)
            for k, v in zip(self.keys_, self._rows[row]):
                text.insert("end", f"{self.heading(k, 'text')}：{'' if v is None else v}\n\n")
            text.configure(state="disabled")
            w.bind("<Escape>", lambda e: w.destroy())
        return "break"

    def selection_text(self, *, header=None):
        columns = range(len(self.keys_)) if self._scope == "rows" or self._active is None else [self._active]
        items = self.selection()
        if not items:
            return ""
        result = io.StringIO(newline="")
        writer = csv.writer(result, delimiter="\t", lineterminator="\r\n")
        include_header = self._show_header.get() if header is None else header
        if include_header:
            writer.writerow([_clipboard_field(self.heading(self.keys_[i], "text")) for i in columns])
        for item in items:
            writer.writerow([_clipboard_field(self._rows[item][i]) for i in columns])
        return result.getvalue()[:-2]

    def copy(self, event=None):
        if self.selection():
            content = self.selection_text()
            self.clipboard_clear()
            self.clipboard_append(content)
        return "break"
