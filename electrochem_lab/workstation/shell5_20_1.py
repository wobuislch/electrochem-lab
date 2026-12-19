"""Independent candidate entry; analysis and project format inherited unchanged."""
from .shell5_20 import MainWindow520
from .profile5_20_1 import SUFFIX,VERSION,settings_dir
class MainWindow5201(MainWindow520):
    version=VERSION
    project_filter="科研工作站 5.17–5.20.1 工程 (*.ecl5_17)"
    def __init__(self,state_dir=None,prompt_recovery=True):
        super().__init__(state_dir=state_dir or settings_dir(),prompt_recovery=prompt_recovery)
