"""ElectroChem Lab native desktop workspace. Persistence and math live outside Tk."""
from __future__ import annotations

import json
import os
import queue
import sys
import threading
from bisect import bisect_left
import tkinter as tk
from copy import deepcopy
from datetime import datetime
from math import isfinite
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk
from uuid import uuid4

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure
from matplotlib.widgets import Cursor, SpanSelector

from . import analysis, exporter, importer, project, state, workflow
from .gui_dialogs import hook_drop, mapping_dialog, prompt, tree_table
from .units import SCALES, dimension, normalize
from .plot_view import bind_view, preview_series

ELN = [
    ("name", "实验名称"), ("group", "分组"), ("date", "日期"), ("number", "实验编号"),
    ("purpose", "目的"), ("hypothesis", "实验假设"), ("control", "对照 / 处理"),
    ("analyte", "分析物"), ("concentration", "浓度"), ("concentration_unit", "浓度单位"),
    ("acquisition_id", "采集编号"), ("sample_id", "样品编号"), ("electrode_id", "电极编号"), ("batch_id", "制备批次"),
    ("preparation", "电极制备参数"), ("method", "方法"), ("order", "测量顺序"),
    ("instrument", "仪器参数"), ("replicate_type", "重复层级", ["技术重复", "独立重复", "未确认"]),
    ("operations", "样品切换与操作时刻"), ("observations", "实验现象"), ("anomalies", "异常 / 失败"),
    ("notes", "结果与备注"), ("next_step", "下一步计划"), ("weight", "逆方差权重"),
    ("custom", "自定义字段（JSON）"),
]
PARAM_LABELS = {
    "closed": {"both":"[a,b] 双闭","right":"(a,b] 左开"},
    "smooth": {"none":"不平滑","mean":"移动平均","median":"中值滤波","savgol":"Savitzky–Golay"},
    "baseline": {"none":"不扣除","initial":"扣除初始基线"},
    "model": {"linear":"线性拟合","log10":"对数浓度拟合","weighted":"加权拟合"},
}
PARAM_VALUES = {k: {label: value for value, label in choices.items()} for k,choices in PARAM_LABELS.items()}


class ParamVar(tk.StringVar):
    def __init__(self, host, value, key):
        self.labels = PARAM_LABELS.get(key, {})
        self.values = PARAM_VALUES.get(key, {})
        super().__init__(host, self.labels.get(value, value))

    def get(self):
        value = super().get()
        return self.values.get(value, value)

    def set(self, value):
        value = str(value)
        super().set(self.labels.get(value, value))


IMPORT_TYPES = [("数据文件", "*.txt *.csv *.tsv *.xlsx"), ("所有文件", "*.*")]
PROJECT_TYPES = [("ElectroChem Lab 项目", "*.eclab")]


def fmt(value):
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.7g}"
    return str(value)


def location():
    root = Path(sys.executable).parent / "State" if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2] / "local" / "phase47" / "state"
    return Path(os.environ.get("ELECTROCHEM_LAB_STATE", str(root)))


def finite_axis(ds):
    return [v for v in ds["x"] if v is not None]


class MainWindow(tk.Tk):
    def __init__(self, path=None):
        super().__init__()
        self.data = project.new_project("未命名项目")
        self.path = None
        self.dirty = False
        self._undo, self._redo = [], []
        self._mode = "raw"
        self._busy = False
        self._redraw_pending = False
        self._refreshing = False
        self._validity_timer = None
        self._history_ref = None
        self._tree_nodes = {}
        self._snap_axis = None
        self._recover_timer = None
        self._recover_poll = None
        self._recover_job = None
        self._original_state = location()
        self._recovery = self._original_state / "recovery.eclab"
        self.buttons, self.params, self.style_vars = {}, {}, {}
        self._recent = []
        try:
            self._recent = json.loads((self._original_state / "recent.json").read_text("utf-8"))[:8]
        except (OSError, ValueError, TypeError):
            pass
        self.geometry(f"{min(1400, self.winfo_screenwidth()-60)}x{min(850, self.winfo_screenheight()-100)}+28+30")
        self.minsize(890, 575)
        self.configure(bg="#e5ebf1")
        self.protocol("WM_DELETE_WINDOW", self.close_window)
        self._theme()
        self._menus()
        self._layout()
        self._rebuild()
        try:
            self._drop_enabled = hook_drop(self, self.dropped)
        except Exception as exc:
            self._drop_enabled = False
            self.log(f"拖放不可用：{exc}")
        if path:
            self.open_project(path)
        elif self._recovery.exists():
            self.after(220, self.restore)
        else:
            self.log("本地工作区已就绪。可导入数据，或打开合成示例。")

    def _theme(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        self.option_add("*Font", ("Microsoft YaHei UI", 9))
        style.configure(".", font=("Microsoft YaHei UI", 9), foreground="#23384d",
                        background="#f4f7fa", bordercolor="#d8e1eb", darkcolor="#dde6ee",
                        lightcolor="#f3f6fa", focuscolor="#517b9b", padding=1)
        style.configure("TButton", padding=(8, 5), background="white", relief="flat")
        style.map("TButton", background=[("active", "#e1edf8")])
        style.configure("Accent.TButton", foreground="white", background="#315f88", bordercolor="#315f88")
        style.map("Accent.TButton", background=[("active", "#234f77"), ("disabled", "#a9b9ca")])
        style.configure("Section.TLabel", font=("Microsoft YaHei UI", 10, "bold"), foreground="#1c4264")
        style.configure("Hint.TLabel", foreground="#546c80")
        style.configure("Status.TLabel", foreground="#e7f2fc", background="#264d70", padding=(8, 4))
        style.configure("TNotebook", tabmargins=0, background="#e9eff5")
        style.configure("TNotebook.Tab", padding=(13, 7))
        style.map("TNotebook.Tab", background=[("selected", "white"), ("!selected", "#e8eef5")],
                  foreground=[("selected", "#184d7a")])
        style.configure("Treeview", rowheight=max(26, int(18 * self.tk.call("tk", "scaling"))),
                        background="#ffffff", fieldbackground="#ffffff", borderwidth=0)
        style.map("Treeview", background=[("selected", "#dbeafa")], foreground=[("selected", "#163e64")])
        style.configure("Treeview.Heading", padding=(6, 6), background="#edf2f7")
        style.configure("TEntry", padding=4)
        style.configure("TCombobox", padding=3, arrowsize=13)

    def _menus(self):
        bar = tk.Menu(self, tearoff=False)
        self.config(menu=bar)
        for name, items in [
            ("文件", [("新建项目", self.new_project), ("打开项目…", self.open_project),
                    ("保存", self.save_project), ("另存为…", self.save_as), ("恢复临时副本", self.restore),
                    ("打开合成示例…", self.demo), ("退出", self.close_window)]),
            ("项目", [("重命名项目", self.rename_project), ("新建实验记录", self.new_experiment),
                    ("编辑实验记录", self.edit_experiment), ("新建分组", self.new_group),
                    ("选中数据关联实验", self.link_experiment), ("批量填写共同条件", self.common_fields),
                    ("另存实验模板", self.save_eln_template), ("从模板创建实验", self.use_eln_template)]),
            ("数据", [("导入文件…", self.choose_files), ("预览与映射…", self.map_files),
                    ("导入文件夹…", self.choose_folder), ("重新定位来源", self.relocate),
                    ("曲线名称与显示", self.series_editor), ("导出表格", self.export_table)]),
            ("分析", [("分析选中曲线", self.analyze), ("设为共同全区间", self.full_interval), ("标准曲线", self.calibrate), ("显示统计表", self.show_results),
                    ("分析历史…", self.show_history), ("当前标曲表", self.show_fit_table)]),
            ("绘图", [("原始曲线", self.raw_plot), ("处理前后对照", self.compare_plot),
                    ("标曲", self.fit_plot), ("残差图", self.residual_plot), ("导出当前图", self.export_plot)]),
            ("工作流", [("保存当前分析为模板", self.save_workflow), ("应用模板", self.apply_workflow),
                      ("导出模板", self.export_workflow), ("导入模板", self.import_workflow)]),
            ("工具", [("撤销", self.undo), ("重做", self.redo), ("恢复全图", self.full_plot)]),
            ("设置", [("图形样式", self.style_editor), ("导出绘图模板", self.save_style),
                    ("载入绘图模板", self.load_style), ("显示 / 隐藏参数", self.toggle_options)]),
            ("帮助", [("快速操作", self.help), ("关于 ElectroChem Lab", self.about)]),
        ]:
            sub = tk.Menu(bar, tearoff=False)
            bar.add_cascade(label=name, menu=sub)
            for label, action in items:
                sub.add_command(label=label, command=action)
            if name == "文件":
                self.recent_menu = tk.Menu(sub, tearoff=False)
                sub.insert_cascade(2, label="最近项目", menu=self.recent_menu)
        self._recent_menu()
        for key, action in [("n", self.new_project), ("o", self.open_project), ("s", self.save_project),
                            ("i", self.choose_files), ("z", self.undo), ("y", self.redo)]:
            self.bind("<Control-" + key + ">", lambda e, fn=action: fn())

    def _recent_menu(self):
        self.recent_menu.delete(0, "end")
        for path in self._recent:
            self.recent_menu.add_command(label=str(path), command=lambda p=path: self.open_project(p))
        if not self._recent:
            self.recent_menu.add_command(label="暂无记录", state="disabled")

    def _layout(self):
        toolbar = ttk.Frame(self, padding=(8, 7))
        toolbar.pack(side="top", fill="x")
        for key, text, command in [
            ("new", "新建", self.new_project), ("open", "打开", self.open_project), ("save", "保存", self.save_project),
            ("undo", "撤销", self.undo), ("redo", "重做", self.redo), ("import", "导入", self.choose_files),
            ("mapping", "列映射", self.map_files), ("analyze", "分析", self.analyze),
            ("plot", "绘图", self.raw_plot), ("export", "导出", self.export_dialog), ("demo", "合成示例", self.demo),
        ]:
            b = ttk.Button(toolbar, text=text, width=7, command=command,
                           style="Accent.TButton" if key == "analyze" else "TButton")
            b.pack(side="left", padx=(1, 3))
            self.buttons[key] = b
        self.status = ttk.Label(self, text="本地离线", style="Status.TLabel")
        self.status.pack(side="bottom", fill="x")
        self.vpanes = ttk.Panedwindow(self, orient="vertical")
        self.vpanes.pack(fill="both", expand=True, padx=6)
        self.panes = ttk.Panedwindow(self.vpanes, orient="horizontal")
        self.vpanes.add(self.panes, weight=8)
        bottom = ttk.Frame(self.vpanes, width=700, height=109)
        bottom.pack_propagate(False)
        self.vpanes.add(bottom, weight=0)
        self.left = ttk.Frame(self.panes, width=228, height=395)
        center = ttk.Frame(self.panes, width=455, height=395)
        self.right = ttk.Frame(self.panes, width=275, height=395)
        # Hidden wide ELN and result tables must never determine pane sizes.
        for pane in (self.left, center, self.right):
            pane.pack_propagate(False)
        self.panes.add(self.left, weight=0)
        self.panes.add(center, weight=7)
        self.panes.add(self.right, weight=0)
        tools = ttk.Frame(self.left, padding=(6, 4))
        tools.pack(fill="x")
        ttk.Label(tools, text="项目资源", style="Section.TLabel").pack(side="left")
        ttk.Button(tools, text="+ 实验", width=7, command=self.new_experiment).pack(side="right")
        self.tree_selected = ttk.Label(self.left, text="已选 0 条", style="Hint.TLabel")
        self.tree_selected.pack(anchor="w", padx=6, pady=2)
        filter_bar = ttk.Frame(self.left, padding=(5, 1))
        filter_bar.pack(fill="x")
        self.query = tk.StringVar(self)
        self.filter_key = tk.StringVar(self, "全部")
        ttk.Combobox(filter_bar, state="readonly", width=6, textvariable=self.filter_key,
                     values=("全部","分组","批次","分析物","方法")).pack(side="left", padx=(0, 3))
        ttk.Entry(filter_bar, textvariable=self.query, width=9).pack(side="left", fill="x", expand=True)
        for var in (self.query, self.filter_key):
            var.trace_add("write", self._filter_tree)
        nav = ttk.Frame(self.left, padding=(4, 2))
        nav.pack(fill="x")
        for action, label in (("all","选组"),("invert","反选"),("clear","取消")):
            ttk.Button(nav, text=label, width=5, command=lambda tag=action:self._select_group(tag)).pack(side="left")
        body = ttk.Frame(self.left)
        body.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(body)
        scroll.pack(side="right", fill="y")
        xscroll = ttk.Scrollbar(body, orient="horizontal")
        xscroll.pack(side="bottom", fill="x")
        self.tree = ttk.Treeview(body, show="tree", selectmode="extended",
                                yscrollcommand=scroll.set, xscrollcommand=xscroll.set)
        self.tree.column("#0", width=245, minwidth=150, stretch=False)
        self.tree.pack(fill="both", expand=True)
        scroll.config(command=self.tree.yview)
        xscroll.config(command=self.tree.xview)
        self.tree.bind("<Control-a>", lambda event: (self._select_group("all"), "break")[-1])
        self.tree.bind("<Motion>", self._resource_name, add="+")
        self.tree.bind("<<TreeviewSelect>>", self._selection)
        self.tree.bind("<Double-1>", self._double)
        self.tree.bind("<Button-3>", self._context)
        self.tabs = ttk.Notebook(center)
        self.tabs.pack(fill="both", expand=True)
        self.plot_tab, self.data_tab, self.result_tab, self.eln_tab, self.fit_tab = [ttk.Frame(self.tabs) for _ in range(5)]
        for label, frame in zip(("曲线工作区", "数据", "分析结果", "实验记录", "标曲"),
                                (self.plot_tab, self.data_tab, self.result_tab, self.eln_tab,self.fit_tab)):
            self.tabs.add(frame, text=label)
        self._plot_widget()
        self.grid_table = tree_table(self.data_tab, ["序号", "X", "Y", "质量"], [75, 145, 145, 135])
        result_actions = ttk.Frame(self.result_tab, padding=3)
        result_actions.pack(fill="x")
        ttk.Button(result_actions, text="分析历史…", command=self.show_history).pack(side="left")
        ttk.Button(result_actions, text="更新当前分析", command=self.analyze).pack(side="left", padx=4)
        self.fit_caption = ttk.Label(self.fit_tab, text="尚无标准曲线", wraplength=480)
        self.fit_caption.pack(anchor="w", padx=6, pady=5)
        self.fit_table = tree_table(self.fit_tab, ["变换后 X", "实测响应", "拟合值", "残差"], [140]*4)
        self.results_table = tree_table(self.result_tab,
            ["曲线", "点数", "均值", "SD", "RSD (%)", "最小", "最大", "斜率", "积分", "漂移", "残差 SD", "变化量", "单点", "单位", "状态", "运行编号"],
            [165] + [89] * 13 + [145, 240])
        self.eln_table = tree_table(self.eln_tab, [a[1] for a in ELN], [125] * len(ELN))
        self.eln_table.bind("<Double-1>", lambda e: self.edit_experiment(self.eln_table.identify_row(e.y))
                            if self.eln_table.identify_region(e.x, e.y) == "cell" else None, add="+")
        self._properties()
        header = ttk.Frame(bottom, padding=(6, 3))
        header.pack(fill="x")
        ttk.Label(header, text="运行日志与质量提示", style="Section.TLabel").pack(side="left")
        self.cancel_button = ttk.Button(header, text="取消任务", state="disabled", command=self.cancel, width=8)
        self.cancel_button.pack(side="right")
        self.progress = ttk.Progressbar(header, length=142, mode="indeterminate")
        self.progress.pack(side="right", padx=6)
        self.console = tk.Text(bottom, height=3, state="disabled", wrap="word", bg="white", fg="#334d64",
                               font=("Microsoft YaHei UI", 9), relief="flat", padx=8, pady=5)
        self.console.pack(fill="both", expand=True)
        self.after_idle(self._positions)

    def _positions(self):
        if self.panes.winfo_width() < 600 or self.vpanes.winfo_height() < 400:
            self.after(60, self._positions)
            return
        self.panes.sashpos(0, max(160, min(230, self.winfo_width() // 6)))
        self.panes.sashpos(1, self.winfo_width() - max(250, min(310, self.winfo_width() // 4)))
        self.vpanes.sashpos(0, max(325, self.vpanes.winfo_height() - 110))

    def _plot_widget(self):
        nav = ttk.Frame(self.plot_tab, padding=(5, 3))
        nav.pack(fill="x")
        self.fig = Figure(figsize=(5, 3.8), dpi=96, facecolor="white", layout="constrained")
        self.ax = self.fig.subplots()
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.plot_tab)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self.nav = NavigationToolbar2Tk(self.canvas, nav, pack_toolbar=False)
        self.nav.pack_forget()
        for name, action in [("全图", self.full_plot), ("平移", self.pan), ("框选放大", self.zoom),
                             ("拖选区间", self.pick_interval), ("线条", self.series_editor)]:
            ttk.Button(nav, text=name, command=action, width=8).pack(side="left", padx=1)
        self.readout = ttk.Label(self.plot_tab, text="滚轮缩放  ·  拖选区间后点击「分析」", style="Hint.TLabel")
        self.readout.pack(fill="x", padx=6, pady=3)
        self.canvas.mpl_connect("motion_notify_event", self._mouse)
        self.canvas.mpl_connect("scroll_event", self._wheel)
        self.cursor = self.span = None

    def _field(self, box, key, label, value="", choices=None, style=False):
        row = ttk.Frame(box)
        row.pack(fill="x", pady=2)
        ttk.Label(row, text=label, width=11).pack(side="left")
        v = ParamVar(self, str(value), key if not style else "")
        if choices:
            labels = v.labels
            item = ttk.Combobox(row, textvariable=v, values=[labels.get(vv, vv) for vv in choices],
                                width=10, state="readonly")
        else:
            item = ttk.Entry(row, textvariable=v, width=10)
        item.pack(side="left", fill="x", expand=True)
        (self.style_vars if style else self.params)[key] = v

    def _properties(self):
        nb = ttk.Notebook(self.right)
        nb.pack(fill="both", expand=True)
        def section(title):
            frame = ttk.Frame(nb)
            nb.add(frame, text=title)
            surface = tk.Canvas(frame, highlightthickness=0, bg="#f4f7fa", width=200, height=180)
            scroll = ttk.Scrollbar(frame, orient="vertical", command=surface.yview)
            scroll.pack(side="right", fill="y")
            surface.pack(fill="both", expand=True)
            surface.configure(yscrollcommand=scroll.set)
            inner = ttk.Frame(surface, padding=(6, 6))
            sid = surface.create_window(0, 0, window=inner, anchor="nw")
            surface.bind("<Configure>", lambda e: surface.itemconfigure(sid, width=e.width))
            inner.bind("<Configure>", lambda e: surface.configure(scrollregion=surface.bbox("all")))

            def wheel(event):
                if (event.widget is surface or str(event.widget).startswith(str(inner) + ".")
                        or event.widget is inner):
                    if inner.winfo_height() > surface.winfo_height():
                        surface.yview_scroll(-1 if event.delta > 0 else 1, "units")
            self.bind("<MouseWheel>", wheel, add="+")
            return inner

        params = section("分析参数")
        styles = section("图形样式")
        self.info = ttk.Label(params, text="请导入或选择数据", style="Hint.TLabel", wraplength=240)
        self.info.pack(anchor="w", pady=(0, 5))
        self.snap = tk.BooleanVar(self, False)
        ttk.Checkbutton(params, text="拖选吸附：首条可见曲线", variable=self.snap).pack(anchor="w", pady=(0,4))
        ttk.Label(params, text="时间窗口与端点", style="Section.TLabel").pack(anchor="w")
        self._field(params, "start", "区间起点")
        self._field(params, "end", "区间终点")
        self._field(params, "read_time", "指定读点")
        self._field(params, "closed", "端点规则", "both", ["both", "right"])
        ttk.Label(params, text="信号预处理", style="Section.TLabel").pack(anchor="w", pady=(4,0))
        self._field(params, "smooth", "平滑方法", "none", ["none", "mean", "median", "savgol"])
        self._field(params, "width", "窗宽（点）", "11")
        self._field(params, "degree", "多项式阶次", "2")
        self._field(params, "baseline", "扣除基线", "none", ["none", "initial"])
        ttk.Label(params, text="统计、标曲与工作流", style="Section.TLabel").pack(anchor="w", pady=(4,0))
        self._field(params, "mean_floor", "RSD 均值下限", "0")
        self._field(params, "model", "标曲类型", "linear", ["linear", "log10", "weighted"])
        self.limits = {}
        for name, action in [("更新分析", self.analyze), ("稳态判据…", self.thresholds), ("生成标曲", self.calibrate),
                             ("保存工作流", self.save_workflow), ("应用工作流", self.apply_workflow)]:
            b = ttk.Button(params, text=name, command=action, style="Accent.TButton" if name == "更新分析" else "TButton")
            b.pack(fill="x", pady=2)
            self.buttons[name] = b
        self.summary = ttk.Label(params, text="", wraplength=232, style="Section.TLabel", justify="left")
        self.summary.pack(fill="x", pady=6)
        for key, label, default in [
            ("title", "图标题", ""), ("xlabel", "X 轴标题", ""), ("ylabel", "Y 轴标题", ""),
            ("font", "字体", "Microsoft YaHei"), ("fontsize", "字号", "10"), ("linewidth", "线宽", "1.5"),
            ("dpi", "导出 DPI", "300"), ("width", "宽度 (in)", "6.2"), ("height", "高度 (in)", "4.0"),
            ("background", "背景色", "#ffffff"),
        ]:
            self._field(styles, key, label, default, style=True)
        self._field(styles, "legend", "显示图例", "是", ["是", "否"], True)
        for name, action in [("应用样式", self.style_apply), ("坐标轴范围…", self.style_editor),
                             ("当前曲线设置…", self.series_editor), ("导出图形", self.export_plot)]:
            b = ttk.Button(styles, text=name, command=action)
            b.pack(fill="x", pady=2)
            self.buttons[name] = b
        self._defaults = {k: v.get() for k, v in self.params.items()}
        self._style_default = {k: v.get() for k, v in self.style_vars.items()}
        for var in self.params.values():
            var.trace_add("write", self._form_changed)

    def report_callback_exception(self, typ, exc, tb):
        try:
            self.log(f"未执行：{exc}")
            messagebox.showerror("操作未完成", str(exc), parent=self)
        except tk.TclError:
            pass

    def log(self, text):
        self.console.config(state="normal")
        self.console.insert("end", datetime.now().strftime("%H:%M:%S  ") + str(text) + "\n")
        self.console.see("end")
        self.console.config(state="disabled")

    def _title(self):
        title = self.data["name"]
        self.title(f"{'* ' if self.dirty else ''}{title}   |   ElectroChem Lab")
        self.status.config(text=f"  {title}     /     {len(self.data['experiments'])} 个实验     ·     "
                                f"{len(self.data['datasets'])} 条数据      |      "
                                f"{'未保存' if self.dirty or self.path is None else '已保存'}      |      仅本地")

    def _change(self, what):
        if self._busy:
            raise ValueError("当前任务尚未结束，不能修改工程；可先取消。")
        self._undo = (self._undo + [state.snapshot(self.data)])[-8:]
        self._redo.clear()
        self.data["history"].append({"event": what, "at": datetime.now().isoformat(timespec="seconds")})
        self._mark()

    def _mark(self):
        self.dirty = True
        self._title()
        if self._recover_timer:
            self.after_cancel(self._recover_timer)
        self._recover_timer = self.after(2000, self._autosave)

    def _autosave(self):
        self._recover_timer=None
        if not self.dirty:
            return
        if self._recover_job is not None:
            self._recover_timer=self.after(200,self._autosave)
            return
        captured=state.snapshot(self.data)
        target=self._recovery
        job={"lock":threading.Lock(),"cancel":False,"done":False,"prepared":None,"error":None}
        self._recover_job=job
        def worker():
            staged=error=None
            try:
                staged=project._prepare_save(captured,target,draft=True)
            except Exception as exc:  # worker must signal all unexpected serialization failures
                error=exc
            with job["lock"]:
                if job["cancel"]:
                    project._discard_save(staged)
                    return
                job.update(done=True,prepared=staged,error=error)
        def finish():
            self._recover_poll=None
            if self._recover_job is not job:
                return
            with job["lock"]:
                done,staged,error=job["done"],job["prepared"],job["error"]
            if not done:
                self._recover_poll=self.after(65,finish)
                return
            self._recover_job=None
            try:
                if error is not None:
                    raise error
                if self.dirty and self.data["id"]==captured["id"]:
                    project._publish_save(self.data,staged,draft=True)
                else:
                    project._discard_save(staged)
            except (ValueError,OSError,TypeError,ArithmeticError) as exc:
                self.log(f"恢复副本未更新，请手动保存：{exc}")
        threading.Thread(target=worker,daemon=True,name="eclab-autosave").start()
        self._recover_poll=self.after(65,finish)

    def _stop_autosave(self):
        for name in ("_recover_timer","_recover_poll"):
            timer=getattr(self,name,None)
            if timer:
                self.after_cancel(timer)
                setattr(self,name,None)
        job=self._recover_job
        self._recover_job=None
        if job is not None:
            with job["lock"]:
                job["cancel"]=True
                staged=job["prepared"]
                job["prepared"]=None
            try:
                project._discard_save(staged)
            except OSError:
                pass

    def _clear_recovery(self):
        self._stop_autosave()
        try:
            project.clear_recovery(self.data,self._recovery)
        except (OSError,ValueError):
            pass

    def restore(self):
        if not self._recovery.is_file():
            return self.log("未找到自动恢复副本。")
        if not self.dirty and messagebox.askyesno("恢复项目", "发现未保存的本地副本，是否恢复？", parent=self):
            self._adopt(project.load_recovery(self._recovery), None)
            self._mark()
        else:
            self.log("未打开恢复副本；要恢复，请在新建项目之前点击 文件 → 恢复临时副本。")

    def undo(self):
        if self._undo and not self._busy:
            self._redo.append(self.data)
            self.data = state.restore_snapshot(self.data, self._undo.pop())
            self._mark()
            self._rebuild()

    def redo(self):
        if self._redo and not self._busy:
            self._undo.append(self.data)
            self.data = state.restore_snapshot(self.data, self._redo.pop())
            self._mark()
            self._rebuild()

    def _can_leave(self):
        if self._busy:
            self.log("请等待当前任务完成或先取消。")
            return False
        if not self.dirty:
            return True
        answer = messagebox.askyesnocancel("未保存的项目", "离开前要保存当前更改吗？", parent=self)
        if answer is None:
            return False
        if answer:
            return bool(self.save_project())
        self._clear_recovery()
        return True

    def close_window(self):
        if self._can_leave():
            self.destroy()

    def destroy(self):
        self._stop_autosave()
        view=getattr(self,"_view_refresh",None)
        if view is not None:
            view.disconnect()
        # Cancel only callbacks owned by this toplevel, including the MPL idle draw.
        for obj, attr in ((self,"_recover_timer"),(self,"_validity_timer"),
                          (getattr(self,"canvas",None),"_idle_draw_id")):
            timer = getattr(obj,attr,None)
            if timer:
                try:
                    scheduler = obj.get_tk_widget() if attr == "_idle_draw_id" else self
                    scheduler.after_cancel(timer)
                except tk.TclError:
                    pass
                setattr(obj,attr,None)
        super().destroy()

    def _recent_save(self):
        if self.path:
            self._recent = ([str(self.path)] + [x for x in self._recent if x != str(self.path)])[:8]
            try:
                self._original_state.mkdir(parents=True, exist_ok=True)
                (self._original_state / "recent.json").write_text(json.dumps(self._recent, ensure_ascii=False), "utf-8")
            except OSError as exc:
                self.log(f"最近文件列表不可写：{exc}")
            self._recent_menu()

    def _adopt(self, data, path):
        self._stop_autosave()
        self.data = data
        self._history_ref = None
        self.path = Path(path) if path else None
        self.dirty = False
        self._undo.clear()
        self._redo.clear()
        self._recent_save()
        self._rebuild(selected=data["settings"].get("selection",[]))

    def new_project(self, name=None):
        name = name or simpledialog.askstring("新建项目", "项目名称", parent=self)
        if name and self._can_leave():
            self._adopt(project.new_project(name), None)
            self._mark()

    def rename_project(self):
        name = simpledialog.askstring("重命名项目", "项目名称", initialvalue=self.data["name"], parent=self)
        if name and name.strip():
            self._change("项目更名")
            self.data["name"] = name.strip()
            self._rebuild()

    def demo(self):
        from .demo import create_demo
        if not self._can_leave():
            return
        directory = filedialog.askdirectory(title="选择合成示例保存位置", parent=self)
        if directory:
            self._adopt(*create_demo(Path(directory), batch=1))
            self.log("仅为合成示例，不能用于真实科研结论。")

    def open_project(self, path=None):
        path = path or filedialog.askopenfilename(parent=self, title="打开项目", filetypes=PROJECT_TYPES)
        if path and self._can_leave():
            self._adopt(project.load_project(path), path)
            self.log("已打开本地项目，未访问外部数据源。")

    def save_project(self, path=None):
        if self._busy:
            return self.log("请等待任务完成。")
        target = path or self.path
        if not target:
            return self.save_as()
        self.data["settings"]["selection"] = [ds["id"] for ds in self.selected()]
        self.data["settings"]["mode"] = "raw" if self._history_ref else self._mode
        self._save_form()
        project.save_project(self.data, target)
        self.path = Path(target)
        self.dirty = False
        self._clear_recovery()
        self._recent_save()
        self._title()
        self.log(f"保存完成：{self.path.name}")
        return True

    def save_as(self):
        target = filedialog.asksaveasfilename(parent=self, title="另存为项目", defaultextension=".eclab",
                                               filetypes=PROJECT_TYPES)
        if target:
            return self.save_project(target)
        return False

    def selected(self):
        keys = set(self.tree.selection())
        return [ds for ds in self.data["datasets"] if ds["id"] in keys]

    def require_selection(self):
        selected = self.selected()
        if not selected:
            raise ValueError("请在左侧选择至少一条曲线；可按 Ctrl 多选。")
        return selected

    def _exp(self, ds):
        return next((x for x in self.data["experiments"] if x["id"] == ds.get("experiment_id")), {})

    def _dataset(self, ds):
        return state.dataset(self.data, ds)

    def _rebuild(self, selected=None):
        before=self.tree.selection()
        self._refreshing = True
        self._history_ref = None
        for key in self._tree_nodes:
            if self.tree.exists(key):
                self.tree.delete(key)
        self._tree_nodes.clear()
        self.tree.delete(*self.tree.get_children())
        self.eln_table.delete(*self.eln_table.get_children())
        self.tree.insert("", "end", iid="@root", text=self.data["name"], open=True)
        e = self.data["experiments"]
        groups = list(dict.fromkeys(self.data["groups"] + [p.get("group") or "" for p in e]))
        for j, g in enumerate(groups):
            k = f"@g{j}"
            self.tree.insert("@root", "end", iid=k, text=g or "未分组实验", open=True)
            for exp in e:
                if (exp.get("group") or "") == g:
                    self.tree.insert(k, "end", iid=exp["id"], text="实验 · " + (exp.get("name") or "未命名实验"), open=True)
                    self.eln_table.insert("", "end", iid=exp["id"], values=[exp.get(s[0]) for s in ELN])
        ds_list = self.data["datasets"]
        if not ds_list or any(not ds.get("experiment_id") for ds in ds_list):
            self.tree.insert("@root", "end", iid="@loose", text="未关联数据", open=True)
        for ds in ds_list:
            flag = "!  " if ds.get("warnings") else ""
            parent = ds.get("experiment_id") or "@loose"
            self.tree.insert(parent, "end", iid=ds["id"], text=flag + "数据 · " + ds["name"])
            self._tree_nodes[ds["id"]] = parent
        self.tree.insert("@root", "end", iid="@results", text=f"分析结果  ({len(self.data['results'])})")
        settings = self.data["settings"]
        saved = selected if selected is not None else (before or settings.get("selection", []))
        keys = [d["id"] for d in ds_list if d["id"] in saved] or [d["id"] for d in ds_list[:1]]
        if keys:
            self.tree.selection_set(keys)
            self.tree.focus(keys[0])
        self._mode = settings.get("mode", "raw")
        for key, var in self.params.items():
            var.set(settings.get("form", {}).get(key, self._defaults[key]))
        self.limits = deepcopy(settings.get("limits", {}))
        self._load_style_values(settings.get("style", {}))
        self._title()
        self._results_refresh()
        self._refreshing = False
        self._filter_tree()
        self._selection(restore=True)
        self.tabs.select(self.plot_tab)

    def _selection(self, event=None, *, restore=False):
        if self._refreshing:
            return
        cur = self.tree.selection()
        if "@results" in cur:
            self.show_results()
            return
        selected = self.selected()
        self.tree_selected.config(text=f"已选 {len(selected)} 条")
        self._snap_axis = None
        if not selected:
            self.info.config(text="选择实验或曲线")
            self._clear_raw_table()
            self.summary.config(text="未选曲线")
            if not restore:
                self._history_ref = None
                self._mode = "raw"
                self._render()
            if any(e["id"] in cur for e in self.data["experiments"]):
                self.tabs.select(self.eln_tab)
                self.eln_table.selection_set([e["id"] for e in self.data["experiments"] if e["id"] in cur])
            if not self.data["datasets"] and restore:
                self._render()
            return
        ds = selected[0]
        key = tuple(d["id"] for d in selected)
        if event and key == getattr(self, "_selection_key", None):
            return
        self._selection_key = key
        self._clear_raw_table()
        self.grid_table.heading("c1", text=f"{ds.get('x_label') or 'X'} ({ds.get('x_unit') or '未标注'})")
        self.grid_table.heading("c2", text=f"{ds.get('y_label') or 'Y'} ({ds.get('y_unit') or '未标注'})")
        self.grid_table.set_curve(ds["x"], ds["y"])
        saved_form = self.data["settings"].get("form", {})
        missing = [k for k in ("start", "end") if k not in saved_form and not self.params[k].get()]
        if missing:
            times = finite_axis(ds)
            if times:
                auto = {"start":min(times), "end":max(times)}
                self._refreshing = True
                try:
                    for k in missing:
                        self.params[k].set(str(auto[k]))
                finally:
                    self._refreshing = False
        self.info.config(text=f"{len(selected)} 条已选 · {len(ds['x'])} 点  {ds.get('method','')}\n"
                         f"X: {ds.get('x_unit') or '?'}    Y: {ds.get('y_unit') or '?'}")
        if not restore:
            self._mode = "raw"
            self._history_ref = None
        self._refresh_validity(render=False)
        self._render()
        if ds.get("warnings"):
            self.log(" · ".join(map(str, ds["warnings"][:4])))

    def _resource_name(self, event):
        key = self.tree.identify_row(event.y)
        text = self.tree.item(key, "text") if key else ""
        self.tree_selected.config(text=f"已选 {len(set(self.tree.selection()) & self._tree_nodes.keys())} 条"
                                       if not text else f"{len(self.selected())} 条已选 · {text[:45]}")

    def _filter_tree(self, *_):
        if self._refreshing or not hasattr(self, "tree"):
            return
        needle = self.query.get().strip().casefold()
        field = self.filter_key.get()
        selected = set(self.tree.selection())
        exp_by_id = {e["id"]:e for e in self.data["experiments"]}
        for ds in self.data["datasets"]:
            key = ds["id"]
            if key not in self._tree_nodes:
                continue
            exp = exp_by_id.get(ds.get("experiment_id"), {})
            meta = ds.get("metadata") or {}
            fields = {"分组":exp.get("group") or meta.get("group"),
                      "批次":exp.get("batch_id") or meta.get("batch_id") or meta.get("batch"),
                      "分析物":exp.get("analyte") or meta.get("analyte"),
                      "方法":ds.get("method") or exp.get("method")}
            values = [ds["name"], exp.get("name"), *fields.values()] if field == "全部" else [fields.get(field)]
            if not needle or any(needle in str(v).casefold() for v in values if v):
                self.tree.reattach(key, self._tree_nodes[key], "end")
            else:
                if key in selected:
                    self.tree.selection_remove(key)
                self.tree.detach(key)

    def _select_group(self, action):
        def descendants(node):
            if node in self._tree_nodes:
                yield node
            else:
                for child in self.tree.get_children(node):
                    yield from descendants(child)
        current = self.tree.focus() or "@root"
        parent = self.tree.parent(current) if current in self._tree_nodes else current
        if action == "clear":
            self.tree.selection_remove(self.tree.selection())
            return "break"
        group = list(descendants(parent or "@root"))
        selection = set(self.tree.selection())
        keys = group if action == "all" else [k for k in group if k not in selection]
        self.tree.selection_set(keys)
        return "break"

    def _clear_raw_table(self):
        self.grid_table.clear()

    def _double(self, event):
        key = self.tree.identify_row(event.y)
        if any(e["id"] == key for e in self.data["experiments"]):
            self.edit_experiment(key)
        elif any(d["id"] == key for d in self.data["datasets"]):
            self.series_editor()

    def _context(self, event):
        key = self.tree.identify_row(event.y)
        if key and key not in self.tree.selection():
            self.tree.selection_set(key)
        menu = tk.Menu(self, tearoff=False)
        for label, action in [("编辑实验", self.edit_experiment), ("关联实验", self.link_experiment),
                              ("显示与样式", self.series_editor), ("分析", self.analyze),
                              ("重新定位来源", self.relocate)]:
            menu.add_command(label=label, command=action)
        menu.tk_popup(event.x_root, event.y_root)

    def _experiment(self):
        key = self.tree.focus()
        choices = self.selected()
        if choices:
            return self._exp(choices[0])
        return next((x for x in self.data["experiments"] if x["id"] == key), {})

    def _eln_form(self, current):
        fields = list(ELN)
        fields[1] = ("group", "分组", self.data["groups"])
        values = dict(current)
        if isinstance(values.get("custom"), dict):
            values["custom"] = json.dumps(values["custom"], ensure_ascii=False)
        result = prompt(self, "实验记录", fields, values, help_text="可暂不填全；定量、独立重复与批次推断需要额外证据。")
        if result:
            if result["custom"]:
                obj = json.loads(result["custom"])
                if not isinstance(obj, dict):
                    raise ValueError("自定义字段应为 JSON 对象")
                result["custom"] = obj
            if result["concentration"]:
                result["concentration"] = float(result["concentration"])
            if result["weight"]:
                result["weight"] = float(result["weight"])
        return result

    def new_experiment(self, values=None):
        record = self._eln_form(values or {})
        if record:
            self._change("新建实验")
            self.data["experiments"].append(project.new_experiment(**record))
            self._rebuild()
            self.tabs.select(self.eln_tab)

    def edit_experiment(self, eid=None):
        exp = next((e for e in self.data["experiments"] if e["id"] == eid), {}) if eid else self._experiment()
        if not exp:
            return self.log("请先在左侧选择一条实验记录。")
        record = self._eln_form(exp)
        if record:
            self._change("编辑实验")
            exp.update(record)
            self._rebuild()
            self.tabs.select(self.eln_tab)
            self.log("已编辑实验。历史分析保留原条件；受影响的结果需重新计算。")

    def new_group(self):
        name = simpledialog.askstring("新建分组", "分组名称", parent=self)
        if name and name.strip() and name not in self.data["groups"]:
            self._change("新建分组")
            self.data["groups"].append(name.strip())
            self._rebuild()

    def link_experiment(self):
        datasets = self.require_selection()
        names = {f"{i+1}: {e.get('name')}": e for i, e in enumerate(self.data["experiments"])}
        if not names:
            return self.log("先创建实验记录，再关联选中的数据。")
        result = prompt(self, "关联实验", [("exp", "目标实验", list(names))])
        if result and result["exp"] in names:
            self._change("关联实验")
            for ds in datasets:
                ds["experiment_id"] = names[result["exp"]]["id"]
            self._rebuild([d["id"] for d in datasets])

    def common_fields(self):
        sel = set(self.tree.selection()) | {ds.get("experiment_id") for ds in self.selected()}
        exps = [e for e in self.data["experiments"] if e["id"] in sel]
        if not exps:
            return self.log("请多选实验或已关联数据。")
        result = prompt(self, "批量填写共同条件", [("group", "分组", self.data["groups"]), ("batch_id", "制备批次"),
                        ("date", "日期"), ("analyte", "分析物"), ("method", "方法"), ("instrument", "仪器参数")],
                        help_text="仅替换非空字段。不会批量填写电极身份、浓度或独立性。")
        if result:
            self._change("共同条件")
            for e in exps:
                e.update({k: v for k, v in result.items() if v})
            self._rebuild()

    def save_eln_template(self):
        exp = self._experiment()
        if not exp:
            return self.log("请选择已建实验。")
        name = simpledialog.askstring("保存实验模板", "模板名", parent=self)
        if name:
            self._change("保存实验模板")
            self.data["templates"][name] = {k: exp.get(k, "") for k in ("purpose", "method", "instrument", "preparation")}

    def _pick_name(self, items, title):
        if not items:
            raise ValueError("无可用模板，请先创建或导入。")
        names = list(items)
        answer = prompt(self, title, [("name", "模板", names)], {"name": names[0]})
        if answer:
            return items[answer["name"]]

    def use_eln_template(self):
        values = self._pick_name(self.data["templates"], "实验模板")
        if values:
            self.new_experiment(values)

    def relocate(self):
        ds = self.require_selection()[0]
        path = filedialog.askopenfilename(title="仅接受同一 SHA-256 的原始文件", parent=self)
        if path:
            candidate = deepcopy(ds)
            project.relocate_source(candidate, path)
            self._change("重新定位同一来源")
            ds.update(candidate)
            self.log("新位置与原文件内容摘要一致。")

    def dropped(self, files):
        if len(files) == 1 and Path(files[0]).suffix.lower() == ".eclab":
            return self.open_project(files[0])
        paths = []
        for entry in files:
            p = Path(entry)
            paths.extend(self._folder_paths(p) if p.is_dir() else [p])
        self.import_paths(paths)

    @staticmethod
    def _folder_paths(folder):
        return sorted(p for p in Path(folder).iterdir() if p.is_file()
                      and p.suffix.lower() in (".txt", ".csv", ".tsv", ".xlsx") and not p.name.startswith("~$"))

    def choose_files(self):
        self.import_paths(filedialog.askopenfilenames(parent=self, filetypes=IMPORT_TYPES))

    def map_files(self):
        self.import_paths(filedialog.askopenfilenames(parent=self, filetypes=IMPORT_TYPES), preview=True)

    def choose_folder(self):
        folder = filedialog.askdirectory(parent=self)
        if folder:
            self.import_paths(self._folder_paths(folder))

    def import_paths(self, paths, preview=False):
        tasks = []
        batch_map = None
        for path in paths:
            mapping = batch_map
            if preview and batch_map is None:
                suggestion = mapping_dialog(self, path)
                if not suggestion:
                    return
                mapping, reuse = suggestion
                if reuse:
                    batch_map = mapping
            tasks.append((path, mapping))
        if tasks:
            self._jobs(tasks, lambda pair: importer.read_dataset(*pair), self._imported)

    def _imported(self, rows):
        if not rows:
            return
        self._change("导入原始文件")
        seen = {ds.get("source", {}).get("sha256") for ds in self.data["datasets"]}
        for ds in rows:
            sha = ds.get("source", {}).get("sha256")
            if sha and sha in seen:
                self.log(f"{ds['name']} 与已有来源 SHA-256 一致；保留映射，不能当成新的独立采集。")
            seen.add(sha)
            self.data["datasets"].append(ds)
        self._rebuild([rows[0]["id"]])
        self.log(f"导入 {len(rows)} 条。不能确定列或单位时，请使用「列映射」。")

    def cancel(self):
        if self._busy:
            self._cancel.set()
            self.log("正在取消，当前文件处理完成后停止。")

    def _jobs(self, jobs, action, done, *, atomic=False):
        if self._busy:
            return self.log("已有运行中的任务。")
        self._busy = True
        origin = self.data
        self.cancel_button.configure(state="normal")
        self.progress.configure(mode="determinate", value=0, maximum=max(1, len(jobs)))
        q = queue.Queue()
        self._cancel = threading.Event()
        def worker():
            rows, errors = [], []
            for i, item in enumerate(jobs):
                if self._cancel.is_set():
                    break
                try:
                    rows.append(action(item))
                except Exception as exc:
                    name = item.get("name") if isinstance(item, dict) else Path(item[0]).name
                    errors.append(f"{name}：{exc}")
                q.put(i + 1)
            q.put((rows, errors))
        def poll():
            while not q.empty():
                v = q.get()
                if isinstance(v, int):
                    self.progress.configure(value=v)
                    continue
                self._busy = False
                self.cancel_button.configure(state="disabled")
                rows, errors = v
                for error in errors:
                    self.log(error)
                if self._cancel.is_set():
                    self.log("任务已取消，未写入此次处理结果。")
                elif self.data is not origin:
                    self.log("工程已切换，未写入此次结果。")
                elif atomic and errors:
                    self.log("本轮有曲线失败，未更改当前工程的参数或结果。")
                else:
                    done(rows)
                return
            self.after(48, poll)
        threading.Thread(target=worker, daemon=True).start()
        self.after(35, poll)

    def thresholds(self):
        labels = [("limit_unit", "响应单位（斜率按单位/s）",
                   [k for k in SCALES if dimension(k) in ("current","voltage")]),
                  ("max_abs_slope", "斜率绝对值上限"), ("max_noise_sd", "残差 SD 上限"),
                  ("min_duration_s", "最短时长 (s)")]
        initial = dict(self.limits)
        if not initial.get("limit_unit"):
            axes = self.selected()
            if axes and not self.limits:
                initial["limit_unit"] = normalize(axes[0].get("y_unit"))
        chosen = prompt(self, "稳定性判据", labels, initial,
            help_text="斜率单位为所选响应单位/s，噪声与响应同单位。跨相同量纲换算，电流和电位不混用。三个数值留空可关闭。旧版无单位判据必须确认单位后才可计算。")
        if chosen is not None:
            values={k:float(chosen[k]) for k in analysis.LIMIT_VALUES if chosen.get(k) not in (None,"")}
            if values:
                unit=chosen.get("limit_unit", initial.get("limit_unit"))
                if not unit:
                    raise ValueError("请明确选择稳定性判据的响应单位，不能从旧数值推断。")
                values=analysis.bind_limits(values,unit,"s")
            self._change("稳定性参数")
            self.limits=values
            self._save_form()
            self._refresh_validity()

    def _analysis_options(self):
        result = {}
        for k, v in self.params.items():
            s = v.get().strip()
            if k == "model" or not s:
                continue
            if k in ("width", "degree"):
                result[k] = int(s)
            elif k in ("start", "end", "read_time", "mean_floor"):
                result[k] = float(s)
            else:
                result[k] = s
        return {**result, **self.limits}

    def _save_form(self):
        self.data["settings"]["form"] = {k: var.get() for k, var in self.params.items()}
        self.data["settings"]["limits"] = dict(self.limits)

    def _form_changed(self, *_):
        if self._refreshing:
            return
        self._save_form()
        if self.path is not None or self.data["datasets"]:
            self._mark()
        if self._validity_timer is None:
            self._validity_timer = self.after_idle(self._refresh_validity)

    def _checked_options(self):
        opts = self._analysis_options()
        if any(k in opts for k in analysis.LIMIT_VALUES) and not (
                opts.get("limit_unit") and opts.get("limit_time_unit") == "s"):
            raise ValueError("旧版手动稳定性判据未绑定单位；请打开「稳态判据」确认或清空再计算。")
        if any(isinstance(v, float) and not isfinite(v) for v in opts.values()):
            raise ValueError("区间及判据必须是有限值。")
        return opts

    def _refresh_validity(self, *, render=True):
        self._validity_timer = None
        opts = self._safe_options()
        rows = self._latest()
        selected_ids = {d["id"] for d in self.selected()}
        chosen = [r for r in rows if not selected_ids or r["dataset_id"] in selected_ids]
        if chosen:
            statuses = sorted({state.status(self.data, row, opts) for row in chosen})
            if opts is None:
                statuses = ["参数无效，需更新"]
            self.summary.config(text="  ·  ".join(statuses) + "\n" + self._stats_summary(chosen))
        else:
            self.summary.config(text="尚无当前分析；选择曲线后点击「更新分析」。")
        fit = self.data["settings"].get("fit")
        if fit:
            validity = state.fit_status(self.data, opts, self._model(), ids=self._fit_selection()) if opts is not None else "参数无效"
            self.summary.config(text=self.summary.cget("text") + f"\n标曲：{validity}")
        if self.limits:
            unit=self.limits.get("limit_unit")
            hint=f"稳定性门槛：{unit}/s、{unit}、s" if unit else "旧稳定性门槛未绑定单位；请重新确认。"
            self.summary.config(text=self.summary.cget("text")+"\n"+hint)
        if not self._refreshing:
            self._results_refresh(opts)
            self._update_fit_table()
        if render and not self._history_ref and self._mode in ("fit", "residual", "compare"):
            self._render()

    def _safe_options(self):
        try:
            return self._checked_options()
        except (TypeError, ValueError):
            return None

    def _stats_summary(self, rows):
        r = rows[0]
        c = analysis.sample_counts(rows)
        xu = r.get("x_unit") or "未标注"
        slopeunit = r.get("slope_unit") or (f"{r['unit']}/{xu}" if r.get("unit") and r.get("x_unit") else "单位未确认")
        parts = [f"{c['curves']} 条曲线 · {c['points']} 个纳入点（非重复数）",
                 "采集 / 电极 / 批次：" + " / ".join(str(c.get(k)) if c.get(k) is not None else "未知"
                                                      for k in ("acquisitions", "electrodes", "batches")),
                 f"首条 {fmt(r.get('mean'))} {r.get('unit','')} · SD {fmt(r.get('sd'))} · RSD {fmt(r.get('rsd_pct'))}%",
                 f"范围 {fmt(r.get('min'))}–{fmt(r.get('max'))}；斜率 {fmt(r.get('slope'))} {slopeunit}"]
        if r.get("x"):
            actual = r["x"]
            p = (r.get("dependency") or {}).get("requested", {})
            parts.append(f"请求 {fmt(p.get('start'))}–{fmt(p.get('end'))} {xu}；纳入 {fmt(actual[0])}–{fmt(actual[-1])} {xu}")
            parts.append(f"端点规则：{PARAM_LABELS['closed'].get(p.get('closed','both'),'未知')}")
        if r.get("warnings"):
            parts.append("提示：" + "；".join(r["warnings"][:2]))
        return "\n".join(parts)

    def analyze(self):
        opts = self._checked_options()
        selected = [self._dataset(d) for d in self.require_selection()]
        form = {k: v.get() for k, v in self.params.items()}
        def completed(rows):
            if self._safe_options() != opts:
                return self.log("运行中参数已变化；未写入结果，请按当前参数重新计算。")
            self._analyzed(rows, opts, form)
        self._jobs(selected, lambda ds: analysis.analyze(ds, opts), completed)

    def _analyzed(self, rows, opts=None, form=None, template=None):
        if not rows:
            self.log("没有符合条件的曲线。请查看错误，确认区间与单位。")
            return
        if opts is None:
            opts = self._checked_options()
        if form is None:
            form = {k: v.get() for k, v in self.params.items()}
        self._change("应用工作流" if template else "分析选中区间")
        state.add_run(self.data, rows, opts, form, template)
        self._history_ref = None
        settings = self.data["settings"]
        self._refreshing = True
        try:
            self.limits = dict(settings.get("limits", {}))
            for k, var in self.params.items():
                var.set(settings["form"].get(k, self._defaults[k]))
        finally:
            self._refreshing = False
        self.tree.item("@results", text=f"分析结果  ({len(self.data['results'])})")
        self.log(f"已记录 {len(rows)} 条分析结果。统计点数不代表独立重复数。")
        self._refresh_validity(render=False)
        self.compare_plot()

    def _latest(self):
        return state.rows(self.data)

    def _results_refresh(self, opts=None):
        self.results_table.delete(*self.results_table.get_children())
        keys = ("name", "n", "mean", "sd", "rsd_pct", "min", "max", "slope", "integral", "drift", "noise_sd", "delta", "point", "unit")
        for row in reversed(self.data["results"]):
            marker = state.status(self.data, row, opts) if opts is not None else (
                "需检查当前参数" if row.get("run_id") == self.data["settings"].get("active_run") else "历史结果")
            self.results_table.insert("", "end", values=[row.get(k) for k in keys] + [marker, row.get("run_id")])
    def show_results(self):
        self.tabs.select(self.result_tab)

    def _update_fit_table(self):
        self.fit_table.delete(*self.fit_table.get_children())
        fit = self._fit_for_view()
        if not fit:
            last=self.data["settings"].get("fit")
            msg="未生成标曲。"
            if last:
                msg=(f"上次标曲：{len(last.get('dataset_ids',[]))} 条 · 运行 {last.get('run_id') or '旧版未记录'}。"
                     "当前选择或参数不可用；请重新拟合，或从「分析历史」查看旧组。")
            self.fit_caption.config(text=msg)
            return
        self.fit_caption.config(text=("历史标曲 · " if self._history_ref else "当前标曲 · ")
                                + fit["equation"] + f" · R² {fmt(fit.get('r2'))} · {len(fit.get('dataset_ids',[]))} 条"
                                + f" · 运行 {fit.get('run_id') or '旧版未记录'}")
        axes = analysis.calibration_axes(fit)
        caption = axes["x_label"] + (f" ({axes['x_unit']})" if axes.get("x_unit") else "")
        for i, label in enumerate((caption, f"响应 ({fit['unit']})",
                                   f"拟合 ({fit['unit']})", f"残差 ({fit['unit']})")):
            self.fit_table.heading(f"c{i}", text=label)
        for values in zip(fit["x"],fit["y"],fit["fitted"],fit["residuals"]):
            self.fit_table.insert("", "end", values=values)

    def show_fit_table(self):
        self._update_fit_table()
        self.tabs.select(self.fit_tab)

    def show_history(self):
        from .gui_history import show_history
        show_history(self)

    def _historical(self, kind, value):
        if kind == "fit":
            analysis.calibration_axes(value)
            mode = "fit"
        else:
            units = {(r.get("x_unit"),r.get("unit"),r.get("method")) for r in value}
            if len(units) != 1 or not all(r.get("x") and r.get("y") and r.get("x_unit") and r.get("unit") for r in value):
                raise ValueError("这些历史曲线没有一致单位或坐标；可查看详情和导出表格。")
            mode = "compare"
        self._history_ref = (kind, value)
        self._mode = mode
        self.tabs.select(self.plot_tab)
        self._render()

    def _model(self):
        return PARAM_VALUES["model"].get(self.params["model"].get(), self.params["model"].get())

    def _fit_selection(self):
        return {d["id"] for d in self.selected()}

    def _require_selected_fit(self):
        return state.require_fit(self.data, self._checked_options(), self._model(), ids=self._fit_selection())

    def calibrate(self):
        if self._busy:
            raise ValueError("分析任务未结束；完成后再拟合。")
        try:
            ids = {d["id"] for d in self.require_selection()}
            opts = self._checked_options()
            rows = state.require_current(self.data, opts, ids)
            if len(rows) < 2:
                raise ValueError("请先选择至少两条同条件、不同浓度的曲线并更新分析。")
            result = analysis.calibrate(rows, model=self._model())
            self._change("描述性标曲")
            state.add_fit(self.data, result, opts)
        except ValueError:
            prior = (self.data["settings"].get("fit") or {}).get("fit_id")
            if prior:
                self.data["settings"]["failed_fit_reference"] = prior
                self._history_ref = None
                self._mark()
                self._refresh_validity()
            raise
        self._history_ref = None
        self._save_form()
        self.log(f"{result['equation']}     R² = {fmt(result['r2'])}")
        for warning in result.get("warnings", []):
            self.log(warning)
        self.summary.config(text=f"R² = {fmt(result['r2'])}\n斜率 {fmt(result['slope'])} {result.get('slope_unit','')}")
        self.fit_plot()
        self._update_fit_table()

    def _fit_for_view(self):
        if self._history_ref and self._history_ref[0] == "fit":
            return self._history_ref[1]
        try:
            return self._require_selected_fit()
        except ValueError:
            return None

    def _series(self):
        if self._mode in ("fit", "residual"):
            fit = self._fit_for_view()
            if not fit:
                return []
            axes = analysis.calibration_axes(fit, residual=self._mode == "residual")
            if self._mode == "residual":
                return [dict(axes, x=fit["x"], y=fit["residuals"], kind="residual", label="Observed - fitted",
                             dataset_id=fit.get("fit_id"))]
            coords = sorted(zip(fit["x"], fit["fitted"]))
            return [dict(axes, x=fit["x"], y=fit["y"], label="Response", kind="scatter",
                         dataset_id=fit.get("fit_id")),
                    dict(axes, x=[v[0] for v in coords], y=[v[1] for v in coords], label="Fit", kind="fit",
                         dataset_id=fit.get("fit_id"))]
        if self._history_ref and self._history_ref[0] == "run":
            return [{"x": r["x"], "y": r["y"], "x_label":"Time" if r["x_unit"] in ("s","ms","min") else "X", "x_unit":r["x_unit"],
                     "y_label":"Response", "y_unit":r["unit"], "label":r["name"], "kind":"line",
                     "dataset_id":r.get("dataset_id"), "source_sha256":r.get("source_sha256")}
                    for r in self._history_ref[1]]
        selected = self._visible_datasets()
        dimensions = {(d.get("x_unit"), d.get("y_unit"), d.get("method")) for d in selected}
        if len(dimensions) > 1:
            self.log("所选方法或单位不一致，不能共用坐标轴；请分开查看。")
            return []
        series = []
        opts = self._safe_options()
        current = {r["dataset_id"]: r for r in self._latest()
                   if opts is not None and state.status(self.data, r, opts) == "当前有效"} if self._mode == "compare" else {}
        if self._mode == "compare" and not current:
            return []
        for ds in selected:
            options = self.data["settings"].get("lines", {}).get(ds["id"], {})
            if not options.get("visible", True):
                continue
            line = {k: ds.get(k) for k in ("x", "y", "x_unit", "y_unit", "x_label", "y_label")}
            line.update({"label": ds["name"], "kind": "line", "dataset_id": ds["id"],
                         "source_sha256": ds.get("source", {}).get("sha256"), **options})
            series.append(line)
            if self._mode == "compare":
                r = current.get(ds["id"])
                if r is not None:
                    tag = "衍生" if r.get("kind") == "derived" else "分析窗"
                    series.append({**line, "x": r["x"], "y": r["y"], "label": f"{ds['name']} · {tag}",
                                   "kind": "line", "linestyle": "--", "marker": ""})
        return series

    def _render(self):
        if self.cursor:
            self.cursor.disconnect_events()
        if self.span:
            self.span.disconnect_events()
        view=getattr(self,"_view_refresh",None)
        if view is not None:
            view.disconnect()
            self._view_refresh=None
        lines = self._series()
        self.ax.clear()
        self.ax.set_axis_on()
        if lines:
            style = self._plot_style()
            crowd = len(lines)>12 and style.get("legend",True)
            if crowd:
                style["legend"]=False
            shown,reduced=preview_series(lines)
            exporter.draw(self.ax,shown,style)
            if reduced:
                self._view_refresh=bind_view(self.ax,lines)
            if crowd or reduced:
                self.ax.text(.01,.99," · ".join(msg for cond,msg in (
                    (crowd,"多曲线图例已隐藏"),(reduced,"屏幕预览保留局部极值；计算和导出用全量")) if cond),
                    transform=self.ax.transAxes,ha="left",va="top",fontsize=8,
                    fontfamily="Microsoft YaHei",color="#3f5260")
        elif self._mode in ("fit", "residual", "compare") and self.data["datasets"]:
            self.ax.set_axis_off()
            self.ax.text(.5, .5, "结果需要重新计算；历史记录仍可查看。", ha="center", va="center",
                         fontsize=13, fontfamily="Microsoft YaHei", transform=self.ax.transAxes)
        else:
            self.ax.set_axis_off()
            self.ax.text(.5, .62, "ElectroChem Lab", ha="center", va="center", fontsize=22,
                         color="#224968", weight="bold", transform=self.ax.transAxes)
            self.ax.text(.5, .49, "新建项目，或拖入 CSV、TXT、XLSX 查看曲线", ha="center", va="center",
                         fontsize=11, color="#425d73", fontfamily="Microsoft YaHei", transform=self.ax.transAxes)
            self.ax.text(.5, .39, "也可以从工具栏打开合成示例", ha="center", va="center",
                         fontsize=10, color="#667e92", fontfamily="Microsoft YaHei", transform=self.ax.transAxes)
        self.nav.update()
        self.cursor = Cursor(self.ax, useblit=True, color="#8196aa", linewidth=.65)
        self.span = SpanSelector(self.ax, self._interval, "horizontal", useblit=True, interactive=True,
                                 props={"facecolor": "#5a96c4", "alpha": .18}, drag_from_anywhere=True)
        self.span.set_active(False)
        self.canvas.draw_idle()

    def _visible_datasets(self):
        lines=self.data["settings"].get("lines", {})
        return [d for d in self.selected() if lines.get(d["id"],{}).get("visible",True)]

    def _nearest(self, x):
        curves=self._visible_datasets()
        if not curves or len({(d.get("x_unit"),d.get("y_unit"),d.get("method")) for d in curves})!=1:
            self._snap_axis=None
            return None
        d=curves[0]
        key=(d["id"],id(d["x"]),id(d["y"]),d["name"])
        if self._snap_axis is None or self._snap_axis[0]!=key:
            points=sorted((xx,i,yy) for i,(xx,yy) in enumerate(zip(d["x"],d["y"]))
                          if xx is not None and yy is not None)
            self._snap_axis=(key,[p[0] for p in points],points,d["name"])
        _,times,points,name=self._snap_axis
        if not times:
            return None
        idx = bisect_left(times,x)
        nearby = [j for j in (idx-1, idx) if 0 <= j < len(times)]
        xx, _, yy = points[min(nearby,key=lambda j:abs(times[j]-x))]
        return xx, yy, name

    def _mouse(self, e):
        if e.inaxes == self.ax and e.xdata is not None and e.ydata is not None:
            msg = f"光标 X {e.xdata:.7g}    Y {e.ydata:.7g}"
            nearest = self._nearest(e.xdata) if self._mode in ("raw","compare") and not self._history_ref else None
            if nearest:
                xx, yy, name = nearest
                msg += f"   ·   吸附基准（首条可见）：{name} · 实测 {xx:.7g}, {yy:.7g}"
            self.readout.configure(text=msg)

    def _wheel(self, event):
        if event.inaxes != self.ax or event.xdata is None or event.ydata is None:
            return
        scale = .82 if event.button == "up" else 1 / .82
        for lim, center, setter in ((self.ax.get_xlim(), event.xdata, self.ax.set_xlim),
                                    (self.ax.get_ylim(), event.ydata, self.ax.set_ylim)):
            setter(*(center + (x-center)*scale for x in lim))
        self.canvas.draw_idle()

    def _interval(self, lo, hi):
        if self._mode in ("fit", "residual") or self._history_ref:
            return self.log("请切回原始时间曲线选择分析区间。")
        if self.snap.get():
            a,b = self._nearest(lo), self._nearest(hi)
            if a is None or b is None:
                return self.log("没有可用的可见曲线作为吸附基准；未修改分析区间。")
            lo,hi=a[0],b[0]
            if lo>=hi:
                return self.log("两个边界吸附到同一个实测点，请扩大区间。")
            self.log(f"吸附基准：{a[2]}（首条可见）。窗口仍对全部选中数据计算，含隐藏曲线。")
        self.params["start"].set(str(lo))
        self.params["end"].set(str(hi))
        self.log(f"已选区间 [{lo:.6g}, {hi:.6g}]；以右侧端点规则为准。")
        self.analyze()

    def full_interval(self):
        axes = [finite_axis(d) for d in self.require_selection()]
        if any(not axis for axis in axes):
            raise ValueError("至少一条曲线没有可用横轴。")
        req = self.selected()
        if len({d.get("x_unit") for d in req}) != 1:
            raise ValueError("选中曲线的横轴单位不同。")
        lo,hi=max(map(min,axes)),min(map(max,axes))
        if lo>=hi:
            raise ValueError("当前选中曲线没有共同区间。")
        self.params["start"].set(str(lo))
        self.params["end"].set(str(hi))
        self.params["read_time"].set("")

    def _nav_reset(self):
        if self.span:
            self.span.set_active(False)
        if "pan" in str(self.nav.mode).lower():
            self.nav.pan()
        elif "zoom" in str(self.nav.mode).lower():
            self.nav.zoom()

    def pick_interval(self):
        self._nav_reset()
        self.span.set_active(True)
        self.log("在图中沿 X 轴拖选；松开后对选定的曲线重新计算。")

    def pan(self):
        self._nav_reset()
        self.nav.pan()

    def zoom(self):
        self._nav_reset()
        self.nav.zoom()

    def full_plot(self):
        self._nav_reset()
        self._render()

    def _plot_mode(self, name):
        if name in ("fit", "residual"):
            self._require_selected_fit()
        self._history_ref = None
        self._mode = name
        self.tabs.select(self.plot_tab)
        self._render()

    def raw_plot(self):
        self._plot_mode("raw")

    def fit_plot(self):
        self._plot_mode("fit")

    def residual_plot(self):
        self._plot_mode("residual")

    def compare_plot(self):
        self._plot_mode("compare")

    def style_editor(self):
        fields = [("xlim", "X 范围（下限,上限）"), ("ylim", "Y 范围（下限,上限）"),
                  ("xtick", "X 主刻度间隔"), ("ytick", "Y 主刻度间隔")]
        old = self.data["settings"].get("style", {})
        defaults = {k: ",".join(map(str, old[k])) if k in old and k.endswith("lim") else old.get(k, "") for k, _ in fields}
        chosen = prompt(self, "坐标轴与刻度", fields, defaults, help_text="留空为自动。字体与尺寸在右栏「图形样式」中设置。")
        if chosen:
            changed = dict(old)
            for k, value in chosen.items():
                if value:
                    changed[k] = [float(v) for v in value.split(",")] if k.endswith("lim") else float(value)
                else:
                    changed.pop(k, None)
            self._set_style(changed)

    def _load_style_values(self, style):
        for k, var in self.style_vars.items():
            value = style.get(k, self._style_default[k])
            if k == "legend" and isinstance(value, bool):
                value = "是" if value else "否"
            var.set(value)

    def _set_style(self, settings):
        before = self.data["settings"].get("style", {})
        self._change("修改图形样式")
        self.data["settings"]["style"] = settings
        try:
            self._render()
            self._load_style_values(settings)
            self.tabs.select(self.plot_tab)
        except Exception:
            self.data["settings"]["style"] = before
            self._render()
            raise

    def style_apply(self):
        style = dict(self.data["settings"].get("style", {}))
        for key, v in self.style_vars.items():
            value = v.get().strip()
            if not value:
                style.pop(key, None)
                continue
            if key in ("fontsize", "linewidth", "width", "height", "dpi"):
                value = float(value)
            elif key == "legend":
                value = value == "是"
            style[key] = value
        self._set_style(style)

    def save_style(self):
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".json", title="导出绘图模板")
        if path:
            with Path(path).open("x", encoding="utf-8") as fp:
                json.dump(self.data["settings"].get("style", {}), fp, ensure_ascii=False, indent=2, allow_nan=False)

    def load_style(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("绘图模板", "*.json")])
        if path:
            style = json.loads(Path(path).read_text("utf-8-sig"))
            if not isinstance(style, dict) or set(style) - set(self.style_vars) - {"xlim", "ylim", "xtick", "ytick"}:
                raise ValueError("模板含不支持的样式参数。")
            self._set_style(style)

    def series_editor(self):
        ds = self.require_selection()[0]
        old = self.data["settings"].get("lines", {}).get(ds["id"], {})
        fields = [("label", "图例名称"), ("color", "颜色 (#RRGGBB)"),
                  ("linestyle", "线型", ["-", "--", ":", "-."]), ("marker", "标记点", ["", "o", "s", "^", "."]),
                  ("kind", "图形类型", ["line", "scatter", "bar"]), ("visible", "显示", ["是", "否"])]
        opts = prompt(self, "曲线设置", fields, {"label": ds["name"], "kind": "line", "linestyle": "-", **old,
                                            "visible": "是" if old.get("visible", True) else "否"})
        if opts:
            opts["visible"] = opts["visible"] != "否"
            self._change("修改单条曲线样式")
            self.data["settings"].setdefault("lines", {})[ds["id"]] = {k: v for k, v in opts.items() if v != ""}
            self._snap_axis=None
            try:
                self.raw_plot()
            except Exception:
                self.data["settings"]["lines"][ds["id"]] = old
                self._render()
                raise

    def export_dialog(self):
        choice = messagebox.askyesnocancel("导出", "导出当前图形？\n选择“否”导出数据表。", parent=self)
        if choice is True:
            self.export_plot()
        elif choice is False:
            self.export_table()

    def _plot_style(self):
        style = dict(self.data["settings"].get("style", {}))
        if self._mode in ("fit", "residual") or self._history_ref:
            # A raw-data axis title/range is never reused for different scientific axes.
            for x in ("x", "y"):
                for suffix in ("label", "lim", "tick"):
                    style.pop(x + suffix, None)
        if self._history_ref:
            style["title"] = "历史结果 · " + str(style.get("title", ""))
        return style

    def export_plot(self, path=None):
        series = self._series()
        if not series:
            raise ValueError("没有有效的当前曲线；请先重新计算或明确选择历史结果。")
        if self._mode == "compare" and not self._history_ref:
            state.require_current(self.data, self._checked_options(), {d["id"] for d in self.require_selection()})
        path = path or filedialog.asksaveasfilename(parent=self, defaultextension=".png", title="导出当前图",
            filetypes=[("PNG", "*.png"), ("SVG", "*.svg"), ("PDF", "*.pdf"), ("TIFF", "*.tiff")])
        if path:
            exporter.export_plot(path, series, self._plot_style())
            self.log(f"图已导出：{Path(path).name}")

    def export_table(self, path=None):
        path = path or filedialog.asksaveasfilename(parent=self, defaultextension=".csv", title="导出最新分析或原始表",
            filetypes=[("CSV", "*.csv"), ("Excel", "*.xlsx")])
        if path:
            tab = self.tabs.select()
            if tab == str(self.eln_tab):
                rows = self.data["experiments"]
            elif tab == str(self.data_tab) or (self._mode == "raw" and not self._latest() and tab == str(self.plot_tab)):
                rows = [{"dataset_id": d["id"], "name": d["name"], "x": x, "y": y,
                         "x_unit": d.get("x_unit"), "y_unit": d.get("y_unit"),
                         "source_sha256":d.get("source", {}).get("sha256")}
                        for d in self.require_selection() for x, y in zip(d["x"], d["y"])]
            elif self._history_ref and (tab == str(self.plot_tab) or
                                        (tab == str(self.fit_tab) and self._history_ref[0] == "fit")):
                kind, record = self._history_ref
                rows = ([dict(record, export_status="历史标曲")] if kind == "fit" else
                        [dict(r, export_status="历史分析") for r in record])
            elif tab == str(self.fit_tab) or (self._mode in ("fit", "residual") and tab == str(self.plot_tab)):
                fit = self._require_selected_fit()
                common = {k:fit.get(k) for k in ("model","unit","concentration_unit","slope","slope_unit","intercept","r2","fit_id","run_id")}
                axes = analysis.calibration_axes(fit)
                x_axis = axes["x_label"]
                w = [r.get("weight") for r in fit.get("row_snapshot",[])]
                rows = [dict(common, x=x, x_axis=x_axis, x_unit=axes["x_unit"],
                             concentration=c, dataset_id=fit["dataset_ids"][i],
                             weight=w[i] if fit["model"]=="weighted" and len(w)==len(fit["x"]) else None,
                             response=y, fitted=f, residual=r, export_status="当前标曲")
                        for i,(x,c,y,f,r) in enumerate(zip(fit["x"],fit["concentrations"],fit["y"],fit["fitted"],fit["residuals"]))]
            else:
                rows = [dict(r, export_status="当前分析") for r in state.require_current(
                    self.data, self._checked_options(), {d["id"] for d in self.require_selection()})]
            if rows and rows[0].get("export_status") in ("当前分析", "历史分析"):
                rows = [{k:v for k,v in r.items() if k not in ("x","y","raw_y")} for r in rows]
            exporter.export_table(path, rows)
            self.log(f"表格已导出：{Path(path).name}")

    def save_workflow(self):
        ds = self._dataset(self.require_selection()[0])
        name = simpledialog.askstring("保存分析工作流", "模板名称", parent=self)
        if name:
            template = workflow.make_template(name, ds, self._checked_options())
            self._change("保存分析工作流")
            self.data["workflows"][name] = template
            self.log("仅保存分析参数与字段要求，不复制实验身份、浓度或文件路径。")

    def apply_workflow(self):
        datasets = [self._dataset(d) for d in self.require_selection()]
        template = self._pick_name(self.data["workflows"], "选择工作流")
        if template:
            opts = workflow.apply_template(template, datasets[0])
            starting_form = {k:var.get() for k,var in self.params.items()}
            form = {k: str(opts.get(k, self._defaults[k])) for k in self.params}
            form["model"] = starting_form["model"]
            def completed(rows):
                if starting_form != {k:var.get() for k,var in self.params.items()}:
                    return self.log("工作流运行期间参数已变化，未应用此次工作流。")
                recorded = {**template,"analysis":opts}
                self._analyzed(rows, opts, form, recorded)
            self._jobs(datasets, lambda d: analysis.analyze(d, workflow.apply_template(template, d)),
                       completed, atomic=True)

    def export_workflow(self):
        template = self._pick_name(self.data["workflows"], "导出工作流")
        if template:
            path = filedialog.asksaveasfilename(parent=self, defaultextension=".json", title="导出工作流")
            if path:
                workflow.save_template(template, path)

    def import_workflow(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("分析模板", "*.json")])
        if path:
            template = workflow.load_template(path)
            self._change("导入工作流")
            self.data["workflows"][template["name"]] = template
            self.log(f"已导入模板：{template['name']}")

    def toggle_options(self):
        if str(self.right) in self.panes.panes():
            self.panes.forget(self.right)
        else:
            self.panes.add(self.right, weight=0)
            self._positions()

    def help(self):
        messagebox.showinfo("快速操作", "新建或打开项目 → 导入文件 → 关联实验 → 多选同类曲线 → 填区间或拖选 → 分析。"
                            "\n标曲需同批次、同单位且有已标注浓度的多条曲线；区间均值不等于稳态。"
                            "\n工作流可导入新项目，只复用分析参数，不复制实验身份。"
                            "\n当前仅支持已验证的 CHI 文本和数值表格，不通用读取 BIN 或 Origin 工程。", parent=self)

    def about(self):
        messagebox.showinfo("关于", "ElectroChem Lab · 0.4.7\n本地科研工作站 · 演示数据必须与实测数据分开。", parent=self)
