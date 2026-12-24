"""Recordings you're done with (the Disk use page): which could go to the Recycle Bin, and moving them.

Nothing else in this tool deletes what can't be made again. So a recording is offered only when everything
known of it says that it can go, and what can't be read or doesn't add up keeps it (or all of them) off the list:
  no kills   it was searched to the end, and nothing in it counts as a kill
  done       each of its moments is in the cut list of a short marked as posted, or skipped in a short
Whatever else is so, KEPT says what keeps a recording, in the order it's looked for.

`move` takes ids of the clip list, never a path, and looks at everything again just before each file. Its kills,
corrections, stars and shorts stay; the clip is only marked as missing, as when you delete a file yourself. Put
back from the bin it has its old path, size and time, so the inventory finds the same clip again.
"""
from __future__ import annotations

from pathlib import Path

from . import kills as K
from . import shorts as R
from . import stars as ST
from .inventory import being_written, fingerprint, load_clips, save_clips
from .moments import NOT_KILLS, STREAK, with_streaks
from .recycle import Bin, NoBin, bin_of, recycle
from .util import ASSETS, SHORTS, STYLES, WORK, load_config, locked, log, low_confidence, read_csv

GROUPS = {"none": ("No kills in them", "nothing in them can be in a short"),
          "done": ("Only moments that are posted or skipped", "each moment is in a short you marked as posted, or skipped in one")}
KEPT = {"unreadable": "can't be read", "writing": "still being written, or in use", "analyze": "not or not fully analyzed",
        "check": "kills still to name or check", "starred": "a starred moment", "needed": "in a short that isn't posted",
        "used": "used by a style, or one of the tool's own files", "open": "moments still to pick or skip"}


def clip_of(moment_id: str) -> str:
    """The clip of a moment's or whole streak's id, also of one that no longer exists."""
    return moment_id.removeprefix(STREAK).rpartition("_")[0]


def _words(text: str) -> str:
    return " ".join(text.split()).lower()


class Facts:
    """What decides whether a recording can go, read once for a list and again for each file that is moved."""

    def __init__(self):
        self.clips = load_clips()
        by_id = with_streaks()
        self.kills: dict[str, list[dict]] = {}
        for r in K.read():
            self.kills.setdefault(r["clip"], []).append(r)
        self.moments: dict[str, list[dict]] = {}
        for m in by_id.values():
            if "moments" not in m:
                self.moments.setdefault(m["clip"], []).append(m)
        try:
            self.low = low_confidence(load_config())
        except Exception:
            self.low = low_confidence({})
        self.starred = {clip_of(i) for i in ST.load()}
        self.needed: set[str] = set()              # clips in the cut list of a short that isn't posted
        self.posted: dict[str, str] = {}           # moment id -> a posted short that has it
        self.skipped: set[str] = set()
        self.trouble: list[dict] = []              # shorts that may need any recording: {name, why}
        styles = [p for p in STYLES.glob("*.y*ml")]
        for d in sorted(SHORTS.iterdir(), key=lambda d: d.name.lower()) if SHORTS.exists() else []:
            if (d / "recipe.yaml").is_file() or (d / "cutlist.csv").is_file():
                self._short(d, by_id)
                styles += [f for f in (R.style_file(d.name), R.switched_off_file(d.name)) if f.is_file()]
        # Read as text: a file name is found in it also when there is a mistake in the rest.
        self.styles = _words(" ".join(f.read_text(encoding="utf-8", errors="replace") for f in styles))

    def _short(self, d: Path, by_id: dict):
        posted, cuts = R.posted(d.name) is not None, []
        try:
            cuts = read_csv(d / "cutlist.csv", "moment_id")
            clips = {clip_of(r["moment_id"] or "") for r in cuts}
            if not posted and clips - self.clips.keys():
                raise ValueError("a cut in it is of a recording that isn't in the clip list")
        except (OSError, ValueError) as e:
            if not posted:
                self.trouble.append({"name": d.name, "why": R.why_unreadable(e)})
            return
        if posted:
            self.posted.update({i: d.name for i in R.taken_ids(cuts, by_id)})
        else:
            self.needed |= clips
        try:
            skipped = (d / "skipped.txt").read_text(encoding="utf-8").splitlines()
        except (OSError, ValueError):              # nothing counts as skipped there
            return
        self.skipped |= R.taken_ids([{"moment_id": s.strip()} for s in skipped if s.strip() and not s.startswith("#")], by_id)


def counted(rows: list[dict]) -> list[dict]:
    return [r for r in rows if (r.get("weapon") or "").strip().lower() not in NOT_KILLS]


def analyzed(cid: str, e: dict, facts: Facts) -> bool:
    """Was all of it searched, and do its kills and moments still agree with that?"""
    det, rows = (e.get("stages") or {}).get("detect") or {}, facts.kills.get(cid, [])
    if not det or not e["stages"].get("weapons") or not isinstance(det.get("kills"), int) or len(rows) < det["kills"]:
        return False
    kills = {f"{float(r['timestamp']):.2f}" for r in counted(rows)}
    in_moments = {f"{float(t):.2f}" for m in facts.moments.get(cid, []) for t in m["kill_times"].split(";")}
    return kills == in_moments and ("spawns" in det or not kills)


def kept(cid: str, e: dict, path: Path, facts: Facts) -> str:
    """What keeps a recording that is there (a key of KEPT); "" when it can go."""
    st, rows = path.stat(), facts.kills.get(cid, [])
    if e.get("unreadable") or not e.get("duration"):
        return "unreadable"
    if being_written(path, st.st_mtime):
        return "writing"
    if (e.get("size"), e.get("mtime")) != (st.st_size, int(st.st_mtime)) or not analyzed(cid, e, facts):
        return "analyze"
    if any(not (r.get("weapon") or "").strip() or not K.is_true(r.get("manual")) and float(r.get("confidence") or 0) < facts.low
           for r in rows if (r.get("weapon") or "").strip().lower() not in NOT_KILLS):
        return "check"
    if cid in facts.starred:
        return "starred"
    if cid in facts.needed:
        return "needed"
    if _words(path.name) in facts.styles or any(path.is_relative_to(top.resolve()) for top in (SHORTS, WORK, ASSETS)):
        return "used"
    if any(m["id"] not in facts.posted and m["id"] not in facts.skipped for m in facts.moments.get(cid, [])):
        return "open"
    return ""


def _why(cid: str, facts: Facts) -> str:
    """Why a recording can go, in words."""
    rows, moments = facts.kills.get(cid, []), facts.moments.get(cid, [])
    if not moments:
        n = len(rows)
        return f"No kills: you marked the {n} found as not a kill" if n > 1 else \
            "No kills: you marked the one found as not a kill" if n else "No kills found"
    used: dict[str, int] = {}
    for m in moments:
        if m["id"] in facts.posted:
            used[facts.posted[m["id"]]] = used.get(facts.posted[m["id"]], 0) + 1
    skipped = len(moments) - sum(used.values())
    parts = [f"{n} posted in {name}" for name, n in used.items()] + ([f"{skipped} skipped"] if skipped else [])
    return f"{len(moments)} moment{'s' if len(moments) != 1 else ''}: {', '.join(parts)}"


def _file(e: dict | None) -> Path | None:
    """The clip's file, when it's there."""
    if not e or e.get("missing") or not e.get("path"):
        return None
    p = Path(e["path"])
    return p if p.is_file() else None


def listing() -> dict:
    """All recordings that are there: what they take, those that can go by group, and how many stay for what."""
    facts, bins = Facts(), {}
    rows, stay, total, n = {k: [] for k in GROUPS}, {}, 0, 0
    for cid, e in facts.clips.items():
        try:
            path = _file(e)
            if path is None:
                continue
            size = path.stat().st_size
            n, total = n + 1, total + size
            why = kept(cid, e, path, facts)
        except OSError:                 # it went away, or can't be looked at
            continue
        if why:
            stay[why] = stay.get(why, 0) + 1
            continue
        try:
            b, refused = bin_of(path, bins), ""
            Bin(b.drive, b.holds).check(size)       # an empty one: whether there is room now is about all you tick
        except NoBin as err:
            b, refused = None, str(err)
        rows["done" if facts.moments.get(cid) else "none"].append({
            "id": cid, "name": path.name, "recorded_at": e.get("recorded_at", ""), "size": size,
            "kills": len(counted(facts.kills.get(cid, []))), "why": _why(cid, facts), "refused": refused,
            "drive": b.drive if b else ""})
    blocked = bool(facts.trouble)
    return {"recordings": n, "size": total,
            "groups": [{"key": k, "label": label, "about": about,
                        "rows": [] if blocked else sorted(rows[k], key=lambda r: (r["recorded_at"], r["name"]))}
                       for k, (label, about) in GROUPS.items()],
            "kept": [{"why": KEPT[k], "n": stay[k]} for k in KEPT if k in stay], "trouble": facts.trouble,
            "drives": {b.drive: {"holds": b.holds, "room": b.room} for b in bins.values() if isinstance(b, Bin)}}


@locked
def move(ids: list[str]) -> dict:
    """Moves recordings to the Recycle Bin. {"moved": [{id, name, path, size}], "refused": [{id, name, why}]}"""
    moved, refused = [], []
    for cid in dict.fromkeys(ids):
        facts = Facts()
        e = facts.clips.get(cid)
        name = e["name"] if e else str(cid)
        try:
            if e is None:
                raise NoBin("It isn't in the clip list.")
            path = _file(e)
            if path is None:
                raise NoBin("Its file is gone already.")
            if facts.trouble:
                raise NoBin(f"The short {facts.trouble[0]['name']} can't be read, and might need it: {facts.trouble[0]['why']}")
            why = kept(cid, e, path, facts)
            if not why and fingerprint(path) != (e.get("fingerprint") or cid):
                why = "analyze"         # another file with the same name, size and time
            if why:
                raise NoBin(f"It changed since the list was made: {KEPT[why]}.")
            size = path.stat().st_size
            recycle(path)
        except OSError as err:
            refused.append({"id": cid, "name": name, "why": str(err)})
            continue
        e["missing"] = True             # as the next analysis would find it
        save_clips(facts.clips)
        moved.append({"id": cid, "name": name, "path": str(path), "size": size})
        log(f"Moved {path} to the Recycle Bin")
    return {"moved": moved, "refused": refused}


def file_of(cid) -> Path | None:
    """The file of a clip in the list, for watching it."""
    return _file(load_clips().get(cid)) if isinstance(cid, str) else None
