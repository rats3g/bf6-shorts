"""Upload help: a title, description and tags to paste into YouTube Studio, and a thumbnail
frame, suggested from a short's cuts (their multi-kill labels, kills, weapons and dates).

Victim names are rough OCR and never used. The suggestions follow the built video's cuts when
the build left a timeline (shorts/<name>/timeline.json), else the cut list. The frame is the
biggest moment's last kill, a moment later: from the built video (its overlays and framing,
what viewers see) when the timeline says where that is, else from the recording, cropped to
9:16 (sharper than the 360p preview, which is the last resort). Another one can be picked on
a strip of the short's frames (frames_view, strip).

A title, description or tags you changed are kept in shorts/<name>/upload.json, and used in place
of the suggestion, also after a new build, until you ask for the suggestions again. The suggested title can be one that a language
model wrote (bf6/titles.py, the dice beside it).

The thumbnail's text (the short's name until it's edited), its look and a frame you picked are kept in
shorts/<name>/thumbnail.json; the review and phone pages draw it over the frame (web/thumb.js). Not in recipe.yaml: it
isn't in the video, so changing it doesn't make a build out of date. A short without its own
look starts with the last one chosen (work/thumbnail-look.json). The picture that the review page saves is
shorts/<name>/<name>-thumbnail.jpg, next to the video.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from pathlib import Path

from . import kills as K
from . import shorts as R
from .inventory import load_clips
from .looks import FONTS
from .moments import LABELS, NOT_KILLS, goes_on, with_streaks
from .util import (ROOT, WORK, atomic_write_bytes, atomic_write_json, delete_file, find_tool, log, making, parse_dt, part_file, read_json,
                   replace_file, run)

TITLE_MAX = 100          # YouTube's limits
DESCRIPTION_MAX = 5000
TEXTS = {"title": "title", "description": "description", "tags": "tags_text"}    # in upload.json: in suggest()
TAGS_MAX = 500           # counted as YouTube does: commas, and quotes around a tag with a space
HASHTAGS = ["#Battlefield6", "#BF6", "#Shorts"]   # the first three show above the title
WEAPON_HASHTAGS = 5      # YouTube ignores every hashtag of a video with more than 15
GAME, GAME_SHORT = "Battlefield 6", "BF6"
BASE_TAGS = [GAME, GAME_SHORT, "Battlefield", "Battlefield 6 Shorts", "Battlefield 6 gameplay"]
END_TAGS = ["FPS", "gaming"]
NO_WEAPON = {"", "?", "unknown"} | NOT_KILLS
AFTER_KILL = 0.3         # the frame: this long after the kill (the kill feed and counter show it)
THUMBS = WORK / "upload"
LAST_LOOK = WORK / "thumbnail-look.json"
STRIPS = THUMBS / "strip"         # a folder of its own: a short may be called anything
TILES, TILE = 10, (108, 192)
# To 9:16 in the middle when wider (a recording); a vertical short stays whole.
CROP = r"crop=w=min(iw\,trunc(ih*9/16/2)*2):h=ih"
_making = threading.Lock()       # a frame: the PC's page and a phone may ask at once
_stripping = threading.Lock()    # a strip, which takes longer: a frame doesn't wait for it
POSITIONS = ["top", "middle", "bottom"]
TEXT_MAX = 200
SIZES = (40, 320)        # pixels on a 1080 wide thumbnail, whatever size the saved one is (web/thumb.js)
LOOK = {"font": "Roboto", "face": "", "size": 130, "color": "#000000", "background": "#ffd92e",
        "opacity": 100, "position": "top"}      # opacity: of the background, 0 = none
# font: one of FONTS, or a font family of the user's PC; then face is the PostScript name of the
# family's font to use (its bold), which the page finds it by.
NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


# ---------------------------------------------------------------- the cuts
def _weapons(m: dict, only: set[str] | None = None) -> list[str]:
    """The moment's weapons; `only`: those of them (as in kills.csv)."""
    out = []
    for w in str(m.get("weapons") or "").split(";"):
        if only is not None and w.strip() not in only:
            continue
        w = re.sub(r"[<>]", "", w).replace(",", " ").strip()     # YouTube refuses < >; a comma splits a tag
        if w.lower() not in NO_WEAPON and w not in out:
            out.append(w)
    return out


def _shows(row: dict, t: float) -> bool:
    """Whether a cut list row's part of the clip has the time t."""
    a = float(row["in"]) if str(row.get("in", "")).strip() else -1e9
    b = float(row["out"]) if str(row.get("out", "")).strip() else 1e9
    return a - 0.01 <= t <= b + 0.01


def _cuts(rows: list[dict], by_id: dict, weapon_of: dict | None = None) -> tuple[list[dict], int]:
    """The rows' moments that still exist (kills, their times, weapons, when), and how many are missing.
    A split cut's parts are one: a moment and its kills count once. A trimmed cut counts as what it still
    shows: a triple without its last kill is a double, with the weapons of those two (`weapon_of`: kills.key
    -> weapon). One that shows no kill at all keeps its moment's words; "shown" has the times that are in it."""
    out, missing = [], set()
    parts: dict[str, list[dict]] = {}
    for r in rows:
        parts.setdefault(r.get("moment_id"), []).append(r)
    for mid, rs in parts.items():
        m = by_id.get(mid)
        if not m:
            missing.add(mid)
            continue
        times = [float(t) for t in str(m["kill_times"]).split(";") if t.strip()]
        shown = [t for t in times if any(_shows(r, t) for r in rs)]
        try:
            when = parse_dt(m["recorded_at"]) if m.get("recorded_at") else None
        except ValueError:
            when = None
        trimmed = 0 < len(shown) < len(times)
        used = {(weapon_of or {}).get(f"{m['clip']}@{t:.2f}", "") for t in shown} if trimmed else {""}
        out.append({"rows": rs, "moment": m, "kills": len(shown) if trimmed else int(m["kills"]),
                    "streak": "moments" in m and not (trimmed and len(shown) == 1),
                    "times": shown if trimmed else times, "shown": shown, "when": when,
                    "weapons": _weapons(m, None if "" in used else used)})       # "": not known, so all of them
    return out, len(missing)


def _as_one(cuts: list[dict]) -> list[dict]:
    """The cuts (_cuts), with a multi-kill that plays on in the next recording as one: all its kills, their times from its first moment on."""
    out: list[dict] = []
    for c in cuts:
        m = c["moment"]
        if out and goes_on(out[-1]["last"], m):
            into = out[-1]
            later = float(m["multi_at"]) - float(m["kill_times"].split(";")[0]) + into["from"]
            into.update(rows=into["rows"] + c["rows"], kills=into["kills"] + c["kills"], last=m,
                        times=into["times"] + [t + later for t in c["times"]], shown=into["shown"] + [t + later for t in c["shown"]],
                        weapons=list(dict.fromkeys(into["weapons"] + c["weapons"])))
        else:
            zero = float(str(m["kill_times"]).split(";")[0] or 0) - float(m.get("multi_at") or 0)
            out.append({**c, "last": m, "from": zero})
    return out


def _ranked_weapons(cuts: list[dict]) -> list[str]:
    """Every weapon, most kills first (a cut's kills shared by its weapons; ties: first seen)."""
    score: dict[str, float] = {}
    for c in cuts:
        for w in c["weapons"]:
            score[w] = score.get(w, 0) + len(c["shown"]) / len(c["weapons"])
    order = list(score)
    return sorted(order, key=lambda w: (-score[w], order.index(w)))


def _word(c: dict) -> str:
    """The cut's label in a list: double ... hexa, single, 7-kill, 12-kill streak."""
    if c["streak"]:
        return f"{c['kills']}-kill streak"
    return LABELS.get(c["kills"], f"{c['kills']}-kill")


def _headline(c: dict) -> str:
    """One cut as a title: PENTA kill, 8 kills in 7 seconds, 12-kill streak."""
    n = c["kills"]
    if c["streak"]:
        return f"{n}-kill streak"
    if n == 1:
        return "Kill"
    if n in LABELS:
        return f"{LABELS[n].upper()} kill"
    secs = max(1, round(c["times"][-1] - c["times"][0]))
    return f"{n} kills in {secs} second{'s' if secs != 1 else ''}"


def _line(c: dict) -> str:
    """One cut in the description's list: Penta kill, Kill, 8 kills, 12-kill streak."""
    n = c["kills"]
    if c["streak"]:
        return f"{n}-kill streak"
    if n == 1:
        return "Kill"
    return f"{LABELS[n].capitalize()} kill" if n in LABELS else f"{n} kills"


def _groups(cuts: list[dict]) -> list[str]:
    """The labels, most kills first, repeats counted: penta, two quads, triple."""
    seen: dict[str, list] = {}
    for c in sorted(cuts, key=lambda c: (-c["kills"], c["streak"])):
        seen.setdefault(_word(c), []).append(c)
    out = []
    for w, cs in seen.items():
        n = len(cs)
        out.append(w if n == 1 else f"{NUMBERS[n] if n < len(NUMBERS) else n} {w}s")
    return out


def _with(ws: list[str], k: int) -> str:
    """'with the A', 'with the A and B', 'with the A, B and C', 'with the A, B and more'."""
    named = ws[:k]
    if not named:
        return ""
    if len(ws) > k:
        return "with the " + ", ".join(named) + " and more"
    if len(named) == 1:
        return f"with the {named[0]}"
    return "with the " + ", ".join(named[:-1]) + " and " + named[-1]


def _weapon_counts(ws: list[str], most: int) -> list[int]:
    """How many weapons to name, most first: all (up to `most`; more: one less and 'and more'),
    then one, then none."""
    full = len(ws) if len(ws) <= most else most - 1
    return list(dict.fromkeys([full, min(1, len(ws)), 0]))


# ---------------------------------------------------------------- the text
def _title(cuts: list[dict], weapons: list[str], total: int) -> str:
    if not cuts:
        return GAME
    one = len(cuts) == 1
    head = _headline(cuts[0]) if one else (
        f"{len(cuts)} multi-kills" if all(c["kills"] > 1 for c in cuts) else f"{total} kills")
    groups = [] if one else _groups(cuts)
    for game in (GAME, GAME_SHORT):
        for k in _weapon_counts(weapons, 3):
            for g in range(len(groups), -1, -1):
                t = " ".join(x for x in (head, _with(weapons, k)) if x)
                if g:
                    t += ": " + ", ".join(groups[:g]) + (" and more" if g < len(groups) else "")
                t += f" | {game}"
                if len(t) <= TITLE_MAX:
                    return t
    return head[:TITLE_MAX]


def _dates(cuts: list[dict]) -> str:
    ds = sorted(c["when"].date() for c in cuts if c["when"])
    if not ds:
        return ""
    a, b = ds[0], ds[-1]
    day = lambda d, year=True: f"{d.day} {MONTHS[d.month - 1]}" + (f" {d.year}" if year else "")  # noqa: E731
    if a == b:
        return day(a)
    if (a.year, a.month) == (b.year, b.month):
        return f"{a.day}-{day(b)}"
    if a.year == b.year:
        return f"{day(a, False)} to {day(b)}"
    return f"{day(a)} to {day(b)}"


def hashtag(name: str) -> str:
    """A weapon as a hashtag: letters, digits and _ only ('' when nothing is left, or digits)."""
    h = re.sub(r"[^0-9A-Za-z_]", "", name)
    return f"#{h}" if h and not h.isdigit() else ""


def _hashtags(weapons: list[str]) -> str:
    tags = list(HASHTAGS)
    for w in weapons:
        h = hashtag(w)
        if h and h.lower() not in {t.lower() for t in tags} and len(tags) < len(HASHTAGS) + WEAPON_HASHTAGS:
            tags.append(h)
    return " ".join(tags)


def _description(cuts: list[dict], weapons: list[str], total: int) -> str:
    tail = _hashtags(weapons)
    if not cuts:
        return tail
    phrase = _with(weapons, _weapon_counts(weapons, 6)[0])
    if len(cuts) == 1:
        summary = " ".join(x for x in (_headline(cuts[0]), phrase) if x) + "."
    elif all(c["kills"] > 1 for c in cuts):
        summary = " ".join(x for x in (f"{len(cuts)} multi-kills", phrase) if x) + f", {total} kills in all."
    else:
        summary = " ".join(x for x in (f"{total} kills", phrase) if x) + "."
    lines = [] if len(cuts) == 1 else [
        f"{i}. {_line(c)}" + (f" ({', '.join(c['weapons'])})" if c["weapons"] else "") for i, c in enumerate(cuts, 1)]
    dates = _dates(cuts)

    def text(lines, more=0):
        parts = [summary]
        if lines:
            parts.append("\n".join(lines + ([f"... and {more} more"] if more else [])))
        if dates:
            parts.append(f"Recorded {dates}.")
        parts.append(tail)
        return "\n\n".join(parts)

    shown = len(lines)
    while len(text(lines[:shown], len(lines) - shown)) > DESCRIPTION_MAX and shown:
        shown -= 1
    return text(lines[:shown], len(lines) - shown)[:DESCRIPTION_MAX]


def tags_length(tags: list[str]) -> int:
    """Tag characters as YouTube counts them against its 500."""
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1)


def _tags(cuts: list[dict], weapons: list[str]) -> list[str]:
    want = list(BASE_TAGS)
    for c in sorted(cuts, key=lambda c: -c["kills"]):
        if c["streak"]:
            want.append("kill streak")
        elif c["kills"] in LABELS and c["kills"] > 1:
            want.append(f"{LABELS[c['kills']]} kill")
        elif c["kills"] > 1:
            want.append("multi kill")
    if any(c["kills"] > 1 for c in cuts):
        want.append("multi kill")
    want += weapons + [f"{GAME} {w}" for w in weapons[:2]] + END_TAGS
    out, seen = [], set()
    for t in want:
        if t.lower() in seen or tags_length(out + [t]) > TAGS_MAX:
            continue
        seen.add(t.lower())
        out.append(t)
    return out


def _weapon_of() -> dict:
    return {K.key(r): (r.get("weapon") or "").strip() for r in K.load()}


def suggest(rows: list[dict], by_id: dict, weapon_of: dict | None = None) -> dict:
    """Title, description and tags for a short of these cuts (cut list rows: moment_id, in,
    out) of these moments (moments.with_streaks), with the weapon of each kill (kills.key)."""
    cuts, missing = _cuts(rows, by_id, weapon_of)
    cuts = _as_one(cuts)
    weapons = _ranked_weapons(cuts)
    total = sum(len(c["shown"]) for c in cuts)
    tags = _tags(cuts, weapons)
    return {"title": _title(cuts, weapons, total), "description": _description(cuts, weapons, total),
            "tags": tags, "tags_text": ", ".join(tags), "kills": total, "cuts": len(cuts), "missing": missing}


# ---------------------------------------------------------------- the short
def suggested(name: str) -> dict:
    """What is suggested for a short: `suggest`, with an idea of the language model as the title when it has one (bf6/titles.py)."""
    from . import titles                 # (loaded already in the home page's program)
    out, idea = suggest(_rows(name)[0], with_streaks(), _weapon_of()), titles.current(name)
    return {**out, "title": idea} if idea else out


def _rows(name: str) -> tuple[list[dict], bool]:
    tl = R.built_timeline(name)
    return (tl["cuts"], True) if tl else (R.load_short(name)["cutlist"], False)


def _spans(rows: list[dict], from_video: bool, name: str) -> list[dict]:
    """The cuts as they follow each other, each with what its frames are taken from: "start" is where it is in the
    short (seconds), "path" the file, and `shift` + a time in the clip is the time in that file. A cut with nothing
    to take a frame from is left out."""
    by_id, clips = with_streaks(), load_clips()
    out, end = [], 0.0
    for r in rows:
        a, b, m = float(r["in"]), float(r["out"]), by_id.get(r.get("moment_id"))
        if from_video:
            got = ("video", R.video(name), float(r["start"]) - a)
        else:
            got = _recording(m, clips) if m else None
        if got:
            start = float(r["start"]) if from_video else end
            out.append({"row": r, "moment": m, "start": start, "in": a, "out": b, "from": got[0], "path": got[1], "shift": got[2]})
            end = start + b - a
    return out


def _recording(m: dict, clips: dict) -> tuple[str, Path, float] | None:
    clip = Path(clips.get(m["clip"], {}).get("path") or "")
    if str(clip) not in ("", ".") and clip.is_file():
        return "clip", clip, 0.0
    prev = ROOT / m.get("preview", "")
    if m.get("preview") and prev.is_file():
        return "preview", prev, -float(m["preview_start"])
    return None


def _frame_in(span: dict, t: float) -> dict:
    """The frame at a time in the clip, kept inside the cut; "at" is where that is in the short."""
    t = max(span["in"], min(t, span["out"] - 0.05))
    return {"from": span["from"], "path": span["path"], "t": max(0.0, span["shift"] + t), "at": span["start"] + t - span["in"]}


def thumbnail_source(name: str) -> dict | None:
    """Where the thumbnail frame comes from: {"from": video|clip|preview, "path", "t", "at" (its time in the
    short), "own": it was picked}, or None. One that was picked in a cut that's gone since: the suggested one."""
    rows, from_video = _rows(name)
    spans = _spans(rows, from_video, name)
    own = own_frame(name)
    if own:
        span = next((s for s in spans if s["row"].get("moment_id") == own["moment"] and _shows(s["row"], own["t"])), None)
        if span:
            return {**_frame_in(span, own["t"]), "own": True}
    cuts, _ = _cuts(rows, with_streaks())
    if not cuts:
        return None
    # Of the kills that it still shows, and a multi-kill that goes on in the next recording as one, as the title counts them.
    best = max(_as_one(cuts), key=lambda c: (len(c["shown"]), c["kills"]))
    parts = [c for c in cuts if any(c["rows"][0] is r for r in best["rows"])]
    c = next((c for c in reversed(parts) if c["shown"]), parts[-1])
    last = (c["shown"] or c["times"])[-1]
    row = next((r for r in c["rows"] if _shows(r, last)), c["rows"][-1])      # of a split cut: the part with it
    span = next((s for s in spans if s["row"] is row), None)
    return {**_frame_in(span, max(last, span["in"]) + AFTER_KILL), "own": False} if span else None


def thumbnail_time(name: str) -> tuple[str, float] | None:
    src = thumbnail_source(name)
    return (src["from"], src["t"]) if src else None


def _key(src: dict) -> str:
    p = Path(src["path"])
    return json.dumps([src["from"], str(p), p.stat().st_mtime, round(src["t"], 2)])


def thumbnail(name: str) -> tuple[Path, str] | None:
    """work/upload/<name>.jpg, made when its source changed: (file, where it came from)."""
    with _making:
        return _thumbnail(name)


def _thumbnail(name: str) -> tuple[Path, str] | None:
    src = thumbnail_source(name)
    if not src:
        return None
    out = THUMBS / f"{name}.jpg"
    meta = out.with_suffix(".json")
    key = _key(src)
    if out.is_file() and meta.is_file() and meta.read_text(encoding="utf-8") == key:
        return out, src["from"]
    THUMBS.mkdir(parents=True, exist_ok=True)
    tmp = part_file(out)
    try:
        run([find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin", "-ss", f"{src['t']:.3f}", "-i", src["path"],
             "-frames:v", "1", "-vf", CROP, "-q:v", "2", tmp])
        if not tmp.is_file() or not tmp.stat().st_size:
            return None
        replace_file(tmp, out)
    except RuntimeError as e:
        log(f"  thumbnail of {name} failed: {e}")
        return None
    finally:
        tmp.unlink(missing_ok=True)
    meta.write_text(key, encoding="utf-8")
    return out, src["from"]


# ---------------------------------------------------------------- picking the frame
def own_frame(name: str) -> dict | None:
    """The frame that was picked: {"moment", "t" (seconds in its clip)}, so it stays the same one when the cuts are
    moved, trimmed or built again. None: the suggested one."""
    return checked_frame(_read(R.short_dir(name) / "thumbnail.json").get("frame"))


def checked_frame(d) -> dict | None:
    if not isinstance(d, dict) or not isinstance(d.get("moment"), str) or not re.fullmatch(r"[\w-]{1,100}", d["moment"]):
        return None
    t = d.get("t")
    if isinstance(t, bool) or not isinstance(t, (int, float)) or not 0 <= t < 1e6:       # (not NaN either)
        return None
    return {"moment": d["moment"], "t": round(float(t), 3)}


def in_short(name: str, frame: dict) -> bool:
    """Whether the short still shows it."""
    return any(r.get("moment_id") == frame["moment"] and _shows(r, frame["t"]) for r in _rows(name)[0])


def _tiles(spans: list[dict]) -> list[dict]:
    """The frames on the strip: the middle of each of TILES equal parts of the short."""
    first, end = spans[0]["start"], _end(spans)
    out = []
    for i in range(TILES):
        at = first + (end - first) * (i + 0.5) / TILES
        s = [s for s in spans if s["start"] <= at][-1]
        out.append(_frame_in(s, s["in"] + at - s["start"]))
    return out


def _end(spans: list[dict]) -> float:
    return max(s["start"] + s["out"] - s["in"] for s in spans)


def _strip_key(spans: list[dict]) -> str:
    return json.dumps([_key(t) for t in _tiles(spans)])


def frames_view(name: str) -> dict | None:
    """What the pages need to pick a frame (web/thumb.js, Thumb.strip): the short from "start" to "end", where the
    frame is now ("at") and whether it was picked ("own"), its cuts, where its kills are, and the strip's version.
    An intro and an outro aren't on it: they are no moment's."""
    rows, from_video = _rows(name)
    spans, src = _spans(rows, from_video, name), thumbnail_source(name)
    if not spans or not src:
        return None
    kills = []
    for s in spans:
        times = [float(t) for t in str((s["moment"] or {}).get("kill_times") or "").split(";") if t.strip()]
        kills += [round(s["start"] + t - s["in"], 3) for t in times if s["in"] <= t <= s["out"]]
    return {"start": spans[0]["start"], "end": _end(spans), "at": src.get("at", spans[0]["start"]), "own": bool(src.get("own")), "kills": kills,
            "cuts": [{"moment": s["row"]["moment_id"], "start": s["start"], "in": s["in"], "out": s["out"]} for s in spans],
            "v": hashlib.sha1(_strip_key(spans).encode()).hexdigest()[:10]}


def strip(name: str) -> Path | None:
    """work/upload/strip/<name>.jpg: small frames of the whole short side by side, made when what they come from
    changed."""
    rows, from_video = _rows(name)
    spans = _spans(rows, from_video, name)
    if not spans:
        return None
    out = STRIPS / f"{name}.jpg"
    meta, key = out.with_suffix(".json"), _strip_key(spans)
    with _stripping:
        if out.is_file() and meta.is_file() and meta.read_text(encoding="utf-8") == key:
            return out
        STRIPS.mkdir(parents=True, exist_ok=True)
        cmd = [find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin"]
        for t in _tiles(spans):          # one thread each: ten 4K decoders with one per core take gigabytes
            cmd += ["-threads", "1", "-ss", f"{t['t']:.3f}", "-i", t["path"]]
        w, h = TILE
        small = "".join(f"[{i}:v:0]trim=end_frame=1,{CROP},scale={w}:{h},setsar=1,format=yuv420p[t{i}];" for i in range(TILES))
        try:
            with making(out) as tmp:
                run([*cmd, "-filter_complex", small + "".join(f"[t{i}]" for i in range(TILES)) + f"hstack={TILES}[all]",
                     "-map", "[all]", "-frames:v", "1", "-q:v", "4", tmp])
                if not tmp.is_file() or not tmp.stat().st_size:
                    raise RuntimeError("no picture")
        except RuntimeError as e:
            log(f"  strip of frames of {name} failed: {e}")
            return None
        meta.write_text(key, encoding="utf-8")
    return out


# ---------------------------------------------------------------- its text and look
def checked_look(d) -> dict:
    """The valid settings of a look, others left out."""
    out = {}
    if not isinstance(d, dict):
        return out
    font, face = d.get("font"), d.get("face")
    if font in FONTS:
        out.update(font=font, face="")
    elif all(isinstance(v, str) and re.fullmatch(r'[^"\\\x00-\x1f]{1,100}', v) for v in (font, face)):
        out.update(font=font, face=face)
    if d.get("position") in POSITIONS:
        out["position"] = d["position"]
    for k in ("color", "background"):
        if re.fullmatch(r"#[0-9a-fA-F]{6}", str(d.get(k))):
            out[k] = d[k].lower()
    for k, (lo, hi) in (("size", SIZES), ("opacity", (0, 100))):
        if isinstance(d.get(k), (int, float)) and d[k] == d[k]:      # not NaN
            out[k] = int(min(max(d[k], lo), hi))
    return out


def _read(path: Path) -> dict:
    try:
        d = read_json(path, {})
    except (OSError, ValueError):      # cut short or edited by hand: as if it weren't there
        return {}
    return d if isinstance(d, dict) else {}


def thumbnail_text(name: str) -> dict:
    """The text on the short's thumbnail ("" for none) and its look."""
    own = _read(R.short_dir(name) / "thumbnail.json")
    text = own.get("text")
    return {**LOOK, **checked_look(_read(LAST_LOOK)), **checked_look(own), "text": text if isinstance(text, str) else name}


def save_thumbnail_text(name: str, data: dict, for_new: bool = True) -> dict:
    """Keeps the thumbnail's text, look and frame ("frame": as own_frame, None for the suggested one) for the short,
    and (for_new) the look for new ones. Text that is the short's name isn't written down, so it follows a rename.
    A frame that the short doesn't show (any more) changes nothing."""
    look = {**thumbnail_text(name), **checked_look(data)}
    if isinstance(data.get("text"), str):
        look["text"] = data["text"][:TEXT_MAX]
    frame = own_frame(name)
    if "frame" in data:
        new = checked_frame(data["frame"])
        frame = None if data["frame"] is None else new if new and in_short(name, new) else frame
    atomic_write_json(R.short_dir(name) / "thumbnail.json", {**{k: v for k, v in look.items() if k != "text" or v != name},
                                                             **({"frame": frame} if frame else {})})
    if for_new:
        atomic_write_json(LAST_LOOK, {k: look[k] for k in LOOK})
    return look


def save_thumbnail_file(name: str, jpeg: bytes) -> Path:
    """Puts the thumbnail that the page drew next to the short's video, over the one saved before."""
    f = R.thumbnail_file(name)
    try:
        atomic_write_bytes(f, jpeg)
    except PermissionError:
        delete_file(f.with_name(f.name + ".tmp"))
        raise SystemExit(f"{f.name} is open in another program. Close it and try again.") from None
    return f


def own_text(name: str) -> dict:
    """The title, description and tags you changed, those that you did."""
    own = _read(R.short_dir(name) / "upload.json")
    return {k: own[k] for k in TEXTS if isinstance(own.get(k), str)}


def save_text(name: str, data: dict) -> dict:
    """Keeps the changed ones of title, description and tags for the short; one that is the
    suggestion again follows it from then on. {"again": True}: back to every suggestion;
    {"again": "title"}: only that one's."""
    own, again = {}, data.get("again")
    if not again or again in TEXTS:
        now = suggested(name)
        own = {**own_text(name), **{k: data[k] for k in TEXTS if isinstance(data.get(k), str)}}
        own = {k: v for k, v in own.items() if k != again and (k not in data or v != now[TEXTS[k]])}
    f = R.short_dir(name) / "upload.json"
    if own:
        atomic_write_json(f, own)
    else:
        delete_file(f)
    return own


def thumbnail_view(name: str) -> dict:
    """The thumbnail's address and source, and what there is to pick another frame from."""
    src = thumbnail_source(name)
    v = hashlib.sha1(_key(src).encode()).hexdigest()[:10] if src else ""
    return {"thumbnail": f"api/thumbnail.jpg?v={v}" if src else None, "thumbnail_from": src["from"] if src else None,
            "frames": frames_view(name)}


def for_short(name: str) -> dict:
    """The review page's upload help: suggestions or what you made of them, and the thumbnail's
    address and source. suggested: what the texts would be without your changes."""
    from_video, out = _rows(name)[1], suggested(name)
    out["suggested"] = {k: out[TEXTS[k]] for k in TEXTS}
    out.update({TEXTS[k]: v for k, v in own_text(name).items()})
    return {**out, "from_video": from_video, **thumbnail_view(name), "thumbnail_name": R.thumbnail_file(name).name,
            "thumbnail_text": thumbnail_text(name), "fonts": FONTS,
            "limits": {"title": TITLE_MAX, "description": DESCRIPTION_MAX, "tags": TAGS_MAX}}
