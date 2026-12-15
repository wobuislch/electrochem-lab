"""Isolated 5.5 project format and state."""
import os
from pathlib import Path

VERSION = "0.5.5-preview"
SUFFIX = ".ecl55"

def settings_dir():
    return Path(os.getenv("ELECTROCHEM_LAB55_STATE") or
                Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ElectroChem Lab" / "Workstation 0.5.5")
