"""Standalone composition root: no new subclass in the 5.x window/service chains."""
import argparse
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[2]
VERSION = "6.0 Phase 1 · 开发预览"

def make_window(state_dir, prompt_recovery=True, *, explorer_class=None):
    from PySide6.QtWidgets import QPushButton
    from ..workstation.shell5_20_1 import MainWindow5201
    from .dialog import Explorer
    win = MainWindow5201(state_dir=state_dir, prompt_recovery=prompt_recovery)
    win.version = VERSION; win._set_name()
    btn = QPushButton("6.0 · 研究问题总览（只读）", win.home)
    btn.setObjectName("v60_home_question")
    btn.setToolTip("按确切计划查看执行、证据和人工判断；此总览不会保存或登记。")
    def show_explorer(plan_id=None):
        if win.busy:
            win.status("请等待本次工程文件操作结束。", True); return
        try: explorer = (explorer_class or Explorer)(win)
        except (ValueError, KeyError, TypeError, IndexError, RuntimeError, OSError) as err:
            win.status("无法列出本工程的问题：" + str(err), True); return
        from PySide6.QtCore import Qt
        explorer.setWindowModality(Qt.WindowModality.WindowModal)
        # Native modal prevents changes from the same shell; stamp guard drops late workers.
        win.explorer60 = explorer
        explorer.finished.connect(lambda *_: explorer.deleteLater())
        if plan_id is not None:
            row = explorer.pick.findData(plan_id)
            if row < 1:
                explorer.reject()
                win.status("原计划编号已失效。未自动选择其他问题。", True)
                return
            explorer.pick.setCurrentIndex(row)
        explorer.open()
    win.open_question_overview = show_explorer
    btn.clicked.connect(lambda checked=False: show_explorer())
    win.home.layout().insertWidget(1, btn)
    return win

def _smoke(app, win):
    """Exercise the public snapshot with an empty project; never needs a saved project file."""
    from PySide6.QtWidgets import QPushButton
    before = (win.service.project["id"], win.service.generation, win.service.dirty)
    app.processEvents()
    win.home.findChild(QPushButton, "v60_home_question").click()
    app.processEvents()
    view = win.explorer60
    assert view.isVisible() and view.pick.count() == 1 and view.pick.currentData() is None
    assert view.shown is None
    view.reject()
    app.processEvents()
    assert before == (win.service.project["id"], win.service.generation, win.service.dirty)
    win.close()
    print("PASS: blank Home -> question explorer -> no implicit selection; project unchanged.")
    return 0

def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("project", nargs="?", type=Path)
    p.add_argument("--smoke", action="store_true", help="Offscreen-capable empty-project startup check (no archived project needed).")
    p.add_argument("--blank", action="store_true", help="Start empty (the default for this source snapshot).")
    a = p.parse_args(argv)
    if a.project and (a.smoke or a.blank or a.project.suffix.lower() != ".ecl5_17"): p.error("unsupported input")
    if a.smoke and a.blank: p.error("--smoke and --blank are mutually exclusive")
    out = ROOT / "local" / "phase60"
    state = out / "profile"
    if a.smoke:
        out.mkdir(parents=True, exist_ok=True)
        state = Path(tempfile.mkdtemp(prefix="entry-test-", dir=out))
    os.environ.setdefault("MPLCONFIGDIR", str(state / "mpl")); os.environ["MPLBACKEND"]="Agg"
    os.environ["QT_API"]="pyside6"
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(["ElectroChem Lab 6.0 Phase 1"]); app.setApplicationName(VERSION)
    win = make_window(state, prompt_recovery=not a.smoke); win.show()
    if a.smoke:
        return _smoke(app, win)
    if a.project:
        win.open_project(a.project.resolve())
    return app.exec()

if __name__ == "__main__":
    raise SystemExit(main())
