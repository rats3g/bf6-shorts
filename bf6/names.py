"""Find the player's own "▸ name" in the kill feed and save it as a detection template.

Detection matches an image of "▸ <player>" (white top-hat, see detect.py). The "▸" marker
is drawn only in front of the local player's name and looks the same whatever the name,
so a new player's template is built from their own clips:

  1. sample the kill feed of a few clips once a second and find the "▸" marker;
  2. read the text after it and keep it only if it matches `player_name` in config.yaml;
  3. line up the matching crops and take their median.

One template is built per video height (1080p, 720p, ...) and saved in work/names/.
"""
from __future__ import annotations

import re
from datetime import datetime

import cv2
import numpy as np
from rapidfuzz import fuzz

from .ocr import ocr_words, prep_text
from .util import ASSETS, CMD, WORK, atomic_imwrite, atomic_write_json, log, read_json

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


def slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name.strip()) or "player"


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _scaled(img: np.ndarray, ref: int, height: int) -> np.ndarray:
    scale = height / ref
    if abs(scale - 1) > 0.02:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return img


def marker_template(height: int) -> np.ndarray:
    ref = min(MARKERS, key=lambda h: abs(h - height))
    return _scaled(cv2.imread(str(ASSETS / MARKERS[ref]), cv2.IMREAD_GRAYSCALE), ref, height)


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
    return _scaled(cv2.imread(str(have[ref]), cv2.IMREAD_GRAYSCALE), ref, height)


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


def _scan_clip(path: str, entry: dict, player: str, hwaccel: str, budget: int, per_clip: int = PER_CLIP):
    """Yield (top-hat crop, colour crop) samples of "▸ <player>" from one clip."""
    from .detect import feed_rect, iter_feed, tophat, tophat_kernel

    w, h = entry["width"], entry["height"]
    s = h / 1080
    mk = marker_template(h)
    mh, mw = mk.shape
    on = mk > 60
    ink_w = max(3, int(12 * s))
    kern = tophat_kernel(h)
    x_feed = feed_rect(w, h)[0]
    # Feed lines stay put for seconds. A line already used is skipped while it stays where
    # it is; a failed read is retried a few times (the background behind it changes).
    seen: list[list] = []          # [y, x, tries, used]
    found = 0
    for t, crop in iter_feed(path, w, h, SAMPLE_FPS, hwaccel):
        th = tophat(crop, kern)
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
        now = []
        for y, x in spots[:6]:
            rec = next((r_ for r_ in seen if abs(y - r_[0]) <= 2 and abs(x - r_[1]) <= 2), None)
            rec = [y, x, rec[2], rec[3]] if rec else [y, x, 0, False]
            now.append(rec)
            if rec[3] or rec[2] >= 3:
                continue
            if budget <= 0:
                return
            budget -= 1
            rec[2] += 1
            got = _read_name(crop, th, y, x, s, player, mh)
            if not got:
                continue
            rec[3] = True
            _, end = got
            y1, x1 = y + mh, min(crop.shape[1], end + int(round(MARGIN * s)))
            if y1 > crop.shape[0] or (x_feed + end) / w > 0.995:
                continue
            yield th[y:y1, x:x1].copy(), crop[y:y1, x:x1].copy()
            found += 1
            if found >= per_clip:
                return
        seen = now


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


def ensure(cfg: dict, clips: dict, todo: list[str], rebuild: bool = False) -> bool:
    """Make sure every clip in `todo` has a name template. Builds missing ones from the
    clips of that height. Returns False if there is none at all for the player."""
    player = cfg.get("player_name") or ""
    if not player:
        raise SystemExit("Set player_name in config.yaml (your name as shown in the kill feed).")
    status = read_json(BUILT_JSON, {}) or {}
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
        log(f"Could not find '{player}' in the kill feed. Check player_name in config.yaml matches the"
            f" name shown next to the arrow marker in your kill-feed lines, and that the clips include\n"
            f"some of your kills.")
        return False
    for key in keys:
        if key not in have:
            near = min(have, key=lambda h: abs(h - key))
            log(f"  {key}p clips will use the {near}p name template, scaled")
    return True
