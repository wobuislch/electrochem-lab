"""Isolated Phase 5.11 preview storage profile."""
import os
from pathlib import Path

VERSION = "0.5.11.3-preview"
SUFFIX = ".ecl5_11"


def settings_dir():
    return Path(os.getenv("ELECTROCHEM_LAB5_11_3_STATE") or
                Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ElectroChem Lab" / "Workstation 0.5.11.3")
