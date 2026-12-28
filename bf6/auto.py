"""Automatic shorts: automations that make and build a short from a play session's best clips.

An automation (automations.json, made on the /auto/ page) is a name, a recipe, how much goes in (seconds or
a number of clips, at least and at most), what to do when that isn't there, and how many shorts it may make of a
session. They run in the order of the list, once a session is over (Runner), or when asked for (run_by_hand; run_all for
every session that one has made nothing from yet).

What one picks from a session (pick):
  a clip      a moment that matches the recipe, with its parts in the next recordings when it goes on there; for a recipe of streaks (streak_min) a whole life, all its
              matching moments together, in order: a 12-kill streak is one clip, not one of its kills. Each
              moment is a cut, so the quiet time between them is left out
  the best    most kills, then the fastest, then the longest streak. One that doesn't fit is passed over for
              the next best, and the same fight in a second recording counts once
  no reuse    unless its "reuse" is on, a clip in another short's cut list isn't taken. So the order counts:
              what one takes, those below it don't get
  more shorts with "shorts" above 1 it picks again from what is left, as long as there is enough for another
              (pick_all). Those never share a clip, whatever "reuse" says
The recipe's own dates don't count: the session takes their place.

The short is one like any other. auto.json in its folder says who made it, from which session, and what its
files were: as long as they still are (untouched), playing on in the same session may replace it.
work/automations.json keeps what has run, so that nothing runs twice and what was missed runs at the next start.
"""
from __future__ import annotations

import hashlib
import secrets
import shutil
import threading
import time
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from . import build as B
from . import deaths as DT
from . import kills as K
from . import moments as M
from . import shorts as R
from . import stats as ST
from .backup import SHORT_HAND
from .inventory import load_clips
from .presets import Invalid
from .util import (AUTOMATIONS_JSON, CLIPS_JSON, DATA_LOCK, KILLS_CSV, MOMENTS_CSV, RECIPES, ROOT, SHORTS, WORK, atomic_write_json,
                   load_config, log, parse_dt, read_json)

STATE_JSON = WORK / "automations.json"
SHORT_JSON = "auto.json"         # in the folder of a short an automation made
LONGEST = B.SHORTS_MAX - 1       # seconds, also when clips are counted: a build is up to a frame per cut longer
LOOK_EVERY = 15                  # seconds between looks whether something is due
OVER_AFTER = 20 * 60             # seconds after the game closed, or after the last recording: the session is over
PREVIEWED = 8                    # sessions the page tries an automation on
NAME_MAX = 60                    # with the date and a number after it, a short's name (at most 80)
ORDERS = {"best_last": "Best last", "best_first": "Best first", "hook": "Second best first, best last",
          "time": "As they happened"}
FEW = {"nothing": "Make nothing", "save": "Save them up for the next session, until there is enough"}
LIMITS = {"length": (5, 180), "clips": (1, 20)}      # what "at least" and "at most" can be
SHORTS_MOST = 20                 # shorts one automation can make of a session
LEAST_MAX = {"length": 170, "clips": 20}             # "at least": whole clips never fill the last seconds up to LONGEST
DEFAULTS = {"on": True, "recipe": "", "style": "", "by": "length", "length": [30, 180], "clips": [1, 1],
            "order": "best_last", "few": "nothing", "reuse": False, "shorts": 1}
# What the list holds, switched off, until you change something in it: automations.json is made then.
EXAMPLES = [{"id": "streak", "name": "Streak of the night", "recipe": "kill-streaks-10", "by": "clips", "clips": [1, 1]},
            {"id": "marauders", "name": "Marauders", "recipe": "marauders", "length": [45, 180], "few": "save"}]

_lock = threading.RLock()        # one run, or change to the list, at a time


# ---------------------------------------------------------------- the list
def load() -> list[dict]:
    """The automations, in the order they run."""
    if not AUTOMATIONS_JSON.exists():
        return [{**DEFAULTS, **a, "on": False, "since": _now()} for a in EXAMPLES if (RECIPES / f"{a['recipe']}.yaml").is_file()]
    try:
        got = read_json(AUTOMATIONS_JSON, []) or []
        return [{**DEFAULTS, **a, "id": str(a["id"]), "name": str(a["name"])} for a in got]
    except Exception as e:
        raise SystemExit(f"automations.json can't be read: {R.why_unreadable(e)}") from None


def _save(autos: list[dict]):
    atomic_write_json(AUTOMATIONS_JSON, autos)


def check(data: dict) -> dict:
    """An automation as the page sends it, checked: without its id and since."""
    if not isinstance(data, dict):
        raise Invalid("Send the automation as a mapping")
    a = {k: data.get(k, v) for k, v in DEFAULTS.items()}
    name = " ".join(str(data.get("name") or "").split())
    if not name:
        raise Invalid("Give it a name first")
    if len(name) > NAME_MAX:
        raise Invalid(f"The name can be at most {NAME_MAX} characters")
    try:
        R.check_name(name)
        R.check_name(f"{name} 2026-01-01")
    except SystemExit:
        raise Invalid("Use letters, digits, spaces, '-', '_' and '.' in the name: its shorts are called after it") from None
    if not any(r["name"] == a["recipe"] for r in R.recipes()):
        raise Invalid(f"There is no recipe {a['recipe']!r}" if a["recipe"] else "Pick a recipe")
    if a["style"] and not any(s["name"] == a["style"] for s in R.styles()):
        raise Invalid(f"There is no style {a['style']!r}")
    for key, known in (("by", LIMITS), ("order", ORDERS), ("few", FEW)):
        if a[key] not in known:
            raise Invalid(f"Unknown {key} {a[key]!r}")
    for key, (lo, hi) in LIMITS.items():
        try:
            least, most = (int(v) for v in a[key])
        except (TypeError, ValueError):
            raise Invalid("At least and at most must be whole numbers") from None
        if not lo <= least <= most <= hi:
            raise Invalid(f"At least and at most must be from {lo} to {hi}, and at most not less than at least")
        a[key] = [min(least, LEAST_MAX[key]), most]
    try:
        a["shorts"] = int(a["shorts"])
    except (TypeError, ValueError):
        raise Invalid("The number of shorts must be a whole number") from None
    if not 1 <= a["shorts"] <= SHORTS_MOST:
        raise Invalid(f"The number of shorts must be from 1 to {SHORTS_MOST}")
    return {"name": name, **a, "on": a["on"] is True, "reuse": a["reuse"] is True}


def resting():
    """Held (`with`) while no automation may run or pick clips. Taken before the jobs' lock: a run takes that one too."""
    return _lock


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def save(data: dict) -> dict:
    """Saves an automation: a new one (without an id) goes to the end of the list. Returns it. "since": only
    what is played after it was switched on makes it run by itself."""
    new = check(data)
    with _lock:
        autos = load()
        if any(a["name"].lower() == new["name"].lower() and a["id"] != data.get("id") for a in autos):
            raise Invalid(f"There is already an automation called {new['name']!r}")
        if not data.get("id"):
            new = {"id": secrets.token_hex(4), **new, "since": _now()}
            _save([*autos, new])
            return new
        old = _of(autos, data["id"])
        new = {"id": old["id"], **new, "since": _now() if new["on"] and not old["on"] else old.get("since") or _now()}
        _save([new if a is old else a for a in autos])
        return new


def _of(autos: list[dict], aid) -> dict:
    got = next((a for a in autos if a["id"] == aid), None)
    if got is None:
        raise Invalid("That automation is gone")
    return got


def delete(aid: str):
    """Shorts it made stay."""
    with _lock:
        autos = load()
        gone = _of(autos, aid)
        _save([a for a in autos if a is not gone])


def move(aid: str, by: int):
    """One place up (-1) or down (1) in the order they run."""
    with _lock:
        autos = load()
        i = autos.index(_of(autos, aid))
        j = min(max(0, i + (1 if by > 0 else -1)), len(autos) - 1)
        autos.insert(j, autos.pop(i))
        _save(autos)


def users(kind: str, name: str) -> list[str]:
    """The automations that use a recipe or style. Not the examples: a recipe of theirs can be deleted."""
    if not AUTOMATIONS_JSON.exists():
        return []
    try:
        return [a["name"] for a in load() if str(a[kind]).lower() == name.lower()]
    except SystemExit:
        return []


# ---------------------------------------------------------------- sessions
class Library:
    """The kills, clips and shorts as they are now, read once for a run or a preview."""

    def __init__(self):
        with DATA_LOCK:          # of one moment, also while an analysis writes them
            self.moments, self.clips = M.load(), load_clips()
            self.deaths, self.kills = DT.by_clip(), K.read()
        self.by_id = M.with_streaks(self.moments)
        self.sessions = sessions(self.moments, self.clips)
        self._extras: dict[str, float] = {}
        self._parts: dict[tuple, tuple[dict, dict]] = {}

    def parts(self, auto: dict) -> tuple[dict, dict]:
        key = (auto["recipe"], auto["style"])
        if key not in self._parts:
            self._parts[key] = parts(auto)
        return self._parts[key]

    def of(self, sess: list[dict]) -> list[dict]:
        clips = {c for s in sess for c in s["clips"]}
        return [m for m in self.moments if m["clip"] in clips]

    def about(self, units: list[list[dict]], ids: set[str]) -> list[dict]:
        """Those of the moments `ids` that can show the same fight as one of units: recorded within a day of them."""
        def when(m: dict) -> float | None:
            try:
                return _seconds(self.clips[m["clip"]]["recorded_at"])
            except (KeyError, TypeError, ValueError):
                return None
        times = [t for u in units for m in u if (t := when(m)) is not None]
        if not times:
            return []
        lo, hi = min(times) - 86400, max(times) + 86400
        found = (self.by_id[i] for i in ids if i in self.by_id and "moments" not in self.by_id[i])
        return [m for m in found if (t := when(m)) is not None and lo <= t <= hi]

    def unnamed(self, sess: dict) -> int:
        clips = set(sess["clips"])
        return sum(1 for r in self.kills if r["clip"] in clips and not (r.get("weapon") or "").strip()
                   and not K.is_true(r.get("manual")))

    def extras(self, style: dict) -> float:
        """Seconds of the style's intro and outro. (One that can't be read: the build says so.)"""
        total = 0.0
        for key in ("intro", "outro"):
            if p := style.get(key):
                f = Path(p) if Path(p).is_absolute() else ROOT / p
                if str(f) not in self._extras:
                    try:
                        self._extras[str(f)] = B.probe_duration(f)
                    except Exception:
                        self._extras[str(f)] = 0.0
                total += self._extras[str(f)]
        return total


def sessions(moments: list[dict], clips: dict) -> list[dict]:
    """The sessions (as the stats page counts them) with a moment in a clip that is still there, oldest first: "first" and
    "last" (when their first and last recording were made), "over" (when the last one ended) and "clips"."""
    spans, has = ST.session_spans(clips), {m["clip"] for m in moments if not (clips.get(m["clip"]) or {}).get("missing")}
    out: dict[tuple, dict] = {}
    for cid, span in spans.items():
        s = out.setdefault(span, {"first": span[0], "last": span[1], "over": datetime.min, "clips": []})
        s["clips"].append(cid)
        s["over"] = max(s["over"], _ended(clips[cid]))
    return [s for _, s in sorted(out.items()) if has & set(s["clips"])]


def _ended(clip: dict) -> datetime:
    """When a recording ended. Its name can hold the time it began or the time it was saved: the file's own time
    says which, unless it was copied since."""
    end = parse_dt(clip["recorded_at"]) + timedelta(seconds=float(clip.get("duration") or 0))
    return min(end, datetime.fromtimestamp(clip["mtime"])) if clip.get("mtime") else end


def _day(sess: dict) -> str:
    """The day a session began: one from 22:00 to 01:00 is of that evening."""
    return parse_dt(sess["first"]).date().isoformat()


# ---------------------------------------------------------------- picking
def _times(m: dict) -> list[float]:
    return [float(t) for t in m["kill_times"].split(";")]


def _units(recipe: dict, found: list[dict]) -> list[list[dict]]:
    """The clips there are to pick from, the best first: each one multi-kill (in parts when it's in several recordings),
    or for streaks one life's moments."""
    if int(recipe.get("streak_min") or 0) > 1:
        lives: dict[str, list[dict]] = {}
        for m in found:
            lives.setdefault(m.get("streak_id") or m["id"], []).append(m)
        units = [sorted(ms, key=lambda m: float(m["start"])) for ms in lives.values()]
        return sorted(units, key=lambda u: (-int(u[0].get("streak") or 0), -sum(int(m["kills"]) for m in u),
                                            _times(u[-1])[-1] - _times(u[0])[0], R._when(u[0])))
    return sorted(M.by_multi(found), key=lambda u: (-sum(int(m["kills"]) for m in u), M.seconds_of(u),
                                                    -max(int(m.get("streak") or 0) for m in u), R._when(u[0])))


@lru_cache(maxsize=8192)
def _seconds(when: str) -> float:
    return parse_dt(when).timestamp()


SAME_WITHIN = 3.0       # seconds two recordings' times can be off
SAME_KILL = 0.4         # seconds the kills in them can be apart then


def same_fight(a: dict, b: dict, clips: dict) -> bool:
    """Do two moments show the same kills, in recordings that overlap (a replay saved twice)? Only when they are at the
    same time and the same time apart: kills a like time apart are common, and say nothing alone."""
    if a["clip"] == b["clip"]:
        return False
    ca, cb = clips.get(a["clip"]) or {}, clips.get(b["clip"]) or {}
    if "mtime" in (ca.get("recorded_at_source"), cb.get("recorded_at_source")):      # perhaps when it was copied
        return False
    try:
        begun = _seconds(cb["recorded_at"]) - _seconds(ca["recorded_at"])
        ended = begun - float(cb.get("duration") or 0) + float(ca.get("duration") or 0)
    except (KeyError, TypeError, ValueError):
        return False
    if min(abs(begun), abs(ended)) > 3600:      # far apart: no recording is that long
        return False
    ta, tb = _times(a), _times(b)
    for off in {begun, ended}:           # the time in a recording's name: when it began, or was saved
        there = [t + off for t in tb]
        for x in ta:
            for y in there:
                if abs(x - y) <= SAME_WITHIN and _line_up(ta, [t + x - y for t in there]):
                    return True
    return False


def _line_up(ta: list[float], tb: list[float]) -> bool:
    """Are the kills in the time that both show the same ones? One in a few may be missed in one of them."""
    lo, hi = max(ta[0], tb[0]) - SAME_KILL, min(ta[-1], tb[-1]) + SAME_KILL
    a, b = [t for t in ta if lo <= t <= hi], [t for t in tb if lo <= t <= hi]
    same = sum(1 for t in a if any(abs(t - u) <= SAME_KILL for u in b))
    return same >= max(min(2, len(ta), len(tb)), 0.7 * max(len(a), len(b)))


def _in_order(units: list[list[dict]], order: str) -> list[list[dict]]:
    """Picked clips (the best first) as they play."""
    if order == "time":
        return sorted(units, key=lambda u: R._when(u[0]))
    if order == "best_first":
        return units
    if order == "hook" and len(units) > 2:
        return [units[1], *units[:1:-1], units[0]]
    return units[::-1]


def _cuts(units: list[list[dict]], ends: dict, by_id: dict, recipe: dict) -> list[dict]:
    """The cut list's rows (a cut without its quiet parts is several)."""
    cards: list[dict] = []
    for m in (m for u in units for m in u):
        cards.append(R.new_cut(recipe, m, ends[m["id"]], cards[-1] if cards else None, by_id))
    return R.rows_of(cards)


def clock(s: float) -> str:
    return f"{int(round(s)) // 60}:{int(round(s)) % 60:02d}"


def _many(n: int, word: str = "clip") -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def parts(auto: dict) -> tuple[dict, dict]:
    """The recipe (without its dates) and the style an automation uses; SystemExit says what is wrong with them."""
    path = R.find_recipe(auto["recipe"])
    try:
        recipe = {**R.check_recipe(R.load_yaml(path)), "recorded": {}}
    except Exception as e:
        raise SystemExit(f"Its recipe can't be read: {R.why_unreadable(e)}") from None
    return recipe, R.find_style(auto["style"] or recipe.get("style") or R.DEFAULT_STYLE)


def pick(auto: dict, moments: list[dict], used: set[str], lib: Library) -> dict:
    """What an automation makes of these moments; used: those it can't have. Returns {"made": is it enough?, "why":
    if not, "cuts": cut list rows, "clips": how many, "seconds", "units"}; also when it isn't enough, as far as it got."""
    recipe, style = lib.parts(auto)
    out = {"made": False, "why": "", "cuts": [], "clips": 0, "seconds": 0.0, "units": []}
    units = _units(recipe, R.select(recipe, moments, clips=lib.clips))
    if not units:
        return {**out, "why": "No clip matches the recipe"}
    gone = lib.about(units, used)
    free = [u for u in units if not any(m["id"] in used for m in u) and not _seen(u, gone, lib.clips)]
    if not free:
        return {**out, "why": f"{'The clip that matches is' if len(units) == 1 else f'All {len(units)} clips that match are'} "
                              "in another short"}
    taken = len(units) - len(free)
    more = f" ({taken} more {'is' if taken == 1 else 'are'} in another short)" if taken else ""
    extra, clips = lib.extras(style), auto["by"] == "clips"
    least, most = auto[auto["by"]]
    least = min(least, LEAST_MAX[auto["by"]])        # (one saved before there was a limit)
    longest = LONGEST if clips else min(most, LONGEST)
    fps = float((style.get("output") or {}).get("fps") or 60)
    ends = {i: ab for u in free for i, ab in R.ends_of(recipe, u, lib.clips, lib.deaths).items()}

    def made_of(units):
        rows = _cuts(_in_order(units, auto["order"]), ends, lib.by_id, recipe)
        return rows, extra + R.length(rows, style, lib.by_id)
    got: list[list[dict]] = []
    rows, secs = [], 0.0
    for u in free:
        if clips and len(got) == most:
            break
        if _seen(u, [m for g in got for m in g], lib.clips):
            continue
        longer, length = made_of([*got, u])
        if length <= min(longest, B.SHORTS_MAX - len(longer) / fps) + 0.05:       # (many quiet parts left out: many rows)
            got, rows, secs = [*got, u], longer, length
    out.update(cuts=rows, clips=len(got), seconds=round(secs, 1), units=_in_order(got, auto["order"]))
    if not got:
        return {**out, "why": f"No clip that matches fits in {clock(180 if clips else most)}{more}"}
    if clips and len(got) < least:
        return {**out, "why": f"{len(got)} of the {least} clips it needs{more}"}
    if not clips and secs < least - 0.5:
        return {**out, "why": f"{clock(secs)} of the {clock(least)} it needs{more}"}
    return {**out, "made": True}


def pick_all(auto: dict, moments: list[dict], used: set[str], lib: Library) -> list[dict]:
    """What it makes of these moments, a pick for each short, the best first. When there isn't enough for one: only
    that pick, which says why."""
    out: list[dict] = []
    while len(out) < auto["shorts"]:
        got = pick(auto, moments, used, lib)
        if not got["made"]:
            return out or [got]
        out.append(got)
        used = used | _takes(got)
    return out


def _seen(unit: list[dict], others: list[dict], clips: dict) -> bool:
    return any(same_fight(m, o, clips) for m in unit for o in others)


def _takes(got: dict) -> set[str]:
    return {r["moment_id"] for r in got["cuts"]}


def waits(auto: dict, sess: dict, lib: Library) -> int:
    """How many of the session's kills need a weapon name before this automation can choose."""
    try:
        recipe, _ = lib.parts(auto)
    except SystemExit:
        return 0
    return lib.unnamed(sess) if R.recipe_weapons(recipe) or float(recipe.get("confidence_min") or 0) > 0 else 0


# ---------------------------------------------------------------- trying one on past sessions
def preview(data: dict, count: int = PREVIEWED) -> list[dict]:
    """What the automation the page shows (perhaps not saved) would have made of the last sessions, newest first, with
    those above it in the list running before it. As if there were no shorts yet: one it made of a session is in "short".
    "more": the shorts after the first."""
    auto = {**check({**data, "name": "x"}), "id": data.get("id") or ""}         # (the name isn't finished while you type)
    autos = load()
    at = next((i for i, a in enumerate(autos) if a["id"] == auto["id"]), len(autos))
    lib, before = Library(), [a for a in autos[:at] if a["on"]]
    shown, own, kept = lib.sessions[-count:], made_shorts(), {}
    had = _had(R.used_elsewhere("", lib.by_id)) if auto["id"] else {}
    rows, used = [], set()
    for i, sess in enumerate(shown):
        for a in [*before, auto]:
            pool = shown[kept.get(a["id"], 0):i + 1] if a["few"] == "save" else [sess]
            try:
                gots = pick_all(a, lib.of(pool), set() if a["reuse"] else used, lib)
            except SystemExit as e:
                if a is auto:
                    raise Invalid(str(e.code))
                continue
            if gots[0]["made"]:
                used = used.union(*map(_takes, gots))
                kept[a["id"]] = i + 1
        there = [n for n, s in own.items() if auto["id"] and _made_from(s, auto, sess)]
        same = _same(gots, there, had)
        others = [n for n in there if n not in same.values()]       # changed since, or made with other settings
        lines = [{"seconds": g["seconds"], "clips": g["clips"], "cuts": [_block(u, g) for u in g["units"]],
                  "short": same.get(k) or (others.pop(0) if others else None)} for k, g in enumerate(gots)]
        rows.append({"first": sess["first"], "from": pool[0]["first"], "day": _day(sess), "made": gots[0]["made"], "why": gots[0]["why"],
                     "unnamed": waits(auto, sess, lib), **lines[0], "more": lines[1:]})
    return rows[::-1]


def _had(elsewhere: dict[str, list[str]]) -> dict[str, set[str]]:
    """R.used_elsewhere the other way around: a short's name -> the moments in its cut list."""
    out: dict[str, set[str]] = {}
    for i, names in elsewhere.items():
        for n in names:
            out.setdefault(n, set()).add(i)
    return out


def _same(gots: list[dict], names: list[str], had: dict[str, set[str]]) -> dict[int, str]:
    """Which picks are in a short already, all of it and nothing else: the pick's place -> the short."""
    out: dict[int, str] = {}
    for k, got in enumerate(gots):
        if got["made"] and (n := next((n for n in names if n not in out.values() and had.get(n) == _takes(got)), None)):
            out[k] = n
    return out


def _block(unit: list[dict], got: dict) -> dict:
    ids = {m["id"] for m in unit}
    weapons = dict.fromkeys(w for m in unit for w in m["weapons"].split("; ") if w)
    return {"kills": sum(int(m["kills"]) for m in unit), "moments": len(M.by_multi(unit)), "weapons": ", ".join(weapons),
            "seconds": round(sum(r["out"] - r["in"] for r in got["cuts"] if r["moment_id"] in ids), 1)}


# ---------------------------------------------------------------- the shorts they made
def of_short(name: str) -> dict | None:
    """What auto.json in a short's folder says: {"automation", "name", "short", "first" and "last" (of the session),
    "from" (the first session it picked from), "clips" (the session's), "made", "files"}."""
    try:
        got = read_json(R.short_dir(name) / SHORT_JSON, None)
        return got if isinstance(got, dict) and isinstance(got.get("clips"), list) else None
    except Exception:
        return None


def made_shorts() -> dict[str, dict]:
    """The shorts automations made: name -> its auto.json."""
    return {d.name: got for d in (sorted(SHORTS.iterdir()) if SHORTS.exists() else [])
            if (d / "recipe.yaml").is_file() and (got := of_short(d.name))}


def _made_from(short: dict, auto: dict, sess: dict) -> bool:
    return short.get("automation") == auto["id"] and bool(set(short["clips"]) & set(sess["clips"]))


def _files(name: str) -> dict[str, str]:
    """What is in a short's folder that you can change: file -> hash."""
    d = R.short_dir(name)
    return {n: hashlib.sha1((d / n).read_bytes()).hexdigest() for n in SHORT_HAND if (d / n).is_file()}


def as_made(name: str):
    """The tool itself changed a file of a short that was `untouched` (its subtitles are made just before a build)."""
    if got := of_short(name):
        atomic_write_json(R.short_dir(name) / SHORT_JSON, {**got, "files": _files(name)})


def untouched(name: str) -> bool:
    """Is a short still as an automation made it: not changed, renamed, posted, exported or given a file, and no sequel to it?"""
    got = of_short(name)
    ours = {*SHORT_HAND, SHORT_JSON, R.TITLES, "timeline.json", f"{name}.mp4"}
    return bool(got) and got.get("short") == name and got.get("files") == _files(name) and not R.sequels().get(name) \
        and all(p.name in ours or p.name.startswith(f"{name}.part.") for p in R.short_dir(name).iterdir())


def short_name(auto: dict, sess: dict) -> str:
    """"<automation> <the session's day>", with a number when there is one already."""
    base = f"{auto['name']} {_day(sess)}"
    return base if not R.short_dir(base).exists() else R.sequel_name(base, numbered=False)


def _make(auto: dict, got: dict, pool: list[dict], lib: Library) -> str:
    """Makes the short, ready to be built. It picks from the same sessions when you open it."""
    sess, name = pool[-1], short_name(auto, pool[-1])
    times = [parse_dt(m["recorded_at"]) for m in lib.of(pool)]
    first, last = min(parse_dt(pool[0]["first"]), *times), max(sess["over"], *times)
    try:
        R.new_short(name, auto["recipe"], from_date=first.replace(microsecond=0).isoformat(),
                    to_date=(last.replace(microsecond=0) + timedelta(seconds=1)).isoformat(), style=auto["style"] or None, hint=False)
        R.save_cutlist(name, got["cuts"])
        atomic_write_json(R.short_dir(name) / SHORT_JSON, {
            "automation": auto["id"], "name": auto["name"], "short": name, "first": sess["first"], "last": sess["last"],
            "from": pool[0]["first"], "clips": sorted(sess["clips"]), "made": datetime.now().isoformat(), "files": _files(name)})
    except BaseException:
        shutil.rmtree(R.short_dir(name), ignore_errors=True)       # half a short: it wasn't there before
        raise
    return name


# ---------------------------------------------------------------- running
def state() -> dict:
    """What has run: "done": {automation: {"clips" (of the session it last ran for), "upto" (the
    end of the last session it made a short of), "made" (clips of all sessions it made one of: run_all leaves those alone, also
    when you have deleted the short), "saved" (the first session that run_all saved up)}}, "last": the last run (for the home
    page), "build": shorts still to build."""
    try:
        got = read_json(STATE_JSON, {}) or {}
        return {"done": dict(got.get("done") or {}), "last": got.get("last") or None, "build": list(got.get("build") or [])}
    except Exception:            # damaged: at worst the last session is looked at again
        return {"done": {}, "last": None, "build": []}


def _keep(st: dict):
    atomic_write_json(STATE_JSON, st)


def _pool(auto: dict, sess: dict, lib: Library, done: dict, olds: list[dict], begin: str | None = None) -> list[dict]:
    """The sessions it picks from: this one, and when it saves up those before it, from the last short it made (or from
    when it was switched on). olds: the shorts it may make again; what those had saved up counts again.
    begin: the first session to pick from as the page showed it, from before it was switched on perhaps."""
    if auto["few"] != "save":
        return [sess]
    since, last = parse_dt(auto["since"]), done.get("upto") and parse_dt(done["upto"])
    if last and sess["over"] <= last:        # an earlier session: as the page showed it, or that one alone
        since, last = last, None
    elif done.get("saved"):
        begin = min(begin or sess["first"], done["saved"])
    again, begin = min((o.get("from") or sess["first"] for o in olds), default=sess["first"]), begin or sess["first"]

    def saved(s: dict) -> bool:
        return s["first"] >= again or ((s["over"] > since or s["first"] >= begin) and not (last and s["over"] <= last))
    return [s for s in lib.sessions if s is sess or (s["first"] < sess["first"] and saved(s))]


def _run(autos: list[dict], sess: dict, lib: Library, remove, by_hand: bool, begin: str | None = None) -> list[dict]:
    """Runs automations, in this order, on a session. remove(name) deletes a short. Holding _lock. Returns for each {"id",
    "name", "short" (made now, or there already), "new", "why" (nothing was made), "seconds", "clips"}; one that makes
    more shorts is in it once for each."""
    st, own = state(), made_shorts()
    # Those made of this session before, now that it has gone on: as if they weren't there, until it's known what
    # takes their place. What you have changed or posted stays, and isn't used again.
    before = {a["id"]: [n for n, s in own.items() if _made_from(s, a, sess)] for a in autos}
    fresh = {n for ns in before.values() for n in ns if untouched(n)}
    elsewhere = R.used_elsewhere("", lib.by_id)
    had = _had(elsewhere)
    used = {i for i, names in elsewhere.items() if set(names) - fresh}
    out = []
    for a in autos:
        results: list[dict] = []

        def result(**what):
            results.append({"id": a["id"], "name": a["name"], "short": None, "new": False, "why": "", "seconds": 0, "clips": 0, **what})
        mine = set().union(*(had.get(n, set()) for n in before[a["id"]] if n not in fresh))
        olds = [n for n in before[a["id"]] if n in fresh]
        pool = _pool(a, sess, lib, st["done"].get(a["id"]) or {}, [own[n] for n in olds], begin)
        try:
            gots = pick_all(a, lib.of(pool), mine if a["reuse"] else used | mine, lib)
            if not gots[0]["made"]:
                if not olds:
                    result(why="It has made a short of this session already" if mine and not gots[0]["cuts"] else gots[0]["why"],
                           seconds=gots[0]["seconds"], clips=gots[0]["clips"])
                gots = []
            same = _same(gots, olds, had)
            # A new one takes the place of an old one: first of those that have a clip of the new ones, which all go.
            takes = set().union(*map(_takes, gots))
            rest = sorted((n for n in olds if n not in same.values()), key=lambda n: not had.get(n, set()) & takes)
            sharing = sum(1 for n in rest if had.get(n, set()) & takes)
            go = max(len(gots) - len(same), sharing)
            for n in rest[:go]:
                remove(n)
            used = used.union(*(had.get(n, set()) for n in [*same.values(), *rest[go:]]))
            for k, got in enumerate(gots):
                name = same.get(k) or _make(a, got, pool, lib)
                used |= _takes(got)
                result(short=name, new=k not in same, seconds=got["seconds"], clips=got["clips"])
            for n in rest[go:]:
                result(short=n)
        except (OSError, ValueError, LookupError, SystemExit) as e:       # it wouldn't go better the next time
            result(why=str(e.code) if isinstance(e, SystemExit) else
                   f"{'Another one' if results else 'It'} could not be made: {R.why_unreadable(e)}")
        for res in results:
            if res["new"]:
                log(f"{a['name']}: made {res['short']} ({_many(res['clips'])}, {clock(res['seconds'])})")
            else:
                log(f"{a['name']}: " + (f"{res['short']} stays as it is" if res["short"] else f"nothing made. {res['why']}" if len(results) == 1 else res["why"]))
        was = st["done"].get(a["id"]) or {}
        upto = max(was.get("upto") or "", sess["over"].isoformat()) if any(r["new"] for r in results) else was.get("upto")
        # By hand on an older session: the last one still has its turn.
        clips = sess["clips"] if sess is lib.sessions[-1] else was.get("clips", [])
        made = _made_clips(was).union(*(s["clips"] for s in pool)) if any(r["short"] for r in results) else _made_clips(was)
        st["done"][a["id"]] = {**was, "clips": sorted(clips), "made": sorted(made), **({"upto": upto} if upto else {})}
        if not by_hand:
            _note(st, sess, results)
        _keep(st)
        out += results
    return out


def _note(st: dict, sess: dict, results: list[dict]):
    """Adds what an automation that ran by itself did, for the home page (with what others did for the same
    session), and its shorts to those to build."""
    last = st["last"] if st["last"] and set(st["last"]["clips"]) & set(sess["clips"]) else {"results": []}
    st["last"] = {"at": datetime.now().isoformat(), "first": sess["first"], "clips": sorted(sess["clips"]),
                  "results": [r for r in last["results"] if r["id"] != results[0]["id"]] + results}
    new = [r["short"] for r in results if r["new"]]
    st["build"] = [n for n in st["build"] if n not in new] + new


def run_by_hand(aid: str, first: str | None, remove, begin: str | None = None) -> dict:
    """One automation, now, on the session that began at `first` (default: the last); one that saves up picks from the
    sessions since the one that began at `begin` (preview's "from"). Returns its first result, with the others in "more"."""
    with _lock:
        auto, lib = _of(load(), aid), Library()
        sess = next((s for s in lib.sessions if s["first"] == first), None) if first else (lib.sessions or [None])[-1]
        if sess is None:
            raise Invalid("That session is gone" if first else "There is no session with kills in it yet")
        got = _run([auto], sess, lib, remove, True, begin if isinstance(begin, str) else None)
        return {**got[0], "more": got[1:], "day": _day(sess), "unnamed": waits(auto, sess, lib)}


def _made_clips(done: dict) -> set[str]:
    """(What an earlier release kept has no "made": the last session it ran for counts then.)"""
    return set(done.get("made", done.get("clips", [])))


def _history(auto: dict, lib: Library, own: dict[str, dict], used: set[str], done: dict):
    """Runs an automation on every session that it has made no short of, the oldest first, without making anything: yields
    the sessions it picked from (one, or what it had saved up with it) and its picks."""
    made, mine = _made_clips(done), [s for s in own.values() if s.get("automation") == auto["id"]]
    begin = 0
    for i, sess in enumerate(lib.sessions):
        clips = set(sess["clips"])
        if clips & made or any(clips & set(s["clips"]) or (s.get("from") or s["first"]) <= sess["first"] <= s["first"] for s in mine):
            begin = i + 1
            continue
        pool = lib.sessions[begin:i + 1] if auto["few"] == "save" else [sess]
        gots = pick_all(auto, lib.of(pool), set() if auto["reuse"] else used, lib)
        if gots[0]["made"]:
            begin, used = i + 1, used.union(*map(_takes, gots))
        yield pool, gots


def count_all(data: dict) -> dict:
    """What run_all would make with the automation the page shows (perhaps not saved): "sessions" (it has made nothing of
    yet), "of" (how many of those give a short), "shorts", "seconds", "unnamed" (kills without the weapon name it
    needs) and "above": automations above it that would take clips first."""
    auto = {**check({**data, "name": "x"}), "id": data.get("id") or ""}
    with _lock:
        autos, lib, own, done = load(), Library(), made_shorts(), state()["done"]
    used = set(R.used_elsewhere("", lib.by_id))
    out = {"sessions": 0, "of": 0, "shorts": 0, "seconds": 0.0, "unnamed": 0, "above": []}
    try:
        for pool, gots in _history(auto, lib, own, used, done.get(auto["id"]) or {}):
            out["sessions"] += 1
            out["unnamed"] += waits(auto, pool[-1], lib)
            if gots[0]["made"]:
                out["of"] += 1
                out["shorts"] += len(gots)
                out["seconds"] += sum(g["seconds"] for g in gots)
    except SystemExit as e:
        raise Invalid(str(e.code)) from None
    if out["shorts"] and not auto["reuse"]:
        for a in autos[:next((i for i, a in enumerate(autos) if a["id"] == auto["id"]), len(autos))]:
            try:
                if a["on"] and any(g[0]["made"] for _, g in _history(a, lib, own, used, done.get(a["id"]) or {})):
                    out["above"].append(a["name"])
            except SystemExit:         # it can't run
                continue
    return out


def run_all(aid: str, queue: bool) -> dict:
    """Makes the shorts of every session that this automation has made none of yet. queue: the Runner builds them.
    Returns {"shorts": names, "why": what went wrong after those}."""
    with _lock:
        auto, lib, st = _of(load(), aid), Library(), state()
        rec, names, why = dict(st["done"].get(aid) or {}), [], ""
        made, saved = _made_clips(rec), None
        try:
            for pool, gots in _history(auto, lib, made_shorts(), set(R.used_elsewhere("", lib.by_id)), rec):
                sess, saved = pool[-1], None if gots[0]["made"] else pool[0]["first"]
                for got in gots if gots[0]["made"] else []:
                    names.append(_make(auto, got, pool, lib))
                    if queue:
                        st["build"].append(names[-1])
                    made = made.union(*(s["clips"] for s in pool))
                    rec.update(made=sorted(made), upto=max(rec.get("upto") or "", sess["over"].isoformat()))
                    st["done"][aid] = rec
                    _keep(st)
                if sess is lib.sessions[-1]:
                    rec["clips"] = sorted(sess["clips"])
            if saved and auto["few"] == "save":
                rec["saved"] = saved
        except (OSError, ValueError, LookupError, SystemExit) as e:
            why = str(e.code) if isinstance(e, SystemExit) else R.why_unreadable(e)
        rec["made"] = sorted(made)
        st["done"][aid] = rec
        _keep(st)
        log(f"{auto['name']}: made {_many(len(names), 'short')} of earlier sessions" + (f". Then it stopped: {why}" if why else ""))
        return {"shorts": names, "why": why}


def due(lib: Library) -> tuple[dict | None, list[dict]]:
    """The last session, and the automations that have yet to run for it (as it is now), in order."""
    if not lib.sessions:
        return None, []
    sess, done = lib.sessions[-1], state()["done"]
    return sess, [a for a in load() if a["on"] and sess["over"] > parse_dt(a["since"])
                  and set(sess["clips"]) - set((done.get(a["id"]) or {}).get("clips", []))]


class Runner:
    """Runs the automations by themselves, in a thread of the home page's server, once the last session is over: the game
    closed and nothing recorded for OVER_AFTER, and every recording analyzed. Its builds wait for the game.
    watch: watch.Watch; busy(): does an analysis run?; ready(): can anything start?; build(name) -> its Job; job(name): its
    last one; stop(name): stops it; remove(name): deletes a short; tell(title, text): a notification."""

    def __init__(self, watch, busy, ready, build, job, stop, remove, tell, refused: type[Exception]):
        self.watch, self.busy, self.ready, self.refused = watch, busy, ready, refused
        self.build, self.job, self.stop, self.remove, self.tell = build, job, stop, remove, tell
        self.auto = False            # not with --no-analyze
        self.at: float | None = None     # when the automations will run (time.time()), if you don't play on
        self.next_look = 0.0
        self.idle: list | None = None    # the data files as they were when there was nothing to do
        self.waiting: list[dict] = []    # {"id", "name", "kills"}: those that wait for weapon names
        self.jobs: dict[str, object] = {}        # the builds started here
        self.built: list[tuple[str, bool]] = []  # and how they ended, until all have
        self.trouble = ""

    def tick(self, now: float):
        if not self.auto or not self.ready():
            return
        self.look_after_builds(now)
        if self.watch.game or self.busy() or now < self.next_look:
            return
        self.next_look = now + LOOK_EVERY
        files = [f.stat().st_mtime_ns if f.exists() else 0 for f in (AUTOMATIONS_JSON, STATE_JSON, CLIPS_JSON, MOMENTS_CSV, KILLS_CSV)]
        if files != self.idle:
            self.idle = None if self.look(now) else files

    def look(self, now: float) -> bool:
        """Runs what is due, if the session is over. False: there is nothing to do or to wait for."""
        self.at, waiting = None, []
        if not any(a["on"] for a in load()):
            self.waiting = []
            return False
        lib = Library()
        sess, autos = due(lib)
        if autos:
            closed = self.watch.closed
            left = max(OVER_AFTER - (datetime.now() - sess["over"]).total_seconds(),
                       OVER_AFTER - (now - closed) if closed is not None else 0)
            if left > 0:
                self.at, self.waiting = time.time() + left, []
                return True
            if self.watch.on and (self.watch.owed or self.watch.something_new(load_config())):
                return True          # the session's last recordings: analyzed first
            waiting = [{"id": a["id"], "name": a["name"], "kills": n} for a in autos if (n := waits(a, sess, lib))]
            autos = [a for a in autos if a["id"] not in {w["id"] for w in waiting}]
        self.waiting = waiting
        if autos:
            log(f"The session of {_day(sess)} is over: running {_many(len(autos), 'automation')}")
            with _lock:
                _run(autos, sess, lib, self.replace, by_hand=False)
            self.look_after_builds(now)
        return bool(autos)

    def replace(self, name: str):
        self.remove(name)
        self.jobs.pop(name, None)        # another short gets the name: how this one's build ended says nothing of it

    def look_after_builds(self, now: float):
        for name in state()["build"]:
            job, last = self.jobs.get(name), self.job(name)
            if not (R.short_dir(name) / "recipe.yaml").is_file():        # deleted, or renamed: yours now
                self.over(name, None)
            elif job is None:
                if last and last.state in ("running", "waiting"):        # you build it
                    continue
                if (R.built(name) or {}).get("stale") is False:
                    self.over(name, True)
                elif self.watch.clear(now):
                    self.jobs[name] = self.build(name)
            elif job.state in ("done", "failed"):
                self.over(name, job.state == "done")
            elif job is not last or job.state == "stopped":              # cancelled by you
                self.over(name, None)
            elif self.watch.game:
                try:
                    self.stop(name)
                except self.refused:         # as good as built
                    continue
                del self.jobs[name]
                log(f"Stopped the build of {name}: {self.watch.game} is running. It is built after you close it.")

    def over(self, name: str, ok: bool | None):
        self.jobs.pop(name, None)
        if ok is not None:
            self.built.append((name, ok))
        with _lock:
            st = state()
            st["build"] = [n for n in st["build"] if n != name]
            _keep(st)
        if not st["build"] and self.built:
            good, bad = [n for n, ok in self.built if ok], [n for n, ok in self.built if not ok]
            self.built = []
            title = f"{_many(len(good), 'short')} {'is' if len(good) == 1 else 'are'} ready" if good else f"{_many(len(bad), 'short')} could not be built"
            self.tell(title, ". ".join(filter(None, [", ".join(good or bad), f"Not built: {', '.join(bad)}" if good and bad else ""])))

    def view(self) -> dict:
        """For the home page."""
        try:
            on = sum(1 for a in load() if a["on"])
        except SystemExit:
            on = 0
        return {"on": on, "last": state()["last"], "waiting": self.waiting,
                "at": self.at if self.at and self.at > time.time() and not self.watch.game else None}

    def keep(self, over):
        """Ticks until over()."""
        while not over():
            try:
                self.tick(time.monotonic())
                self.trouble = ""
            except self.refused:           # an update, say: at the next look
                pass
            except (Exception, SystemExit) as e:
                if str(e) != self.trouble:
                    self.trouble = str(e)
                    log(f"Could not run the automations: {e}")
            time.sleep(5)


# ---------------------------------------------------------------- the page
def listing() -> dict:
    """What the page shows: the automations with what is wrong with each ("problem"), and what there is to choose from."""
    autos, problem = [], ""
    try:
        for a in load():
            try:
                parts(a)
                autos.append({**a, "problem": ""})
            except SystemExit as e:
                autos.append({**a, "problem": str(e.code)})
    except SystemExit as e:
        problem = str(e.code)
    own_dates = [r["name"] for r in R.recipes() if r["recorded"]]
    return {"automations": autos, "problem": problem, "defaults": DEFAULTS, "orders": ORDERS, "few": FEW, "limits": LIMITS, "least_max": LEAST_MAX,
            "shorts_most": SHORTS_MOST,
            "recipes": [{k: r[k] for k in ("name", "about", "style", "kills_min", "streak_min", "weapons")} for r in R.recipes()],
            "styles": R.styles(), "own_dates": own_dates, "name_max": NAME_MAX}
