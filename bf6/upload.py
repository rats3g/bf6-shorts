"""Upload help: a title, description and tags to paste into YouTube Studio, and a thumbnail
frame, suggested from a short's cuts (their multi-kill labels, kills, weapons and dates).

Victim names are rough OCR and never used. The suggestions follow the built video's cuts when
the build left a timeline (shorts/<name>/timeline.json), else the cut list. The frame is the
biggest moment's last kill, a moment later: from the built video (its overlays and framing,
what viewers see) when the timeline says where that is, else from the recording, cropped to
9:16 (sharper than the 360p preview, which is the last resort).

A title, description or tags you changed are kept in shorts/<name>/upload.json, and used in place
of the suggestion, also after a new build, until you ask for the suggestions again.

The thumbnail's text (the short's name until it's edited) and its look are kept in
shorts/<name>/thumbnail.json; the review and phone pages draw it over the frame (web/thumb.js). Not in recipe.yaml: it
isn't in the video, so changing it doesn't make a build out of date. A short without its own
look starts with the last one chosen (work/thumbnail-look.json).
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from pathlib import Path

from . import shorts as R
from .inventory import load_clips
from .looks import FONTS
from .moments import LABELS, NOT_KILLS, with_streaks
from .util import ROOT, WORK, atomic_write_json, find_tool, log, parse_dt, part_file, read_json, replace_file, run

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
_making = threading.Lock()       # a frame: the PC's page and a phone may ask at once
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
def _weapons(m: dict) -> list[str]:
    out = []
    for w in str(m.get("weapons") or "").split(";"):
        w = re.sub(r"[<>]", "", w).replace(",", " ").strip()     # YouTube refuses < >; a comma splits a tag
        if w.lower() not in NO_WEAPON and w not in out:
            out.append(w)
    return out


def _shows(row: dict, t: float) -> bool:
    """Whether a cut list row's part of the clip has the time t."""
    a = float(row["in"]) if str(row.get("in", "")).strip() else -1e9
    b = float(row["out"]) if str(row.get("out", "")).strip() else 1e9
    return a - 0.01 <= t <= b + 0.01


def _cuts(rows: list[dict], by_id: dict) -> tuple[list[dict], int]:
    """The rows' moments that still exist (label, kills, kills in the trimmed cut, weapons,
    when), and how many are missing. A split cut's parts are one: a moment and its kills count
    once."""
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
        out.append({"rows": rs, "moment": m, "kills": int(m["kills"]), "streak": "moments" in m,
                    "times": times, "shown": shown, "weapons": _weapons(m), "when": when})
    return out, len(missing)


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


def suggest(rows: list[dict], by_id: dict) -> dict:
    """Title, description and tags for a short of these cuts (cut list rows: moment_id, in,
    out) of these moments (moments.with_streaks)."""
    cuts, missing = _cuts(rows, by_id)
    weapons = _ranked_weapons(cuts)
    total = sum(len(c["shown"]) for c in cuts)
    tags = _tags(cuts, weapons)
    return {"title": _title(cuts, weapons, total), "description": _description(cuts, weapons, total),
            "tags": tags, "tags_text": ", ".join(tags), "kills": total, "cuts": len(cuts), "missing": missing}


# ---------------------------------------------------------------- the short
def _rows(name: str) -> tuple[list[dict], bool]:
    tl = R.built_timeline(name)
    return (tl["cuts"], True) if tl else (R.load_short(name)["cutlist"], False)


def thumbnail_source(name: str) -> dict | None:
    """Where the thumbnail frame comes from: {"from": video|clip|preview, "path", "t"}, or None."""
    rows, from_video = _rows(name)
    cuts, _ = _cuts(rows, with_streaks())
    if not cuts:
        return None
    c = max(cuts, key=lambda c: (c["kills"], -cuts.index(c)))
    last = (c["shown"] or c["times"])[-1]
    row = next((r for r in c["rows"] if _shows(r, last)), c["rows"][-1])      # of a split cut: the part with it
    a, b = float(row["in"]), float(row["out"])
    t = max(a, min(max(last, a) + AFTER_KILL, b - 0.05))
    if from_video:
        return {"from": "video", "path": R.video(name), "t": float(row["start"]) + t - a}
    m = c["moment"]
    clip = Path(load_clips().get(m["clip"], {}).get("path") or "")
    if str(clip) not in ("", ".") and clip.is_file():
        return {"from": "clip", "path": clip, "t": t}
    prev = ROOT / m.get("preview", "")
    if m.get("preview") and prev.is_file():
        return {"from": "preview", "path": prev, "t": max(0.0, t - float(m["preview_start"]))}
    return None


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
        # Cropped to 9:16 in the middle when wider (a recording); a vertical short stays whole.
        run([find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin", "-ss", f"{src['t']:.3f}", "-i", src["path"],
             "-frames:v", "1", "-vf", r"crop=w=min(iw\,trunc(ih*9/16/2)*2):h=ih", "-q:v", "2", tmp])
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
    """Keeps the thumbnail's text and look for the short, and (for_new) the look for new ones. Text that is
    the short's name isn't written down, so it follows a rename."""
    look = {**thumbnail_text(name), **checked_look(data)}
    if isinstance(data.get("text"), str):
        look["text"] = data["text"][:TEXT_MAX]
    atomic_write_json(R.short_dir(name) / "thumbnail.json", {k: v for k, v in look.items() if k != "text" or v != name})
    if for_new:
        atomic_write_json(LAST_LOOK, {k: look[k] for k in LOOK})
    return look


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
        suggested = suggest(_rows(name)[0], with_streaks())
        own = {**own_text(name), **{k: data[k] for k in TEXTS if isinstance(data.get(k), str)}}
        own = {k: v for k, v in own.items() if k != again and (k not in data or v != suggested[TEXTS[k]])}
    f = R.short_dir(name) / "upload.json"
    if own:
        atomic_write_json(f, own)
    else:
        f.unlink(missing_ok=True)
    return own


def for_short(name: str) -> dict:
    """The review page's upload help: suggestions or what you made of them, and the thumbnail's
    address and source."""
    rows, from_video = _rows(name)
    out = suggest(rows, with_streaks())
    out.update({TEXTS[k]: v for k, v in own_text(name).items()})
    src = thumbnail_source(name)
    v = hashlib.sha1(_key(src).encode()).hexdigest()[:10] if src else ""
    return {**out, "from_video": from_video, "thumbnail": f"api/thumbnail.jpg?v={v}" if src else None,
            "thumbnail_from": src["from"] if src else None, "thumbnail_name": f"{name}-thumbnail.jpg",
            "thumbnail_text": thumbnail_text(name), "fonts": FONTS,
            "limits": {"title": TITLE_MAX, "description": DESCRIPTION_MAX, "tags": TAGS_MAX}}
