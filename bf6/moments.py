"""Stage 4: group kills into moments. moments.csv is always rebuilt from kills.csv
(and the spawns in clips.json).

A moment is a multi-kill: kills at most moment_gap seconds apart (a "double", "triple", ...).
Its streak is the kill streak it is part of: every kill of that life in the clip. A life ends
when I spawn again (the screen goes black: clips.json, stages.detect.spawns); being revived
continues it.
"""
from __future__ import annotations

from bisect import bisect_right

from . import kills as K
from .inventory import load_clips
from .util import MOMENTS_CSV, WORK, locked, log, read_csv, write_csv

FIELDS = ["id", "clip", "recorded_at", "start", "end", "kills", "label", "weapons", "min_confidence",
          "thumbnail", "preview", "kill_times", "preview_start", "preview_end", "clip_name", "streak", "streak_id"]
# streak: kills in the life (within the clip) the moment is part of; empty when the clip
# wasn't searched for spawns yet. streak_id: that life's id, the id of its first moment.
LABELS = {1: "single", 2: "double", 3: "triple", 4: "quad", 5: "penta", 6: "hexa"}
NOT_KILLS = {"not a kill", "not-a-kill", "notakill"}


def label_for(n: int) -> str:
    return LABELS.get(n, f"{n}-kill")


def moment_id(clip: str, first_kill: float) -> str:
    return f"{clip}_{int(round(first_kill * 100)):06d}"


def counted(rows: list[dict]) -> list[dict]:
    return [r for r in rows if (r.get("weapon") or "").strip().lower() not in NOT_KILLS]


def streaks(times: list[float], spawns: list[float]) -> tuple[list[int], dict[int, list[float]]]:
    """Which life each kill (sorted times) belongs to: the number of spawns before it. A kill
    between my death and my spawn (a trade, a grenade) belongs to the life that ended.
    Returns (life of each kill, {life: its kill times})."""
    life = [bisect_right(spawns, t) for t in times]
    by_life: dict[int, list[float]] = {}
    for t, n in zip(times, life):
        by_life.setdefault(n, []).append(t)
    return life, by_life


def build(cfg: dict, rows: list[dict] | None = None, clips: dict | None = None) -> list[dict]:
    rows = counted(K.load() if rows is None else rows)
    clips = load_clips() if clips is None else clips
    gap = float(cfg.get("moment_gap", 5))
    pb, pa = float(cfg.get("pad_before", 3)), float(cfg.get("pad_after", 2))
    margin = float(cfg.get("preview_margin", 10))
    by_clip: dict[str, list[dict]] = {}
    for r in rows:
        by_clip.setdefault(r["clip"], []).append(r)
    out = []
    for cid, rs in by_clip.items():
        rs.sort(key=lambda r: float(r["timestamp"]))
        groups: list[list[dict]] = []
        for r in rs:
            if groups and float(r["timestamp"]) - float(groups[-1][-1]["timestamp"]) <= gap:
                groups[-1].append(r)
            else:
                groups.append([r])
        info = clips.get(cid, {})
        dur = float(info.get("duration") or 0) or None
        det = (info.get("stages") or {}).get("detect") or {}
        searched = "spawns" in det            # clips analysed before spawns were looked for: unknown
        life, by_life = streaks([float(r["timestamp"]) for r in rs], sorted(det.get("spawns") or []))
        life_of = {id(r): n for r, n in zip(rs, life)}
        for g in groups:
            ts = [float(r["timestamp"]) for r in g]
            # A moment normally sits in one life; if a spawn falls inside it, it counts for
            # the longer streak.
            n = max({life_of[id(r)] for r in g}, key=lambda n: len(by_life[n]))
            start = max(0.0, ts[0] - pb)
            end = ts[-1] + pa if dur is None else min(dur, ts[-1] + pa)
            mid = moment_id(cid, ts[0])
            weapons = []
            for r in g:
                w = r.get("weapon") or "unknown"
                if w not in weapons:
                    weapons.append(w)
            out.append({
                "id": mid, "clip": cid, "recorded_at": g[0].get("recorded_at", ""),
                "start": f"{start:.2f}", "end": f"{end:.2f}", "kills": len(g), "label": label_for(len(g)),
                "weapons": "; ".join(weapons),
                "min_confidence": f"{min(float(r.get('confidence') or 0) for r in g):.2f}",
                "thumbnail": f"work/thumbs/{mid}.jpg", "preview": f"work/previews/{mid}.mp4",
                "kill_times": ";".join(f"{t:.2f}" for t in ts),
                "preview_start": f"{max(0.0, start - margin):.2f}",
                "preview_end": f"{(end + margin) if dur is None else min(dur, end + margin):.2f}",
                "clip_name": info.get("name", ""),
                "streak": len(by_life[n]) if searched else "",
                "streak_id": moment_id(cid, by_life[n][0]) if searched else "",
            })
    out.sort(key=lambda m: (m["recorded_at"], m["clip"], float(m["start"])))
    return out


@locked
def run_moments(cfg: dict):
    log("Stage 4: moments")
    ms = build(cfg)
    write_csv(MOMENTS_CSV, ms, FIELDS)
    counts: dict[str, int] = {}
    for m in ms:
        counts[m["label"]] = counts.get(m["label"], 0) + 1
    order = sorted(counts, key=lambda l: min(int(m["kills"]) for m in ms if m["label"] == l))
    log(f"  {len(ms)} moments: " + ", ".join(f"{counts[l]} {l}" for l in order))
    lives = {m["streak_id"]: int(m["streak"]) for m in ms if m["streak_id"]}
    if lives:
        big = sum(1 for n in lives.values() if n >= 5)
        log(f"  {len(lives)} kill streaks (kills in one life), {big} of 5+ kills, longest {max(lives.values())}")
    return ms


def load() -> list[dict]:
    return read_csv(MOMENTS_CSV)
