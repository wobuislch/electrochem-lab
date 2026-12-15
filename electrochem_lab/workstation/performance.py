"""Private synthetic performance fixture shared by source and frozen 5.1."""
from __future__ import annotations
import ctypes as ct
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import sys
import time
import traceback

SCALES = {"10k": (10, 1000), "100k": (20, 5000), "250k": (50, 5000), "500k": (50, 10000), "1m": (100, 10000)}
BUDGET = {"10k": (200, 512), "100k": (280, 750), "250k": (320, 1000), "500k": (450, 1450), "1m": (600, 2000)}
clock = time.perf_counter


def available():
    # MEMORYSTATUSEX, dwLength+dwMemoryLoad followed by seven ULONGLONGs.
    data = (ct.c_uint64 * 8)()
    data[0] = ct.sizeof(data)
    if not ct.windll.kernel32.GlobalMemoryStatusEx(ct.byref(data)):
        raise ct.WinError()
    return {"load_pct": data[0] >> 32, "total_mib": data[1] >> 20, "free_mib": data[2] >> 20,
            "commit_left_mib": data[4] >> 20}


def metrics():
    class PM(ct.Structure):
        _fields_ = [("cb", ct.c_uint32), ("pageFault", ct.c_uint32)] + [
            (name, ct.c_size_t) for name in ("peak", "working", "q1", "q2", "q3", "q4",
                                              "commit", "peakcommit", "private")]
    pm = PM()
    pm.cb = ct.sizeof(pm)
    if not ct.windll.psapi.GetProcessMemoryInfo(ct.c_void_p(-1), ct.byref(pm), pm.cb):
        raise ct.WinError()
    return {field: round(getattr(pm, field) / 2**20, 2)
            for field in ("working", "peak", "private", "peakcommit")}


def synthetic(directory, count, n):
    inputs = []
    for k in range(count):
        target = directory / f"SYN 合成曲线 {k:03}.csv"
        with target.open("x", encoding="utf-8", newline="") as out:
            out.write("Time (s),Current (uA)\n")
            for i in range(n):
                value = 500+k if i == n//2 else -10-k if i == n//2+1 else k/100 + math.sin(i/7)
                out.write(f"{i},{value:.8f}\n")
        inputs.append(target)
    return inputs


def _fingerprint(data):
    # Stream one dataset / analysis result at a time. Exclude only save-specific
    # information, relative paths (different destination) and GUI selection/mode.
    h = hashlib.sha256()

    def add(value):
        h.update(json.dumps(value, ensure_ascii=False, sort_keys=True,
                            allow_nan=False, separators=(",", ":")).encode("utf-8"))
        h.update(b"\n")

    header = {k: v for k, v in data.items() if k not in ("datasets", "results", "revision", "saved_utc")}
    header["settings"] = {k: v for k, v in data["settings"].items() if k not in ("mode", "selection")}
    add(header)
    for ds in data["datasets"]:
        add(dict(ds, source={k: v for k, v in ds["source"].items() if k != "relative_path"}))
    for row in data["results"]:
        add(row)
    return h.hexdigest()


def check(value, message):
    if not value:
        raise AssertionError(message)


def series(n, action):
    data = []
    for i in range(n+2):
        start = clock()
        action(i)
        if i >= 2:
            data.append(round((clock()-start)*1000, 4))
    return {"count": n, "median_ms": round(statistics.median(data), 4),
            "p95_ms": sorted(data)[(n*95+99)//100-1], "samples_ms": data}


def guard(label, memory):
    ram, commit = BUDGET[label]
    return memory["free_mib"] >= ram and memory["commit_left_mib"] >= commit


def verify(data, count, n):
    rows = data["results"][-count:]
    check(len(data["datasets"]) == len(rows) == count, "curve count")
    check(all(len(ds["x"]) == len(ds["y"]) == n for ds in data["datasets"]), "raw points")
    check(all(row["n"] == n and row["max"] == 500+k and row["min"] == -10-k
              for k, row in enumerate(rows)), "statistics points/extrema")


class Bench:
    """Clock a workflow by real application event-loop heartbeats, not just callbacks."""
    def __init__(self, folder, data):
        self.folder = folder
        self.data = data
        self.errors = []
        self.count, self.n = data["shape"]
        self.inputs = synthetic(folder, self.count, self.n)
        self.data["input_sha256"] = hashlib.sha256(
            b"".join(hashlib.sha256(path.read_bytes()).digest() for path in self.inputs)
        ).hexdigest()

    def measure(self, key, action, done=lambda: True):
        start = last = clock()
        gaps = []
        intervals = []

        def beat():
            nonlocal last
            current = clock()
            gaps.append(current-last)
            intervals.append((current-last, last-start, current-start))
            last = current

        cancel = self.timer(beat)
        try:
            action()
            while True:
                self.pump()
                check(not self.errors, self.errors)
                if done():
                    self.pump()
                    break
                if clock() - start > 320:
                    raise TimeoutError(key)
                time.sleep(.005)
        finally:
            end = clock()
            cancel()
            intervals.append((end-last,last-start,end-start))
            stats = self.data["phases"][key] = {
                "start_clock": round(start, 6), "worst_heartbeats_s": sorted(intervals, reverse=True)[:8],
                "seconds": round(end-start, 5), "ticks": len(gaps),
                "max_gap_s": round(max(gaps + [end-last]), 5),
                "over_250ms": sum(g > .25 for g in gaps + [end-last]),
                "mib": metrics(),
            }
            with (self.folder/"progress.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps({key: stats})+"\n")
            print(key, stats["seconds"], "s; heartbeat max", stats["max_gap_s"], flush=True)

    def settle(self, key, duration):
        until = clock()+duration
        self.measure(key, lambda: None, lambda: clock() >= until)

    def watch(self, key, action):
        self.data["preview"][key] = series(20, action)
        print(key, "p95", self.data["preview"][key]["p95_ms"], "ms", flush=True)

    def fingerprint(self, label, project):
        verify(project, self.count, self.n)
        fingerprint = _fingerprint(project)
        self.data[label+"_sha256"] = fingerprint
        if label=="before":
            # Different workflows create different IDs and timestamps. This
            # additional digest compares exact arrays, statistics, units and
            # settings across synthetic runs without those incidental fields.
            start=hashlib.sha256()
            keys=("x","y","raw_y","unit","x_unit","raw_stats","stability","effective_limits",
                  "transition","params","algorithm","source_sha256","mapping","result_sha256")
            for ds,row in zip(project["datasets"],project["results"][-self.count:]):
                raw={k:ds.get(k) for k in ("x","y","x_unit","y_unit","mapping","trace_sha256")}
                stats={k:row.get(k) for k in keys}
                start.update(json.dumps([raw,stats],sort_keys=True,separators=(",",":"),
                                        allow_nan=False,ensure_ascii=False).encode("utf-8"))
                start.update(b"\n")
            self.data["science_sha256"]=start.hexdigest()
        if label != "before":
            check(self.data["before_sha256"] == fingerprint, label+" scientific fingerprint")


class QtBench(Bench):
    def timer(self, func):
        from PySide6.QtCore import QTimer, Qt
        beat = QTimer()
        beat.setTimerType(Qt.TimerType.PreciseTimer)
        beat.timeout.connect(func)
        beat.start(50)
        return beat.stop

    def pump(self):
        self.app.processEvents()
        self.app.processEvents()

    def interact(self):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        chart = self.w.analysis.chart
        n = self.n
        check(chart.isVisible() and not chart.error and chart.trace_count == self.count*n and len(chart.lines) == self.count,
              chart.error or "plot count/visibility")
        self.data["canvas_px"] = [chart.width(), chart.height()]
        self.data["plotted_points"] = chart.display_count
        self.data["dpr"] = chart.devicePixelRatioF()
        check(chart.grab().save(str(self.folder/"first.png")), "cannot capture plot")

        def limits(a, b):
            chart.reset_zoom()
            chart.zoom((b-a)/(n-1))
            chart.pan((a-chart.view[0])/(b-a))
            self.pump()
            check(abs(chart.view[0]-a) < 1e-7 and abs(chart.view[1]-b) < 1e-7,
                  "viewport not moved")

        self.watch("zoom", lambda i: limits(.1*n, (.6 if i % 2 else .75)*n))
        self.watch("pan", lambda i: limits((.1+.005*i)*n, (.6+.005*i)*n))
        chart.reset_zoom()
        self.pump()
        rect = chart.plot_rect()

        def mouse(kind, x):
            loc = QPointF(rect.x()+x*rect.width(), rect.center().y())
            left, no = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
            event = QMouseEvent(kind, loc, chart.mapToGlobal(loc),
                                no if kind == QEvent.Type.MouseMove else left,
                                no if kind == QEvent.Type.MouseButtonRelease else left,
                                Qt.KeyboardModifier.ShiftModifier)
            self.app.sendEvent(chart, event)
            self.pump()

        mouse(QEvent.Type.MouseButtonPress, .2)
        self.watch("drag_preview", lambda i: mouse(QEvent.Type.MouseMove, .35+.01*i))
        check(abs(chart.start-.2*n) < n*.02 and abs(chart.end-.56*n) < n*.02, "drag did not move")
        mouse(QEvent.Type.MouseMove, .2)
        mouse(QEvent.Type.MouseButtonRelease, .2)
        check(not self.w.busy and not chart.error, "unexpected analysis")

    def module_hashes(self):
        from electrochem_lab.workstation import interactive_chart
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in Path(interactive_chart.__file__).parent.glob("*.py")}

    def run(self):
        os.environ.update(QT_API="pyside6", PYQTGRAPH_QT_LIB="PySide6")
        from PySide6 import __version__ as qt_version
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtWidgets import QApplication, QMessageBox
        from electrochem_lab.workstation import interactive_chart as ic
        from electrochem_lab.workstation.shell import MainWindow

        self.data.update(qt=qt_version, arrayToQPath=bool(ic.arrayToQPath),
                         module_hashes=self.module_hashes())
        self.app = QApplication([])
        self.app.setQuitOnLastWindowClosed(False)

        def fail(*args, **kwargs):
            self.errors.append(str(args))
            return QMessageBox.StandardButton.Cancel
        sys.excepthook = lambda typ, err, tb: fail(*traceback.format_exception(typ, err, tb))
        QMessageBox.question = QMessageBox.warning = QMessageBox.critical = fail

        def make():
            cls=getattr(self,"window_class",MainWindow)
            self.w = w = cls(state_dir=self.folder/"state",prompt_recovery=False)
            check(w.service.state_dir == self.folder/"state", "state not isolated")
            report = w.status

            def status(message, error=False):
                if error:
                    self.errors.append(message)
                report(message, error)
            w.status = status
            w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            w.setGeometry(5, 5, 1250, 700)
            w.show()
            self.pump()
            return w

        def retire():
            self.w.hide()
            self.w.deleteLater()
            self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.w = None

        def published():
            done = not w.autosaving and not w.autosave_timer.isActive() and not w.busy
            if done:
                check(w.last_autosave_generation == w.service.generation and
                      w.service.draft_path.is_file(), "not published")
            return done

        w = make()
        try:
            self.settle("idle", .5)
            w.service.new("SYN performance")
            eid = w.service.add_experiment("SYN acquisition", method="i-t")
            w.changed("Synthetic")
            self.measure("load", lambda: w.import_paths(self.inputs, eid, {"method": "i-t"}),
                         lambda: not w.busy)
            ids = [ds["id"] for ds in w.service.datasets]
            check(len(ids) == self.count, "import incomplete")
            self.measure("load_draft", lambda: None, published)

            def plot_all():
                w.navigate("analysis")
                if set(w.analysis.selected_ids()) != set(ids):
                    w.analysis.refresh(ids=ids)

            self.measure("first_plot", plot_all)
            self.interact()
            w.analysis.start.setText("0")
            w.analysis.end.setText(str(self.n-1))
            self.pump()
            self.measure("analysis", w.analysis.run_analysis, lambda: not w.busy)
            verify(w.service.project, self.count, self.n)
            self.measure("analysis_draft", lambda: None, published)
            self.measure("edit_to_draft", lambda: w.rename_project("SYN final edit"), published)
            check(w.service.dirty and w.service.path is None and w.service.project["revision"] == 0,
                  "autosave not distinct")
            check(w.service.project["name"] == "SYN final edit", "rename")
            prior_draft = w.service.draft_path
            self.data["draft_bytes"] = prior_draft.stat().st_size
            self.fingerprint("before", w.service.project)
            if hasattr(w.service, "release_drafts"):
                w.service.release_drafts()  # retire this instance; leave its draft on disk
        finally:
            retire()
        del w
        gc.collect()
        w = make()
        try:
            self.measure("restore", lambda: w.restore_project(prior_draft), lambda: not w.busy)
            check(w.service.dirty and w.service.path is None, "recovery must not be a regular save")
            self.fingerprint("restored", w.service.project)
            p = self.folder/("SYN synthetic"+w.project_suffix)
            self.measure("save", lambda: w.save_project(p), lambda: not w.busy)
            self.data["saved_bytes"] = p.stat().st_size
            check(not w.service.dirty and not w.service.draft_path.exists()
                  and not prior_draft.exists(), "draft not cleared")
            self.measure("reopen", lambda: w.open_project(p), lambda: not w.busy)
            self.fingerprint("reopened", w.service.project)
        finally:
            retire()



def run_case(folder, mode, label, factory):
    folder.mkdir(parents=True, exist_ok=False)
    os.environ.update(ELECTROCHEM_LAB_STATE=str(folder/"state"),
                      ELECTROCHEM_WORKSTATION_STATE=str(folder/"state"),
                      MPLCONFIGDIR=str(folder/"mpl"), TEMP=str(folder), TMP=str(folder),
                      OPENBLAS_NUM_THREADS="1")
    before = available()
    if mode=="frozen":
        (folder/"running.txt").write_text("Synthetic case in a detached preview window\n",encoding="utf8")
    data = {"synthetic": True, "mode": mode, "shape": SCALES[label], "before": before,
            "verified": False, "tick_ms": 50, "phases": {}, "preview": {}}
    try:
        if not guard(label, before):
            data["skipped"] = "memory guard"
            return 3
        bench = factory(folder, data)
        bench.run()
        check(not bench.errors, bench.errors)
        if isinstance(bench, QtBench):
            final=bench.module_hashes()
            data["module_hashes_after"]=final
            first=data["module_hashes"]
            data["module_changes"]=sorted(k for k in final.keys()|first.keys()
                                          if final.get(k)!=first.get(k))
        data["verified"] = True
        data["after"] = available()
        return 0
    except Exception:
        data["error"] = traceback.format_exc()
        print(data["error"], flush=True)
        return 1
    finally:
        (folder/"result.json").write_text(json.dumps(data, indent=2, ensure_ascii=False),
                                           encoding="utf8")


def run_frozen(scale: str, output: Path, *, window_class=None) -> int:
    """Fixed synthetic-only fixture. Caller must provide a new local directory."""
    if sys.platform != "win32" or scale not in SCALES:
        raise ValueError("Unsupported synthetic scale")
    output=Path(output)
    if not output.is_absolute() or output.exists() or output.is_symlink():
        raise ValueError("A new absolute synthetic evidence directory is required")
    def factory(folder,data):
        bench=QtBench(folder,data)
        if window_class is not None:
            bench.window_class=window_class
        return bench
    return run_case(output,"frozen",scale,factory)
