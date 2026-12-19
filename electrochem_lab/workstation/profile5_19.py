"""5.19 separate runtime state; the compatible project format remains 5.17."""
import os
from pathlib import Path
import sys

VERSION = "0.5.19-preview"
SUFFIX = ".ecl5_17"


def settings_dir():
    override = os.getenv("ELECTROCHEM_LAB5_19_STATE")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent.parent / "state-519"
    return Path(__file__).resolve().parents[2] / "local" / "phase5_19" / "state"
