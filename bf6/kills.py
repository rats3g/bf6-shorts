"""kills.csv access, plus detection of hand edits (which set manual=true)."""
from __future__ import annotations

from .util import KILLS_CSV, WORK, atomic_write_json, read_csv, read_json, write_csv

FIELDS = ["clip", "timestamp", "recorded_at", "weapon", "method", "confidence", "manual",
          "victim", "detect_conf", "weapon_text"]
# weapon_text: the weapon as the kill feed wrote it ("[M67]" lines, a HUD option), "?" for
# such a line that couldn't be read, empty for icon lines.
AUTO_JSON = WORK / "kills_auto.json"   # what the tool last wrote, to spot hand edits


def key(row) -> str:
    return f"{row['clip']}@{float(row['timestamp']):.2f}"


def crop_path(clip: str, ts: float):
    return WORK / "crops" / clip / f"{float(ts):08.2f}.png"


def line_path(clip: str, ts: float):
    return WORK / "lines" / clip / f"{float(ts):08.2f}.png"


def snap_path(clip: str, ts: float):
    return WORK / "snaps" / clip / f"{float(ts):08.2f}.jpg"


def is_text(row) -> bool:
    """The kill-feed line showed the weapon as text, not an icon."""
    return bool((row.get("weapon_text") or "").strip())


def is_true(v) -> bool:
    return str(v).strip().lower() in ("true", "1", "yes", "y")


def load() -> list[dict]:
    rows = read_csv(KILLS_CSV)
    auto = read_json(AUTO_JSON, {}) or {}
    changed = False
    for r in rows:
        r["manual"] = "true" if is_true(r.get("manual")) else "false"
        k = key(r)
        # A weapon that differs from what the tool wrote was edited by hand.
        if r["manual"] == "false" and k in auto and (r.get("weapon") or "") != (auto[k] or ""):
            r["manual"] = "true"
            r["method"] = "manual"
            r["confidence"] = "1.00"
            changed = True
    if changed:
        save(rows)
    return rows


def save(rows: list[dict]):
    rows = sorted(rows, key=lambda r: (r.get("recorded_at", ""), r["clip"], float(r["timestamp"])))
    write_csv(KILLS_CSV, rows, FIELDS)
    atomic_write_json(AUTO_JSON, {key(r): r.get("weapon", "") for r in rows})


def replace_clip_rows(clip: str, new_rows: list[dict]):
    """Swap one clip's rows atomically; rows of every other clip are kept as they are."""
    rows = [r for r in load() if r["clip"] != clip]
    save(rows + new_rows)
