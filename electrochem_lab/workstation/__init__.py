"""Independent Windows workstation preview. Scientific APIs live in the existing core."""
from os import getenv
from pathlib import Path

VERSION = "0.5.1.1-preview"


def workstation_state_dir() -> Path:
    return Path(getenv("ELECTROCHEM_WORKSTATION_STATE") or
                Path(getenv("LOCALAPPDATA") or Path.home()) / "ElectroChem Lab" / "Workstation 0.5.1.1")
