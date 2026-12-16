"""Independent Phase 5.8 candidate storage and profile."""
import os
from pathlib import Path

VERSION = "0.5.8-preview"
SUFFIX = ".ecl58"


def settings_dir():
    return Path(os.getenv("ELECTROCHEM_LAB58_STATE") or
                Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ElectroChem Lab" / "Workstation 0.5.8")
