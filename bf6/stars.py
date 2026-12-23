"""stars.txt: the moments starred on a review page, one id a line. For every short, not one: a good
moment is good whichever short it ends up in.

An id no moment has now stays in the file: its clip may only be missing for a while. (Detecting a
clip's kills again can give a moment another id, which loses its star.)
"""
from __future__ import annotations

from .util import STARS_TXT, atomic_write_text, locked

ABOUT = "# Moments you starred on a short's review page\n"


def load() -> list[str]:
    """The starred moments' ids, oldest star first."""
    lines = STARS_TXT.read_text(encoding="utf-8").splitlines() if STARS_TXT.exists() else []
    return [s.strip() for s in lines if s.strip() and not s.startswith("#")]


@locked
def put(moment_id: str, on: bool):
    """Stars a moment, or takes its star away."""
    ids = load()
    if (moment_id in ids) != on:
        ids = ids + [moment_id] if on else [i for i in ids if i != moment_id]
        atomic_write_text(STARS_TXT, ABOUT + "".join(f"{i}\n" for i in ids))      # empty: none, also for a backup
