"""5.18 separate runtime state; the compatible project format remains 5.17."""
import os
from pathlib import Path
import sys

VERSION = "0.5.18-preview"
SUFFIX = ".ecl5_17"


def settings_dir():
    override = os.getenv("ELECTROCHEM_LAB5_18_STATE")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent.parent / "state-518"
    return Path(__file__).resolve().parents[2] / "local" / "phase5_18" / "state"
