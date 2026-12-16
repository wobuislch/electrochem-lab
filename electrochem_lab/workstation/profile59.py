"""Independent Phase 5.9 preview profile."""
import os
from pathlib import Path

VERSION = "0.5.9-preview"
SUFFIX = ".ecl59"


def settings_dir():
    return Path(os.getenv("ELECTROCHEM_LAB59_STATE") or
                Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ElectroChem Lab" / "Workstation 0.5.9")
