"""Same 5.12 project format, separate 5.12.1 preview state."""
import os
import sys
from pathlib import Path

VERSION = "0.5.12.1-preview"
SUFFIX = ".ecl5_12"


def settings_dir():
    override = os.getenv("ELECTROCHEM_LAB5_12_1_STATE")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent.parent / "state-5121"
    return Path(__file__).resolve().parents[2] / "local" / "phase5_12_1" / "state"
