"""Find the player's own "▸ name" in the kill feed and save it as a detection template.

Detection matches an image of "▸ <player>" (white top-hat, see detect.py). The "▸" marker
is drawn only in front of the local player's name and looks the same whatever the name,
so a new player's template is built from their own clips:

  1. sample the kill feed of a few clips once a second and find the "▸" marker;
  2. read the text after it and keep it only if it matches `player_name` in config.yaml;
  3. line up the matching crops and take their median.

One template is built per video height (1080p, 720p, ...) and saved in work/names/.

Before there is a `player_name`, suggest() reads whatever stands after the marker in the newest clips,
for the home page to propose (bf6/settings.py).
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from rapidfuzz import fuzz

from .ocr import ocr_words, prep_text
from .util import ASSETS, CMD, WORK, Stopped, atomic_imwrite, atomic_write_json, imread, log, read_made, working

BUILT = WORK / "names"
BUILT_JSON = BUILT / "names.json"
MARKERS = {1080: "marker_1080.png", 720: "marker_720.png"}

# Layout at 1080p (template coordinates): 3 px margin, the marker, then the name at x=22.
# Crops are as tall as the marker template.
NAME_X = 22
MARGIN = 3
# The marker template is the "▸" plus the empty gap after it, so it works for any name.
MARKER_MIN = 0.70       # marker template score to look at a spot at all
MARKER_V = 190          # the marker is drawn near-white: median brightness of its pixels ...
MARKER_S = 80           # ... and saturation (other shapes that match are mostly darker or coloured)
NAME_INK = 0.5          # share of columns with ink right after the gap (the name's first letters)
NAME_MATCH = 80         # fuzzy ratio between the OCR read and the player name
SAMPLE_FPS = 1.0
MAX_CLIPS = 12          # clips scanned per height
PER_CLIP = 6            # samples kept per clip (different backgrounds matter more), raised
OCR_PER_CLIP = 40       # when there are only a few clips to learn from
WANT = 24               # stop after this many samples ...
MIN_SAMPLES = 8         # ... and give up below this many

# Reading a name that isn't known yet (measured by dev/eval_names.py). The weapon starts about 13 px
# after the name; a space in a name is about 7.
NAME_GAP = 9            # px without ink that end the name
NAME_MIN_W = 8          # px; less is no name
SAME_NAME = 75          # fuzzy ratio between two reads of one name ("fats3g", "rats3qg")
ENOUGH = 8.0            # stop once a name has this much (the sum of its reads' confidences, 0-1 each) ...
ENOUGH_CLIPS = 3        # ... in this many clips
PER_CLIP_ENOUGH = 4.0   # and go to the next clip at this much in one
NAME_OK = 1.0           # a name with less is only suggested when there is no other
NAME_SURE = 2.0         # less: perhaps misspelled (a name drawn green, as before mid-2026, gives 1.3)
NAMES_MAX = 3
NOT_IN_NAMES = str.maketrans("!|", "ll")      # what the OCR takes an l for


def slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name.strip()) or "player"


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def readable(name: str) -> bool:
    """Can the kill feed's text be compared with this name? (_norm keeps only what the OCR knows.)"""
    return bool(_norm(name))


def _scaled(img: np.ndarray, ref: int, height: int) -> np.ndarray:
    scale = height / ref
    if abs(scale - 1) > 0.02:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return img


def marker_template(height: int) -> np.ndarray:
    ref = min(MARKERS, key=lambda h: abs(h - height))
    return _scaled(imread(ASSETS / MARKERS[ref], cv2.IMREAD_GRAYSCALE), ref, height)


def available(player: str) -> dict[int, "Path"]:
    """{height: template path} for this player."""
    out = {}
    for p in BUILT.glob(f"{slug(player)}_*.png"):
        m = re.fullmatch(re.escape(slug(player)) + r"_(\d+)", p.stem)
        if m:
            out[int(m.group(1))] = p
    return out


def template_for(player: str, height: int) -> np.ndarray:
    """The name template for clips of this height, scaled from the nearest one if needed."""
    have = available(player)
    if not have:
        raise RuntimeError(f"no name template for {player!r}: run `{CMD} find-name`")
    ref = min(have, key=lambda h: abs(h - height))
    return _scaled(imread(have[ref], cv2.IMREAD_GRAYSCALE), ref, height)


def _key(entry: dict) -> int:
    """Template size key: the frame height. 0 for portrait video (an edited Short has no
    normal kill feed to learn from; detection scales the nearest template for it)."""
    w, h = int(entry.get("width") or 0), int(entry.get("height") or 0)
    return h if w >= h else 0


def _read_name(crop: np.ndarray, th: np.ndarray, y: int, x: int, s: float, player: str, h: int):
    """OCR the text after a marker found at (y, x). Returns (ratio, name_end_x) or None."""
    y0, y1 = max(0, y - int(2 * s)), min(crop.shape[0], y + h + int(2 * s))
    x0 = x + int(round((NAME_X - MARGIN) * s))
    if x0 >= crop.shape[1] - 4:
        return None
    # Enough width for the name plus a little of what follows it.
    region = th[y0:y1, x0:x0 + int((15 * len(player) + 30) * s)]
    scale, border = float(np.clip(3 / s, 3, 5)), 12      # small text gets a bigger upscale
    target = _norm(player)
    best = None
    # A contrast-stretched top-hat reads best on small text; a plain threshold is the fallback.
    for img in (cv2.normalize(region, None, 0, 255, cv2.NORM_MINMAX),
                cv2.threshold(region, 60, 255, cv2.THRESH_BINARY)[1]):
        words = ocr_words(prep_text(img, scale))
        # The name must be the first thing after the marker; it may be read as several words.
        if not words or (words[0][1] - border) / scale > (MARGIN + 6) * s:
            continue
        text = ""
        for wd in words[:3]:
            text += _norm(wd[0])
            r = fuzz.ratio(text, target)
            if r >= NAME_MATCH and (best is None or r > best[0]):
                best = (r, x0 + (wd[1] + wd[3] - border) / scale)
        if best:
            break
    if not best:
        return None
    # Snap the end to the last column with ink near where OCR put it.
    cols = (th[y:y + h, x:] > 60).sum(axis=0)
    end = int(round(best[1])) - x
    lo, hi = max(0, end - int(4 * s)), min(len(cols), end + int(4 * s) + 1)
    ink = [c for c in range(lo, hi) if cols[c] > 0]
    if ink:
        end = ink[-1] + 1
    return best[0], x + end


def _spots(crop: np.ndarray, th: np.ndarray, mk: np.ndarray, s: float) -> list[tuple[int, int]]:
    """Where the marker stands in a kill feed (th: its top-hat), best match first."""
    mh, mw = mk.shape
    on = mk > 60
    ink_w = max(3, int(12 * s))
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    r = cv2.matchTemplate(th, mk, cv2.TM_CCOEFF_NORMED)
    ys, xs = np.where(r >= MARKER_MIN)
    spots = []
    for y, x in sorted(zip(ys.tolist(), xs.tolist()), key=lambda p: -r[p[0], p[1]]):
        if any(abs(y - sy) < mh and abs(x - sx) < mw for sy, sx in spots):
            continue
        if x + mw + ink_w > crop.shape[1]:
            continue
        px = hsv[y:y + mh, x:x + mw][on]
        if np.median(px[:, 2]) < MARKER_V or np.median(px[:, 1]) > MARKER_S:
            continue
        if (th[y:y + mh, x + mw:x + mw + ink_w] > 60).any(axis=0).mean() < NAME_INK:
            continue
        spots.append((y, x))
    return spots


@dataclass
class _Line:
    """A kill-feed line with the marker, in one sample of a clip."""
    crop: np.ndarray        # the whole feed, and its top-hat
    th: np.ndarray
    y: int                  # the marker's place in it
    x: int
    tries: int = 0          # how often it has been read
    used: bool = False      # set by the reader: seen enough of it


def _lines(path: str, entry: dict, mk: np.ndarray, hwaccel: str):
    """Yields the lines with the marker in one clip, to be read. Feed lines stay put for seconds: one that
    is `used` is skipped while it stays where it is; others come up to three times (the background
    behind them changes)."""
    from .detect import iter_feed, tophat, tophat_kernel

    w, h = entry["width"], entry["height"]
    kern = tophat_kernel(h)
    seen: list[_Line] = []
    for _, crop in iter_feed(path, w, h, SAMPLE_FPS, hwaccel):
        th = tophat(crop, kern)
        now = []
        for y, x in _spots(crop, th, mk, h / 1080)[:6]:
            was = next((q for q in seen if abs(y - q.y) <= 2 and abs(x - q.x) <= 2), None)
            line = _Line(crop, th, y, x, was.tries, was.used) if was else _Line(crop, th, y, x)
            now.append(line)
            if line.used or line.tries >= 3:
                continue
            line.tries += 1
            yield line
        seen = now
        stop = getattr(working, "stop", None)
        if stop and stop.asked:
            raise Stopped


def _scan_clip(path: str, entry: dict, player: str, hwaccel: str, budget: int, per_clip: int = PER_CLIP):
    """Yield (top-hat crop, colour crop) samples of "▸ <player>" from one clip."""
    from .detect import feed_rect

    w, h = entry["width"], entry["height"]
    s = h / 1080
    mk = marker_template(h)
    mh = mk.shape[0]
    x_feed = feed_rect(w, h)[0]
    found = 0
    for line in _lines(path, entry, mk, hwaccel):
        if budget <= 0:
            return
        budget -= 1
        crop, th, y, x = line.crop, line.th, line.y, line.x
        got = _read_name(crop, th, y, x, s, player, mh)
        if not got:
            continue
        line.used = True
        _, end = got
        y1, x1 = y + mh, min(crop.shape[1], end + int(round(MARGIN * s)))
        if y1 > crop.shape[0] or (x_feed + end) / w > 0.995:
            continue
        yield th[y:y1, x:x1].copy(), crop[y:y1, x:x1].copy()
        found += 1
        if found >= per_clip:
            return


# ---------------------------------------------------------------- a name that isn't known yet
@dataclass
class Read:
    text: str
    conf: float             # 0-1
    clip: str
    picture: np.ndarray     # the line it was read from, in color


def _read_any(line: _Line, s: float, mh: int, clip: str) -> Read | None:
    """What stands after the marker, up to the first gap wider than a space."""
    crop, th, y, x = line.crop, line.th, line.y, line.x
    x0 = x + int(round((NAME_X - MARGIN) * s))
    cols = np.flatnonzero((th[y:y + mh, x0:] > 70).any(axis=0))
    if not len(cols):
        return None
    gaps = np.flatnonzero(np.diff(cols) > NAME_GAP * s)
    end = int(cols[gaps[0]] if len(gaps) else cols[-1]) + 1
    if end < NAME_MIN_W * s:
        return None
    pad = int(2 * s)
    region = th[max(0, y - pad):y + mh + pad, x0:x0 + end + int(3 * s)]
    words = ocr_words(prep_text(cv2.normalize(region, None, 0, 255, cv2.NORM_MINMAX), float(np.clip(3 / s, 3, 5))))
    text = re.sub(r"^[^\w-]+|[^\w-]+$", "", " ".join(w[0] for w in words)).translate(NOT_IN_NAMES)
    if len(_norm(text)) < 2:
        return None
    m = int(8 * s)
    picture = crop[max(0, y - m):y + mh + m, max(0, x - m):x0 + end + int(170 * s)].copy()
    return Read(text, max(0.0, min(w[5] for w in words)) / 100, clip, picture)


def _same_names(reads: list[Read]) -> list[dict]:
    """The names in these reads, the surest first: {"name", "sure", "weight", "reads", "clips", "picture"}.
    The OCR reads one name in several ways; the spelling is the one it was surest of in all."""
    weight, n = Counter(), Counter()
    for r in reads:
        weight[r.text] += r.conf
        n[r.text] += 1
    groups: list[list[str]] = []
    for text in sorted(weight, key=lambda t: (-weight[t], -n[t], t)):
        for g in groups:
            if fuzz.ratio(_norm(text), _norm(g[0])) >= SAME_NAME:
                g.append(text)
                break
        else:
            groups.append([text])
    out = []
    for g in groups:
        mine = [r for r in reads if r.text in g]
        best = max((r for r in mine if r.text == g[0]), key=lambda r: r.conf)
        total = sum(r.conf for r in mine)
        out.append({"name": g[0], "sure": total >= NAME_SURE, "weight": total, "reads": len(mine),
                    "clips": len({r.clip for r in mine}), "picture": best.picture})
    return sorted(out, key=lambda o: -o["weight"])


def suggest(clips: list[tuple[str, dict]], hwaccel: str = "auto", progress=lambda done, total: None) -> list[dict]:
    """The names after the marker in these clips ((path, entry with name, width and height), looked at in
    this order until one is sure), the likeliest first; see _same_names."""
    reads: list[Read] = []
    for i, (path, entry) in enumerate(clips):
        progress(i, len(clips))
        s = entry["height"] / 1080
        mk = marker_template(entry["height"])
        tried, sure = 0, 0.0
        try:
            for line in _lines(path, entry, mk, hwaccel):
                if tried >= OCR_PER_CLIP or sure >= PER_CLIP_ENOUGH:
                    break
                tried += 1
                got = _read_any(line, s, mk.shape[0], path)
                if got:
                    reads.append(got)
                    sure += got.conf
        except RuntimeError as e:       # a clip that can't be decoded
            log(f"  {entry['name']}: {e}")
        top = _same_names(reads)[:1]
        log(f"  {entry['name']}: " + (f"{tried} line{'s' if tried != 1 else ''} with the marker" if tried else "no line with the marker"))
        if top and top[0]["weight"] >= ENOUGH and top[0]["clips"] >= ENOUGH_CLIPS:
            break
    names = _same_names(reads)
    good = [n for n in names if n["reads"] >= 2 and n["weight"] >= max(NAME_OK, names[0]["weight"] / 10)]
    return (good or [n for n in names[:1] if n["weight"] >= NAME_OK / 2])[:NAMES_MAX]


def _combine(samples: list[np.ndarray]) -> np.ndarray:
    """Median of samples of (nearly) the same width, aligned to each other by ±2 px."""
    wid = int(np.median([s.shape[1] for s in samples]))
    keep = [s for s in samples if abs(s.shape[1] - wid) <= 2]
    h = min(s.shape[0] for s in keep)

    def fit(img):       # exactly h x wid
        img = img[:h, :wid]
        return cv2.copyMakeBorder(img, 0, 0, 0, wid - img.shape[1], cv2.BORDER_CONSTANT, value=0)

    ref = fit(max(keep, key=lambda s: float(s.std())))
    pad = 2
    stack = np.zeros((len(keep), h, wid), np.float32)
    for i, smp in enumerate(keep):
        big = cv2.copyMakeBorder(fit(smp), pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)
        r = cv2.matchTemplate(big, ref, cv2.TM_CCOEFF_NORMED)
        _, _, _, (dx, dy) = cv2.minMaxLoc(r)
        stack[i] = big[dy:dy + h, dx:dx + wid]
    return np.median(stack, axis=0).clip(0, 255).astype(np.uint8)


def _file_id(clip: tuple[str, dict]) -> str:
    """A clip as it is now: one that has grown since it was tried is worth another try."""
    return clip[1].get("fingerprint") or clip[0]


def build(player: str, key: int, entries: list[tuple[str, dict]], hwaccel: str = "auto") -> dict:
    """Build the template for one height from these clips. Returns a status record."""
    samples, colour, used = [], [], []
    scale = max(1, -(-WANT // (PER_CLIP * max(1, min(len(entries), MAX_CLIPS)))))   # few clips: take more from each
    for cid, entry in entries[:MAX_CLIPS]:
        n = 0
        try:
            for th, col in _scan_clip(entry["path"], entry, player, hwaccel, OCR_PER_CLIP * scale, PER_CLIP * scale):
                samples.append(th)
                colour.append(col)
                n += 1
        except RuntimeError as e:
            log(f"    {entry['name']}: {e}")
        if n:
            used.append(cid)
        log(f"    {entry['name']}: {n} sample(s)")
        if len(samples) >= WANT and len(used) >= 3:
            break
    rec = {"player": player, "height": key, "samples": len(samples), "clips": used,
           "tried": [_file_id(ce) for ce in entries[:MAX_CLIPS]], "built": datetime.now().isoformat(timespec="seconds")}
    if len(samples) < MIN_SAMPLES:
        rec["ok"] = False
        return rec
    tpl = _combine(samples)
    out = BUILT / f"{slug(player)}_{key}.png"
    atomic_imwrite(out, tpl)
    _check_sheet(player, key, tpl, colour)
    rec["ok"] = True
    rec["file"] = out.name
    return rec


def _check_sheet(player: str, key: int, tpl: np.ndarray, colour: list[np.ndarray]):
    """work/names/<player>_<height>_check.png: the template, then the crops it came from."""
    zoom = 4
    rows = [cv2.cvtColor(tpl, cv2.COLOR_GRAY2BGR)] + colour[:12]
    wid = max(r.shape[1] for r in rows)
    tiles = []
    for r in rows:
        r = cv2.copyMakeBorder(r, 2, 2, 2, 2 + wid - r.shape[1], cv2.BORDER_CONSTANT, value=(40, 40, 40))
        tiles.append(cv2.resize(r, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_NEAREST))
    atomic_imwrite(BUILT / f"{slug(player)}_{key}_check.png", np.vstack(tiles))


def not_found(player: str) -> str:
    return (f"Could not find '{player}' often enough in the kill feed of your clips. It must be your name as the kill feed"
            f" shows it, next to the arrow marker, and the clips must show several of your kills. To change the name: the home"
            f" page, or player_name in config.yaml.")


def ensure(cfg: dict, clips: dict, todo: list[str], rebuild: bool = False) -> bool:
    """Make sure every clip in `todo` has a name template. Builds missing ones from the
    clips of that height. Returns False if there is none at all for the player (say `not_found`)."""
    player = cfg.get("player_name") or ""
    if not player:
        raise SystemExit("Set player_name in config.yaml (your name as shown in the kill feed), or on the home page.")
    status = read_made(BUILT_JSON, {}) or {}
    have = available(player)
    keys = sorted({_key(clips[c]) for c in todo if _key(clips[c])})
    for key in keys:
        if key in have and not rebuild:
            continue
        sk = f"{slug(player)}_{key}"
        prev = status.get(sk, {})
        # Every clip of this height, most recent first; skip clips already tried in vain.
        pool = sorted(((c, e) for c, e in clips.items() if _key(e) == key and not e.get("missing")),
                      key=lambda ce: ce[1].get("recorded_at") or "", reverse=True)
        if not rebuild and prev and not prev.get("ok"):
            pool = [ce for ce in pool if _file_id(ce) not in set(prev.get("tried", []))]
            if not pool:
                continue
        log(f"Finding '{player}' in the kill feed of {key}p clips ...")
        rec = build(player, key, pool, cfg.get("hwaccel", "auto"))
        if not rec["ok"] and prev and not rebuild:
            rec["tried"] = sorted(set(rec["tried"]) | set(prev.get("tried", [])))
        status[sk] = rec
        atomic_write_json(BUILT_JSON, status)
        if rec["ok"]:
            log(f"  saved {BUILT / rec['file']} from {rec['samples']} sample(s) in {len(rec['clips'])} clip(s)"
                f"\n  check it: {BUILT / (sk + '_check.png')}")
        else:
            log(f"  found '{player}' only {rec['samples']} time(s) in {key}p clips (need {MIN_SAMPLES})")
        have = available(player)
    if not have:
        return False
    for key in keys:
        if key not in have:
            near = min(have, key=lambda h: abs(h - key))
            log(f"  {key}p clips will use the {near}p name template, scaled")
    return True
