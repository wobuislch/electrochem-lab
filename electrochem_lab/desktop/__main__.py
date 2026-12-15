"""Native desktop app entry point."""
import argparse
import os
import traceback
from pathlib import Path


def main(args=None):
    parser = argparse.ArgumentParser(description="ElectroChem Lab · 科研桌面工作站")
    parser.add_argument("project", nargs="?", type=Path)
    parser.add_argument("--smoke-exit", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--smoke-marker", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--verify-release", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--verify-autosave", type=Path, help=argparse.SUPPRESS)
    ns = parser.parse_args(args)
    if ns.verify_autosave is not None and (ns.verify_autosave.exists() or ns.project
                                          or ns.smoke_exit or ns.verify_release is not None):
        return 2
    if ns.verify_release is not None:
        if ns.project or ns.verify_release.exists() or ns.smoke_exit:
            return 2
        os.environ["ELECTROCHEM_LAB_STATE"] = str(ns.verify_release.resolve() / "state")
    try:
        import tkinter as tk
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            except (AttributeError, OSError):
                pass
        if ns.verify_autosave is not None:
            from tools.phase47_autosave_check import run_frozen
            return run_frozen(ns.verify_autosave)
        from .gui import MainWindow
        root = MainWindow(ns.project)
        if ns.verify_release is not None:
            from tools.phase46_release_case import run
            return run(root, ns.verify_release)
        if ns.smoke_exit:
            done = [False]
            def finish():
                try:
                    if root.winfo_width() <= 10 or root.winfo_height() <= 10:
                        raise RuntimeError("window layout did not render")
                    if ns.smoke_marker:
                        with ns.smoke_marker.open("x", encoding="utf-8") as fp:
                            fp.write(f"WINDOW_OK {root.winfo_width()}x{root.winfo_height()}\n")
                    done[0] = True
                finally:
                    root.destroy()
            root.after(800, finish)
            root.mainloop()
            return 0 if done[0] else 1
        root.mainloop()
        return 0
    except Exception:
        traceback.print_exc()
        try:
            from tkinter.messagebox import showerror
            if not ns.smoke_exit and ns.verify_release is None and ns.verify_autosave is None:
                showerror("ElectroChem Lab", "启动失败：\n" + traceback.format_exc()[-1800:])
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
