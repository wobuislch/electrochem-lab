"""Independent 5.6 preview project format and desktop state."""
import os
from pathlib import Path

VERSION = "0.5.6-preview"
SUFFIX = ".ecl56"

def settings_dir():
    return Path(os.getenv("ELECTROCHEM_LAB56_STATE") or
                Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ElectroChem Lab" / "Workstation 0.5.6")
