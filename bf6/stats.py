"""Numbers for the stats page: kills by weapon, multi-kills, sessions and streaks.

Everything is counted in the player's clips, which are highlights saved from a replay
buffer, not whole matches: kills per death and streaks are only what the clips show.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta

from . import kills as K
from .inventory import load_clips
from .moments import NOT_KILLS, by_multi, wholes
from .util import DEATHS_CSV, MOMENTS_CSV, parse_dt, read_csv

SESSION_GAP = timedelta(hours=3)   # clips further apart than this are another session
LABELS = ["single", "double", "triple", "quad", "penta", "hexa"]   # then "7-kill", "8-kill", ...


def _dt(s) -> datetime | None:
    try:
        return parse_dt(s) if s else None
    except Exception:
        return None


def _key(clip: str, t) -> tuple[str, int]:
    return clip, round(float(t) * 100)


def sessions_of(clips: dict) -> dict[str, int]:
    """Session number of each clip: recordings with no gap of SESSION_GAP between them."""
    dated = sorted((d, cid) for cid, c in clips.items() if (d := _dt(c.get("recorded_at"))))
    out, n, last = {}, -1, None
    for d, cid in dated:
        if last is None or d - last > SESSION_GAP:
            n += 1
        out[cid] = n
        last = d
    return out


def session_spans(clips: dict) -> dict[str, tuple[str, str]]:
    """The session of each clip, as this page shows it: when its first and its last recording were made.
    For the review page, which filters by session. A clip without a date isn't in one."""
    clips = _readable(clips)
    of = sessions_of(clips)
    times: dict[int, list[str]] = defaultdict(list)
    for cid, n in of.items():
        times[n].append(clips[cid]["recorded_at"])
    return {cid: (min(times[n]), max(times[n])) for cid, n in of.items()}


def _readable(clips: dict) -> dict:
    return {cid: c for cid, c in clips.items() if not c.get("unreadable")}


def compute(kills: list[dict] | None = None, moments: list[dict] | None = None,
            deaths: list[dict] | None = None, clips: dict | None = None, days: int | None = None) -> dict:
    kills = K.read() if kills is None else kills
    moments = read_csv(MOMENTS_CSV) if moments is None else moments
    deaths = read_csv(DEATHS_CSV) if deaths is None else deaths
    clips = load_clips() if clips is None else clips
    clips = _readable(clips)

    weapon = lambda r: (r.get("weapon") or "").strip()
    kills = [r for r in kills if weapon(r).lower() not in NOT_KILLS]
    if days:   # the days up to the latest clip, so a break from playing doesn't empty the page
        dated = {cid: d for cid, c in clips.items() if (d := _dt(c.get("recorded_at")))}
        if dated:
            cut = max(dated.values()) - timedelta(days=days)
            keep = {cid for cid, d in dated.items() if d >= cut}
            kills = [r for r in kills if r["clip"] in keep]
            moments = [m for m in moments if m["clip"] in keep]
            deaths = [r for r in deaths if r["clip"] in keep]
            clips = {cid: c for cid, c in clips.items() if cid in keep}

    # each kill's moment, to say which kills were part of a multi-kill
    moment_of = {}
    for m in moments:
        for t in (m.get("kill_times") or "").split(";"):
            if t.strip():
                moment_of[_key(m["clip"], t)] = m
    # A multi-kill that goes on in the next recording is a moment in each, and counts as one.
    multi_kills = wholes(moments)
    whole_of = {m["id"]: w for ms, w in zip(by_multi(moments), multi_kills) for m in ms}
    big = lambda r: whole_of.get((moment_of.get(_key(r["clip"], r["timestamp"])) or {}).get("id")) or {}  # noqa: E731
    mk = lambda r: int(big(r).get("kills") or 1)

    # streaks: one per life (streak_id); the moments of a life share its streak
    lives: dict[str, dict] = {}
    for m in moments:
        sid = m.get("streak_id")
        if sid and m.get("streak"):
            life = lives.setdefault(sid, {"id": sid, "clip": m["clip"], "clip_name": m.get("clip_name", ""),
                                          "streak": int(m["streak"]), "recorded_at": m.get("recorded_at", ""),
                                          "start": float(m["start"]), "end": float(m["end"]), "weapons": Counter(),
                                          "thumbnail": m.get("thumbnail", ""), "moments": 0, "best": 0})
            life["end"] = max(life["end"], float(m["end"]))
            life["moments"] += 1
            life["best"] = max(life["best"], int(m["kills"]))
    for r in kills:
        m = moment_of.get(_key(r["clip"], r["timestamp"]))
        if m and m.get("streak_id") in lives:
            lives[m["streak_id"]]["weapons"][weapon(r) or "unknown"] += 1
    streaks = sorted(lives.values(), key=lambda s: (-s["streak"], s["recorded_at"]))

    # weapons
    by_w: dict[str, dict] = {}
    for r in kills:
        w = weapon(r) or "unknown"
        e = by_w.setdefault(w, {"weapon": w, "kills": 0, "in_multi": 0, "best_moment": 0, "best_streak": 0,
                                "first": "", "last": "", "sessions": set(), "by_session": Counter()})
        e["kills"] += 1
        n = mk(r)
        e["in_multi"] += n >= 2
        if n > e["best_moment"] or "top" not in e:
            e["best_moment"] = n
            m = big(r)
            e["top"] = {"id": m.get("id", ""), "label": m.get("label", ""), "thumbnail": m.get("thumbnail", ""),
                        "preview": m.get("preview", ""), "clip_name": m.get("clip_name", "")}
        d = r.get("recorded_at", "")
        e["first"] = min(e["first"] or d, d)
        e["last"] = max(e["last"], d)
    for s in lives.values():
        for w in s["weapons"]:
            if w in by_w:
                by_w[w]["best_streak"] = max(by_w[w]["best_streak"], s["streak"])

    # sessions
    sess_of = sessions_of(clips)
    sess: dict[int, dict] = {}
    for cid, n in sess_of.items():
        c = clips[cid]
        e = sess.setdefault(n, {"n": n, "start": c.get("recorded_at"), "end": c.get("recorded_at"), "clips": 0,
                                "minutes": 0.0, "kills": 0, "deaths": 0, "multis": 0, "best_moment": 0,
                                "best_streak": 0, "weapons": Counter(), "top": None})
        e["clips"] += 1
        e["minutes"] += float(c.get("duration") or 0) / 60
        e["start"] = min(e["start"], c.get("recorded_at"))
        e["end"] = max(e["end"], c.get("recorded_at"))
    for r in kills:
        if (n := sess_of.get(r["clip"])) is not None:
            sess[n]["kills"] += 1
            sess[n]["weapons"][weapon(r) or "unknown"] += 1
            by_w.get(weapon(r) or "unknown", {}).get("sessions", set()).add(n)
            by_w[weapon(r) or "unknown"]["by_session"][n] += 1
    for r in deaths:
        if (n := sess_of.get(r["clip"])) is not None:
            sess[n]["deaths"] += 1
    for m in multi_kills:
        if (n := sess_of.get(m["clip"])) is not None:
            k = int(m["kills"])
            e = sess[n]
            e["multis"] += k >= 2
            if k > e["best_moment"]:
                e["best_moment"] = k
                e["top"] = {"id": m["id"], "label": m["label"], "thumbnail": m.get("thumbnail", ""),
                            "preview": m.get("preview", ""), "clip_name": m.get("clip_name", "")}
    for s in lives.values():
        if (n := sess_of.get(s["clip"])) is not None:
            sess[n]["best_streak"] = max(sess[n]["best_streak"], s["streak"])
    sessions = sorted(sess.values(), key=lambda e: e["start"] or "")
    for e in sessions:
        e["weapons"] = e["weapons"].most_common(3)

    # multi-kill moments
    labels = Counter(m["label"] for m in multi_kills)
    order = LABELS + sorted((l for l in labels if l not in LABELS), key=lambda l: int(l.split("-")[0]))
    multis = [{"label": l, "kills": i + 1 if i < len(LABELS) else int(l.split("-")[0]), "moments": labels[l]}
              for i, l in enumerate(order) if labels[l] or l in LABELS]
    top_moments = [m for _, m in sorted(zip(by_multi(moments), multi_kills), key=lambda x: (-int(x[1]["kills"]), sum(float(m["end"]) - float(m["start"]) for m in x[0])))][:12]

    total_k, total_d = len(kills), len(deaths)
    clip_min = sum(float(c.get("duration") or 0) for c in clips.values()) / 60
    weapons = sorted(by_w.values(), key=lambda e: -e["kills"])
    for e in weapons:
        e["share"] = e["kills"] / total_k if total_k else 0
        e["multi_rate"] = e["in_multi"] / e["kills"]
        e["sessions"] = len(e["sessions"])
        e["by_session"] = [e["by_session"].get(s["n"], 0) for s in sessions]
    lives_n = len(lives)
    return {
        "totals": {
            "kills": total_k, "deaths": total_d, "clips": len(clips), "minutes": round(clip_min, 1),
            "moments": len(multi_kills), "multis": sum(1 for m in multi_kills if int(m["kills"]) >= 2),
            "kills_in_multis": sum(1 for r in kills if mk(r) >= 2),
            "kpd": round(total_k / total_d, 2) if total_d else None,
            "kills_per_min": round(total_k / clip_min, 2) if clip_min else None,
            "lives": lives_n, "kills_per_life": round(sum(s["streak"] for s in lives.values()) / lives_n, 1) if lives_n else None,
            "longest_streak": streaks[0]["streak"] if streaks else 0,
            "best_moment": max((int(m["kills"]) for m in multi_kills), default=0),
            "weapons_used": len(weapons), "sessions": len(sessions),
            "first": min((s["start"] for s in sessions if s["start"]), default=None),
            "last": max((s["end"] for s in sessions if s["end"]), default=None),
        },
        "weapons": weapons,
        "multis": multis,
        "streak_lengths": sorted(Counter(s["streak"] for s in lives.values()).items()),
        "streaks": [{**s, "weapons": s["weapons"].most_common()} for s in streaks[:15]],
        "sessions": sessions,
        "top_moments": [{k: m.get(k, "") for k in ("id", "clip", "label", "kills", "weapons", "thumbnail", "preview",
                                                     "clip_name", "recorded_at", "streak")} for m in top_moments],
    }
