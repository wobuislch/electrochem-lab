"""Separate local 5.15 preview with an append-only research review format."""
import os
from pathlib import Path
import sys

VERSION = "0.5.15-preview"
SUFFIX = ".ecl5_15"


def settings_dir():
    override = os.getenv("ELECTROCHEM_LAB5_15_STATE")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent.parent / "state-515"
    return Path(__file__).resolve().parents[2] / "local" / "phase5_15" / "state"
