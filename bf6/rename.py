"""Renaming a weapon everywhere, or merging it into another (web/weapons.html, `run.py rename`):
its kills (those named by hand too), its icons, and the recipes and shorts that pick it.

preview() says what would change and changes nothing. rename() makes a backup first
(bf6/backup.py) and notes what it changed in LAST, so undo() can take back the last one, also
after a restart: exactly those kills, icons and recipes, and only as far as they are still as it
left them. What was done since stays done; going back to the backup would undo that too.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path

from . import backup as BK
from . import build as B
from . import kills as K
from . import shorts as R
from . import weapons as W
from .inventory import load_clips
from .moments import NOT_KILLS, run_moments, with_streaks
from .util import (ICONS, RECIPES, ROOT, SHORTS, WORK, atomic_write_json, atomic_write_text, imread, load_config,
                   locked, log, read_csv, read_json)

LAST = WORK / "weapon_rename.json"      # the last rename, for undo
NO_WEAPON = {*NOT_KILLS, "unknown", "any"}
NAME_MAX = 40
SAMPLES = 4         # kills shown for a weapon without icons


# ---------------------------------------------------------------- the weapons there are
def _weapon(r: dict) -> str:
    return (r.get("weapon") or "").strip()


def weapons(rows: list[dict] | None = None) -> list[dict]:
    """Every weapon with kills or icons, most kills first: {"name", "kills", "named" (by hand),
    "icons" (files in icons/), "samples" (its kills' own crops, when it has no icons)}."""
    rows = K.load() if rows is None else rows
    out: dict[str, dict] = {}
    new = lambda w: {"name": w, "kills": 0, "named": 0, "icons": [], "samples": []}
    for r in rows:
        w = _weapon(r)
        if w and w.lower() not in NO_WEAPON:
            e = out.setdefault(w, new(w))
            e["kills"] += 1
            e["named"] += K.is_true(r["manual"])
    by_file = {W.safe_file(w): w for w in out}       # an icon's file name can't hold every character
    for p in W._icon_paths():
        w = W.icon_name(p.stem)[0]
        w = by_file.get(w, w)
        if w.lower() not in NO_WEAPON:
            out.setdefault(w, new(w))["icons"].append(p.name)
    for r in rows:
        e = out.get(_weapon(r))
        if e and not e["icons"] and len(e["samples"]) < SAMPLES and not K.is_text(r):
            crop = K.crop_path(r["clip"], r["timestamp"])
            if crop.is_file():
                e["samples"].append(crop.relative_to(ROOT).as_posix())
    return sorted(out.values(), key=lambda e: (-e["kills"], e["name"].lower()))


def _new_name(old: str, new: str, there: dict[str, dict]) -> str:
    """The name to give, as other weapons already spell it. SystemExit: it can't be one."""
    new = " ".join(str(new or "").split())
    if not new:
        raise SystemExit("Type the weapon's new name")
    if new == old:
        raise SystemExit(f"It's called {old} already")
    if new.lower() in NO_WEAPON:
        raise SystemExit(f"{new!r} isn't a weapon's name")
    if len(new) > NAME_MAX:
        raise SystemExit(f"That name is too long ({NAME_MAX} characters at most)")
    if new not in there and new.lower() != old.lower():
        known = [w for w in [*there, *W.weapon_list()] if w.lower() == new.lower()]
        new = known[0] if known else new
    # Icons are files named after their weapon, and moments.csv separates weapons with ";".
    if new not in there and (W.safe_file(new) != new or ";" in new or not new.isprintable()):
        raise SystemExit(r"A weapon's name can't hold \ / : * ? " + '" < > | ~ ; or end in a number in brackets')
    return new


# ---------------------------------------------------------------- the recipes that pick one
def _recipe_files() -> list[Path]:
    """recipes/ and each short's own."""
    return sorted(RECIPES.glob("*.y*ml")) + sorted(SHORTS.glob("*/recipe.yaml"))


def _picks(text: str) -> list[str]:
    """The weapons a recipe picks; none for one that can't be read (the home page names those)."""
    try:
        return R.recipe_weapons(R.parse_yaml(text))
    except Exception:
        return []


def _text(f: Path) -> str:
    """A recipe's text with its own line ends (read_text would turn Windows' into "\\n")."""
    return f.read_bytes().decode("utf-8")


def _other_weapons(text: str, names: dict[str, list[str]]) -> str:
    """A recipe that picks the weapons `names` (in lower case) maps to in their place."""
    if "\r\n" in text:
        return _other_weapons(text.replace("\r\n", "\n"), names).replace("\n", "\r\n")
    out: list[str] = []
    for w in _picks(text):
        for x in names.get(w.lower(), [w]):
            if x.lower() not in {o.lower() for o in out}:
                out.append(x)
    return R.with_weapons(text, out)


def _recipes_with(old: str, new: str) -> dict[str, str]:
    """The recipes that pick `old`: place in the tool's folder -> text. (They don't mind case.)"""
    if old.lower() == new.lower():
        return {}
    out = {}
    for f in _recipe_files():
        try:
            text = _text(f)
        except (OSError, UnicodeDecodeError):
            continue
        if old.lower() in {w.lower() for w in _picks(text)}:
            out[f.relative_to(ROOT).as_posix()] = text
    return out


def _write_recipe(rel: str, text: str):
    """Writes a recipe that picks the same moments as before: a video built from it isn't out of
    date for that (shorts.built goes by the recipe's hash, or the file's time)."""
    f = ROOT / rel
    st, was = f.stat(), hashlib.sha1(f.read_bytes()).hexdigest()
    atomic_write_text(f, text)
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    timeline = f.parent / "timeline.json"
    if f.name == "recipe.yaml" and timeline.is_file():
        tl = read_json(timeline) or {}
        made = tl.get("made_from") or {}
        if made.get(f.name) == was:
            made[f.name] = hashlib.sha1(f.read_bytes()).hexdigest()
            atomic_write_json(timeline, tl)


# ---------------------------------------------------------------- cuts whose clip is gone
def _lone_cuts() -> dict[tuple[str, int], tuple[dict, dict]]:
    """The rendered cuts that can't be made again, their clip being gone: (short, cut) -> (segment,
    style). A cut's file is found by a name made of its weapons too (build.cut_file)."""
    clips = load_clips()
    gone = {cid for cid, c in clips.items() if c.get("missing") or not Path(c.get("path") or "").exists()}
    out = {}
    if gone and SHORTS.exists():
        moments = with_streaks()
        for d in SHORTS.iterdir():
            try:
                ids = [r["moment_id"] for r in read_csv(d / "cutlist.csv")]
                if not any(i in moments and moments[i]["clip"] in gone for i in ids):
                    continue
                plan = B.plan_short(d.name, quiet=True)
            except (Exception, SystemExit):      # a short that can't be read or built as it is
                continue
            out.update({(d.name, s["n"]): (s, plan["style"]) for s in plan["segs"] if s["clip_gone"]})
    return out


def _keep_lone_cuts(before: dict):
    """After the weapons' names changed: gives such a cut that isn't found any more its new name
    too (a link to the same file where the drive can)."""
    if not before:
        return
    after, moments = _lone_cuts(), with_streaks()
    for at, (seg, style) in before.items():
        if at in after or seg["id"] not in moments:
            continue
        dst = B.cut_file({**seg, "weapons": moments[seg["id"]]["weapons"]}, style)
        if dst.exists():
            continue
        try:
            os.link(seg["file"], dst)
        except OSError:
            shutil.copy2(seg["file"], dst)


# ---------------------------------------------------------------- renaming
def _plan(old: str, new: str, rows: list[dict]) -> tuple[dict, dict[str, str]]:
    there = {e["name"]: e for e in weapons(rows)}
    if old not in there:
        raise SystemExit(f"No kills or icons are called {old!r}")
    new = _new_name(old, new, there)
    recipes = _recipes_with(old, new)
    of = lambda top: sorted(Path(r).parent.name if top == "shorts" else Path(r).stem
                            for r in recipes if r.startswith(top + "/"))
    return {"old": there[old], "new": there.get(new), "name": new, "merge": new in there,
            "recipes": of("recipes"), "shorts": of("shorts"),
            # Later updates bring icons under the names of assets/weapons.txt, and weapons written
            # in the kill feed are read as those.
            "listed": old in W.weapon_list() and old.lower() != new.lower()}, recipes


@locked
def preview(old: str, new: str) -> dict:
    """What rename() would change: {"old", "new" (as in weapons(); None: no such weapon yet), "name"
    (as it will be spelled), "merge", "recipes", "shorts", "listed"}. SystemExit: it can't."""
    return _plan(old, new, K.load())[0]


@locked
def rename(old: str, new: str, kills: int | None = None) -> dict:
    """Renames weapon `old`, or merges it into `new` when there is one. kills: how many the page
    said would change. SystemExit, with nothing changed: it can't, or that number isn't right any
    more. Returns last()."""
    cfg, rows = load_config(), K.load()
    p, recipes = _plan(old, new, rows)
    new, n = p["name"], p["old"]["kills"]
    if kills is not None and kills != n:
        raise SystemExit(f"{old} has {n} kills now, not {kills}: nothing was changed. Look again and confirm")
    try:
        BK.make(f"before {'merging' if p['merge'] else 'renaming'} {old} {'into' if p['merge'] else 'to'} {new}")
    except Exception as e:
        raise SystemExit(f"Nothing was changed: the backup couldn't be made ({e})") from e
    lone = _lone_cuts()
    had = [q.name for q in W.icons_of(new)]
    were = [K.key(r) for r in rows if _weapon(r) == new]
    try:
        moves = W.move_icons(old, new)       # first: what Windows may refuse (all or none)
    except OSError as e:
        raise SystemExit(f"Nothing was changed: an icon couldn't be renamed ({e})") from e
    changed = {}
    for r in rows:
        if _weapon(r) == old:
            r["weapon"] = new
            changed[K.key(r)] = K.is_true(r["manual"])
    texts = {rel: _other_weapons(text, {old.lower(): [new]}) for rel, text in recipes.items()}
    try:
        atomic_write_json(LAST, {
            "at": datetime.now().isoformat(timespec="seconds"), "old": old, "new": new, "merge": p["merge"],
            "kills": changed, "were": were, "had_icons": had,
            "icons": [[a, b, _sha(ICONS / b)] for a, b in moves],
            "recipes": {rel: [recipes[rel], texts[rel]] for rel in recipes}})
        K.save(rows)
    except OSError as e:
        LAST.unlink(missing_ok=True)
        W.put_back(moves)
        raise SystemExit(f"Nothing was changed: kills.csv couldn't be saved ({e})") from e
    for rel, text in texts.items():
        _write_recipe(rel, text)
    run_moments(cfg)
    _keep_lone_cuts(lone)
    log(f"{old} -> {new}: {n} kill(s), {len(moves)} icon(s)"
        + (f", {len(texts)} recipe(s) that pick it" if texts else ""))
    return last()


# ---------------------------------------------------------------- undo
def _sha(p: Path) -> str:
    return hashlib.sha1(p.read_bytes()).hexdigest()


def last() -> dict | None:
    """The rename that can be undone: {"at", "old", "new", "merge", "kills", "icons"}."""
    try:
        got = read_json(LAST)
        return got and {**{k: got[k] for k in ("at", "old", "new", "merge")},
                        "kills": len(got["kills"]), "icons": len(got["icons"])}
    except (json.JSONDecodeError, KeyError, TypeError):
        return None


def forget():
    """After going back to a backup: there is nothing to undo any more."""
    LAST.unlink(missing_ok=True)


def _icons_back(u: dict):
    """Gives the renamed icons their old names again (found by what they show)."""
    old, new = u["old"], u["new"]
    now = {p: _sha(p) for p in W.icons_of(new)}
    for was, then, sha in u["icons"]:
        same = [p for p, s in now.items() if s == sha]
        p = next((p for p in same if p.name == then), same[0] if same else None)
        if p is None or p.name == was:
            continue                            # deleted since, or it kept its name
        del now[p]
        dst = ICONS / was
        if dst.exists() and not os.path.samefile(p, dst):
            dst = W.free_icon(old)
        W.move_icon(p, dst)
    # Icons saved since under the new name go with the weapon they look most like: left there, a
    # weapon's icons under both names would tie, and name nothing for sure.
    had = set(u["had_icons"])
    if W.safe_file(old) != W.safe_file(new):
        mine = [t for t in W.load_templates() if t[0] == W.safe_file(old)
                or (t[0] == W.safe_file(new) and t[3].name in had)]
        for p in W.icons_of(new):
            if p.name not in had and mine and W.best_template(imread(p), mine)[0] == W.safe_file(old):
                W.move_icon(p, W.free_icon(old))


@locked
def undo() -> dict:
    """Takes the last rename back. Returns {"old", "new", "kills" (that have their old name again),
    "kept" (you named them by hand since: they stay)}. SystemExit: there is none, or an icon is in use."""
    u = read_json(LAST) if last() else None
    if not u:
        raise SystemExit("There is no rename to undo")
    cfg, old, new = load_config(), u["old"], u["new"]
    lone = _lone_cuts()
    try:
        _icons_back(u)
    except OSError as e:
        raise SystemExit(f"Not undone: an icon couldn't be renamed ({e}). Try again") from e
    rows, were = K.load(), set(u["were"])
    templates = None
    n = kept = 0
    for r in rows:
        key, manual = K.key(r), K.is_true(r["manual"])
        if _weapon(r) != new or key in were:
            continue
        if key in u["kills"]:
            if manual and not u["kills"][key]:
                kept += 1
                continue
        else:       # found since: named from the icons, so by the icons there are now
            crop = None if manual or K.is_text(r) else imread(K.crop_path(r["clip"], r["timestamp"]))
            templates = W.load_templates() if templates is None else templates
            if crop is None or W.best_template(crop, templates)[0] != W.safe_file(old):
                continue
        r["weapon"] = old
        n += 1
    K.save(rows)
    for rel, (was, then) in u["recipes"].items():
        f = ROOT / rel
        if not f.is_file():
            continue
        text = _text(f)
        if text == then:
            _write_recipe(rel, was)
        elif new.lower() in {w.lower() for w in _picks(text)}:       # changed since: only its weapons
            both = new.lower() in {w.lower() for w in _picks(was)}
            _write_recipe(rel, _other_weapons(text, {new.lower(): [old, new] if both else [old]}))
    run_moments(cfg)
    _keep_lone_cuts(lone)
    forget()
    log(f"Undone: {n} kill(s) are {old} again" + (f"; {kept} you named {new} by hand since stay" if kept else ""))
    return {"old": old, "new": new, "kills": n, "kept": kept}


def names() -> list[str]:
    """Names to suggest: the weapons there are, then the rest of assets/weapons.txt."""
    there = [e["name"] for e in weapons()]
    return there + [w for w in W.weapon_list() if w not in there and w.lower() not in NO_WEAPON]


def listing() -> dict:
    """What the page shows."""
    return {"weapons": weapons(), "names": names(), "last": last()}
