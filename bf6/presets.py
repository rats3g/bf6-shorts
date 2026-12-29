"""Recipes and styles for the editor page (/presets/, web/presets.html): read with every setting
filled in, check, and write back with comments that say what each setting does.

A saved file always holds every setting the tool knows, in a fixed order, with the defaults
build.py and shorts.py use for missing ones (so writing them out changes nothing). Settings this
version doesn't know are kept, after the known ones. The file's own comments are replaced by the
standard ones, except its first line: the description the pages show (shorts.about).
"""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime
from pathlib import Path

import yaml

from . import audio as A
from . import looks as L
from . import shorts as R
from .inventory import load_clips
from .shorts import FLOW, merged
from .util import RECIPES, ROOT, SHORTS, STYLES, atomic_write_text, delete_file, parse_dt

KINDS = {"recipe": RECIPES, "style": STYLES}

RECIPE_DEFAULTS = {
    "recorded": {},
    "kills_min": 1,
    "streak_min": 0,
    "weapons": "any",
    "confidence_min": 0,
    "order": "chronological",
    "padding": {"before": 3, "after": 2},
    "end_before_death": False,
    "leave_out_quiet": False,
    "style": R.DEFAULT_STYLE,
}

STYLE_DEFAULTS = {
    "output": {"width": 1080, "height": 1920, "fps": 60, "crf": 18, "preset": "medium",
               "framing": "crop", "feed_width": 0.9, "feed_top": 0.09, "medals_width": 0.9, "medals_top": 0.09},
    "transition": {"type": "cut", "duration": 0.5},
    "punch_in": {"enabled": False, "zoom": 12, "duration": 0.35},
    "intro": None,
    "outro": None,
    "title_cards": {"enabled": False, "text": "{label}", "position": "top-left",
                    "margin": {"x": 48, "y": 48}, "duration": 2.0, "size": 48, "font": L.STANDARD, "color": L.WHITE},
    "overlays": {
        "kill_counter": {"enabled": False, "mode": "cut", "position": "top-right", "margin": {"x": 48, "y": 48},
                         "size": 64, "font": L.STANDARD, "color": L.WHITE},
        "watermark": None,
    },
    "subtitles": L.SUBTITLES,
    "audio": {"game_volume": 1.0, "music": None, "music_volume": 0.8, "duck": 0.35, "loudnorm": True,
              "target_lufs": -14},
}
WATERMARK_DEFAULTS = {"text": "", "picture": None, "position": "bottom-right", "margin": {"x": 36, "y": 36}, "size": 32,
                      "font": L.STANDARD, "color": L.WHITE, "picture_size": L.PICTURE_SIZE, "opacity": 0.6}

POSITIONS = ("top-left", "top", "top-right", "center", "bottom-left", "bottom", "bottom-right")
FRAMINGS = ("crop", "blur", "crop-feed", "crop-medals", "fit")       # build.FRAMINGS (build imports ffmpeg helpers)
PRESETS = ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow")
# ffmpeg's xfade transitions (the page offers these; any other lowercase name is passed on as it is)
TRANSITIONS = ("cut", "fade", "fadeblack", "fadewhite", "fadegrays", "dissolve", "wipeleft", "wiperight",
               "wipeup", "wipedown", "slideleft", "slideright", "slideup", "slidedown", "smoothleft",
               "smoothright", "smoothup", "smoothdown", "circleopen", "circleclose", "circlecrop", "rectcrop",
               "vertopen", "vertclose", "horzopen", "horzclose", "radial", "pixelize", "distance", "hblur",
               "zoomin", "squeezeh", "squeezev", "diagtl", "diagtr", "diagbl", "diagbr", "hlslice", "hrslice",
               "vuslice", "vdslice")
CHOICES = {"positions": POSITIONS, "framings": FRAMINGS, "presets": PRESETS, "transitions": TRANSITIONS,   # for the form
           "fonts": [L.STANDARD, *L.FONTS], "font_chars": L.FONT_CHARS, "pictures": L.PICTURES}



def choices() -> dict:
    """CHOICES, and "drawn": the characters that a built video can show, those of the standard font (looks.ranges; "": not known).
    A browser takes the others from another font."""
    from .build import font_path
    try:
        return {**CHOICES, "drawn": L.ranges(L.advances(font_path().replace(r"\:", ":")))}
    except SystemExit:          # no font at all: the build says so
        return {**CHOICES, "drawn": ""}


PLACEHOLDERS = {"label": "Triple", "kills": 3, "weapons": "M4A1"}

# Comments written with each setting: (lines above it, comment after it).
COMMENTS = {
    "recipe": {
        "recorded": ([], "{} for any time, {since: 18h}, or {from: 2026-12-01T18:00, to: 2026-12-02}"),
        "kills_min": ([], "kills in the moment (the multi-kill)"),
        "streak_min": ([], "kills in the same life (the kill streak); 0 = any"),
        "weapons": ([], "or a list, e.g. [USG-90, M250]"),
        "confidence_min": ([], "0-1: leave out moments with a less certain weapon name"),
        "order": ([], " | ".join(R.ORDERS)),
        "padding.before": ([], "seconds before the first kill"),
        "padding.after": ([], "seconds after the last kill"),
        "end_before_death": ([], "true: a cut ends just before I die, when that is in those seconds"),
        "leave_out_quiet": ([], "true: cuts leave out what is over 1 s after a kill and over 1.5 s before the next"),
        "style": ([], "a style in styles/"),
    },
    "style": {
        "output.crf": ([], "lower = better quality, bigger file"),
        "output.preset": ([], "x264 preset"),
        "output.framing": (["How 16:9 gameplay fills a frame of another shape:",
                            "  crop       center crop, fills the screen (kill feed, minimap and ammo are cut off)",
                            "  blur       whole frame in the middle over a blurred, zoomed copy",
                            "  crop-feed  center crop with the kill feed pasted back in near the top",
                            "  crop-medals  center crop with the medals (Triple Kill, Marauder, ...) pasted in after each kill",
                            "  fit        whole frame with black bars"], ""),
        "output.feed_width": ([], "crop-feed: kill feed width as a fraction of the frame width"),
        "output.feed_top": ([], "crop-feed: kill feed top as a fraction of the frame height"),
        "output.medals_width": ([], "crop-medals: their width as a fraction of the frame width"),
        "output.medals_top": ([], "crop-medals: their top as a fraction of the frame height"),
        "transition.type": ([], 'any ffmpeg xfade type (fade, wipeleft, slideup, circleopen, ...) or "cut"'),
        "punch_in": (["A quick zoom at every kill that eases back."], ""),
        "punch_in.zoom": ([], "how much closer at the kill, in percent"),
        "punch_in.duration": ([], "seconds until it's back"),
        "intro": ([], "path to a clip played first (relative to the bf6-shorts folder)"),
        "outro": ([], "path to a clip played last"),
        "title_cards": (["Positions: top-left | top | top-right | center | bottom-left | bottom | bottom-right.",
                         "Margins are in pixels at 1080p (scaled with the short side): a number, or {x: .., y: ..}.",
                         f"Fonts: {L.STANDARD} (Segoe UI Bold) | {' | '.join(L.FONTS)}. Colors: '#rrggbb'."],
                        ""),
        "title_cards.text": ([], "{label}, {kills}, {weapons}"),
        "title_cards.duration": ([], "seconds from the start of each cut"),
        "overlays.kill_counter.mode": ([], "cut: counts within each cut; short: keeps counting across the short"),
        "overlays.watermark": ([], "e.g. {text: rats3g, position: bottom-right, margin: 36, size: 32, opacity: 0.6}"),
        "overlays.watermark.picture": ([], "path to a PNG, JPG, WebP or BMP, shown in place of the text"),
        "overlays.watermark.picture_size": ([], "the picture's height"),
        "subtitles": (["What is said, as text on the video; made on this PC once subtitles are enabled on a short's review page."], ""),
        "subtitles.enabled": ([], "also in the shorts that automations make"),
        "subtitles.voice_1": (["Two voices, each on an audio track of the recording (its name, '' = none), with its own color and place."], ""),
        "audio.music": ([], "path to a music track; game audio is lowered under it"),
        "audio.duck": ([], "game audio level while music plays (0-1)"),
        "audio.loudnorm": ([], "EBU R128 loudness normalization"),
        "audio.target_lufs": ([], "YouTube plays everything at about -14 LUFS"),
    },
}
# FLOW: mappings written on one line ({x: 48, y: 560}); others are written as blocks.

_NAME = re.compile(r"[A-Za-z0-9][\w.-]{0,59}")
SINCE = re.compile(r"\d+[hdw]")


class Invalid(Exception):
    """A setting that can't be saved (the message names it)."""


# ---------------------------------------------------------------- reading
def normalized(kind: str, data: dict) -> dict:
    """Every section a mapping (a section set to null by hand gets its defaults), margins as
    {x, y}, a watermark with all its settings, the old kill counter mode "reel" as "short"."""
    def fill(d: dict, shape: dict):
        for k, v in shape.items():
            if isinstance(v, dict) and k not in FLOW:
                if not isinstance(d.get(k), dict):
                    d[k] = copy.deepcopy(v)
                fill(d[k], v)
    fill(data, defaults(kind))
    if kind != "style":
        return data
    ov = data["overlays"]
    if isinstance(ov.get("watermark"), dict):
        ov["watermark"] = merged(WATERMARK_DEFAULTS, ov["watermark"])
    su = data["subtitles"]
    su["font"] = su.get("font") or L.STANDARD
    for d in (data["title_cards"], ov["kill_counter"], ov.get("watermark"), *(su[v] for v in L.VOICES)):
        if not isinstance(d, dict):
            continue
        if not isinstance(d.get("margin"), dict):
            m = d.get("margin", 48)
            d["margin"] = {"x": m, "y": m}
        for k in ("color",) if "track" in d else ("font", "color"):       # none, or a color written without quotes: a comment to YAML
            d[k] = d.get(k) or L.ADDED[k]
        d["color"] = str(d["color"]).lower()
    if ov["kill_counter"].get("mode") == "reel":
        ov["kill_counter"]["mode"] = "short"
    return data


def defaults(kind: str) -> dict:
    return copy.deepcopy(RECIPE_DEFAULTS if kind == "recipe" else STYLE_DEFAULTS)


def path_of(kind: str, name: str) -> Path | None:
    """The recipe or style file of that name (any case, .yaml or .yml), None when there is none."""
    folder = KINDS[kind]
    for p in sorted(folder.glob("*.y*ml")) if folder.is_dir() else []:
        if p.stem.lower() == str(name).lower() and p.suffix.lower() in (".yaml", ".yml"):
            return p
    return None


def check_kind(kind: str) -> str:
    if kind not in KINDS:
        raise Invalid(f"unknown kind {kind!r}")
    return kind


def read(kind: str, name: str) -> dict:
    """{name, about, data: every setting, problem: why the file can't be read ('' when it can)}."""
    p = path_of(check_kind(kind), name)
    if p is None:
        raise Invalid(f"No {kind} called {name!r}")
    try:
        raw = R.load_yaml(p)
        if not isinstance(raw, dict):
            raise ValueError("not a list of settings")
        problem = ""
    except Exception as e:   # a file edited by hand into something unreadable: start from defaults
        raw, problem = {}, f"{p.name} can't be read ({R.why_unreadable(e)}); saving replaces it"
    if kind == "recipe":
        try:
            R.check_recipe(raw)
        except ValueError as e:      # the other settings are there: put this one right
            problem = f"{p.name} can't be used: {e}. Correct it here and save."
    data = normalized(kind, merged(defaults(kind), raw))
    return {"name": p.stem, "about": R.about(p), "data": data, "problem": problem}


def users(style: str) -> dict:
    """What uses a style: {recipes: [...], shorts: [...], automations: [...]} (names; a short's own recipe copy)."""
    from . import auto
    low = style.lower()

    def uses(name) -> bool:     # a retired style that is gone stands for its replacement
        p = R.style_path(str(name))
        return (p.stem if p else str(name)).lower() == low
    recipes = [r["name"] for r in R.recipes() if uses(r["style"])]
    shorts = []
    for d in sorted(SHORTS.iterdir()) if SHORTS.is_dir() else []:
        try:
            if uses(R.load_yaml(d / "recipe.yaml").get("style") or R.DEFAULT_STYLE):
                shorts.append(d.name)
        except Exception:
            continue
    return {"recipes": recipes, "shorts": shorts, "automations": auto.users("style", style)}


def track_names() -> list[str]:
    """What the audio tracks of the latest recordings are called: what a voice of the subtitles can be on."""
    try:
        clips = sorted(load_clips().values(), key=lambda c: str(c.get("recorded_at") or ""), reverse=True)
        return A.names([c["path"] for c in clips if Path(c.get("path") or "").is_file()][:12])
    except (Exception, SystemExit):         # the form works without
        return []


def listing() -> dict:
    """The editor page's lists and choices. A file that can't be read is listed too, with "why"."""
    both = {}
    for kind, (good, bad) in (("recipes", R.read_recipes()), ("styles", R.read_styles())):
        both[kind] = sorted(good + [{"name": b["name"], "about": "", "why": b["why"]} for b in bad],
                            key=lambda x: x["name"].lower())
    return {"recipes": both["recipes"], "styles": [{**s, "users": users(s["name"])} for s in both["styles"]],
            "defaults": {"recipe": defaults("recipe"), "style": defaults("style"), "watermark": WATERMARK_DEFAULTS},
            "orders": {k: v[0] for k, v in R.ORDERS.items()}, "tracks": track_names(), **choices()}


# ---------------------------------------------------------------- checking
def _num(d: dict, key: str, what: str, lo: float, hi: float, integer: bool = False):
    v = d.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        try:
            v = float(str(v).strip())
        except ValueError:
            raise Invalid(f"{what} must be a number") from None
    if not lo <= v <= hi:
        raise Invalid(f"{what} must be between {lo:g} and {hi:g}")
    if integer and v != int(v):
        raise Invalid(f"{what} must be a whole number")
    d[key] = int(v) if v == int(v) else round(float(v), 4)    # 3, not 3.0
    return d[key]


def _choice(d: dict, key: str, what: str, options):
    v = d.get(key)
    if v not in options:
        raise Invalid(f"{what} must be one of: {', '.join(options)}")
    return v


def _flag(d: dict, key: str):
    d[key] = bool(d.get(key))


def _margin(d: dict, what: str):
    m = d.get("margin", 48)
    if not isinstance(m, dict):
        m = {"x": m, "y": m}
    m = {"x": m.get("x", 0), "y": m.get("y", 0)}
    _num(m, "x", f"{what} margin (x)", 0, 2000, integer=True)
    _num(m, "y", f"{what} margin (y)", 0, 2000, integer=True)
    d["margin"] = m


def _clip(v, what: str):
    """An intro, outro or music path: None, or a file that exists (relative to the data folder)."""
    v = str(v or "").strip().strip('"')
    if not v:
        return None
    p = Path(v)
    if not (p if p.is_absolute() else ROOT / p).is_file():
        raise Invalid(f"{what}: no file {v}")
    return v


def _look(d: dict, what: str):
    _choice(d, "font", f"{what} font", [L.STANDARD, *L.FONTS])
    _color(d, what)


def _color(d: dict, what: str):
    try:
        d["color"] = L.color(d)
    except SystemExit:
        raise Invalid(f"{what} color must be written like #ffd54a") from None


def _picture(v):
    """The watermark's picture: None, or a file that can be read."""
    v = str(v or "").strip().strip('"')
    try:
        return L.picture(v) is not None and v if v else None
    except L.NoPicture as e:
        raise Invalid(f"Watermark picture: {e}") from None


def _shows(wm) -> bool:
    """A watermark with something to show."""
    return isinstance(wm, dict) and any(str(wm.get(k) or "").strip() for k in ("text", "picture"))


def check_picks(r: dict) -> dict:
    """The settings of a recipe that a short can change (PICKS)."""
    rec = r.get("recorded") or {}
    if not isinstance(rec, dict):
        raise Invalid("recorded must be {} or {since: ..} or {from: .., to: ..}")
    rec = {k: str(v).strip() for k, v in rec.items() if k in ("since", "from", "to") and str(v or "").strip()}
    if "since" in rec and not SINCE.fullmatch(rec["since"]):
        raise Invalid("Recorded within: a number and h, d or w (18h, 3d, 2w)")
    if "since" in rec and ("from" in rec or "to" in rec):
        raise Invalid("Recorded: either within the last ..., or between dates, not both")
    for k in ("from", "to"):
        if k in rec:
            try:
                parse_dt(rec[k])
            except Exception:
                raise Invalid(f"Recorded {k}: {rec[k]!r} isn't a date") from None
    try:
        lo, hi = R.resolve_recorded(rec)
    except ValueError:
        raise Invalid(f"Recorded within: {rec['since']} is too long. Choose Any time instead") from None
    if lo and hi and lo > hi:
        raise Invalid("Recorded: \"from\" is after \"to\", so no moment can match")
    r["recorded"] = rec
    _num(r, "kills_min", "Kills at least", 1, 99, integer=True)
    _num(r, "streak_min", "Kill streak at least", 0, 999, integer=True)
    _num(r, "confidence_min", "Confidence at least", 0, 1)
    ws = r.get("weapons", "any")
    if ws != "any":
        try:
            r["weapons"] = R.weapons_arg(ws if isinstance(ws, list) else [ws])
        except SystemExit as e:
            raise Invalid(str(e.code)) from None
    pad = r.get("padding")
    if not isinstance(pad, dict):
        pad = r["padding"] = dict(RECIPE_DEFAULTS["padding"])
    _num(pad, "before", "Seconds before the first kill", 0, 60)
    _num(pad, "after", "Seconds after the last kill", 0, 60)
    _flag(r, "end_before_death")
    _flag(r, "leave_out_quiet")
    return r


def check_recipe(r: dict) -> dict:
    check_picks(r)
    _choice(r, "order", "Order", list(R.ORDERS))
    if path_of("style", r.get("style", "")) is None:
        raise Invalid(f"No style called {r.get('style')!r}")
    r["style"] = path_of("style", r["style"]).stem
    return r


def check_style(s: dict) -> dict:
    out = s["output"]
    _num(out, "width", "Width", 16, 7680, integer=True)
    _num(out, "height", "Height", 16, 7680, integer=True)
    if out["width"] % 2 or out["height"] % 2:
        raise Invalid("Width and height must be even numbers")
    _num(out, "fps", "Frames per second", 1, 240, integer=True)
    _num(out, "crf", "Quality (crf)", 0, 51, integer=True)
    _choice(out, "preset", "Encoder preset", PRESETS)
    _choice(out, "framing", "Framing", FRAMINGS)
    _num(out, "feed_width", "Kill feed width", 0.1, 1)
    _num(out, "feed_top", "Kill feed top", 0, 0.9)
    _num(out, "medals_width", "Medals width", 0.1, 1)
    _num(out, "medals_top", "Medals top", 0, 0.9)
    tr = s["transition"]
    tr["type"] = str(tr.get("type") or "cut").strip().lower()
    if not re.fullmatch(r"[a-z]+", tr["type"]):
        raise Invalid("Transition: an ffmpeg xfade name, or cut")
    _num(tr, "duration", "Transition length", 0, 5)
    pi = s["punch_in"]
    _flag(pi, "enabled")
    _num(pi, "zoom", "Punch-in zoom", 1, 100)
    _num(pi, "duration", "Punch-in length", 0.1, 3)
    s["intro"] = _clip(s.get("intro"), "Intro")
    s["outro"] = _clip(s.get("outro"), "Outro")
    tc = s["title_cards"]
    _flag(tc, "enabled")
    tc["text"] = str(tc.get("text") or "")
    try:
        tc["text"].format(**PLACEHOLDERS)
    except KeyError as e:
        raise Invalid(f"Title card text: unknown {{{e.args[0]}}}; use {{label}}, {{kills}} or {{weapons}}") from None
    except (ValueError, IndexError):
        raise Invalid("Title card text: write { and } only around label, kills or weapons") from None
    if tc["enabled"] and not tc["text"].strip():
        raise Invalid("Title card text is empty")
    _choice(tc, "position", "Title card position", POSITIONS)
    _margin(tc, "Title card")
    _num(tc, "duration", "Title card duration", 0.1, 60)
    _num(tc, "size", "Title card text size", 8, 400, integer=True)
    _look(tc, "Title card")
    ov = s["overlays"]
    kc = ov["kill_counter"]
    _flag(kc, "enabled")
    _choice(kc, "mode", "Kill counter counts", ("cut", "short"))
    _choice(kc, "position", "Kill counter position", POSITIONS)
    _margin(kc, "Kill counter")
    _num(kc, "size", "Kill counter size", 8, 400, integer=True)
    _look(kc, "Kill counter")
    wm = ov.get("watermark")
    if wm is not None:
        if not _shows(wm):
            ov["watermark"] = None
        else:
            wm = ov["watermark"] = merged(WATERMARK_DEFAULTS, wm)
            wm["text"] = str(wm["text"] or "").strip()
            wm["picture"] = _picture(wm["picture"])
            _choice(wm, "position", "Watermark position", POSITIONS)
            _margin(wm, "Watermark")
            _num(wm, "size", "Watermark size", 8, 400, integer=True)
            _num(wm, "picture_size", "Watermark picture height", 8, 2000, integer=True)
            _look(wm, "Watermark")
            _num(wm, "opacity", "Watermark opacity", 0, 1)
    su = s["subtitles"]
    _flag(su, "enabled")
    _num(su, "size", "Subtitle text size", 8, 400, integer=True)
    _choice(su, "font", "Subtitle font", [L.STANDARD, *L.FONTS])
    for i, v in enumerate(L.VOICES, 1):
        what = f"Voice {i}"
        su[v]["track"] = str(su[v].get("track") or "").strip()
        _choice(su[v], "position", f"{what} position", POSITIONS)
        _margin(su[v], what)
        _color(su[v], what)
    au = s["audio"]
    _num(au, "game_volume", "Game volume", 0, 4)
    au["music"] = _clip(au.get("music"), "Music")
    _num(au, "music_volume", "Music volume", 0, 4)
    _num(au, "duck", "Game audio under music", 0, 1)
    _flag(au, "loudnorm")
    _num(au, "target_lufs", "Loudness", -40, -5)
    return s


# ---------------------------------------------------------------- writing
def _scalar(v) -> str:
    if isinstance(v, dict) or isinstance(v, list):
        return yaml.safe_dump(v, default_flow_style=True, sort_keys=False, allow_unicode=True, width=10**6).strip()
    text = yaml.safe_dump(v, allow_unicode=True, width=10**6)
    return text.removesuffix("\n").removesuffix("\n...").strip()


def _line(key: str, v, comment: str) -> str:
    line = f"{key}: {_scalar(v)}"
    return f"{line.ljust(23)} # {comment}" if comment else line


def _ordered(data: dict, shape: dict) -> list:
    """data's items, those in shape first in shape's order."""
    known = [k for k in shape if k in data]
    return [(k, data[k]) for k in known] + [(k, v) for k, v in data.items() if k not in shape]


def dump(kind: str, data: dict, about: str = "") -> str:
    """The file text: description line, then every setting with its comment."""
    notes = COMMENTS[kind]
    lines = [f"# {line}" for line in str(about or "").strip().splitlines()[:1]]

    def emit(d: dict, shape: dict, prefix: str, indent: int):
        for k, v in _ordered(d, shape or {}):
            path = prefix + str(k)
            above, after = notes.get(path, ([], ""))
            pad = " " * indent
            lines.extend(f"{pad}# {a}" if a else f"{pad}#" for a in above)
            if isinstance(v, dict) and v and k not in FLOW:
                lines.append(f"{pad}{_key(k)}:")
                sub = (shape or {}).get(k)
                if path == "overlays.watermark":
                    sub = WATERMARK_DEFAULTS
                emit(v, sub if isinstance(sub, dict) else {}, path + ".", indent + 2)
            else:
                lines.append(_line(f"{pad}{_key(k)}", v, after))

    emit(data, defaults(kind), "", 0)
    return "\n".join(lines) + "\n"


def _key(k) -> str:
    return k if isinstance(k, str) and re.fullmatch(r"[A-Za-z_][\w-]*", k) else _scalar(k)


def check_name(name: str) -> str:
    name = str(name or "").strip()
    if name.lower().endswith((".yaml", ".yml")):
        name = name.rsplit(".", 1)[0]
    if not _NAME.fullmatch(name):
        raise Invalid("A name: letters, digits, '-', '_' and '.', starting with a letter or digit (no spaces)")
    if R._DEVICE.fullmatch(name):
        raise Invalid(f"{name!r} can't be a name: Windows keeps it for itself. Add something to it")
    return name


def save(kind: str, name: str, data: dict, about: str = "", new: bool = False, base: str | None = None) -> dict:
    """Writes recipes/<name>.yaml or styles/<name>.yaml. new: refuse an existing name; base: the
    recipe or style a new one starts from (its settings the page doesn't show are kept)."""
    check_kind(kind)
    name = check_name(name)
    existing = path_of(kind, name)
    if new and existing is not None:
        raise Invalid(f"There is already a {kind} called {existing.stem!r}")
    if not new and existing is None:
        raise Invalid(f"No {kind} called {name!r}")
    if not isinstance(data, dict):
        raise Invalid("send the settings as a mapping")
    start = read(kind, existing.stem if existing else base)["data"] if (existing or base) else defaults(kind)
    full = normalized(kind, merged(start, data))
    full = check_recipe(full) if kind == "recipe" else check_style(full)
    about = " ".join(str(about or "").split())
    text = dump(kind, full, about)
    assert yaml.safe_load(text) == full, "the written file must read back as saved"
    target = existing or KINDS[kind] / f"{name}.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(target, text)
    return {"ok": True, "name": target.stem, "saved": datetime.now().isoformat(timespec="seconds")}


# ---------------------------------------------------------------- settings one by one (the phone page)
def flat(d: dict, pre: str = "") -> dict:
    """A style's settings by their path: {"output.crf": 18, "title_cards.margin": {...}, ...}."""
    out = {}
    for k, v in d.items():
        if isinstance(v, dict) and v and k not in FLOW:
            out |= flat(v, f"{pre}{k}.")
        else:
            out[f"{pre}{k}"] = v
    return out


def put(d: dict, path: str, v):
    """Sets one of them."""
    *sections, last = path.split(".")
    for k in sections:
        if not isinstance(d.get(k), dict):
            d[k] = {}
        d = d[k]
    d[last] = v


def nested(settings: dict) -> dict:
    """The reverse of flat."""
    out: dict = {}
    for path, v in settings.items():
        put(out, path, copy.deepcopy(v))
    return out


STYLE_PATHS = {*flat(STYLE_DEFAULTS), *flat({"overlays": {"watermark": WATERMARK_DEFAULTS}})}      # every setting
WATERMARK, PICTURE = "overlays.watermark", "overlays.watermark.picture"
FILES = {"intro": "Intro", "outro": "Outro", "audio.music": "Music", PICTURE: "Watermark picture"}      # those that name a file on the PC


def file_works(path: str, v: str) -> bool:
    """Whether the file that one of FILES names can be used."""
    try:
        return bool(_picture(v) if path == PICTURE else _clip(v, FILES[path]))
    except Invalid:
        return False


# ---------------------------------------------------------------- one short's own changes
SHORT_ABOUT = "This short's own changes to its style (named in recipe.yaml); everything else follows that style."


def diff(base: dict, full: dict) -> dict:
    """The settings of full that differ from base: merged(base, diff(base, full)) == full."""
    out = {}
    for k, v in full.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict) and k not in FLOW:
            sub = diff(base[k], v)
            if sub:
                out[k] = sub
        elif k not in base or base[k] != v:
            out[k] = copy.deepcopy(v)
    return out


def complete(raw: dict) -> dict:
    """A style with every setting. A watermark without a text or picture is none: the build draws nothing
    (a short's change to the size of a watermark that its style has since dropped, say)."""
    s = normalized("style", merged(defaults("style"), raw))
    if not _shows(s["overlays"].get("watermark")):
        s["overlays"]["watermark"] = None
    return s


def build_settings(style: dict) -> str:
    """What a style (shorts.short_style) builds, as text to compare: its settings that aren't the
    default. So a file saved with every setting written out is the same style, and so is one from
    before a later version's new setting."""
    def plain(v):      # 2 and 2.0 are the same
        if isinstance(v, dict):
            return {str(k): plain(x) for k, x in v.items()}
        return float(v) if isinstance(v, int) and not isinstance(v, bool) else v
    own = diff(complete({}), complete(style))
    if (own.get("overlays") or {}).get("watermark"):       # new as a whole, so with its own defaults
        own["overlays"]["watermark"] = L.as_before(own["overlays"]["watermark"])
    return json.dumps(plain(own), sort_keys=True, default=str)


def _base_of(recipe: dict) -> dict:
    base = complete(R.find_style(recipe.get("style") or R.DEFAULT_STYLE))
    try:      # written as save_for_short writes a value, so an equal one isn't a change
        return check_style(copy.deepcopy(base))
    except Invalid:
        return base


def look(style: str, own: dict) -> tuple[dict, dict]:
    """A style's settings, and those with a short's own changes on top."""
    base = _base_of({"style": style})
    return base, complete(merged(base, own))


def for_short(name: str, recipe: dict) -> dict:
    """The review page's Style panel: {base: its style's settings, data: the short's (both with
    every setting), problem: why they can't be read ('' when they can)}."""
    problem = ""
    try:
        base = _base_of(recipe)
    except (Exception, SystemExit) as e:
        return {"base": defaults("style"), "data": defaults("style"), "problem": f"The style can't be read: {e}"}
    try:
        data = complete(merged(base, R.style_changes(name)))
    except (Exception, SystemExit) as e:
        data, problem = copy.deepcopy(base), f"{e}. A change here replaces it."
    return {"base": base, "data": data, "problem": problem}


def save_for_short(name: str, recipe: dict, changes: dict) -> dict:
    """Makes changes ({setting: value}, nested like a style) the short's own, in place of the
    ones it had. Only what differs from its style is written; {} goes back to the style."""
    if not isinstance(changes, dict):
        raise Invalid("send the changes as a mapping")
    base = _base_of(recipe)
    own = diff(base, check_style(normalized("style", merged(base, changes))))
    f = R.style_file(name)
    text = dump("style", own, SHORT_ABOUT)
    assert (yaml.safe_load(text) or {}) == own, "the written file must read back as saved"
    # Without changes the file stays, empty: its time says the built video is out of date.
    if f.is_file() and f.read_text(encoding="utf-8") != text or own and not f.is_file():
        atomic_write_text(f, text)
    return own


def save_short_as(name: str, recipe: dict, new_name: str) -> str:
    """Saves the short's style, its changes included, as a new style in styles/, and makes the
    short use it (with no changes of its own any more). Returns the new style's name."""
    got = for_short(name, recipe)
    if got["problem"]:
        raise Invalid(got["problem"])
    saved = save("style", new_name, got["data"], f"Made for the short {name}, from {R.style_of(recipe)}.", new=True)["name"]
    R.set_style(name, saved)
    save_for_short(name, {**recipe, "style": saved}, {})
    return saved


# ---------------------------------------------------------------- what one short picks
# The settings the review page's Change… panel changes in a short's own copy of its recipe.
PICKS = ("recorded", "kills_min", "streak_min", "weapons", "confidence_min", "padding.before", "padding.after",
         "end_before_death", "leave_out_quiet")


def _at(d: dict, path: str):
    for k in path.split("."):
        d = d[k]
    return d


def picks_of(recipe: dict) -> dict:
    """Those settings of a recipe, with the defaults for missing ones."""
    full = normalized("recipe", merged(defaults("recipe"), recipe))
    out = {k: full[k] for k in dict.fromkeys(p.split(".")[0] for p in PICKS)}
    out["weapons"] = out["weapons"] or "any"          # an empty list picks every weapon too
    try:      # written as the panel's settings are, so an equal one isn't a change
        return check_picks(copy.deepcopy(out))
    except Invalid:
        return out


def with_picks(recipe: dict, data) -> dict:
    """The recipe with the panel's settings (checked) in place of its own."""
    if not isinstance(data, dict):
        raise Invalid("send the settings as a mapping")
    now = picks_of(recipe)
    new = check_picks(merged(now, {k: v for k, v in data.items() if k in now}))
    return merged(recipe, new)


def save_picks(name: str, data: dict):
    """Changes what a short picks, in its recipe.yaml: only the settings that differ are rewritten, so
    the rest of the file and its comments stay (as shorts.set_style). Its cut list and skipped
    moments are files of their own."""
    f = R.short_dir(name) / "recipe.yaml"
    text = f.read_text(encoding="utf-8")
    recipe = R.parse_yaml(text)
    want = with_picks(recipe, data)
    now, then = picks_of(recipe), picks_of(want)
    paths = [p for p in PICKS if _at(now, p) != _at(then, p)]
    if not paths:
        return
    rest = lambda r: {k: v for k, v in r.items() if k not in then}  # noqa: E731
    try:
        new = text
        for p in paths:
            new = _set_in(new, p, then)
        got = R.parse_yaml(new)
        same = picks_of(got) == then and rest(got) == rest(recipe)
    except (yaml.YAMLError, AttributeError, TypeError, ValueError):
        same = False
    if not same:              # written in some way _set_in doesn't know
        new = yaml.safe_dump(want, sort_keys=False, allow_unicode=True)
    atomic_write_text(f, new)


def _set_in(text: str, path: str, data: dict) -> str:
    """A recipe's text with the setting at path ("weapons", "padding.after") as it is in data. A
    missing one is added at the end, with its comment. save_picks checks the result."""
    top, _, sub = path.partition(".")
    doc = yaml.compose(text, R._Loader)
    found = {k.value: (k, v) for k, v in doc.value} if doc else {}
    if top not in found:
        return text + ("" if text.endswith("\n") or not text else "\n") + _line(top, data[top], COMMENTS["recipe"].get(top, ([], ""))[1]) + "\n"
    key, node = found[top]
    value = data[top]
    if sub and isinstance(node, yaml.MappingNode):
        inner = {k.value: (k, v) for k, v in node.value}
        if sub in inner:
            (key, node), value = inner[sub], value[sub]
    a, b, new = node.start_mark.index, node.end_mark.index, _scalar(value)
    if isinstance(node, yaml.CollectionNode) and not node.flow_style:     # over several lines: up to its last value
        while isinstance(node, yaml.CollectionNode):
            node = node.value[-1][1] if isinstance(node, yaml.MappingNode) else node.value[-1]
        a, b = key.end_mark.index, node.end_mark.index
        note = re.match(r":[ \t]*(#[^\n]*)", text[a:])       # a comment beside the setting's name
        new = f": {new}" + (f"  {note[1]}" if note else "")
    elif a == b:              # nothing after the colon
        new = " " + new
    after = text[b:]
    if gap := re.match(r" +(?=#)", after):                 # the comment after it stays in its column
        after = " " * max(1, len(gap[0]) - len(new) + (b - a if "\n" not in text[a:b] else len(new))) + after[len(gap[0]):]
    return text[:a] + new + after


def delete(kind: str, name: str) -> dict:
    """Removes a recipe no automation uses, or a style nothing uses."""
    from . import auto
    check_kind(kind)
    p = path_of(kind, name)
    if p is None:
        raise Invalid(f"No {kind} called {name!r}")
    if kind == "style":
        u = users(p.stem)
        parts = [f"recipe{'s' if len(u['recipes']) > 1 else ''} {', '.join(u['recipes'])}" if u["recipes"] else "",
                 f"short{'s' if len(u['shorts']) > 1 else ''} {', '.join(u['shorts'])}" if u["shorts"] else "",
                 f"automation{'s' if len(u['automations']) > 1 else ''} {', '.join(u['automations'])}" if u["automations"] else ""]
        if any(parts):
            raise Invalid(f"Style {p.stem!r} is used by {' and '.join(x for x in parts if x)}: pick another style there first")
    elif by := auto.users("recipe", p.stem):
        raise Invalid(f"Recipe {p.stem!r} is used by the automation{'s' if len(by) > 1 else ''} {', '.join(by)}: pick another recipe there first")
    delete_file(p)
    return {"ok": True, "name": p.stem}
