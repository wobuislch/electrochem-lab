"""Independent 5.3 state; never enumerate old preview drafts."""
import os
from pathlib import Path

VERSION = "0.5.3-preview"
SUFFIX = ".ecl53"


def settings_dir():
    return Path(os.getenv("ELECTROCHEM_LAB53_STATE") or
                Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ElectroChem Lab" / "Workstation 0.5.3")
