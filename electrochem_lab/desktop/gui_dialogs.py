"""Native dialogs, no experimental calculations or network calls."""
from __future__ import annotations

import ctypes
import json
import sys
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path

from .tables import ScientificTable


def tree_table(parent, labels, widths=None, *, height=10, preview=False):
    return ScientificTable(parent, labels, widths, height=height, preview=preview)


def prompt(parent, title, fields, values=None, *, help_text="", min_width=420):
    """Modal form for text and enum fields; returns strings, never evals user input."""
    w = tk.Toplevel(parent)
    w.title(title)
    w.transient(parent)
    w.resizable(True, True)
    notebook = ttk.Notebook(w)
    notebook.pack(fill="both", expand=True, padx=12, pady=(12, 0))
    entries = {}
    f = None
    for i, (key, label, *choices) in enumerate(fields):
        if i % 9 == 0:
            f = ttk.Frame(notebook, padding=14)
            notebook.add(f, text=title if len(fields) <= 9 else f"第 {i // 9 + 1} 页")
            f.columnconfigure(1, weight=1)
        v = (values or {}).get(key, "")
        sv = tk.StringVar(w, value="" if v is None else str(v))
        entries[key] = sv
        ttk.Label(f, text=label).grid(row=i % 9, column=0, sticky="w", padx=(0, 12), pady=5)
        if choices:
            edit = ttk.Combobox(f, values=list(choices[0]), textvariable=sv, width=32)
        else:
            edit = ttk.Entry(f, textvariable=sv, width=34)
        edit.grid(row=i % 9, column=1, sticky="ew", pady=5)
        if not i:
            edit.focus_set()
            edit.selection_range(0, "end")
    footer = ttk.Frame(w, padding=12)
    footer.pack(fill="x")
    if help_text:
        ttk.Label(footer, text=help_text, style="Hint.TLabel", wraplength=min_width).pack(anchor="w", pady=(0, 8))
    result = []

    def ok():
        result.append({k: v.get().strip() for k, v in entries.items()})
        w.destroy()

    ttk.Button(footer, text="确定", style="Accent.TButton", command=ok).pack(side="right")
    ttk.Button(footer, text="取消", command=w.destroy).pack(side="right", padx=6)
    w.bind("<Escape>", lambda e: w.destroy())
    w.bind("<Return>", lambda e: ok())
    w.minsize(min_width, 160)
    w.grab_set()
    w.wait_window()
    return result[0] if result else None


def mapping_dialog(parent, path):
    """Map one selected worksheet/channel; may reuse explicit columns for a batch."""
    from .importer import preview_file
    w = tk.Toplevel(parent)
    w.title("导入预览与列映射")
    w.transient(parent)
    w.geometry("790x575")
    w.minsize(630, 450)
    body = ttk.Frame(w, padding=12)
    body.pack(fill="both", expand=True)
    ttk.Label(body, text=Path(path).name, style="Section.TLabel").pack(anchor="w")
    panel = ttk.Frame(body)
    panel.pack(fill="x", pady=(8, 4))
    values = {}
    widgets = {}
    units = ["", "s", "ms", "min", "V", "mV", "uV", "A", "mA", "uA", "nA", "pA", "M", "mM", "uM", "nM"]
    fields = [
        ("encoding", "文件编码", ["", "utf-8-sig", "gb18030", "utf-16"]),
        ("delimiter", "分隔符", ["", ",", ";", "TAB", "|"]),
        ("sheet", "工作表", []), ("header_row", "表头行号¹", []),
        ("x", "X 轴", []), ("y", "Y 轴", []),
        ("x_source_unit", "X 原单位", units), ("y_source_unit", "Y 原单位", units),
        ("x_unit", "X 输出单位", units), ("y_unit", "Y 输出单位", units),
        ("method", "方法", ["", "OCP", "i-t"]),
    ]
    for i, (key, label, options) in enumerate(fields):
        r, c = divmod(i, 2)
        var = tk.StringVar(w)
        values[key] = var
        ttk.Label(panel, text=label).grid(row=r, column=c * 2, sticky="w", padx=(0, 6), pady=2)
        panel.columnconfigure(1 + c * 2, weight=1)
        ctrl = ttk.Combobox(panel, textvariable=var, values=options, width=23)
        ctrl.grid(row=r, column=1 + c * 2, sticky="ew", padx=(0, 14), pady=2)
        widgets[key] = ctrl
    footer = ttk.Frame(body)
    footer.pack(side="bottom", fill="x", pady=(6, 0))
    ttk.Label(body, text="¹ 首行为 0，无表头为 −1。改编码、工作表或表头后请刷新。i–t、OCP 分析请将 X 输出单位设为 s。",
              style="Hint.TLabel").pack(anchor="w", pady=(4, 8))
    grid = ttk.Frame(body)
    grid.pack(fill="both", expand=True)
    result = []
    batch = tk.BooleanVar(w, False)

    def options(preview=False):
        opts = {}
        for key, var in values.items():
            v = var.get().strip()
            if not v or (preview and key not in ("encoding", "sheet", "header_row", "delimiter")):
                continue
            if key in ("x", "y"):
                v = int(v.split(":", 1)[0]) - 1
                if v < 0:
                    raise ValueError("列序号从 1 开始")
            if key == "delimiter" and v == "TAB":
                v = "\t"
            if key == "header_row":
                v = int(v)
            opts[key] = v
        return opts

    def refresh():
        try:
            pred = preview_file(path, options(True))
            labels = [str(s) for s in pred["columns"]]
            axes = [f"{i + 1}: {s}" for i, s in enumerate(labels)]
            for k in ("x", "y"):
                widgets[k].configure(values=axes)
                pos = pred.get(k)
                values[k].set(axes[pos] if isinstance(pos, int) and 0 <= pos < len(axes) else "")
            widgets["sheet"].configure(values=pred.get("sheets", []))
            for k in ("x_unit", "y_unit", "method", "sheet", "header_row", "encoding", "delimiter"):
                v = pred.get(k)
                values[k].set("TAB" if v == "\t" else ("" if v is None else v))
            for k in ("x_source_unit", "y_source_unit"):
                values[k].set(pred.get(k) or "")
            for child in grid.winfo_children():
                child.destroy()
            table = tree_table(grid, axes, height=7, preview=True)
            for row in pred["rows"][:32]:
                table.insert("", "end", values=row)
        except Exception as exc:
            messagebox.showwarning("预览", str(exc), parent=w)

    def accept():
        try:
            opts = options()
            if opts.get("x") is None or opts.get("y") is None or opts["x"] == opts["y"]:
                raise ValueError("请选择不同的 X、Y 列")
            result.append((opts, batch.get()))
            w.destroy()
        except Exception as exc:
            messagebox.showwarning("列映射", str(exc), parent=w)

    ttk.Checkbutton(footer, text="其余文件沿用本次映射", variable=batch).pack(side="left")
    ttk.Button(footer, text="导入", style="Accent.TButton", command=accept).pack(side="right")
    ttk.Button(footer, text="刷新预览", command=refresh).pack(side="right", padx=6)
    ttk.Button(footer, text="取消", command=w.destroy).pack(side="right")
    for axis in ("x", "y"):
        def reset(_event, name=axis):
            values[name + "_unit"].set("")
            values[name + "_source_unit"].set("")
        widgets[axis].bind("<<ComboboxSelected>>", reset)
    w.grab_set()
    w.after_idle(refresh)
    w.wait_window()
    return result[0] if result else None


def hook_drop(target, callback):
    """Receive CF_HDROP from Windows Explorer without changing any shell settings."""
    if sys.platform != "win32":
        return False
    from ctypes import wintypes as w
    user, shell, comctl = ctypes.windll.user32, ctypes.windll.shell32, ctypes.windll.comctl32
    ptr = ctypes.c_size_t
    lresult = ctypes.c_ssize_t
    proc = ctypes.WINFUNCTYPE(lresult, w.HWND, w.UINT, w.WPARAM, w.LPARAM, ptr, ptr)
    comctl.SetWindowSubclass.argtypes = [w.HWND, proc, ptr, ptr]
    comctl.RemoveWindowSubclass.argtypes = [w.HWND, proc, ptr]
    comctl.DefSubclassProc.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    comctl.DefSubclassProc.restype = lresult
    shell.DragQueryFileW.argtypes = [w.HANDLE, w.UINT, w.LPWSTR, w.UINT]
    shell.DragAcceptFiles.argtypes = [w.HWND, w.BOOL]
    shell.DragFinish.argtypes = [w.HANDLE]
    user.GetParent.argtypes = [w.HWND]
    user.GetParent.restype = w.HWND
    target.update_idletasks()
    hwnd = user.GetParent(target.winfo_id())

    @proc
    def receive(h, msg, wp, lp, sid, ref):
        if msg == 0x0233:
            try:
                files = []
                for i in range(shell.DragQueryFileW(wp, 0xFFFFFFFF, None, 0)):
                    size = shell.DragQueryFileW(wp, i, None, 0)
                    buf = ctypes.create_unicode_buffer(size + 1)
                    shell.DragQueryFileW(wp, i, buf, size + 1)
                    files.append(buf.value)
                target.after_idle(lambda: callback(files))
            finally:
                shell.DragFinish(wp)
            return 0
        if msg == 0x0082:
            comctl.RemoveWindowSubclass(h, receive, sid)
        return comctl.DefSubclassProc(h, msg, wp, lp)

    if not hwnd or not comctl.SetWindowSubclass(hwnd, receive, 1, 0):
        return False
    target._drop_proc = receive
    shell.DragAcceptFiles(hwnd, True)
    return True
