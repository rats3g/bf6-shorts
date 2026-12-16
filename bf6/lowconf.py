"""Stage 5: list low-confidence kills for checking, and apply corrections."""
from __future__ import annotations

from . import kills as K
from .inventory import load_clips
from .util import WORK, log, write_csv

LOWCONF_CSV = WORK / "lowconf" / "lowconf.csv"


def low_rows(cfg: dict) -> list[dict]:
    th = float(cfg.get("low_confidence", 0.7))
    from .moments import NOT_KILLS
    return [r for r in K.load() if not K.is_true(r["manual"]) and float(r.get("confidence") or 0) < th
            and (r.get("weapon") or "").lower() not in NOT_KILLS]


def run_lowconf(cfg: dict):
    from .sheet import sheets

    rows = low_rows(cfg)
    log(f"Stage 5: low-confidence review ({len(rows)} kill(s) below {cfg.get('low_confidence', 0.7)})")
    out = WORK / "lowconf"
    out.mkdir(parents=True, exist_ok=True)
    clips = load_clips()
    rows.sort(key=lambda r: (r["clip"], float(r["timestamp"])))
    listing = [dict(r, clip_name=clips.get(r["clip"], {}).get("name", ""),
                    snapshot=str(K.snap_path(r["clip"], r["timestamp"])),
                    line=str(K.line_path(r["clip"], r["timestamp"]))) for r in rows]
    write_csv(LOWCONF_CSV, listing, ["clip", "clip_name", "timestamp", "weapon", "confidence", "detect_conf",
                                     "victim", "snapshot", "line"])
    paths = sheets(rows, out, prefix="lowconf") if rows else []
    if rows:
        log(f"  listed in {LOWCONF_CSV.relative_to(WORK.parent)}; sheets: {len(paths)} in work/lowconf/")
        log("  correct with: python run.py fix <clip> <time> --weapon NAME | --not-a-kill")
    return rows


def fix_kill(clip: str, t: float, weapon: str | None, not_a_kill: bool):
    clips = load_clips()
    ids = [c for c in clips if c == clip or c.startswith(clip) or clips[c]["name"] == clip
           or clip.lower() in clips[c]["name"].lower()]
    if not ids:
        raise SystemExit(f"No clip matches {clip!r}")
    rows = K.load()
    cands = [r for r in rows if r["clip"] in ids and abs(float(r["timestamp"]) - t) <= 0.6]
    if not cands:
        raise SystemExit(f"No kill within 0.6 s of {t} in {clip!r}")
    r = min(cands, key=lambda r: abs(float(r["timestamp"]) - t))
    from .weapons import normalise_name
    r["weapon"] = "not a kill" if not_a_kill else normalise_name(weapon)
    r.update(method="manual", confidence="1.00", manual="true")
    K.save(rows)
    log(f"{clips[r['clip']]['name']} @ {r['timestamp']}: {r['weapon']} (manual)")
    from .weapons import mark_weapon_stage
    mark_weapon_stage(clips, [r["clip"]])
