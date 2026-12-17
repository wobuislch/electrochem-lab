"""Independent 5.14 preview; the read-only review adds no project format."""
import os
from pathlib import Path
import sys

from .profile5_13 import SUFFIX

VERSION = "0.5.14-preview"


def settings_dir():
    override = os.getenv("ELECTROCHEM_LAB5_14_STATE")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent.parent / "state-514"
    return Path(__file__).resolve().parents[2] / "local" / "phase5_14" / "state"
