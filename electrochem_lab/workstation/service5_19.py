"""5.19 provides a separate default profile; the portable .ecl5_17 format is unchanged."""
from .profile5_19 import settings_dir
from .service5_18 import Workstation518


class Workstation519(Workstation518):
    def __init__(self, state_dir=None):
        super().__init__(state_dir=settings_dir() if state_dir is None else state_dir)
