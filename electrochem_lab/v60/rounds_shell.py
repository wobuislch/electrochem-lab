"""Explicit product compositions shared by the actual launcher and acceptance adapters.
Attach additive workspaces/controllers to the existing audited shell instead of subclassing
MainWindow once per release. This file does not compute or save scientific results.
"""
def make_window_r4(state_dir,prompt_recovery=True):
    from .r3_ui import make_window_r3
    from .r4_ui import install_r4
    win=make_window_r3(state_dir,prompt_recovery=prompt_recovery)
    install_r4(win)
    win.version='6.0 研发候选 · R4';win.badge.setText(win.version);win._set_name()
    return win

def make_window_r5(state_dir,prompt_recovery=True):
    from .r5_ui import install_r5
    win=make_window_r4(state_dir,prompt_recovery=prompt_recovery)
    install_r5(win)
    win.version='6.0 研发候选 · R5';win.badge.setText(win.version);win._set_name()
    return win

def make_window_r6(state_dir,prompt_recovery=True):
    from .r6_ui import install_r6
    win=make_window_r5(state_dir,prompt_recovery=prompt_recovery)
    install_r6(win)
    win.version='6.0 研发候选 · R6';win.badge.setText(win.version);win._set_name()
    return win
