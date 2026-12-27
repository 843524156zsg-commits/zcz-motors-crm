"""The release fixture deliberately has no physical device backend."""
from datetime import datetime
from pathlib import Path
from typing import NamedTuple
from zoneinfo import ZoneInfo
PROJECT = Path(__file__).resolve().parents[1]
CACHE = PROJECT / ".local"
PRODUCT = Path("ZCZCRM.app")
BUNDLE = "invalid.example.ZCZCRM"
NZ = ZoneInfo("Pacific/Auckland")

class Stop(Exception):
    pass


class Build(NamedTuple):
    version: str
    number: int
    expires: datetime


def require(ok, message):
    if not ok:
        raise Stop(message)

def device(*args, **kwargs):
    raise Stop("No device backend in source distribution.")

if __name__ == "__main__":
    raise SystemExit("Device access is disabled. See docs/APPLE.md.")
