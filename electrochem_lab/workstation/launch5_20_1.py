"""5.20.1 ordinary positional project start and explicitly isolated QA only."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import traceback

from .profile5_20_1 import SUFFIX, VERSION, settings_dir


def main(argv=None):
    cli = argparse.ArgumentParser(prog="ElectroChem Lab 5.20.1")
    cli.add_argument("project", nargs="?", type=Path)
    cli.add_argument("--version", action="version", version=VERSION)
    cli.add_argument("--verify-synthetic", type=Path, help=argparse.SUPPRESS)
    cli.add_argument("--verify-stage", choices=("pin", "compare", "review", "reopen", "draft", "recover"),
                     help=argparse.SUPPRESS)
    args = cli.parse_args(argv)
    if args.project is not None and (args.project.suffix.lower() != SUFFIX or args.verify_synthetic):
        return 2
    if (args.verify_stage is None) != (args.verify_synthetic is None):
        return 2
    out = None
    try:
        from ..desktop.project import _local
        os.environ["QT_API"] = "pyside6"
        os.environ["MPLBACKEND"] = "Agg"
        if args.verify_synthetic:
            dest = _local(args.verify_synthetic)
            if dest.exists() or dest.is_symlink():
                return 2
            dest.mkdir(parents=True, exist_ok=False)
            out = dest
            os.environ["ELECTROCHEM_LAB5_20_1_STATE"] = str(out.parent / "local-profile")
            os.environ["MPLCONFIGDIR"] = str(out / "mpl")
        os.environ.setdefault("MPLCONFIGDIR", str(settings_dir() / "mpl"))
        from matplotlib.backends import backend_agg, backend_pdf, backend_svg
        from PySide6.QtCore import QCoreApplication, Qt
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtWidgets import QApplication
        from .shell5_20_1 import MainWindow5201
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        if out:
            QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, True)
        app = QApplication(["ElectroChem Lab Workstation 5.20.1 Preview"])
        app.setApplicationName("ElectroChem Lab Workstation 5.20.1 Preview")
        app.setApplicationVersion(VERSION)
        app.setOrganizationName("ElectroChem Lab")
        if out:
            try:
                from tools.phase5_20_1_qa import run
            except ModuleNotFoundError as e:
                if e.name not in ("tools", "tools.phase5_20_1_qa"):
                    raise
                raise ValueError("This source-only copy does not include the packaged synthetic QA.") from e
            return run(app, out, args.verify_stage)
        window = MainWindow5201()
        window.show()
        if args.project:
            window.open_project(args.project)
        return app.exec()
    except Exception:
        failure = traceback.format_exc()
        if out is not None:
            (out / "failure.txt").write_text(failure, encoding="utf-8")
        elif sys.stderr is not None:
            print(failure, file=sys.stderr)
        else:
            from PySide6.QtWidgets import QApplication, QMessageBox
            app = QApplication.instance() or QApplication([])
            QMessageBox.critical(None, "科研工作站启动失败", failure[-1500:])
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
