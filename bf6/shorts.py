"""Recipes (selection templates) and short folders."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import sys
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse

import yaml

from . import deaths as DT
from . import looks as L
from .inventory import load_clips
from .moments import load as load_moments
from .moments import by_multi, goes_on, part, whole, with_streaks
from .recycle import NoBin, recycle
from .util import (CMD, RECIPES, SHORTS, STYLES, WORK, atomic_write_text, delete_file, log, parse_dt, parse_end, parse_since,
                   read_csv, read_ids, read_made, replace_file, text_of, write_csv)

# audio: "" = config default; text: shown at the start of the cut, in place of its title card.
CUT_FIELDS = ["order", "moment_id", "in", "out", "transition", "audio", "text"]
# A cut without its quiet parts is several rows, like one split by hand, so what builds, measures or counts rows
# needs to know no more. This column tells the two apart: it's filled in on each row that goes on from the one above
# it, and only there in a cut list with such a row (one more column would make every built short count as changed).
QUIET, LEFT_OUT = "quiet", "left out"
# A cut's own choice about the voices in its sound (bf6/voices.py): "remove", "keep", or "" as the settings say. Like the one
# above only there when a row has it.
VOICES, REMOVE, KEEP = "voices", "remove", "keep"
CUT_TEXT_MAX = 100                   # review.html's field has the same limit
DEFAULT_STYLE = "vertical-1080p"     # a recipe without a style uses it
# Styles shipped up to v0.6 -> the shipped style that took their place.
RETIRED_STYLES = {"clean": DEFAULT_STYLE, "montage": DEFAULT_STYLE, "shorts": DEFAULT_STYLE,
                  "shorts-plain": DEFAULT_STYLE}


def short_dir(name: str) -> Path:
    return SHORTS / name


# Deleting a short (the home page): its folder goes to the Recycle Bin. Elsewhere than Windows,
# with BF6_RECYCLE=0 (the tests, sandboxes), and when the bin can't take it (recycle.NoBin: a network
# drive, or no room), to shorts/.deleted/<name>-<time>/ instead: no recipe.yaml directly in it, so never
# listed as a short, and its name can't be a short's.
DELETED = SHORTS / ".deleted"


def deletes_to() -> str:
    """Where a deleted short's folder goes, as the home page says it."""
    return "the Recycle Bin" if sys.platform == "win32" and os.environ.get("BF6_RECYCLE") != "0" else "shorts/.deleted"


def trash(folder: Path) -> str:
    """Moves a short's folder away (see DELETED); returns where it went."""
    if deletes_to() == "the Recycle Bin":
        try:
            recycle(folder)
            return "the Recycle Bin"
        except NoBin as e:
            log(f"{folder.name} is kept in shorts/.deleted. {e}")
    stamp = f"{folder.name}-{datetime.now():%Y%m%d-%H%M%S}"
    dest, n = DELETED / stamp, 2
    while dest.exists():
        dest, n = DELETED / f"{stamp}-{n}", n + 1
    DELETED.mkdir(parents=True, exist_ok=True)
    shutil.move(str(folder), str(dest))
    return f"shorts/.deleted/{dest.name}"


def _move(src: Path, dst: Path, wait: float = 2.0):
    """Renames src, trying for a moment: Windows refuses while a file in it is open, such as a
    video the page has only just let go of."""
    end = time.monotonic() + wait
    while True:
        try:
            return os.rename(src, dst)
        except PermissionError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.1)


def rename(old: str, new: str) -> str:
    """Renames a short: its folder and the built video and saved thumbnail in it (named after the short). Times stay,
    so the video is as current as it was. Returns the new name."""
    new = check_name(new)
    src, dst = short_dir(old), short_dir(new)
    if new == old:
        return new
    # Only the case changed: on Windows the new name is the same folder.
    if dst.exists() and not dst.samefile(src):
        raise SystemExit(f"There is already a short called {new!r}")
    vid, to = src / f"{old}.mp4", src / f"{new}.mp4"
    if to.exists() and not (vid.exists() and to.samefile(vid)):
        raise SystemExit(f"The short's folder already has a file called {to.name}")
    try:
        _move(src, dst)
        if (dst / vid.name).exists():
            try:
                _move(dst / vid.name, dst / to.name)
            except OSError:
                _move(dst, src)     # all or nothing
                raise
    except PermissionError:
        raise SystemExit(f"Can't rename {old!r}: a file in its folder is open in another program. "
                         "Close it and try again.")
    pic, to = dst / thumbnail_file(old).name, thumbnail_file(new)
    if pic.exists() and (not to.exists() or to.samefile(pic)):
        try:
            _move(pic, to)
        except OSError:                       # the short has its new name all the same
            log(f"Couldn't rename {pic}")
    for s in sequels().get(old, []):          # they say whose sequel they are
        f = short_dir(s) / "used.txt"
        try:
            atomic_write_text(f, USED_ABOUT.format(new) + text_of(f).partition("\n")[2])
        except OSError:                       # the short has its new name all the same
            log(f"Couldn't note the new name in {f}")
    _rename_draft(old, new)
    return new


class _Loader(yaml.SafeLoader):
    """Keeps dates as the text they are: YAML would make a date of 2026-12-02, which the pages'
    JSON can't hold (util.parse_dt reads the text)."""


_Loader.yaml_implicit_resolvers = {c: [(tag, rx) for tag, rx in rs if tag != "tag:yaml.org,2002:timestamp"]
                                   for c, rs in yaml.SafeLoader.yaml_implicit_resolvers.items()}


def parse_yaml(text: str) -> dict:
    return yaml.load(text, _Loader) or {}


def load_yaml(path: Path) -> dict:
    return parse_yaml(Path(path).read_text(encoding="utf-8"))


def why_unreadable(e: BaseException) -> str:
    """What an error from reading a file says is wrong with it, in one line."""
    if isinstance(e, UnicodeDecodeError):
        return "it isn't saved as UTF-8 text"
    if isinstance(e, KeyError):
        return f"{e.args[0]} is missing"
    mark = getattr(e, "problem_mark", None)       # YAML: its first line only says what it was reading
    if mark is not None and getattr(e, "problem", None):
        at = mark.line + 1
        # A bracket left open is only noticed further down: say from where it was opened.
        start = e.context_mark.line + 1 if e.context_mark and "flow" in (e.context or "") else at
        return (f"line {at}" if start == at else f"lines {start}-{at}") + f": {e.problem}"
    return next((s.strip() for s in str(e).splitlines() if s.strip()), type(e).__name__)


def check_recipe(r: dict) -> dict:
    """r, when moments can be picked with it; a ValueError says which setting makes no sense."""
    if not isinstance(r, dict):
        raise ValueError("not a list of settings")

    def check(d, key, read, what, name=""):
        try:
            read(d.get(key) or 0)
        except (TypeError, ValueError):
            raise ValueError(f"{name or key} must be {what}, not {d[key]!r}") from None
    check(r, "kills_min", int, "a whole number")
    check(r, "streak_min", int, "a whole number")
    check(r, "confidence_min", float, "a number")
    for k in ("recorded", "padding"):
        if not isinstance(r.get(k) or {}, dict):
            raise ValueError(f"{k} must be settings in {{ }}, not {r[k]!r}")
    pad, rec = r.get("padding") or {}, r.get("recorded") or {}
    for k in ("before", "after"):
        check(pad, k, float, "a number", f"padding {k}")
    if not isinstance(r.get("end_before_death") or False, bool):
        raise ValueError(f"end_before_death must be true or false, not {r['end_before_death']!r}")
    if not isinstance(r.get("leave_out_quiet") or False, bool):
        raise ValueError(f"leave_out_quiet must be true or false, not {r['leave_out_quiet']!r}")
    for k, read, what in (("since", parse_since, "a time like 18h, 3d or 2w"), ("from", parse_dt, "a date"),
                          ("to", parse_dt, "a date")):
        if rec.get(k):
            check(rec, k, read, what, f"recorded {k}")
    return r


def find_recipe(template: str) -> Path:
    p = Path(template)
    for c in (p, RECIPES / template, RECIPES / f"{template}.yaml", RECIPES / f"{template}.yml"):
        if c.is_file():
            return c
    names = ", ".join(sorted(x.stem for x in RECIPES.glob("*.y*ml")))
    raise SystemExit(f"No recipe {template!r}. Available: {names}")


def style_path(name: str) -> Path | None:
    """The style file of that name; a retired style that is gone (an update removes the ones
    you didn't edit) stands for its replacement, so shorts made with it still build."""
    for n in (name, RETIRED_STYLES.get(str(name).lower())):
        for c in (STYLES / f"{n}.yaml", STYLES / f"{n}.yml", Path(n)) if n else ():
            if c.is_file():
                return c
    return None


def find_style(name: str) -> dict:
    p = style_path(name)
    if p is None:
        raise SystemExit(f"No style {name!r} in styles/")
    try:
        return _load_style(p)
    except Exception as e:
        raise SystemExit(f"styles/{p.name} can't be read: {why_unreadable(e)}") from None


def _load_style(p: Path) -> dict:
    got = load_yaml(p)
    if not isinstance(got, dict):
        raise ValueError("not a list of settings")
    return got


# Settings that are one value though they're written as a mapping: taken whole, never merged.
FLOW = {"recorded", "margin"}


def merged(base: dict, over: dict) -> dict:
    """base with over's values on top, mapping by mapping (over's own keys come after base's)."""
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k not in FLOW:
            out[k] = merged(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


# A short's own style.yaml: the settings it changes from its style, and nothing else (the
# review page's Style panel writes it, presets.save_for_short). styles/ stays as it is, and what
# the short doesn't change keeps following its style.
def style_file(name: str) -> Path:
    return short_dir(name) / "style.yaml"


# What the phone page switched off of the short's own changes (its music, intro, outro or watermark), so it
# can be switched on again there: a file on the PC can't be picked from a phone (bf6/phone.py).
def switched_off_file(name: str) -> Path:
    return short_dir(name) / "switched-off.json"


TITLES = "titles.json"       # in a short's folder: ideas for its title (bf6/titles.py)


# What is said, as text on the video: made and changed by bf6/speech.py.
def subtitles_file(name: str) -> Path:
    return short_dir(name) / "subtitles.json"


def style_changes(name: str) -> dict:
    f = style_file(name)
    if not f.is_file():
        return {}
    try:
        return _load_style(f)
    except Exception as e:
        raise SystemExit(f"{f} can't be read: {why_unreadable(e)}") from None


def short_style(name: str, recipe: dict) -> dict:
    """The style a short builds with: its recipe's, with the short's own changes on top.
    Without changes exactly the style file's settings, so rendered cuts stay shared."""
    style = find_style(recipe.get("style") or DEFAULT_STYLE)
    changes = style_changes(name)
    return merged(style, changes) if changes else style


def style_of(recipe: dict) -> str:
    """The style a recipe builds with: its own, or what took the place of a retired one."""
    want = str(recipe.get("style") or DEFAULT_STYLE)
    p = style_path(want)
    return p.stem if p else want


_STYLE_LINE = re.compile(r"(?m)^style:[ \t]*[^#\n]*?([ \t]*#[^\n]*)?[ \t]*$")


def set_style(name: str, style: str) -> str:
    """Makes short `name` build with another style: rewrites the style line of its recipe.yaml,
    keeping the rest of the file and its comments. Returns the style's name."""
    found = [s["name"] for s in styles() if s["name"].lower() == str(style).lower()]
    if not found:
        raise SystemExit(f"No style {style!r} in styles/")
    style = found[0]
    f = short_dir(name) / "recipe.yaml"
    text = f.read_text(encoding="utf-8")
    new, n = _STYLE_LINE.subn(lambda m: f"style: {style}" + (m.group(1) or ""), text, count=1)
    if not n:
        new = text + ("" if text.endswith("\n") or not text else "\n") + f"style: {style}\n"
    if parse_yaml(new).get("style") != style:    # a style written some other way
        recipe = parse_yaml(text)
        recipe["style"] = style
        new = yaml.safe_dump(recipe, sort_keys=False, allow_unicode=True)
    if new != text:
        atomic_write_text(f, new)
    return style


_WEAPONS = re.compile(r"(?m)^weapons:(?P<value>[^#\n]*)(?P<note>#[^\n]*)?(?P<items>(?:\n[ \t]*-[ \t][^\n]*)*)$")


def recipe_weapons(recipe: dict) -> list[str]:
    """The weapons a recipe picks; none when it takes any."""
    ws = recipe.get("weapons") or "any"
    return [] if ws == "any" else [str(w) for w in (ws if isinstance(ws, list) else [ws])]


def with_weapons(text: str, weapons: list[str]) -> str:
    """A recipe's text with other weapons, the rest and its comments kept."""
    want = {**parse_yaml(text), "weapons": weapons}
    flow = yaml.safe_dump(weapons, default_flow_style=True, allow_unicode=True, width=float("inf")).strip()

    def write(m):
        if m["items"]:
            return ("weapons:" + (f"  {m['note']}" if m["note"] else "") + "\n"
                    + yaml.safe_dump(weapons, default_flow_style=False, allow_unicode=True, width=float("inf")).rstrip())
        return f"weapons: {flow}" + (f"  {m['note']}" if m["note"] else "")
    new = _WEAPONS.sub(write, text, count=1)
    try:
        if parse_yaml(new) == want:
            return new
    except yaml.YAMLError:
        pass
    return yaml.safe_dump(want, sort_keys=False, allow_unicode=True)      # a list written some other way


def about(path: Path) -> str:
    """The first comment line of a recipe or style file: what it is for."""
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("#"):
            return line.lstrip("# ").strip()
        if line.strip():
            break
    return ""


def _read_all(folder: Path, read) -> tuple[list[dict], list[dict]]:
    """What `read` makes of each yaml file, by name; and the files it can't, for example one being
    edited by hand: [{name, file, why}]."""
    good, bad = [], []
    for p in sorted(folder.glob("*.y*ml"), key=lambda p: p.stem.lower()):
        try:
            good.append(read(p))
        except Exception as e:
            bad.append({"name": p.stem, "file": p.name, "why": why_unreadable(e)})
    return good, bad


def _recipe(p: Path) -> dict:
    r = check_recipe(load_yaml(p))
    return {"name": p.stem, "about": about(p), "style": r.get("style") or DEFAULT_STYLE,
            "kills_min": int(r.get("kills_min") or 1), "streak_min": int(r.get("streak_min") or 0),
            "weapons": recipe_weapons(r) or "any", "recorded": r.get("recorded") or {}}


def _style(p: Path) -> dict:
    _load_style(p)
    return {"name": p.stem, "about": about(p)}


def read_recipes() -> tuple[list[dict], list[dict]]:
    """(recipes, the files that can't be read: see _read_all)."""
    return _read_all(RECIPES, _recipe)


def read_styles() -> tuple[list[dict], list[dict]]:
    """(styles, the files that can't be read: see _read_all)."""
    return _read_all(STYLES, _style)


def recipes() -> list[dict]:
    return read_recipes()[0]


def styles() -> list[dict]:
    return read_styles()[0]


_NAME = re.compile(r"\w[\w .-]{0,79}")
# Windows' names for devices: never a file or folder there, whatever comes after a dot.
_DEVICE = re.compile(r"(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]) *(\..*)?", re.IGNORECASE)


def check_name(name: str) -> str:
    """A short's name is its folder name: letters, digits, spaces, '.', '-' and '_', and not one
    that Windows keeps for itself (refused everywhere: the folder may move to a Windows PC)."""
    name = (name or "").strip()
    if not _NAME.fullmatch(name) or name.endswith("."):
        raise SystemExit(f"{name!r} can't be a short's name: use letters, digits, spaces, '-', '_' and '.'")
    if _DEVICE.fullmatch(name):
        raise SystemExit(f"{name!r} can't be a short's name: Windows keeps it for itself. Add a word to it")
    return name


def weapons_arg(weapons) -> str | list[str] | None:
    """A weapon override for a new short: None (the recipe's), "any", or a list of weapon names
    (stripped, without duplicates; an empty list is refused)."""
    if weapons is None:
        return None
    if isinstance(weapons, str):
        weapons = [weapons]
    if any(str(w).strip().lower() == "any" for w in weapons):
        return "any"
    out, seen = [], set()
    for w in weapons:
        w = str(w).strip()
        if w and w.lower() not in seen:
            seen.add(w.lower())
            out.append(w)
    if not out:
        raise SystemExit("Pick at least one weapon")
    return out


def _given(read, text, like: str):
    """What someone typed as a time, read; SystemExit when it isn't one."""
    try:
        return read(text)
    except (ValueError, OverflowError):
        raise SystemExit(f"{str(text)!r} isn't {like}") from None


def make_recipe(template: str, since=None, from_date=None, to_date=None, style=None,
                weapons=None, picks: dict | None = None) -> tuple[Path, str, dict]:
    """The recipe a new short gets: (source recipe, text to write, parsed recipe). `weapons`
    replaces the recipe's: "any" or a list of weapon names. picks: other settings in place of the
    recipe's, checked (presets.with_picks)."""
    weapons = weapons_arg(weapons)
    src = find_recipe(template)
    try:
        text = src.read_text(encoding="utf-8")
        recipe = check_recipe(parse_yaml(text))
    except Exception as e:
        raise SystemExit(f"The recipe {src.name} can't be read: {why_unreadable(e)}") from None
    changed = any(recipe.get(k) != v for k, v in (picks or {}).items())
    recipe.update(picks or {})
    rec = dict(recipe.get("recorded") or {})
    note = ""
    if since:
        # Freeze "since" to a fixed start so the short's candidates don't drift over time.
        start = _given(lambda s: datetime.now() - parse_since(s), since, "a length of time, such as 18h, 3d or 2w")
        rec = {"from": start.replace(microsecond=0).isoformat()}
        note = f"  # --since {since} at creation"
    if from_date:
        rec["from"] = _given(parse_dt, from_date, "a date, such as 2026-12-01").isoformat()
    if to_date:
        rec["to"] = _given(parse_end, to_date, "a date, such as 2026-12-01").isoformat()
    if from_date or to_date:
        lo, hi = resolve_recorded(rec)
        if lo and hi and lo > hi:
            fmt = "%Y-%m-%d" if lo.date() != hi.date() else "%Y-%m-%d %H:%M"
            whose = lambda given: "" if given else " in the recipe"  # noqa: E731
            raise SystemExit(f"No moment can match: \"from\" ({lo.strftime(fmt)}{whose(from_date)}) "
                             f"is after \"to\" ({hi.strftime(fmt)}{whose(to_date)})")
    if style:
        find_style(style)                       # fail early on a typo
        recipe["style"] = style
    if weapons is not None:
        recipe["weapons"] = weapons
    if rec != (recipe.get("recorded") or {}) or style or weapons is not None or changed:
        recipe["recorded"] = rec
        body = yaml.safe_dump(recipe, sort_keys=False, allow_unicode=True)
        text = f"# Copied from {src.name} on {datetime.now():%Y-%m-%d %H:%M}{note}\n" + body
    return src, text, recipe


def new_short(name: str, template: str, since=None, from_date=None, to_date=None, style=None,
              hint: bool = True, weapons=None, picks: dict | None = None) -> int:
    """Creates shorts/<name>/ from a recipe. Returns how many moments it matches."""
    name = check_name(name)
    d = short_dir(name)
    if d.exists() and any(d.iterdir()):
        raise SystemExit(f"Short {name!r} already exists at {d}")
    src, text, recipe = make_recipe(template, since, from_date, to_date, style, weapons, picks)
    drop_draft(name)              # of a short whose folder was deleted by hand
    d.mkdir(parents=True, exist_ok=True)
    atomic_write_text(d / "recipe.yaml", text)
    write_csv(d / "cutlist.csv", [], CUT_FIELDS)
    atomic_write_text(d / "skipped.txt", "")
    n = len(select(recipe))
    log(f"Created {d} from {src.name}: {n} matching moment(s).")
    if hint:
        log(f"Next: {CMD} review {name}")
    return n


USED_ABOUT = "# Moments used before this sequel of {}: never candidates here\n"      # the first line of used.txt


def sequels() -> dict[str, list[str]]:
    """The sequels there are, by the short each was started from."""
    out = {}
    for f in SHORTS.glob("*/used.txt"):
        try:
            m = re.fullmatch(USED_ABOUT.strip().format("(.+)"), text_of(f).partition("\n")[0].strip())
        except (OSError, ValueError):
            continue
        if m and (f.parent / "recipe.yaml").is_file():
            out.setdefault(m[1], []).append(f.parent.name)
    return {k: sorted(v, key=lambda n: (len(n), n.lower())) for k, v in out.items()}


def sequel_name(name: str, numbered: bool) -> str:
    """The first free name for a sequel: "x 2", "x 3"... numbered: `name` is a sequel itself,
    so "x 2" goes on with "x 3" (another short's own number, "top 10", is part of its name)."""
    base, n = name, 2
    m = re.fullmatch(r"(.*\S) (\d+)", name) if numbered else None
    if m:
        base, n = m[1], int(m[2]) + 1
    while True:
        new = f"{base[:80 - len(f' {n}')].rstrip()} {n}"
        if not short_dir(new).exists():
            return new
        n += 1


def sequel(name: str, keep_look: bool = False) -> tuple[str, int]:
    """A new short from the moments short `name` left over: its recipe (time range, weapons and
    base style as they are now, not its own style.yaml), without the moments in its cut list or in those it is itself a sequel
    of (used.txt). What was skipped stays skipped, and can be restored there. keep_look: with its own style.yaml
    after all (the phone page, where that is the only place a look can be). Returns the new short's name and how
    many candidates it has."""
    s, moments = load_short(name), load_moments()
    by_id = with_streaks(moments)
    n = len(remaining(s, moments, by_id))
    if not n:
        raise SystemExit(f"No moments left for a sequel: {name!r} used or skipped all that match its recipe")
    used = set(s["used"]) | {i for i in taken_ids(s["cutlist"], by_id) if "moments" not in by_id.get(i, {})}
    new = sequel_name(name, numbered=bool(s["used"]))
    d = short_dir(new)
    drop_draft(new)
    d.mkdir(parents=True)
    write_csv(d / "cutlist.csv", [], CUT_FIELDS)
    save_skipped(new, s["skipped"])
    atomic_write_text(d / "used.txt", USED_ABOUT.format(name) + "".join(f"{i}\n" for i in sorted(used)))
    for f, to in ((style_file(name), style_file(new)), (switched_off_file(name), switched_off_file(new))) if keep_look else ():
        if f.is_file():
            atomic_write_text(to, f.read_text(encoding="utf-8"))
    atomic_write_text(d / "recipe.yaml", (s["dir"] / "recipe.yaml").read_text(encoding="utf-8"))
    log(f"Created {d}, a sequel of {name}: {n} moment(s) left.")
    return new, n


def resolve_recorded(rec: dict) -> tuple[datetime | None, datetime | None]:
    rec = rec or {}
    lo = hi = None
    if rec.get("since"):
        lo = datetime.now() - parse_since(rec["since"])
    if rec.get("from"):
        lo = parse_dt(rec["from"])
    if rec.get("to"):
        hi = parse_end(rec["to"])
    return lo, hi


def matches(recipe: dict, m: dict, recorded: tuple | None = None) -> bool:
    """recorded: the recipe's dates, already read (resolve_recorded)."""
    lo, hi = recorded or resolve_recorded(recipe.get("recorded"))
    if lo or hi:
        try:
            t = datetime.fromisoformat(m["recorded_at"])
        except ValueError:
            return False
        if (lo and t < lo) or (hi and t > hi):
            return False
    if int(m["kills"]) < int(recipe.get("kills_min") or 1):
        return False
    # Kills in the same life as the moment. Unknown (a clip not searched for deaths) fails.
    if int(recipe.get("streak_min") or 0) > 1 and int(m.get("streak") or 0) < int(recipe["streak_min"]):
        return False
    if float(m["min_confidence"] or 0) < float(recipe.get("confidence_min") or 0):
        return False
    want = {w.lower() for w in recipe_weapons(recipe)}
    if want:
        if not want & {w.strip().lower() for w in m["weapons"].split(";")}:
            return False
    return True


def _when(m: dict) -> tuple:
    return m["recorded_at"], float(m["start"])


# A recipe's `order`, and the review page's Sort menu: key -> (label, sort key, reversed).
# Ties go oldest first.
ORDERS = {
    "chronological": ("Oldest first", _when, False),
    "newest": ("Newest first", _when, True),
    "kills_desc": ("Most kills", lambda m: (-int(m["kills"]), *_when(m)), False),
    "kills_asc": ("Fewest kills", lambda m: (int(m["kills"]), *_when(m)), False),
    "confidence": ("Least confident first", lambda m: (float(m["min_confidence"] or 0), *_when(m)), False),
    "weapon": ("Weapon A-Z", lambda m: (m["weapons"].lower(), *_when(m)), False),
    "streak_desc": ("Longest streaks", None, False),     # key: _streak_key, from all the moments
}


def _streak_key(moments: list[dict]):
    """Longest kill streaks first, each streak's moments together and in order; streaks of
    the same length oldest first."""
    began: dict[str, str] = {}
    for m in moments:
        k = m.get("streak_id") or m["id"]
        began[k] = min(began.get(k, m["recorded_at"]), m["recorded_at"])
    return lambda m: (-int(m.get("streak") or 0), began[m.get("streak_id") or m["id"]],
                      m.get("streak_id") or m["id"], float(m["start"]))


def order_of(recipe: dict) -> str:
    """The recipe's order, or chronological when it names none (or one this version doesn't know)."""
    o = str(recipe.get("order") or "")
    return o if o in ORDERS else "chronological"


def select(recipe: dict, moments: list[dict] | None = None, order: str | None = None, clips: dict | None = None) -> list[dict]:
    """The moments that match the recipe, in `order` (default: the recipe's). moments, clips: read when not given."""
    moments = load_moments() if moments is None else moments
    clips = load_clips() if clips is None else clips
    recorded = resolve_recorded(recipe.get("recorded")) if moments else None         # once: thousands of moments
    there = [m for m in moments if not clips.get(m["clip"], {}).get("missing")]
    # The parts of a multi-kill in several recordings match and sort as one, but each has a streak of its own.
    one = {m["id"]: whole(parts) for parts in by_multi(there) if len(parts) > 1 for m in parts}
    as_one = lambda m: {**one[m["id"]], "streak": m.get("streak"), "streak_id": m.get("streak_id")} if m["id"] in one else m  # noqa: E731
    out = [m for m in there if matches(recipe, as_one(m), recorded)]
    _, key, rev = ORDERS[order if order in ORDERS else order_of(recipe)]
    if key:
        out.sort(key=part)         # stays so where the next leaves them equal
        out.sort(key=lambda m: key(as_one(m)), reverse=rev)
    else:
        out.sort(key=_streak_key(out), reverse=rev)
    return out


# end_before_death: the cut ends this long before my death (found in 3 samples a second, so its time
# can be 0.17 s off), and never sooner than KILL_SHOWN after the last kill.
BEFORE_DEATH = 0.2
KILL_SHOWN = 0.5


def default_in_out(recipe: dict, m: dict, clips: dict | None = None,
                   deaths: dict[str, list[float]] | None = None) -> tuple[float, float]:
    """The In and Out a moment gets when it's accepted. clips, deaths (deaths.by_clip()): read when
    not given."""
    pad = recipe.get("padding") or {}
    before, after = (float(usual if pad.get(k) in (None, "") else pad[k]) for k, usual in (("before", 3), ("after", 2)))
    ts = [float(t) for t in m["kill_times"].split(";")]
    clips = load_clips() if clips is None else clips
    dur = float(clips.get(m["clip"], {}).get("duration") or 0) or None
    a = max(0.0, ts[0] - before)
    b = ts[-1] + after
    if dur:
        b = min(dur, b)
    if recipe.get("end_before_death") is True:
        died = [t for t in (DT.by_clip() if deaths is None else deaths).get(m["clip"], []) if ts[-1] < t]
        if died:
            b = min(b, max(min(died) - BEFORE_DEATH, ts[-1] + KILL_SHOWN))
    return round(a, 2), round(b, 2)


# What is quiet in a cut: more than QUIET_AFTER after a kill and more than QUIET_BEFORE before the next one in it. Left
# in where leaving it out saves less than QUIET_MIN. (web/quiet.js has the same, for the cut editor.)
QUIET_AFTER, QUIET_BEFORE, QUIET_MIN = 1.0, 1.5, 0.5


def without_quiet(a: float, b: float, kill_times: list[float]) -> list[tuple[float, float]]:
    """What stays of a cut from a to b without its quiet parts, as (in, out); one when it has none. What is
    before its first kill and after its last is the padding, or what it was trimmed to: that stays."""
    kills, out, start = sorted(t for t in kill_times if a <= t <= b), [], a
    for t, then in zip(kills, kills[1:]):
        x, y = round(t + QUIET_AFTER, 2), round(then - QUIET_BEFORE, 2)
        if y - x > QUIET_MIN - 0.001:
            out.append((start, x))
            start = y
    return [*out, (start, b)]


def default_parts(recipe: dict, a: float, b: float, kill_times: list[float]) -> list[tuple[float, float]]:
    """What a cut from a to b that is accepted now shows: all of it, or without its quiet parts."""
    return without_quiet(a, b, kill_times) if recipe.get("leave_out_quiet") is True else [(a, b)]


def ends_of(recipe: dict, moments: list[dict], clips: dict | None = None,
            deaths: dict[str, list[float]] | None = None) -> dict[str, tuple[float, float]]:
    """default_in_out of moments that are accepted together, by id. A multi-kill that goes on in the next recording is
    cut where the one ends and the other begins, so that it plays on, unless the recipe leaves out what is quiet there."""
    clips = load_clips() if clips is None else clips
    out = {m["id"]: default_in_out(recipe, m, clips, deaths) for m in moments}
    for m, then in zip(moments, moments[1:]):
        end = float(clips.get(m["clip"], {}).get("duration") or 0)
        if not end or not goes_on(m, then):
            continue
        last, first, start = float(m["kill_times"].split(";")[-1]), float(then["kill_times"].split(";")[0]), 0.0
        if recipe.get("leave_out_quiet") is True and end - last + first > QUIET_AFTER + QUIET_BEFORE + QUIET_MIN - 0.001:
            end, start = min(end, last + QUIET_AFTER), max(0.0, first - QUIET_BEFORE)
        out[m["id"]] = (out[m["id"]][0], round(end, 2))
        out[then["id"]] = (round(start, 2), out[then["id"]][1])
    return out


def new_cut(recipe: dict, m: dict, in_out: tuple[float, float], prev: dict | None, by_id: dict) -> dict:
    """The card (see `cards`) of a moment that is accepted, after the card prev."""
    a, b = in_out
    item = join_overlap(prev, {"moment_id": m["id"], "in": a, "out": b, "transition": "", "audio": "", "text": ""}, by_id)
    parts = default_parts(recipe, float(item["in"]), float(item["out"]), [float(t) for t in m["kill_times"].split(";")])
    return {**item, "parts": parts} if len(parts) > 1 else item


def _goes_on(before: dict, r: dict) -> bool:
    """Is a row the next part of a cut without its quiet parts? Not when it was given something of its own in the file."""
    return bool((r.get(QUIET) or "").strip()) and r["moment_id"] == before["moment_id"] and float(r["in"]) >= float(before["out"]) \
        and r.get("transition") == "cut" and not r.get("text") and all((r.get(k) or "") == (before.get(k) or "") for k in ("audio", VOICES))


def cards(rows: list[dict]) -> list[dict]:
    """A cut list as the pages show it. The rows of a cut without its quiet parts are one card, from the first one's In to
    the last one's Out, with "parts": the (in, out) of each. Every other row is a card as it is, also the parts of a cut
    split by hand. save_cutlist takes cards."""
    out: list[dict] = []
    for r in rows:
        if out and _goes_on(out[-1], r):
            c = out[-1]
            c["parts"] = [*c.get("parts", [(c["in"], c["out"])]), (r["in"], r["out"])]
            c["out"] = r["out"]
        else:
            out.append({k: v for k, v in r.items() if k != QUIET})
    return out


def rows_of(cards: list[dict]) -> list[dict]:
    """The rows of cutlist.csv that cards are."""
    out = []
    for c in cards:
        (a, b), *rest = c.get("parts") or [(c["in"], c["out"])]
        out.append({**{k: v for k, v in c.items() if k != "parts"}, "in": a, "out": b})
        out += [{"moment_id": c["moment_id"], "in": a, "out": b, "transition": "cut", "audio": c.get("audio") or "", "text": "",
                 VOICES: c.get(VOICES) or "", QUIET: LEFT_OUT} for a, b in rest]
    return out


def numbered(rows: list[dict]) -> list[tuple[int, dict]]:
    """The rows, each with the number of its card on the review page (from 1)."""
    sizes = [len(c.get("parts") or [1]) for c in cards(rows)]
    return list(zip((n for n, size in enumerate(sizes, 1) for _ in range(size)), rows))


def taken_ids(cutlist: list[dict], by_id: dict) -> set[str]:
    """Moment ids a cut list holds, counting the moments of a whole streak taken as one cut."""
    out = set()
    for r in cutlist:
        out.add(r["moment_id"])
        out.update((by_id.get(r["moment_id"]) or {}).get("moments", []))
    return out


def used_elsewhere(name: str, by_id: dict) -> dict[str, list[str]]:
    """Which other shorts have a moment in their cut list: moment id -> their names. Only the
    cut lists are read: it's asked for every time the review page loads."""
    out: dict[str, list[str]] = {}
    me = short_dir(name)
    for d in sorted(SHORTS.iterdir(), key=lambda d: d.name.lower()) if SHORTS.exists() else []:
        if not (d / "recipe.yaml").is_file() or (me.exists() and d.samefile(me)):
            continue
        try:
            ids = taken_ids(read_csv(d / "cutlist.csv", "moment_id"), by_id)
        except Exception:       # one that can't be read (edited by hand) is no reason to fail here
            continue
        for i in ids:
            out.setdefault(i, []).append(d.name)
    return out


def remaining(short: dict, moments: list[dict], by_id: dict, order: str | None = None) -> list[dict]:
    """A short's candidates: what its recipe matches, neither in its cut list, skipped nor used
    before (a sequel). by_id: with_streaks(moments)."""
    gone = taken_ids(short["cutlist"], by_id) | set(short["skipped"]) | set(short["used"])
    return [m for m in select(short["recipe"], moments, order) if m["id"] not in gone]


def join_overlap(prev: dict | None, item: dict, by_id: dict) -> dict:
    """A new cut that starts inside the cut before it (same clip, later on) starts where that
    one ends instead, without a transition, so no second is shown twice and the two play as
    one. Moments are more than moment_gap apart, so this only happens with padding beyond it
    (recipe padding, or a cut trimmed longer). The next part of a multi-kill, in the next
    recording, has no transition either."""
    if not prev:
        return item
    pm, m = by_id.get(prev["moment_id"]), by_id.get(item["moment_id"])
    if goes_on(pm, m):
        return {**item, "transition": "cut"}
    if not pm or not m or pm["clip"] != m["clip"]:
        return item
    a, b, pa, pb = float(item["in"]), float(item["out"]), float(prev["in"]), float(prev["out"])
    if pa < a <= pb < b:
        item = {**item, "in": pb, "transition": "cut"}
    return item


# ---------------------------------------------------------------- short files
def load_short(name: str) -> dict:
    d = short_dir(name)
    if not (d / "recipe.yaml").exists():
        raise SystemExit(f"No short {name!r}. Create it with: {CMD} new {name} --from <recipe>")

    try:
        recipe = check_recipe(load_yaml(d / "recipe.yaml"))
        cut = check_cuts(read_csv(d / "cutlist.csv", "moment_id"))
    except Exception as e:
        file, why = _unreadable_file(d, e)
        raise SystemExit(f"{file or 'The short'} can't be read: {why}") from None
    cut.sort(key=lambda r: int(r.get("order") or 0))
    return {"dir": d, "recipe": recipe, "cutlist": cut,
            "skipped": read_ids(d / "skipped.txt"), "used": read_ids(d / "used.txt")}


def voices_choice(row: dict) -> str:
    """A cut's own REMOVE or KEEP, "" when it has none (or something else was typed in the file)."""
    value = str(row.get(VOICES) or "").strip().lower()
    return value if value in (REMOVE, KEEP) else ""


def save_cutlist(name: str, items: list[dict]):
    """items: rows, or cards."""
    rows = [{"order": i + 1, "moment_id": it["moment_id"], "in": f"{float(it['in']):.2f}",
             "out": f"{float(it['out']):.2f}", "transition": it.get("transition") or "",
             "audio": it.get("audio") or "",
             "text": " ".join(str(it.get("text") or "").split())[:CUT_TEXT_MAX],
             VOICES: voices_choice(it), QUIET: it.get(QUIET) or ""}
            for i, it in enumerate(rows_of(items))]
    more = [k for k in (VOICES, QUIET) if any(r[k] for r in rows)]
    write_csv(short_dir(name) / "cutlist.csv", [{k: r[k] for k in (*CUT_FIELDS, *more)} for r in rows], [*CUT_FIELDS, *more])


def save_skipped(name: str, ids: list[str]):
    atomic_write_text(short_dir(name) / "skipped.txt", "".join(f"{i}\n" for i in ids))


def video(name: str) -> Path:
    """Where `build` writes the short."""
    return short_dir(name) / f"{name}.mp4"


def thumbnail_file(name: str) -> Path:
    """The thumbnail saved on the review page (upload.save_thumbnail_file)."""
    return short_dir(name) / f"{name}-thumbnail.jpg"


# A quick draft (build.draft_short): a small video to check a short with. It and what it was made from are in work/drafts,
# never in the short's folder: nothing that looks there for the built video, or for what you changed, sees a draft.
DRAFTS = WORK / "drafts"


def draft_video(name: str) -> Path:
    return DRAFTS / f"{name}.mp4"


def draft_file(name: str) -> Path:
    """{"video", "made_from" (as in timeline.json), "width", "height"} of the draft."""
    return DRAFTS / f"{name}.json"


def _rename_draft(old: str, new: str):
    try:
        for was, to in ((draft_video(old), draft_video(new)), (draft_file(old), draft_file(new))):
            if was.is_file():
                replace_file(was, to)
            else:                             # no other short's draft under the new name
                to.unlink(missing_ok=True)
    except OSError as e:                      # it's soon made again
        log(f"The draft of {old} couldn't be renamed: {e}")
        drop_draft(old)
        drop_draft(new)


def drop_draft(name: str):
    """Deletes a short's draft, if there is one. Its cuts go with a clean-up (disk.py)."""
    for f in (draft_file(name), draft_video(name)):         # without the first there is no draft
        try:
            f.unlink(missing_ok=True)
        except OSError:                       # (Windows: open) a clean-up deletes it
            pass


# posted.json in a short's folder: when it was posted, and its link ("" for none). It says nothing
# about the video, so marking a short doesn't make its build out of date.
def posted_file(name: str) -> Path:
    return short_dir(name) / "posted.json"


def _link(link) -> str:
    """A video's web address ("" for none); https:// is added when it was left out."""
    link = str(link or "").strip()
    if not link:
        return ""
    if not re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", link):
        link = "https://" + link
    try:
        u = urlparse(link)
        ok = u.scheme in ("http", "https") and "." in (u.hostname or "") and not re.search(r"\s", link)
    except ValueError:
        ok = False
    if not ok:
        raise SystemExit(f"{link!r} isn't a web address")
    return link


def posted(name: str) -> dict | None:
    """{"date", "link"} of a short marked as posted, else None. What can't be read in a file
    edited by hand is "": the short still counts as posted."""
    f = posted_file(name)
    if not f.is_file():
        return None
    out = {"date": "", "link": ""}
    for key, read in (("date", lambda v: date.fromisoformat(v).isoformat()), ("link", _link)):
        try:
            out[key] = read(json.loads(f.read_text(encoding="utf-8"))[key])
        except (Exception, SystemExit):
            pass
    return out


def set_posted(name: str, day: str = "", link: str = "") -> dict:
    """Marks a short as posted (or changes when and where); day: YYYY-MM-DD, default today."""
    day = str(day or "").strip()
    try:
        day = (date.fromisoformat(day) if day else date.today()).isoformat()
    except ValueError:
        raise SystemExit(f"{day!r} isn't a date (YYYY-MM-DD)") from None
    got = {"date": day, "link": _link(link)}
    atomic_write_text(posted_file(name), json.dumps(got, indent=2, ensure_ascii=False) + "\n")
    return got


def not_posted(name: str):
    """Takes the mark back."""
    delete_file(posted_file(name))


def _inputs(name: str) -> list[Path]:
    """The short's own files a build is made from: its cut list, recipe and style changes."""
    d = short_dir(name)
    return [p for p in (d / "cutlist.csv", d / "recipe.yaml", style_file(name)) if p.is_file()]


def fingerprint(name: str) -> dict:
    """What those files hold now, {file: hash}, and "style": a hash of the settings the short builds
    with (None: they can't be read). A build keeps the one it was made from."""
    from .presets import build_settings
    said = {}
    try:
        settings = short_style(name, load_yaml(short_dir(name) / "recipe.yaml"))
        style = build_settings(settings)
        if L.subtitles(settings)["enabled"]:        # else it builds the same with other ones
            lines = {cid: [[x["voice"], x["start"], x["end"], x["text"]] for x in c.get("lines") or []]
                     for cid, c in (read_made(subtitles_file(name), {}) or {}).get("clips", {}).items()}
            if any(lines.values()):
                said = {subtitles_file(name).name: hashlib.sha1(json.dumps(lines, sort_keys=True).encode()).hexdigest()}
    except (Exception, SystemExit):
        style = None
    return {**{p.name: hashlib.sha1(p.read_bytes()).hexdigest() for p in _inputs(name)}, **said,
            "style": style and hashlib.sha1(style.encode()).hexdigest()}


def built_timeline(name: str) -> dict | None:
    """The built video's timeline.json (build.write_timeline), if it belongs to the video there now."""
    v = video(name)
    tl = read_made(short_dir(name) / "timeline.json") if v.is_file() else None
    if not tl:
        return None
    st = v.stat()
    return tl if (tl.get("video") or {}) == {"size": st.st_size, "mtime": st.st_mtime} else None


def _changed_since(was: dict, name: str) -> bool:
    """Is the short another than the one with this fingerprint?"""
    was, now = dict(was), fingerprint(name)
    if "style" not in was:             # built before the style's settings were kept: no telling
        del now["style"]
    else:                              # all a build takes from the recipe is its style, not what it picks
        for d in (was, now):
            d.pop("recipe.yaml", None)
    return was != now


def draft(name: str) -> dict | None:
    """The short's quick draft: {"file", "size", "made" (time), "mtime", "width", "height", "stale": the cut list or style
    changed since}; None when there is none."""
    v, facts = draft_video(name), read_made(draft_file(name)) or {}
    if not v.is_file():
        return None
    st = v.stat()
    if facts.get("video") != {"size": st.st_size, "mtime": st.st_mtime} or not facts.get("made_from"):
        return None
    return {"file": str(v), "size": st.st_size, "made": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            "mtime": st.st_mtime, "width": facts.get("width"), "height": facts.get("height"),
            "stale": _changed_since(facts["made_from"], name)}


def built(name: str) -> dict | None:
    """The built video: {"file", "size", "built" (time), "stale": the cut list, recipe,
    style or the short's own changes to it aren't what it was made from}; None before the first build."""
    v = video(name)
    if not v.is_file():
        return None
    st = v.stat()
    was = (built_timeline(name) or {}).get("made_from")
    if was is not None:      # what the build read: a change made while it ran isn't in the video
        stale = _changed_since(was, name)
    else:                    # built by a version up to v0.11
        stale = max((p.stat().st_mtime for p in _inputs(name)), default=0) > st.st_mtime
    return {"file": str(v), "size": st.st_size, "built": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            "mtime": st.st_mtime, "stale": stale}


def transition_length(style: dict) -> float:
    """Seconds of a transition that doesn't say: the style's (0 is a length too), or 0.5."""
    d = (style.get("transition") or {}).get("duration")
    return 0.5 if d in (None, "") else float(d)


def parse_transition(spec: str, style: dict) -> tuple[str, float]:
    """A cut's transition ("" for the style's) as (type, seconds)."""
    st = style.get("transition") or {}
    default_type = st.get("type") or "cut"
    default_dur = transition_length(style)
    spec = (spec or "").strip()
    if not spec:
        return (default_type, 0.0 if default_type == "cut" else default_dur)
    if spec == "cut":
        return ("cut", 0.0)
    typ, _, dur = spec.partition(":")
    return (typ, float(dur) if dur else default_dur)


def timeline(durs: list[float], trans: list[tuple[str, float]]) -> list[float]:
    """Where each joined file starts in the result (seconds), as build.join_batch overlaps them:
    a transition starts the next file before the one before ends."""
    starts, acc = [0.0], float(durs[0]) if durs else 0.0
    for i, (typ, d) in enumerate(trans, start=1):
        if typ == "cut" or d <= 0:
            starts.append(acc)
            acc += durs[i]
        else:
            d = min(d, acc - 0.05, durs[i] - 0.05)
            starts.append(acc - d)
            acc += durs[i] - d
    return [round(t, 3) for t in starts]


def length(cutlist: list[dict], style: dict, by_id: dict) -> float:
    """How long the short will be, as the review page says it (renderTotal): its cuts minus what
    the transitions overlap; without intro and outro, and cuts of moments that are gone."""
    cuts = [r for r in cutlist if r["moment_id"] in by_id]
    if not cuts:
        return 0.0
    durs = [max(0.0, float(r["out"]) - float(r["in"])) for r in cuts]
    return timeline(durs, [parse_transition(r.get("transition"), style) for r in cuts[1:]])[-1] + durs[-1]


def _card(d: Path, moments: list[dict], by_id: dict) -> dict:
    """What the home page shows of a short."""
    s = load_short(d.name)
    cut_ids = [c["moment_id"] for c in cards(s["cutlist"])]
    first = next((by_id[i] for i in cut_ids if i in by_id), None)
    problem = ""
    try:
        style = short_style(d.name, s["recipe"])
    except (Exception, SystemExit) as e:      # it can't build until that's put right
        style, problem = {}, why_unreadable(e)
    try:
        secs = length(s["cutlist"], style, by_id)
    except (AttributeError, ValueError):      # a transition that makes no sense: counted as plain cuts
        secs = length([{**r, "transition": "cut"} for r in s["cutlist"]], {}, by_id)
    return {"name": d.name, "recipe": s["recipe"], "cuts": len(cut_ids),
            "candidates": len(remaining(s, moments, by_id)),
            "length": round(secs, 1), "missing": sum(1 for i in cut_ids if i not in by_id),
            "thumb": f"/media/{first['thumbnail']}" if first and first.get("thumbnail") else None,
            "style_problem": problem, "built": built(d.name), "posted": posted(d.name),
            "changed": (d / "recipe.yaml").stat().st_mtime}


def check_cuts(rows: list[dict]) -> list[dict]:
    """The rows of a cutlist.csv, when they can be used; a ValueError says which cut makes no sense."""
    for i, r in enumerate(rows, start=1):
        for k, read in (("moment_id", str), ("order", lambda v: int(v or 0)), ("in", float), ("out", float)):
            try:
                read(r.get(k) if k == "order" else r[k])
            except (TypeError, ValueError):
                raise ValueError(f"cut {i}: {k} must be a number, not {r[k]!r}") from None
    return rows


def _unreadable_file(d: Path, e: BaseException) -> tuple[str, str]:
    """Which file of a short _card couldn't read, and why."""
    try:
        check_recipe(load_yaml(d / "recipe.yaml"))
    except Exception as err:
        return "recipe.yaml", why_unreadable(err)
    try:
        check_cuts(read_csv(d / "cutlist.csv", "moment_id"))
    except Exception as err:
        return "cutlist.csv", why_unreadable(err)
    return "", why_unreadable(e)


def read_shorts(moments: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
    """Every short folder, newest first: name, recipe, cut list size, candidates left, built video.
    And those that can't be read, by name: [{name, file, why}]."""
    moments = load_moments() if moments is None else moments
    by_id = with_streaks(moments)
    good, bad = [], []
    for d in sorted(SHORTS.iterdir(), key=lambda d: d.name.lower()) if SHORTS.exists() else []:
        if not (d / "recipe.yaml").is_file():
            continue
        try:
            good.append(_card(d, moments, by_id))
        except (Exception, SystemExit) as e:
            file, why = _unreadable_file(d, e)
            bad.append({"name": d.name, "file": file, "why": why})
    good.sort(key=lambda s: -max(s["changed"], (s["built"] or {}).get("mtime", 0)))
    return good, bad


def list_shorts(moments: list[dict] | None = None) -> list[dict]:
    """The shorts that can be read (see read_shorts)."""
    return read_shorts(moments)[0]
