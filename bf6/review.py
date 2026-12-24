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
from . import deaths as DT
from . import presets as PR
from . import shorts as R
from . import stars as ST
from . import stats
from .inventory import load_clips
from . import previews as P
from . import upload as UP
from .moments import load as load_moments
from .moments import streak_cut_id, with_streaks
from .util import WORK, find_tool, load_config, log, run

WEB = Path(__file__).parent / "web"
XFADE_TYPES = ["fade", "fadeblack", "fadewhite", "dissolve", "wipeleft", "wiperight", "wipeup", "wipedown",
               "slideleft", "slideright", "slideup", "slidedown", "smoothleft", "smoothright", "circleopen",
               "circleclose", "circlecrop", "rectcrop", "radial", "pixelize", "hblur", "zoomin", "distance",
               "diagtl", "diagtr", "diagbl", "diagbr", "squeezeh", "squeezev"]
_lock = threading.RLock()       # the phone page holds it around a change and what it says of it (changing)
_mix_lock = threading.Lock()
MIXES = WORK / "mix"


_phone_changes: dict[str, int] = {}
_phone_stars = 0
_phone_texts: dict[str, int] = {}


def changed_by_phone(name: str):
    """Counts a change the phone page made to a short (holding `changing`). The review page saves its whole
    cut list and all the short's changes to its style: one that hasn't seen the phone's last change would
    undo it, so `post` refuses that."""
    _phone_changes[name] = phone_changes(name) + 1


def phone_changes(name: str) -> int:
    return _phone_changes.get(name, 0)


def starred_by_phone():
    """Counts a star put or taken on the phone. An open review page shows it when you go back to it, but nothing
    it saves could undo it, so unlike changed_by_phone nothing is refused."""
    global _phone_stars
    _phone_stars += 1


def phone_stars() -> int:
    return _phone_stars


def text_by_phone(name: str):
    """Counts a title, description or thumbnail text or look changed on the phone: an open review page shows it, as
    with a star. That page saves only what is changed there, so nothing is refused."""
    _phone_texts[name] = phone_texts(name) + 1


def phone_texts(name: str) -> int:
    return _phone_texts.get(name, 0)


def all_phone_changes() -> int:
    """Those of every short: the home page lists the shorts again when there are more."""
    return sum(_phone_changes.values())


def state(name: str, order: str | None = None) -> dict:
    """What the review page shows. Candidates come in `order` (a key of shorts.ORDERS; default:
    the recipe's). Waits for a change being saved: a page saves its last text as it reloads, and
    Windows refuses to open a file that is just being replaced."""
    with _lock:
        return _state(name, order)


def _state(name: str, order: str | None) -> dict:
    short = R.load_short(name)
    recipe = short["recipe"]
    plain = load_moments()
    moments = with_streaks(plain)      # and whole streaks, for cuts that hold one
    clips = load_clips()
    deaths = DT.by_clip() if recipe.get("end_before_death") else {}
    own = PR.for_short(name, recipe)       # the style, and the short's changes to it

    stars, sessions = set(ST.load()), stats.session_spans(clips)
    used = set(short["used"])          # a sequel: in the shorts before it

    def view(m):
        a, b = R.default_in_out(recipe, m, clips, deaths)
        return {"id": m["id"], "clip": m["clip"], "clip_name": m.get("clip_name", ""), "recorded_at": m["recorded_at"],
                "kills": int(m["kills"]), "label": m["label"], "weapons": m["weapons"],
                "streak": int(m["streak"]) if m.get("streak") else None, "streak_id": m.get("streak_id") or "",
                # Part of a longer streak that can be accepted whole (its moments, or one cut).
                # Not when a short before this sequel used some of it: one cut would repeat that.
                "whole_streak": "moments" not in m and streak_cut_id(m.get("streak_id") or "") in moments
                and not used & set(moments[streak_cut_id(m["streak_id"])]["moments"]),
                "min_confidence": float(m["min_confidence"] or 0),
                "kill_times": [float(t) for t in m["kill_times"].split(";")],
                "fps": float(clips.get(m["clip"], {}).get("fps") or 30),        # the arrow keys step one frame
                "preview_start": float(m["preview_start"]), "preview_end": float(m["preview_end"]),
                "default_in": a, "default_out": b,
                "starred": m["id"] in stars, "session": sessions.get(m["clip"], ("", ""))[0],   # its start is its name
                "thumb": f"/media/{m['thumbnail']}", "preview": f"/media/{m['preview']}"}

    cfg = load_config()
    default_audio = A.text(cfg.get("audio_tracks"))
    try:     # below it, a candidate warns that its weapon name may be wrong
        low_confidence = float(cfg.get("low_confidence", 0.7))
    except (TypeError, ValueError):
        low_confidence = 0.7
    order = order if order in R.ORDERS else R.order_of(recipe)
    elsewhere = R.used_elsewhere(name, moments)
    cands = [{**view(m), "used_in": elsewhere.get(m["id"], [])} for m in R.remaining(short, plain, moments, order)]
    cut = []
    for r in short["cutlist"]:
        m = moments.get(r["moment_id"])
        item = {"moment_id": r["moment_id"], "in": float(r["in"]), "out": float(r["out"]),
                "transition": r.get("transition") or "", "audio": A.text(r.get("audio")), "text": r.get("text") or "",
                "missing": m is None}
        if m:
            item.update(view(m))
            path = clips.get(m["clip"], {}).get("path", "")
            item["clip_gone"] = bool(clips.get(m["clip"], {}).get("missing")) or not Path(path).is_file()
            # The clip's audio tracks, and which of them the config default picks for it.
            item["tracks"] = A.tracks(path)
            item["default_tracks"] = A.resolve(path, cfg.get("audio_tracks"))[0]      # (not from its text: a label can hold a "+")
        cut.append(item)
    return {"short": name, "recipe": recipe, "candidates": cands, "cutlist": cut,
            "matching": len(cands) or len(R.select(recipe, plain)),       # 0: nothing matches the recipe
            # The sessions with candidates, latest first.
            "sessions": [{"start": a, "end": b} for a, b in
                         sorted({sessions[c["clip"]] for c in cands if c["clip"] in sessions}, reverse=True)],
            "order": order, "recipe_order": R.order_of(recipe),
            "orders": [{"key": k, "label": v[0]} for k, v in R.ORDERS.items()],
            # Of the shorts named in used_in, those that are posted: name -> date ("" when unknown).
            "posted": {n: p["date"] for n in sorted({n for c in cands for n in c["used_in"]}) if (p := R.posted(n))},
            "skipped": len(set(short["skipped"])), "used": len(used), "xfade_types": XFADE_TYPES, **default_transition(own["data"]),
            "default_audio": default_audio, "low_confidence": low_confidence, "style": R.style_of(recipe),
            "styles": R.styles(), "own_style": own, "style_choices": PR.CHOICES,
            "watermark_defaults": PR.WATERMARK_DEFAULTS, "phone_changes": phone_changes(name),
            "phone_stars": phone_stars()}


def default_transition(style: dict) -> dict:
    """How the page says what a cut without its own transition gets."""
    typ, dur = (style.get("transition") or {}).get("type") or "cut", R.transition_length(style)
    return {"default_transition": "cut" if typ == "cut" else f"{typ}:{dur:g}",
            "transition_duration": dur}      # of an xfade picked without one


def mix_audio(moment_id: str, picked: list[int]) -> Path:
    """work/mix/<...>.m4a: the picked tracks of a moment's clip, mixed, over its preview range
    (so it plays in step with the preview video). Made once, then reused."""
    m = with_streaks().get(moment_id)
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
    """The review page's changes to short `name`: accept, accept_streak, star, skip, unskip
    (undo of one skip), unskip_all, cutlist, picks (what the short picks), style, style_changes
    (the short's own changes to its style), style_save_as (those as a new style), thumbnail-text or
    upload-text."""
    with _lock:
        short = R.load_short(name)
        recipe = short["recipe"]
        items = [dict(r) for r in short["cutlist"]]

        def cut(m):
            a, b = R.default_in_out(recipe, m)
            return {"moment_id": m["id"], "in": a, "out": b, "transition": "", "audio": "", "text": ""}

        if action in ("cutlist", "style_changes") and phone_changes(name) > data.get("phone_changes", phone_changes(name)):
            return {"error": "changed on your phone meanwhile", "phone": True}
        if action == "accept":
            by_id = with_streaks()
            m = by_id.get(data.get("id"))
            if not m:
                return {"error": "unknown moment"}
            if m["id"] not in R.taken_ids(items, by_id):    # else a double-click, or another tab
                items.append(R.join_overlap(items[-1] if items else None, cut(m), by_id))
                R.save_cutlist(name, items)
        elif action == "accept_streak":
            plain = load_moments()
            by_id = with_streaks(plain)
            whole = by_id.get(streak_cut_id(data.get("streak_id") or ""))
            if not whole:
                return {"error": "unknown streak"}
            if data.get("as_one"):
                # One cut from the streak's first kill to its last, in place of any of its
                # moments already in the cut list.
                members = set(whole["moments"])
                at = next((i for i, r in enumerate(items) if r["moment_id"] in members), len(items))
                items = [r for r in items if r["moment_id"] not in members]
                if whole["id"] not in {r["moment_id"] for r in items}:
                    items.insert(at, R.join_overlap(items[at - 1] if at else None, cut(whole), by_id))
                try:
                    P.ensure(whole, load_config())       # its preview, for the cut editor
                except Exception as e:  # the cut builds without it
                    log(f"  preview of {whole['id']} failed: {e}")
            else:
                # All its moments, in order, also those the recipe leaves out (fewer kills than
                # kills_min, say): the streak is what was asked for, as with one cut. Not those
                # already in the cut list, skipped for this short or used before it.
                taken = R.taken_ids(items, by_id) | set(short["skipped"]) | set(short["used"])
                for m in sorted((m for m in plain if m["id"] in whole["moments"] and m["id"] not in taken),
                                key=lambda m: float(m["start"])):
                    items.append(R.join_overlap(items[-1] if items else None, cut(m), by_id))
            R.save_cutlist(name, items)
        elif action == "star":       # for every short (stars.py)
            if data.get("on") and data.get("id") not in {m["id"] for m in load_moments()}:
                return {"error": "unknown moment"}
            ST.put(data.get("id") or "", bool(data.get("on")))
        elif action == "skip":
            if data["id"] not in short["skipped"]:
                R.save_skipped(name, short["skipped"] + [data["id"]])
        elif action == "unskip":
            if data.get("id") in short["skipped"]:
                R.save_skipped(name, [s for s in short["skipped"] if s != data["id"]])
        elif action == "unskip_all":
            R.save_skipped(name, [])
        elif action == "cutlist":
            R.save_cutlist(name, data["items"])
        elif action == "style":     # the next build uses it
            return {"ok": True, "style": R.set_style(name, data.get("style") or "")}
        elif action == "picks":     # the cut list and what was skipped stay as they are
            PR.save_picks(name, data.get("data"))
        elif action == "thumbnail-text":
            look = UP.save_thumbnail_text(name, data)
            return {**look, **UP.thumbnail_view(name)} if "frame" in data else look
        elif action == "upload-text":
            return {"ok": True, "own": UP.save_text(name, data)}
        elif action == "style_changes":
            PR.save_for_short(name, recipe, data.get("changes"))
            own = PR.for_short(name, recipe)
            return {"ok": True, "own_style": own, **default_transition(own["data"])}
        elif action == "style_save_as":
            return {"ok": True, "style": PR.save_short_as(name, recipe, data.get("name") or "")}
        else:
            return {"error": "not found"}
    return {"ok": True}


def picks(name: str) -> dict:
    """The Change… panel: what the short picks now, and how many moments that is."""
    with _lock:
        recipe = R.load_short(name)["recipe"]
    return {"data": PR.picks_of(recipe), "moments": len(R.select(recipe))}


def match(name: str, data: dict) -> dict:
    """What it would pick with those settings: {moments, left: how many of them are still to pick
    (not in the cut list, skipped or used before)}."""
    with _lock:
        short = R.load_short(name)
    recipe, moments = PR.with_picks(short["recipe"], data), load_moments()
    return {"moments": len(R.select(recipe, moments)),
            "left": len(R.remaining({**short, "recipe": recipe}, moments, with_streaks(moments)))}


def changing():
    """Held (`with`) while the shorts' files are changed by something else than their page."""
    return _lock


def rename(old: str, new: str) -> str:
    """shorts.rename, not while a change to a short is being saved."""
    with _lock:
        return R.rename(old, new)


def set_posted(name: str, day: str, link: str) -> dict:
    """shorts.set_posted, not while the short is being renamed."""
    with _lock:
        R.load_short(name)
        return R.set_posted(name, day, link)


def not_posted(name: str):
    """shorts.not_posted, not while the short is being renamed."""
    with _lock:
        R.not_posted(name)


def sequel(name: str, keep_look: bool = False) -> tuple[str, int]:
    """shorts.sequel, not while a change to a short is being saved."""
    with _lock:
        return R.sequel(name, keep_look)


def serve(name: str, port: int = 8765, open_browser: bool = True):
    """`review <short>`: the home page's server, opened at the short's review page."""
    from urllib.parse import quote

    from .home import serve as serve_home
    R.load_short(name)   # fail early if the short doesn't exist
    serve_home(port, path=f"/short/{quote(name)}/", open_browser=open_browser, analyse=False)
