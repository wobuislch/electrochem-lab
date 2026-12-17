"""The comparison-receipt preview does not share drafts with older versions."""
import os
from pathlib import Path

VERSION = "0.5.12-preview"
SUFFIX = ".ecl5_12"


def settings_dir():
    return Path(os.getenv("ELECTROCHEM_LAB5_12_STATE") or
                Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ElectroChem Lab" / "Workstation 0.5.12")
