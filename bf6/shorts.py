"""Recipes (selection templates) and short folders."""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

import yaml

from .inventory import load_clips
from .moments import load as load_moments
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


def new_short(name: str, template: str, since=None, from_date=None, to_date=None, style=None):
    d = short_dir(name)
    if d.exists() and any(d.iterdir()):
        raise SystemExit(f"Short {name!r} already exists at {d}")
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
    d.mkdir(parents=True, exist_ok=True)
    if rec != (recipe.get("recorded") or {}) or style:
        recipe["recorded"] = rec
        body = yaml.safe_dump(recipe, sort_keys=False, allow_unicode=True)
        text = f"# Copied from {src.name} on {datetime.now():%Y-%m-%d %H:%M}{note}\n" + body
    atomic_write_text(d / "recipe.yaml", text)
    write_csv(d / "cutlist.csv", [], CUT_FIELDS)
    atomic_write_text(d / "skipped.txt", "")
    n = len(select(recipe))
    log(f"Created {d} from {src.name}: {n} matching moment(s).")
    log(f"Next: {CMD} review {name}")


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
