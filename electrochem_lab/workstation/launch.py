"""Entry point for the independent native workstation; never opens legacy projects."""
from __future__ import annotations

import argparse
import os
import sys
import traceback
from pathlib import Path

from . import VERSION, workstation_state_dir


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ElectroChem Lab Workstation Preview")
    parser.add_argument("project", nargs="?", type=Path)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--verify-window", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--verify-performance", nargs=2, metavar=("SCALE","OUT"), help=argparse.SUPPRESS)
    ns = parser.parse_args(argv)
    if ns.verify_performance is not None:
        if ns.project or ns.verify_window is not None:
            return 2
        scale, raw = ns.verify_performance
        from ..desktop.project import _local
        try:
            target = _local(raw)
            if target.exists() or target.is_symlink() or scale not in ("10k","100k","250k","500k","1m"):
                return 2
        except (OSError, ValueError):
            return 2
        os.environ["QT_API"]="pyside6"
        os.environ["MPLBACKEND"]="Agg"
        from .performance import run_frozen
        return run_frozen(scale,target)
    if ns.project is not None and ns.project.suffix.lower() != ".ecl51":
        return 2
    dest = ns.verify_window
    if dest is not None:
        if ns.project:
            return 2
        from ..desktop.project import _local
        try:
            dest = _local(dest)
            if dest.exists() or dest.is_symlink():
                return 2
            dest.mkdir(parents=True, exist_ok=False)
        except (OSError, ValueError):
            return 2
        os.environ["ELECTROCHEM_WORKSTATION_STATE"] = str(dest / "state")
        os.environ.setdefault("MPLCONFIGDIR", str(dest / "mpl"))
    os.environ["QT_API"] = "pyside6"
    os.environ["MPLBACKEND"] = "Agg"
    if dest is None:
        conf = workstation_state_dir() / "mpl"
        os.environ.setdefault("MPLCONFIGDIR",str(conf))
    try:
        # Load renderer modules before Qt/Shiboken installs its source-inspecting
        # import hooks. Plot exports still run in a worker; no GUI backend or
        # filesystem paths from study data participate in renderer initialization.
        from matplotlib.backends import backend_agg, backend_pdf, backend_svg
        from matplotlib.figure import Figure
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        app = QApplication(["ElectroChem Lab Workstation Preview"])
        app.setApplicationName("ElectroChem Lab Workstation Preview")
        app.setApplicationVersion(VERSION)
        app.setOrganizationName("ElectroChem Lab")
        from .shell import MainWindow
        win = MainWindow(prompt_recovery=dest is None)
        win.show()
        if dest is not None:
            from tools.phase51_window_check import run
            return run(app, win, dest)
        if ns.project:
            getattr(win, "open_project_path", win.open_project)(ns.project)
        return app.exec()
    except Exception:
        report = traceback.format_exc()
        if dest is not None:
            (dest / "failure.txt").write_text(report, encoding="utf-8")
        elif sys.stderr is not None:
            print(report, file=sys.stderr)
        else:
            try:
                from PySide6.QtWidgets import QApplication, QMessageBox
                app = QApplication.instance() or QApplication([])
                QMessageBox.critical(None, "工作站启动失败", report[-1600:])
            except Exception:
                pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
