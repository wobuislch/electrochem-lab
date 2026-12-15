"""History dialogs for immutable run and calibration snapshots."""
import json
import tkinter as tk
from collections import defaultdict
from tkinter import filedialog, messagebox, ttk
from .gui_dialogs import tree_table
from .analysis import LIMIT_KEYS


def entries(data):
    runs, fits = defaultdict(list), {}
    for r in data["results"]:
        runs[r.get("run_id") or "旧记录（无编号）"].append(r)
    for i,event in enumerate(data["history"]):
        f = event.get("fit")
        if isinstance(f,dict):
            fits[f.get("fit_id") or f"旧拟合-{i+1}"] = f
    active = data["settings"].get("fit")
    if active and not any(active==f for f in fits.values()):
        fits[active.get("fit_id") or "旧拟合（活动引用）"] = active
    return [("run",k,r) for k,r in reversed(list(runs.items()))] + [
        ("fit",k,f) for k,f in reversed(list(fits.items()))]


def compare(left,right):
    a={r.get("dataset_id"):r for r in left}
    b={r.get("dataset_id"):r for r in right}
    if None in a or None in b or len(a)!=len(left) or len(b)!=len(right):
        raise ValueError("曲线编号缺失或重复，无法对照。")
    out=[]
    for k,x in a.items():
        y=b.get(k,{})
        dig=x.get("dependency",{}).get("trace_sha256")
        if (dig and dig==y.get("dependency",{}).get("trace_sha256")
                and x.get("unit") and x["unit"]==y.get("unit")
                and x.get("mean") is not None and y.get("mean") is not None):
            out.append({"曲线":x["name"],"单位":x["unit"],"均值 A":x["mean"],
                        "均值 B":y["mean"],"差 B−A":y["mean"]-x["mean"]})
    if not out:
        raise ValueError("没有可证实同源、同响应单位的曲线。")
    return out


def show_history(host):
    records=entries(host.data)
    if not records:
        host.log("当前工程还没有分析历史。")
        return
    win=tk.Toplevel(host)
    win.title("分析历史 · 快照只读")
    win.geometry("825x565")
    win.minsize(585,430)
    win.transient(host)
    win.grab_set()
    actions=ttk.Frame(win,padding=5)
    actions.pack(fill="x")
    box=ttk.Panedwindow(win,orient="vertical")
    box.pack(fill="both",expand=True)
    top,bottom=ttk.Frame(box),ttk.Frame(box)
    box.add(top,weight=1)
    box.add(bottom,weight=2)
    tab=tree_table(top,["类型","状态","编号","UTC 时间","曲线数"],[80,100,240,173,90])
    details=tk.Text(bottom,wrap="none",font=("Microsoft YaHei",10),height=11)
    y=ttk.Scrollbar(bottom,command=details.yview)
    x=ttk.Scrollbar(bottom,orient="horizontal",command=details.xview)
    x.pack(side="bottom",fill="x")
    y.pack(side="right",fill="y")
    details.pack(fill="both",expand=True)
    details.configure(yscrollcommand=y.set,xscrollcommand=x.set)
    settings=host.data["settings"]
    for i,(kind,key,rec) in enumerate(records):
        active=key==(settings.get("active_run") if kind=="run" else (settings.get("fit") or {}).get("fit_id"))
        n=len(rec) if kind=="run" else len(rec.get("x",[]))
        utc=rec[0].get("run_utc") if kind=="run" else rec.get("fit_utc")
        tab.insert("","end",iid=str(i),values=("区间分析" if kind=="run" else "标曲",
                   "活动引用" if active else "历史",key,utc,n))
    def read(count):
        picked=[records[int(i)] for i in tab.selection()]
        if len(picked)!=count:
            raise ValueError(f"请选择 {count} 条历史记录。")
        return picked
    def screen(obj):
        details.configure(state="normal")
        details.delete("1.0","end")
        details.insert("1.0",json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False))
        details.configure(state="disabled")
    def show(event=None):
        if not tab.selection():
            return
        kind,key,rec=records[int(tab.selection()[0])]
        screen(rec if kind=="fit" else [{k:v for k,v in r.items() if k not in ("x","y","raw_y")} for r in rec])
    def replot():
        kind,_,rec=read(1)[0]
        host._historical(kind,rec)
        win.destroy()
    def restore():
        kind,_,rec=read(1)[0]
        src=rec if kind=="run" else [r for r in host.data["results"] if r.get("run_id")==rec.get("run_id")
                                    and r.get("dataset_id") in (rec.get("dataset_ids") or ())]
        opts=(src[0].get("dependency") or {}).get("requested") if src else None
        if not opts:
            raise ValueError("这条历史记录缺少可安全复用的参数。")
        host.query.set("")
        host.tree.selection_set([r["dataset_id"] for r in src if host.tree.exists(r.get("dataset_id",""))])
        host._selection(restore=True)
        host._change("复制历史参数到当前表单")
        host._refreshing=True
        try:
            for k,v in host.params.items():
                v.set(opts.get(k,host._defaults[k]) if k!="model" else (
                    rec.get(k,host._defaults[k]) if kind=="fit" else host._model()))
            host.limits={k:opts[k] for k in LIMIT_KEYS if k in opts}
            host._save_form()
        finally:
            host._refreshing=False
        host.raw_plot()
        host._refresh_validity()
        host.log("参数已复制，点击「更新分析」建立新运行。")
        win.destroy()
    def diff():
        a,b=read(2)
        if a[0]!="run" or b[0]!="run":
            raise ValueError("请按 Ctrl 选择两条区间分析。")
        screen({"A":a[1],"B":b[1],"说明":"同源曲线描述性差值；不是独立重复或显著性检验。",
                "比较":compare(a[2],b[2])})
    def export():
        kind,key,rec=read(1)[0]
        p=filedialog.asksaveasfilename(parent=win,title="导出选定历史记录",defaultextension=".json",
                                       confirmoverwrite=False,filetypes=[("JSON","*.json")])
        if p:
            with open(p,"x",encoding="utf-8") as out:
                json.dump({"状态":"历史快照，不保证符合当前条件","类型":kind,"编号":key,"结果":rec},
                          out,ensure_ascii=False,indent=2,allow_nan=False)
    def safe(fn):
        try:
            fn()
        except (ValueError,OSError) as exc:
            messagebox.showerror("分析历史",str(exc),parent=win)
    for label,fn in [("查看详情",show),("历史绘图",replot),("复制参数",restore),
                     ("对照两次分析",diff),("导出快照",export)]:
        ttk.Button(actions,text=label,command=lambda j=fn:safe(j)).pack(side="left",padx=2)
    tab.bind("<<TreeviewSelect>>",show)
    tab.selection_set("0")
    show()
