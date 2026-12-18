"""Project format stays 5.15; profile and cache belong to this preview."""
import os
from pathlib import Path
import sys

from .profile5_15 import SUFFIX

VERSION = "0.5.16-preview"


def settings_dir():
    override = os.getenv("ELECTROCHEM_LAB5_16_STATE")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent.parent / "state-516"
    return Path(__file__).resolve().parents[2] / "local" / "phase5_16" / "state"
