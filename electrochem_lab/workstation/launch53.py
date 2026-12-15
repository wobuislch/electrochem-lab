"""Phase 5.3 preview. Only explicit .ecl53 opens, isolated synthetic checks."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import traceback

from .profile53 import SUFFIX, VERSION, settings_dir


def main(argv=None):
    cli = argparse.ArgumentParser(prog="ElectroChem Lab 5.3")
    cli.add_argument("project", nargs="?", type=Path)
    cli.add_argument("--version", action="version", version=VERSION)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--verify-compare", nargs=2, help=argparse.SUPPRESS)
    group.add_argument("--verify-matrix", type=Path, help=argparse.SUPPRESS)
    group.add_argument("--verify-performance", nargs=2, help=argparse.SUPPRESS)
    args = cli.parse_args(argv)
    if args.project is not None and (args.project.suffix.lower() != SUFFIX
            or args.verify_compare or args.verify_matrix or args.verify_performance):
        return 2
    out = None
    try:
        from ..desktop.project import _local
        os.environ["QT_API"] = "pyside6"
        os.environ["MPLBACKEND"] = "Agg"
        if args.verify_performance:
            from .performance import run_frozen
            from .shell53 import MainWindow53
            scale, target = args.verify_performance
            dest = _local(target)
            if dest.exists() or dest.is_symlink() or scale not in ("10k","100k","250k","500k","1m"):
                return 2
            os.environ["MPLCONFIGDIR"] = str(dest.parent / ("mpl-" + dest.name))
            return run_frozen(scale, dest, window_class=MainWindow53)
        if args.verify_compare or args.verify_matrix:
            dest = _local(args.verify_compare[1] if args.verify_compare else args.verify_matrix)
            if dest.exists() or dest.is_symlink():
                return 2
            dest.mkdir(parents=True, exist_ok=False)
            out = dest
            os.environ["ELECTROCHEM_LAB53_STATE"] = str(out / "state")
            os.environ["MPLCONFIGDIR"] = str(out / "mpl")
        os.environ.setdefault("MPLCONFIGDIR", str(settings_dir() / "mpl"))
        from matplotlib.backends import backend_agg, backend_pdf, backend_svg
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtCore import QCoreApplication, Qt
        from PySide6.QtWidgets import QApplication
        from .shell53 import MainWindow53
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        if out:
            QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, True)
        app = QApplication(["ElectroChem Lab Workstation Preview"])
        app.setApplicationName("ElectroChem Lab Workstation Preview")
        app.setApplicationVersion(VERSION)
        app.setOrganizationName("ElectroChem Lab")
        if out:
            from tools.phase53_qa import run
            return run(app, out, _local(args.verify_compare[0]) if args.verify_compare else None)
        window = MainWindow53()
        window.show()
        if args.project:
            window.open_project(args.project)
        return app.exec()
    except Exception:
        failure = traceback.format_exc()
        if out is not None:
            (out / "failure.txt").write_text(failure, encoding="utf8")
        elif sys.stderr is not None:
            print(failure, file=sys.stderr)
        else:
            from PySide6.QtWidgets import QApplication, QMessageBox
            app = QApplication.instance() or QApplication([])
            QMessageBox.critical(None, "科研工作站启动失败", failure[-1400:])
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
