"""Recipes (selection templates) and short folders."""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import yaml

from .inventory import load_clips
from .moments import load as load_moments
from .moments import with_streaks
from .util import (CMD, RECIPES, SHORTS, STYLES, atomic_write_text, log, parse_dt, parse_since, read_csv,
                   write_csv)

CUT_FIELDS = ["order", "moment_id", "in", "out", "transition", "audio"]   # audio: "" = config default


def short_dir(name: str) -> Path:
    return SHORTS / name


def load_yaml(path: Path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def find_recipe(template: str) -> Path:
    p = Path(template)
    for c in (p, RECIPES / template, RECIPES / f"{template}.yaml", RECIPES / f"{template}.yml"):
        if c.is_file():
            return c
    names = ", ".join(sorted(x.stem for x in RECIPES.glob("*.y*ml")))
    raise SystemExit(f"No recipe {template!r}. Available: {names}")


def find_style(name: str) -> dict:
    for c in (STYLES / f"{name}.yaml", STYLES / f"{name}.yml", Path(name)):
        if c.is_file():
            return load_yaml(c)
    raise SystemExit(f"No style {name!r} in styles/")


def about(path: Path) -> str:
    """The first comment line of a recipe or style file: what it is for."""
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            return line.lstrip("# ").strip()
        if line.strip():
            break
    return ""


def recipes() -> list[dict]:
    out = []
    for p in sorted(RECIPES.glob("*.y*ml")):
        try:
            r = load_yaml(p)
        except Exception:   # a recipe you are editing may not parse; leave it out
            continue
        out.append({"name": p.stem, "about": about(p), "style": r.get("style", "clean"),
                    "kills_min": int(r.get("kills_min") or 1), "streak_min": int(r.get("streak_min") or 0)})
    return out


def styles() -> list[dict]:
    return [{"name": p.stem, "about": about(p)} for p in sorted(STYLES.glob("*.y*ml"))]


_NAME = re.compile(r"\w[\w .-]{0,79}")


def check_name(name: str) -> str:
    """A short's name is its folder name: letters, digits, spaces, '.', '-' and '_'."""
    name = (name or "").strip()
    if not _NAME.fullmatch(name) or name.endswith("."):
        raise SystemExit(f"{name!r} can't be a short's name: use letters, digits, spaces, '-', '_' and '.'")
    return name


def make_recipe(template: str, since=None, from_date=None, to_date=None, style=None) -> tuple[Path, str, dict]:
    """The recipe a new short gets: (source recipe, text to write, parsed recipe)."""
    src = find_recipe(template)
    text = src.read_text(encoding="utf-8")
    recipe = yaml.safe_load(text) or {}
    rec = dict(recipe.get("recorded") or {})
    note = ""
    if since:
        # Freeze "since" to a fixed start so the short's candidates don't drift over time.
        rec = {"from": (datetime.now() - parse_since(since)).replace(microsecond=0).isoformat()}
        note = f"  # --since {since} at creation"
    if from_date:
        rec["from"] = parse_dt(from_date).isoformat()
    if to_date:
        rec["to"] = parse_dt(to_date).isoformat()
    if style:
        find_style(style)                       # fail early on a typo
        recipe["style"] = style
    if rec != (recipe.get("recorded") or {}) or style:
        recipe["recorded"] = rec
        body = yaml.safe_dump(recipe, sort_keys=False, allow_unicode=True)
        text = f"# Copied from {src.name} on {datetime.now():%Y-%m-%d %H:%M}{note}\n" + body
    return src, text, recipe


def new_short(name: str, template: str, since=None, from_date=None, to_date=None, style=None,
              hint: bool = True) -> int:
    """Creates shorts/<name>/ from a recipe. Returns how many moments it matches."""
    name = check_name(name)
    d = short_dir(name)
    if d.exists() and any(d.iterdir()):
        raise SystemExit(f"Short {name!r} already exists at {d}")
    src, text, recipe = make_recipe(template, since, from_date, to_date, style)
    d.mkdir(parents=True, exist_ok=True)
    atomic_write_text(d / "recipe.yaml", text)
    write_csv(d / "cutlist.csv", [], CUT_FIELDS)
    atomic_write_text(d / "skipped.txt", "")
    n = len(select(recipe))
    log(f"Created {d} from {src.name}: {n} matching moment(s).")
    if hint:
        log(f"Next: {CMD} review {name}")
    return n


def resolve_recorded(rec: dict) -> tuple[datetime | None, datetime | None]:
    rec = rec or {}
    lo = hi = None
    if rec.get("since"):
        lo = datetime.now() - parse_since(rec["since"])
    if rec.get("from"):
        lo = parse_dt(rec["from"])
    if rec.get("to"):
        hi = parse_dt(rec["to"])
    return lo, hi


def matches(recipe: dict, m: dict) -> bool:
    lo, hi = resolve_recorded(recipe.get("recorded"))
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
    ws = recipe.get("weapons", "any")
    if ws and ws != "any":
        want = {str(w).lower() for w in (ws if isinstance(ws, list) else [ws])}
        if not want & {w.strip().lower() for w in m["weapons"].split(";")}:
            return False
    return True


def select(recipe: dict, moments: list[dict] | None = None) -> list[dict]:
    moments = load_moments() if moments is None else moments
    clips = load_clips()
    out = [m for m in moments if matches(recipe, m) and not clips.get(m["clip"], {}).get("missing")]
    if recipe.get("order") == "kills_desc":
        out.sort(key=lambda m: (-int(m["kills"]), m["recorded_at"]))
    elif recipe.get("order") == "streak_desc":
        # Longest streaks first, each streak's moments together and in order.
        began: dict[str, str] = {}
        for m in out:
            k = m.get("streak_id") or m["id"]
            began[k] = min(began.get(k, m["recorded_at"]), m["recorded_at"])
        out.sort(key=lambda m: (-int(m.get("streak") or 0), began[m.get("streak_id") or m["id"]],
                                m.get("streak_id") or m["id"], float(m["start"])))
    else:
        out.sort(key=lambda m: (m["recorded_at"], float(m["start"])))
    return out


def default_in_out(recipe: dict, m: dict, clips: dict | None = None) -> tuple[float, float]:
    pad = recipe.get("padding") or {}
    before, after = float(pad.get("before", 3)), float(pad.get("after", 2))
    ts = [float(t) for t in m["kill_times"].split(";")]
    clips = load_clips() if clips is None else clips
    dur = float(clips.get(m["clip"], {}).get("duration") or 0) or None
    a = max(0.0, ts[0] - before)
    b = ts[-1] + after
    if dur:
        b = min(dur, b)
    return round(a, 2), round(b, 2)


def taken_ids(cutlist: list[dict], by_id: dict) -> set[str]:
    """Moment ids a cut list holds, counting the moments of a whole streak taken as one cut."""
    out = set()
    for r in cutlist:
        out.add(r["moment_id"])
        out.update((by_id.get(r["moment_id"]) or {}).get("moments", []))
    return out


def join_overlap(prev: dict | None, item: dict, by_id: dict) -> dict:
    """A new cut that starts inside the cut before it (same clip, later on) starts where that
    one ends instead, without a transition, so no second is shown twice and the two play as
    one. Moments are more than moment_gap apart, so this only happens with padding beyond it
    (recipe padding, or a cut trimmed longer)."""
    if not prev:
        return item
    pm, m = by_id.get(prev["moment_id"]), by_id.get(item["moment_id"])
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
    skipped = [s.strip() for s in (d / "skipped.txt").read_text(encoding="utf-8").splitlines() if s.strip()] \
        if (d / "skipped.txt").exists() else []
    cut = read_csv(d / "cutlist.csv")
    cut.sort(key=lambda r: int(r.get("order") or 0))
    return {"dir": d, "recipe": load_yaml(d / "recipe.yaml"), "cutlist": cut, "skipped": skipped}


def save_cutlist(name: str, items: list[dict]):
    rows = [{"order": i + 1, "moment_id": it["moment_id"], "in": f"{float(it['in']):.2f}",
             "out": f"{float(it['out']):.2f}", "transition": it.get("transition") or "",
             "audio": it.get("audio") or ""}
            for i, it in enumerate(items)]
    write_csv(short_dir(name) / "cutlist.csv", rows, CUT_FIELDS)


def save_skipped(name: str, ids: list[str]):
    atomic_write_text(short_dir(name) / "skipped.txt", "".join(f"{i}\n" for i in ids))


def video(name: str) -> Path:
    """Where `build` writes the short."""
    return short_dir(name) / f"{name}.mp4"


def built(name: str) -> dict | None:
    """The built video: {"file", "size", "built" (time), "stale": the cut list or recipe
    changed since}; None before the first build."""
    v = video(name)
    if not v.is_file():
        return None
    st = v.stat()
    d = short_dir(name)
    changed = max((p.stat().st_mtime for p in (d / "cutlist.csv", d / "recipe.yaml") if p.exists()), default=0)
    return {"file": str(v), "size": st.st_size, "built": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            "mtime": st.st_mtime, "stale": changed > st.st_mtime}


def list_shorts(moments: list[dict] | None = None) -> list[dict]:
    """Every short folder, newest first: name, recipe, cut list size, candidates left, built video."""
    moments = load_moments() if moments is None else moments
    by_id = with_streaks(moments)
    out = []
    if not SHORTS.exists():
        return out
    for d in SHORTS.iterdir():
        if not (d / "recipe.yaml").is_file():
            continue
        try:
            s = load_short(d.name)
        except Exception:
            continue
        cut_ids = [r["moment_id"] for r in s["cutlist"]]
        taken = set(cut_ids) | set(s["skipped"])
        cands = sum(1 for m in select(s["recipe"], moments) if m["id"] not in taken)
        first = next((by_id[i] for i in cut_ids if i in by_id), None)
        length = sum(max(0.0, float(r["out"]) - float(r["in"])) for r in s["cutlist"])
        out.append({"name": d.name, "recipe": s["recipe"], "cuts": len(cut_ids), "candidates": cands,
                    "length": round(length, 1), "missing": sum(1 for i in cut_ids if i not in by_id),
                    "thumb": f"/media/{first['thumbnail']}" if first and first.get("thumbnail") else None,
                    "built": built(d.name), "changed": (d / "recipe.yaml").stat().st_mtime})
    out.sort(key=lambda s: -max(s["changed"], (s["built"] or {}).get("mtime", 0)))
    return out
