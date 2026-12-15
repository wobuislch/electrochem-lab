"""Names and state separation for the independent Phase 5.2 Windows preview."""
import os
from pathlib import Path

VERSION = "0.5.2-preview"
SUFFIX = ".ecl52"

def settings_dir():
    return Path(os.getenv("ELECTROCHEM_LAB52_STATE") or
                Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ElectroChem Lab" / "Workstation 0.5.2")
