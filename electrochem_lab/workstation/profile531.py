"""Separate candidate version and default draft/profile directory."""
import os
from pathlib import Path

VERSION = "0.5.3.1-preview"
SUFFIX = ".ecl531"

def settings_dir():
    return Path(os.getenv("ELECTROCHEM_LAB531_STATE") or
                Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ElectroChem Lab" / "Workstation 0.5.3.1")

