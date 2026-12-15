"""Independent Windows desktop preview and explicit synthetic verification harness."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import traceback

from .profile531 import SUFFIX, VERSION, settings_dir


def main(argv=None):
    cli = argparse.ArgumentParser(prog="ElectroChem Lab 5.3.1")
    cli.add_argument("project", nargs="?", type=Path)
    cli.add_argument("--version", action="version", version=VERSION)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--verify-synthetic", type=Path, help=argparse.SUPPRESS)
    group.add_argument("--verify-performance", nargs=2, help=argparse.SUPPRESS)
    args = cli.parse_args(argv)
    if args.project is not None and (args.project.suffix.lower() != SUFFIX or
                                      args.verify_synthetic or args.verify_performance):
        return 2
    out = None
    try:
        from ..desktop.project import _local
        os.environ["QT_API"] = "pyside6"
        os.environ["MPLBACKEND"] = "Agg"
        if args.verify_performance:
            from .performance import run_frozen
            from .shell531 import MainWindow531
            scale, raw = args.verify_performance
            dest = _local(raw)
            if dest.exists() or dest.is_symlink() or scale not in ("10k","100k","250k","1m"):
                return 2
            os.environ["ELECTROCHEM_LAB531_STATE"] = str(dest/"state531")
            os.environ["MPLCONFIGDIR"] = str(dest.parent/("mpl-"+dest.name))
            return run_frozen(scale, dest, window_class=MainWindow531)
        if args.verify_synthetic:
            dest = _local(args.verify_synthetic)
            if dest.exists() or dest.is_symlink():
                return 2
            dest.mkdir(parents=True, exist_ok=False)
            out = dest
            os.environ["ELECTROCHEM_LAB531_STATE"] = str(out/"state")
            os.environ["MPLCONFIGDIR"] = str(out/"mpl")
        os.environ.setdefault("MPLCONFIGDIR", str(settings_dir()/"mpl"))
        from matplotlib.backends import backend_agg, backend_pdf, backend_svg
        from PySide6.QtCore import QCoreApplication, Qt
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtWidgets import QApplication
        from .shell531 import MainWindow531
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        if out:
            QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, True)
        app = QApplication(["ElectroChem Lab Workstation 5.3.1 Preview"])
        app.setApplicationName("ElectroChem Lab Workstation 5.3.1 Preview")
        app.setApplicationVersion(VERSION)
        app.setOrganizationName("ElectroChem Lab")
        if out:
            from tools.phase531_qa import run
            return run(app, out)
        window = MainWindow531()
        window.show()
        if args.project:
            window.open_project(args.project)
        return app.exec()
    except Exception:
        failure = traceback.format_exc()
        if out is not None:
            (out/"failure.txt").write_text(failure, encoding="utf-8")
        elif sys.stderr is not None:
            print(failure, file=sys.stderr)
        else:
            from PySide6.QtWidgets import QApplication, QMessageBox
            app = QApplication.instance() or QApplication([])
            QMessageBox.critical(None, "科研工作站启动失败", failure[-1500:])
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

