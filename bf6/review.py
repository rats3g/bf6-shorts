"""`run.py review <short>`: a local web page to pick and trim a short's moments, and build it.

The page (web/review.html) is served by the home page's server (bf6/home.py) at
/short/<name>/. Every change is written straight to the short folder.
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

from . import audio as A
from . import shorts as R
from .inventory import load_clips
from .moments import load as load_moments
from .util import WORK, find_tool, load_config, run

WEB = Path(__file__).parent / "web"
XFADE_TYPES = ["fade", "fadeblack", "fadewhite", "dissolve", "wipeleft", "wiperight", "wipeup", "wipedown",
               "slideleft", "slideright", "slideup", "slidedown", "smoothleft", "smoothright", "circleopen",
               "circleclose", "circlecrop", "rectcrop", "radial", "pixelize", "hblur", "zoomin", "distance",
               "diagtl", "diagtr", "diagbl", "diagbr", "squeezeh", "squeezev"]
_lock = threading.Lock()
_mix_lock = threading.Lock()
MIXES = WORK / "mix"


def state(name: str, order: str | None = None) -> dict:
    """What the review page shows. Candidates come in `order` (a key of shorts.ORDERS; default:
    the recipe's)."""
    short = R.load_short(name)
    recipe = short["recipe"]
    moments = {m["id"]: m for m in load_moments()}
    clips = load_clips()
    style = {}
    try:
        style = R.find_style(recipe.get("style", "clean"))
    except SystemExit:
        pass
    tr = style.get("transition") or {}

    def view(m):
        a, b = R.default_in_out(recipe, m, clips)
        return {"id": m["id"], "clip_name": m.get("clip_name", ""), "recorded_at": m["recorded_at"],
                "kills": int(m["kills"]), "label": m["label"], "weapons": m["weapons"],
                "min_confidence": float(m["min_confidence"] or 0),
                "kill_times": [float(t) for t in m["kill_times"].split(";")],
                "preview_start": float(m["preview_start"]), "preview_end": float(m["preview_end"]),
                "default_in": a, "default_out": b,
                "thumb": f"/media/{m['thumbnail']}", "preview": f"/media/{m['preview']}"}

    default_audio = A.text(load_config().get("audio_tracks"))
    in_cut = {r["moment_id"] for r in short["cutlist"]}
    skipped = set(short["skipped"])
    order = order if order in R.ORDERS else R.order_of(recipe)
    cands = [view(m) for m in R.select(recipe, list(moments.values()), order)
             if m["id"] not in in_cut and m["id"] not in skipped]
    cut = []
    for r in short["cutlist"]:
        m = moments.get(r["moment_id"])
        item = {"moment_id": r["moment_id"], "in": float(r["in"]), "out": float(r["out"]),
                "transition": r.get("transition") or "", "audio": A.text(r.get("audio")), "missing": m is None}
        if m:
            item.update(view(m))
            path = clips.get(m["clip"], {}).get("path", "")
            # The clip's audio tracks, and which of them the config default picks for it.
            item["tracks"] = A.tracks(path)
            item["default_tracks"] = A.resolve(path, default_audio)[0]
        cut.append(item)
    default_tr = "cut" if (tr.get("type") or "cut") == "cut" else f"{tr.get('type')}:{tr.get('duration', 0.5)}"
    return {"short": name, "recipe": recipe, "candidates": cands, "cutlist": cut,
            "order": order, "recipe_order": R.order_of(recipe),
            "orders": [{"key": k, "label": v[0]} for k, v in R.ORDERS.items()],
            "skipped": len(skipped), "default_transition": default_tr, "xfade_types": XFADE_TYPES,
            "default_audio": default_audio}


def mix_audio(moment_id: str, picked: list[int]) -> Path:
    """work/mix/<...>.m4a: the picked tracks of a moment's clip, mixed, over its preview range
    (so it plays in step with the preview video). Made once, then reused."""
    m = next((m for m in load_moments() if m["id"] == moment_id), None)
    if not m:
        raise KeyError(moment_id)
    path = load_clips().get(m["clip"], {}).get("path", "")
    avail = {t["n"] for t in A.tracks(path)}
    picked = [n for n in picked if n in avail] or [1]
    a, b = float(m["preview_start"]), float(m["preview_end"])
    key = json.dumps([m["clip"], round(a, 2), round(b, 2), picked])
    out = MIXES / f"{moment_id}_{hashlib.sha1(key.encode()).hexdigest()[:10]}.m4a"
    with _mix_lock:
        if not out.exists():
            MIXES.mkdir(parents=True, exist_ok=True)
            tmp = out.with_name(out.stem + ".part.m4a")
            run([find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin", "-ss", f"{a:.3f}", "-to", f"{b:.3f}",
                 "-i", path, "-filter_complex", A.mix_filter(picked), "-map", "[a]", "-vn",
                 "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", tmp])
            tmp.replace(out)
    return out


def post(name: str, action: str, data: dict) -> dict:
    """The review page's changes to short `name`: accept, skip, unskip_all or cutlist."""
    with _lock:
        short = R.load_short(name)
        if action == "accept":
            m = next((m for m in load_moments() if m["id"] == data.get("id")), None)
            if not m:
                return {"error": "unknown moment"}
            a, b = R.default_in_out(short["recipe"], m)
            items = [dict(r) for r in short["cutlist"]] + [{"moment_id": m["id"], "in": a, "out": b, "transition": "", "audio": ""}]
            R.save_cutlist(name, items)
        elif action == "skip":
            if data["id"] not in short["skipped"]:
                R.save_skipped(name, short["skipped"] + [data["id"]])
        elif action == "unskip_all":
            R.save_skipped(name, [])
        elif action == "cutlist":
            R.save_cutlist(name, data["items"])
        else:
            return {"error": "not found"}
    return {"ok": True}


def serve(name: str, port: int = 8765, open_browser: bool = True):
    """`review <short>`: the home page's server, opened at the short's review page."""
    from urllib.parse import quote

    from .home import serve as serve_home
    R.load_short(name)   # fail early if the short doesn't exist
    serve_home(port, path=f"/short/{quote(name)}/", open_browser=open_browser, analyse=False)
