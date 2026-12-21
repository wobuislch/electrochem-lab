"""R7 source-mirror entry: the frozen window composition, without private practice archives."""
import argparse
import os
from pathlib import Path
import tempfile

VERSION = "6.0 R7 · 源码候选"

def _run(a, profile):
    os.environ.setdefault("MPLCONFIGDIR", str(profile / "plot-cache"))
    os.environ.setdefault("MPLBACKEND", "Agg")
    os.environ["QT_API"] = "pyside6"
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication, QPushButton
    from .rounds_shell import make_window_r6
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(["ElectroChem Lab R7"])
    app.setApplicationName(VERSION)
    win = make_window_r6(profile, prompt_recovery=not a.smoke)
    win.version = VERSION
    win.badge.setText(VERSION)
    win._set_name()
    win.show()
    if a.project:
        win.open_project(a.project.resolve())
    if not a.smoke:
        return app.exec()
    # Exercise actual shipped controls without relying on an archived experiment or project.
    try:
        app.processEvents()
        before = (win.service.project["id"], win.service.generation, win.service.dirty)
        for name in ("r4_home_plans", "r5_open_batch", "r6_studio_outputs", "r6_data_handoff"):
            assert win.findChild(QPushButton, name) is not None, name
        win.home.findChild(QPushButton, "r4_home_plans").click()
        app.processEvents()
        from PySide6.QtWidgets import QDialog
        desk=win.findChild(QDialog, "r4_plan_desk")
        assert desk is not None and desk.isVisible(), "Home -> ordinary plans"
        desk.reject()
        app.processEvents()
        assert before == (win.service.project["id"], win.service.generation, win.service.dirty)
        print("PASS: blank R7 Home -> plan desk; R5/R6 controls present; project unchanged.")
        return 0
    finally:
        win.close()
        app.processEvents()

def main(argv=None):
    p=argparse.ArgumentParser(description=VERSION)
    g=p.add_mutually_exclusive_group()
    g.add_argument("project", nargs="?", type=Path, help="Open an existing compatible project copy")
    g.add_argument("--blank", action="store_true", help="Start a new project (default)")
    g.add_argument("--smoke", action="store_true", help="Exercise the real blank-project GUI then exit")
    a=p.parse_args(argv)
    if a.project and (not a.project.is_file() or a.project.suffix.lower() != ".ecl5_17"):
        p.error("Select an existing .ecl5_17 project copy")
    if a.smoke:
        with tempfile.TemporaryDirectory(prefix="ecl-r7-source-") as d:
            return _run(a,Path(d))
    local=Path(os.environ.get("ECL_ROUNDS_STATE") or
               Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ElectroChemLab" / "SourceR7")
    return _run(a,local / "profile")

if __name__ == "__main__":
    raise SystemExit(main())
