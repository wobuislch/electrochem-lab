"""Independent Phase 5.10 preview storage profile."""
import os
from pathlib import Path

VERSION = "0.5.10-preview"
SUFFIX = ".ecl510"


def settings_dir():
    return Path(os.getenv("ELECTROCHEM_LAB510_STATE") or
                Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ElectroChem Lab" / "Workstation 0.5.10")
