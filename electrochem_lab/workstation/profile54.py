"""Independent 5.4 project and draft profile; no enumeration of older drafts."""
import os
from pathlib import Path

VERSION = "0.5.4-preview"
SUFFIX = ".ecl54"

def settings_dir():
    return Path(os.getenv("ELECTROCHEM_LAB54_STATE") or
                Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ElectroChem Lab" / "Workstation 0.5.4")

