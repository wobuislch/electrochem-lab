"""Independent 5.7 preview project and desktop profile."""
import os
from pathlib import Path

VERSION = "0.5.7-preview"
SUFFIX = ".ecl57"

def settings_dir():
    return Path(os.getenv("ELECTROCHEM_LAB57_STATE") or
                Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ElectroChem Lab" / "Workstation 0.5.7")
