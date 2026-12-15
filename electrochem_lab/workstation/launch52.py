"""Independent local Phase 5.2 launcher and synthetic-only acceptance entry."""
from __future__ import annotations
import argparse
import os
import re
import sys
import traceback
from pathlib import Path

from .profile52 import SUFFIX, VERSION, settings_dir

def main(argv=None):
    parser=argparse.ArgumentParser(prog="ElectroChem Lab 5.2")
    parser.add_argument("project",nargs="?",type=Path)
    parser.add_argument("--version",action="version",version=VERSION)
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--verify-window",type=Path,help=argparse.SUPPRESS)
    group.add_argument("--verify-lifecycle",type=Path,help=argparse.SUPPRESS)
    group.add_argument("--verify-performance",nargs=2,help=argparse.SUPPRESS)
    group.add_argument("--verify-recovery",nargs=3,help=argparse.SUPPRESS)
    ns=parser.parse_args(argv)
    if ns.project is not None and (ns.project.suffix.lower()!=SUFFIX or ns.verify_window or
                                   ns.verify_lifecycle or ns.verify_performance or ns.verify_recovery):
        return 2
    from ..desktop.project import _local
    output=ns.verify_window or ns.verify_lifecycle
    recovery_state=None
    scenario=None
    try:
        if ns.verify_recovery:
            scenario, raw_out, raw_state=ns.verify_recovery
            output=_local(raw_out)
            recovery_state=_local(raw_state)
            parent=recovery_state.parent.resolve(strict=True)
            match=re.fullmatch(r"multi-([0-9a-f]{32})",parent.name)
            token=parent/"synthetic.token"
            if (scenario not in ("A","B","C","D","E","F") or
                output.name != scenario or recovery_state.name != "state" or
                output.parent.resolve(strict=True) != parent or
                recovery_state.resolve(strict=True) != parent/"state" or not recovery_state.is_dir() or
                [x.lower() for x in parent.parts[-4:-1]]!=["local","phase52","qa"] or
                token.is_symlink() or not token.is_file() or token.stat().st_size>50 or
                not match or match[1]!=os.getenv("ECL52_QA_TOKEN") or
                token.read_text(encoding="ascii").strip()!=match[1]):
                return 2
        if output is not None:
            output=_local(output)
            if output.exists() or output.is_symlink():
                return 2
            output.mkdir(parents=True,exist_ok=False)
            os.environ["ELECTROCHEM_LAB52_STATE"]=str(recovery_state or output/"state")
            os.environ["MPLCONFIGDIR"]=str(output/"mpl")
        os.environ["QT_API"]="pyside6"
        os.environ["MPLBACKEND"]="Agg"
        conf=settings_dir()/"mpl"
        os.environ.setdefault("MPLCONFIGDIR",str(conf))
        if ns.verify_performance:
            scale,raw=ns.verify_performance
            target=_local(raw)
            if target.exists() or target.is_symlink() or scale not in ("10k","100k","250k","500k","1m"):
                return 2
            from .performance import run_frozen
            from .shell52 import MainWindow52
            return run_frozen(scale,target,window_class=MainWindow52)
        from matplotlib.backends import backend_agg, backend_pdf, backend_svg
        from matplotlib.figure import Figure
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtCore import QCoreApplication, Qt
        if ns.verify_lifecycle:
            QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs,True)
        from PySide6.QtWidgets import QApplication
        from .shell52 import MainWindow52
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        app=QApplication(["ElectroChem Lab Workstation Preview"])
        app.setApplicationName("ElectroChem Lab Workstation Preview")
        app.setApplicationVersion(VERSION)
        app.setOrganizationName("ElectroChem Lab")
        if ns.verify_window:
            from .shell import SPACES
            from tools.phase51_window_check import run
            class CheckCompatibility(MainWindow52):
                # Scientific regression fixtures use the original label/editor
                # controls; --verify-lifecycle exercises the new ELN pages.
                spaces=SPACES
                def _lab_flush(self):
                    return True
            w=CheckCompatibility(prompt_recovery=False)
            w.show()
            return run(app,w,output)
        w=MainWindow52(prompt_recovery=output is None)
        w.show()
        if ns.verify_recovery:
            from tools.phase52_recovery_qa import run_window
            return run_window(app,w,output,scenario)
        if ns.verify_lifecycle:
            from tools.phase52_lifecycle_qa import run_window
            return run_window(app,w,output)
        if ns.project:
            w.open_project(ns.project)
        return app.exec()
    except Exception:
        failure=traceback.format_exc()
        if output and output.is_dir():
            (output/"failure.txt").write_text(failure,encoding="utf8")
        elif sys.stderr is not None:
            print(failure,file=sys.stderr)
        else:
            try:
                from PySide6.QtWidgets import QApplication,QMessageBox
                app=QApplication.instance() or QApplication([])
                QMessageBox.critical(None,"科研工作站启动失败",failure[-1400:])
            except Exception:
                pass
        return 1

if __name__=="__main__":
    raise SystemExit(main())
