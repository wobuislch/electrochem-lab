"""Separate 5.13 figure studio preview and project format."""
import os
import sys
from pathlib import Path

VERSION = "0.5.13-preview"
SUFFIX = ".ecl5_13"


def settings_dir():
    override = os.getenv("ELECTROCHEM_LAB5_13_STATE")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent.parent / "state-513"
    return Path(__file__).resolve().parents[2] / "local" / "phase5_13" / "state"
