"""deaths.csv: my deaths found in the kill feed (stage 2).

respawn: seconds into the clip when the screen went black after the death (spawning);
empty when I was revived or the clip ended first. Lives are told apart by the spawns
themselves (clips.json, stages.detect.spawns), which also catch deaths before the clip.
"""
from __future__ import annotations

from .util import DEATHS_CSV, read_csv, write_csv

FIELDS = ["clip", "timestamp", "recorded_at", "respawn", "detect_conf"]


def load() -> list[dict]:
    return read_csv(DEATHS_CSV)


def by_clip() -> dict[str, list[float]]:
    """When I died, for each clip: seconds into it."""
    out: dict[str, list[float]] = {}
    for r in load():
        out.setdefault(r["clip"], []).append(float(r["timestamp"]))
    return out


def save(rows: list[dict]):
    rows = sorted(rows, key=lambda r: (r.get("recorded_at", ""), r["clip"], float(r["timestamp"])))
    write_csv(DEATHS_CSV, rows, FIELDS)


def replace_clip_rows(clip: str, new_rows: list[dict]):
    """Swap one clip's rows; rows of every other clip are kept as they are."""
    save([r for r in load() if r["clip"] != clip] + new_rows)
