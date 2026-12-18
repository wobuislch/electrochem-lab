"""Local independent attachment-carry preview and its own recovery directory."""
import os
from pathlib import Path
import sys

VERSION = "0.5.17-preview"
SUFFIX = ".ecl5_17"


def settings_dir():
    override = os.getenv("ELECTROCHEM_LAB5_17_STATE")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent.parent / "state-517"
    return Path(__file__).resolve().parents[2] / "local" / "phase5_17" / "state"
