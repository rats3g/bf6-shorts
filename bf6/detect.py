"""Stage 2: find my kills in the kill feed.

The BF6 kill feed (top right) lists "killer [weapon icon] victim" lines. New lines are
added at the bottom and older ones scroll up and fade. My own name is drawn in white
with a small "▸" marker in front of it; everyone else's name is tinted by team. A line
where I am the killer starts with "▸ rats3g"; when I am the victim "▸ rats3g" sits at the
right-hand end of the line instead.

We sample the feed a few times per second, template-match the white "▸ rats3g" mask,
track each matched line as it scrolls, and record one kill per line. The "▸ <name>"
templates come from names.py (shipped, or built from the player's own clips).
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field

import cv2
import numpy as np
from rapidfuzz import fuzz

from .ocr import ocr_line, prep_text
from .weapon_text import read_weapon
from .util import atomic_imwrite, find_tool, log

# Kill-feed region as fractions of the frame (x0, y0, x1, y1).
FEED = (0.70, 0.03, 1.00, 0.26)
# A "▸ rats3g" match ending right of this fraction of the frame width is a line where I
# am the victim (the name is right-aligned at the end of the line).
VICTIM_END_X = 0.955
MATCH_MIN = 0.55          # template score to consider at all
# "▸ <player>" templates (names.py) are white top-hat images cut from real frames: the
# top-hat keeps thin strokes brighter than their surroundings, so text stays visible
# on bright sky or snow where a plain brightness threshold fails.
ICON_MAX_W = 150          # px at 1080p: widest weapon icon + margin
ICON_H = 30               # height of the saved icon window (1080p reference)
# Real kills have a pale weapon icon before the red victim name (red starts >= ~60 px after
# my name); squad-wipe notices put red marks straight after the name (~12 px).
SQUAD_WIPE_RED_X = 30
SQUAD_WIPE_MAX_PALE = 25   # a weapon icon has ~50+ pale columns; squad-wipe marks ~12
NO_VICTIM_RED = 20        # min red columns (1080p px) for a line to have a victim name
NOT_A_KILL_TEXT = re.compile(r"ping|cancel", re.I)   # "Pinged a location", "Canceled ping"


def white_mask(img: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return (((hsv[..., 2] > 190) & (hsv[..., 1] < 60)) * 255).astype(np.uint8)


def red_mask(img: np.ndarray) -> np.ndarray:
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    return (((h < 12) | (h > 165)) & (s > 90) & (v > 150)).astype(np.uint8) * 255


def light_mask(img: np.ndarray) -> np.ndarray:
    """Pale pixels: my weapon icon is drawn white / pale green."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return ((hsv[..., 2] > 135) & (hsv[..., 1] < 120)).astype(np.uint8) * 255


def tophat_kernel(height: int) -> int:
    return max(5, int(round(9 * height / 1080)) | 1)


def tophat(img: np.ndarray, k: int) -> np.ndarray:
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return cv2.morphologyEx(g, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))


def load_template(height: int, player: str) -> tuple[np.ndarray, float]:
    from .names import template_for
    return template_for(player, height), height / 1080


def feed_rect(w: int, h: int) -> tuple[int, int, int, int]:
    x0, y0 = int(FEED[0] * w), int(FEED[1] * h)
    return x0, y0, int(FEED[2] * w) - x0, int(FEED[3] * h) - y0


def iter_feed(path: str, w: int, h: int, fps: float, hwaccel: str = "auto"):
    """Yield (t, feed_crop_bgr) at `fps` samples per second, decoded by ffmpeg."""
    x0, y0, cw, ch = feed_rect(w, h)
    frame_bytes = cw * ch * 3
    modes = {"auto": ["cuda", None], "cuda": ["cuda"], "none": [None]}.get(hwaccel, [None])
    for mode in modes:
        cmd = [find_tool("ffmpeg"), "-hide_banner", "-v", "quiet", "-nostdin"]
        vf = f"fps={fps},crop={cw}:{ch}:{x0}:{y0}"
        if mode:
            # Keep decoded frames on the GPU and drop the unused ones there, so only the
            # sampled frames are copied back (about 18% faster for one AV1 clip).
            cmd += ["-hwaccel", mode, "-hwaccel_output_format", mode]
            vf = f"fps={fps},hwdownload,format=nv12,crop={cw}:{ch}:{x0}:{y0}"
        cmd += ["-i", path, "-an", "-sn", "-dn", "-vf", vf, "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        i = 0
        try:
            while True:
                buf = p.stdout.read(frame_bytes)
                if len(buf) < frame_bytes:
                    break
                yield i / fps, np.frombuffer(buf, np.uint8).reshape(ch, cw, 3)
                i += 1
        finally:
            p.stdout.close()
            p.wait()
        if i > 0:
            return
    raise RuntimeError(f"ffmpeg could not decode {path}")


@dataclass
class Track:
    y: int
    x: int
    first_t: float
    last_t: float
    obs: list = field(default_factory=list)   # (score, t, y, x, band_crop, line_crop, name_crop)
    hits: int = 0
    best: float = 0.0
    sig: np.ndarray | None = None              # appearance of icon + victim, to tell lines apart


SIG_W, SIG_H = 120, 12


def signature(band: np.ndarray) -> np.ndarray | None:
    """Red (victim name) pixels of a line's right-hand part, normalised. A weak cue: it
    only has to tell lines apart after a line was hidden for a moment."""
    if band is None or band.size == 0:
        return None
    m = (red_mask(band) > 0).astype(np.float32)
    m = cv2.resize(m, (SIG_W, SIG_H), interpolation=cv2.INTER_AREA)
    m = cv2.GaussianBlur(m, (5, 3), 0)
    m -= m.mean()
    n = np.linalg.norm(m)
    return m / n if n > 1e-6 else None


def sig_sim(a, b) -> float:
    if a is None or b is None:
        return 0.0
    return float((a * b).sum())


def find_hits(crop: np.ndarray, tpl: np.ndarray, frame_w: int, x0: int, k: int = 9) -> list[tuple[int, int, float]]:
    r = cv2.matchTemplate(tophat(crop, k), tpl, cv2.TM_CCOEFF_NORMED)
    th, tw = tpl.shape
    hits = []
    ys, xs = np.where(r >= MATCH_MIN)
    for y, x in sorted(zip(ys.tolist(), xs.tolist()), key=lambda p: -r[p[0], p[1]]):
        if any(abs(y - hy) < th * 0.8 and abs(x - hx) < tw * 0.6 for hy, hx, _ in hits):
            continue
        if (x0 + x + tw) / frame_w > VICTIM_END_X:
            continue   # I'm the victim on this line
        hits.append((y, x, float(r[y, x])))
    return sorted(hits)


def detect_clip(path: str, info: dict, cfg: dict, out_dir_cb) -> dict:
    """Return {"kills": [...], "preexisting": n}. Saves icon/line crops via out_dir_cb(ts)."""
    w, h = info["width"], info["height"]
    fps = float(cfg.get("sample_fps", 3))
    tpl, s = load_template(h, cfg.get("player_name", ""))
    th, tw = tpl.shape
    kern = tophat_kernel(h)
    x0, y0, cw, ch = feed_rect(w, h)
    tol = int(5 * s)           # lines only ever move up (older lines expire above them)
    keep_after_miss = 8.0      # a feed line lives ~9 s; bright backgrounds can hide it for a while
    band_pad = int(5 * s)
    icon_w = int(ICON_MAX_W * s)
    line_end = int(0.99 * w) - x0

    active: list[Track] = []
    done: list[Track] = []
    first_t = None
    for t, crop in iter_feed(path, w, h, fps, cfg.get("hwaccel", "auto")):
        if first_t is None:
            first_t = t
        hits = find_hits(crop, tpl, w, x0, kern)
        sigs = []
        for (y, x, sc) in hits:
            by0, by1 = max(0, y - band_pad), min(ch, y + th + band_pad)
            sigs.append(signature(crop[by0:by1, x + tw:line_end]))
        # Feed lines never change order: older lines only move up and new ones enter at the
        # bottom. So match tracks to hits top-down, each track taking the topmost compatible
        # hit below the previous match; hits left over at the bottom are new lines.
        hit_track: dict[int, Track] = {}
        next_hit = 0
        for tr in sorted(active, key=lambda tr: tr.y):
            young = t - tr.first_t < 1.0
            for hi in range(next_hit, len(hits)):
                y, x, sc = hits[hi]
                if y > tr.y + tol:
                    break
                dx = x - tr.x
                gap = t - tr.last_t
                if young:
                    ok = -int(3 * s) <= dx <= int(80 * s)          # still sliding in from the left
                else:
                    # Settled lines keep their x. Explosions shake the whole HUD by ~5 px for a
                    # moment, so allow that for a line seen just now, not after a long gap.
                    ok = abs(dx) <= int((6 if gap <= 1.0 else 3) * s)
                if ok and gap > 1.0 and abs(dx) > int(2 * s) + 1:
                    sim = sig_sim(sigs[hi], tr.sig) if tr.sig is not None and sigs[hi] is not None else 0.5
                    ok = sim >= 0.3
                if ok:
                    hit_track[hi] = tr
                    next_hit = hi + 1
                    break
        for hi, (y, x, sc) in enumerate(hits):
            tr = hit_track.get(hi)
            if tr is None:
                tr = Track(y=y, x=x, first_t=t, last_t=t)
                active.append(tr)
            tr.y, tr.x, tr.last_t = y, x, t
            tr.hits += 1
            tr.best = max(tr.best, sc)
            if sigs[hi] is not None and (tr.sig is None or sc >= 0.6):
                tr.sig = sigs[hi]
            bx0, bx1 = x + tw, min(cw, x + tw + icon_w)
            if y - band_pad >= 0 and y + th + band_pad <= ch and bx1 > bx0:
                band = crop[y - band_pad:y + th + band_pad, bx0:bx1]
                # A long name on a short line leaves less than a full window before the
                # feed's right edge: pad it so every observation has the same size.
                band = cv2.copyMakeBorder(band, 0, 0, 0, icon_w - band.shape[1], cv2.BORDER_CONSTANT, value=0)
                line = crop[y - band_pad:y + th + band_pad, max(0, x - int(6 * s)):].copy()
                name = crop[max(0, y - 2):y + th + 2, x:x + tw].copy()
                tr.obs.append((sc, t, y, x, band, line, name))
                tr.obs = sorted(tr.obs, key=lambda o: -o[0])[:6]
        still = []
        for tr in active:
            (still if t - tr.last_t <= keep_after_miss else done).append(tr)
        active = still
    done += active

    kills, pre = [], 0
    for tr in sorted(done, key=lambda tr: tr.first_t):
        if first_t is not None and tr.first_t <= first_t + 1e-6:
            pre += 1          # already on screen when the clip starts: kill happened before it
            continue
        k = _finish_track(tr, fps, s, cfg)
        if k:
            kills.append(k)
    kills = _dedupe(kills)
    # The HUD setting doesn't change within a clip: once some lines are text, a line that
    # couldn't be read (bright background) is text too, never an icon to match or group.
    if any(k["wtext"] for k in kills):
        for k in kills:
            if not k["wtext"]:
                k["wtext"] = read_weapon(*k["_lines"], sure_text=True)
    for k in kills:
        k.pop("_lines", None)
    # Kills that show up in the same sample (collaterals) still need distinct timestamps:
    # media files and kill keys are named by clip + time.
    for a, b in zip(kills, kills[1:]):
        if b["timestamp"] <= a["timestamp"]:
            b["timestamp"] = round(a["timestamp"] + 0.01, 2)
    for k in kills:
        out_dir_cb(k)
    return {"kills": kills, "preexisting": pre}


def _finish_track(tr: Track, fps: float, s: float, cfg: dict) -> dict | None:
    if not tr.obs:
        return None
    name_ok = None
    conf = float(np.clip((tr.best - 0.50) / 0.25, 0, 1))
    if tr.hits >= 3:
        conf = min(1.0, conf + 0.15)
    if conf < 0.75:
        # Confirm weak matches by reading the killer name.
        txt = ocr_line(prep_text(white_mask(tr.obs[0][6])))
        name_ok = fuzz.partial_ratio(cfg.get("player_name", "").lower(), txt.lower()) >= 75
        if name_ok:
            conf = max(conf, 0.8)
        elif tr.best < 0.62 and tr.hits < 2:
            return None
    # Only lines with a red (enemy) victim are kills: pings ("Pinged a location",
    # "Canceled ping") also start with my name but have no victim.
    if max(red_columns(o[5]) for o in tr.obs) < NO_VICTIM_RED * s:
        return None
    # Pings can sit over an orange or red background and pass the red check: read the text.
    best_line = tr.obs[0][5]
    tw = int(round(tr.obs[0][6].shape[1]))
    rest = best_line[:, int(6 * s) + tw:]
    if rest.size:
        _, m = cv2.threshold(tophat(rest, tophat_kernel(int(round(s * 1080)))), 60, 255, cv2.THRESH_BINARY)
        txt = ocr_line(prep_text(m))
        if NOT_A_KILL_TEXT.search(txt):
            return None
        # "<name> SQUAD" lines announce a squad wipe. Their red marks can look like an icon
        # on orange backgrounds, so read the text too (a plain grey read helps on orange).
        gray_txt = ocr_line(prep_text(255 - cv2.cvtColor(rest, cv2.COLOR_BGR2GRAY)))
        if is_squad_wipe_text(txt) or is_squad_wipe_text(gray_txt):
            return None
    # The template ignores colour; a squadmate's green or a teammate's blue name can match it.
    if np.median([team_coloured(o[6]) for o in tr.obs]) > 0.5:
        return None
    bands = [o[4] for o in tr.obs]
    med = np.median(np.stack(bands), axis=0).astype(np.uint8) if len(bands) >= 3 else bands[0]
    _, victim_img = split_icon_victim(med, s)
    # Fixed window right of my name, scaled to the 1080p reference size: the icon always
    # starts at the same offset, so weapons compare without guessing a bounding box.
    icon = cv2.resize(med, (ICON_MAX_W, ICON_H), interpolation=cv2.INTER_AREA)
    rs = red_start(icon)
    if rs is not None and rs < SQUAD_WIPE_RED_X and pale_icon_columns(icon) < SQUAD_WIPE_MAX_PALE:
        # Red marks right after my name and no pale weapon icon: a squad-wipe notice.
        # (Red alone isn't enough: blood or an explosion behind the icon also reads as red.)
        return None
    victim = ""
    if victim_img is not None and victim_img.size:
        victim = ocr_line(prep_text(red_mask(victim_img)))
        victim = "".join(ch for ch in victim if ch.isalnum() or ch in " _-.?").strip()
        toks = [t for t in victim.split() if len(t) >= 3]
        victim = " ".join(toks) if len(toks) <= 2 else max(toks, key=len)   # best effort only
    if victim.upper().endswith("SQUAD"):
        return None   # "<name> SQUAD" lines announce a squad wipe, not another kill
    ts = max(0.0, tr.first_t - 0.5 / fps)
    # The weapon may be written out ("[M67]") instead of drawn as an icon (a HUD option).
    lines = [o[5] for o in tr.obs]
    name_w = tr.obs[0][6].shape[1]
    wtext = read_weapon(lines, name_w, s)
    return {"timestamp": round(ts, 2), "detect_conf": round(conf, 2), "victim": victim,
            "icon": icon, "line": tr.obs[0][5], "score": round(tr.best, 3), "hits": tr.hits,
            "wtext": wtext, "_lines": (lines, name_w, s)}


def is_squad_wipe_text(text: str) -> bool:
    """The line ends in a word that reads like SQUAD (OCR gives e.g. SQUAR, SoUAD).
    A player called 'CREEP SQUAD 194' ends in 194, so stays a kill."""
    words = re.findall(r"[A-Za-z0-9]+", text or "")
    w = words[-1].upper() if words else ""
    return 4 <= len(w) <= 6 and fuzz.ratio(w, "SQUAD") >= 70


def red_columns(img: np.ndarray) -> int:
    return int(((red_mask(img) > 0).sum(axis=0) >= 2).sum())


def team_coloured(name_crop: np.ndarray) -> float:
    """Share of the brightest name strokes that are clearly green/blue (another player's name)."""
    if name_crop is None or name_crop.size == 0:
        return 0.0
    th = tophat(name_crop, 7)
    hsv = cv2.cvtColor(name_crop, cv2.COLOR_BGR2HSV)
    m = th >= np.percentile(th, 93)
    h, sat = hsv[..., 0][m], hsv[..., 1][m]
    return float(np.mean((h >= 35) & (h <= 130) & (sat > 60))) if m.any() else 0.0


def pale_icon_columns(icon_window: np.ndarray, upto: int = 70) -> int:
    """Columns (1080p px) near the start of the icon window holding pale icon strokes."""
    light = (light_mask(icon_window[:, :upto]) > 0) & ~(red_mask(icon_window[:, :upto]) > 0)
    return int((light.sum(axis=0) >= 2).sum())


def red_start(icon_window: np.ndarray) -> int | None:
    """First column (1080p reference px after my name) where red text/marks begin."""
    cols = (red_mask(icon_window) > 0).sum(axis=0)
    run = 0
    for c in range(len(cols)):
        run = run + 1 if cols[c] >= 2 else 0
        if run >= 3:
            return c - 2
    return None


def split_icon_victim(band: np.ndarray, s: float) -> tuple[np.ndarray | None, np.ndarray | None]:
    """Split the strip right of my name into the weapon icon and the victim name."""
    red = red_mask(band)
    light = light_mask(band) & ~red
    gap = max(2, int(4 * s))
    cols_red = (red > 0).sum(axis=0)
    # Victim name: the first run of red columns at least ~1 letter wide after the icon area.
    start = int(10 * s)
    vstart = None
    run = 0
    for c in range(start, band.shape[1]):
        run = run + 1 if cols_red[c] >= 2 else 0
        if run >= max(3, int(5 * s)):
            vstart = c - run + 1
            break
    icon_end = (vstart - gap) if vstart else band.shape[1]
    cols_light = (light[:, :icon_end] > 0).sum(axis=0)
    lc = np.where(cols_light >= 2)[0]
    if lc.size == 0:
        return None, band[:, vstart:] if vstart else None
    cx0, cx1 = max(0, lc[0] - 2), min(icon_end, lc[-1] + 3)
    rows = np.where((light[:, cx0:cx1] > 0).sum(axis=1) >= 2)[0]
    ry0, ry1 = (max(0, rows[0] - 2), min(band.shape[0], rows[-1] + 3)) if rows.size else (0, band.shape[0])
    icon = band[ry0:ry1, cx0:cx1]
    victim = band[:, vstart:] if vstart else None
    return icon, victim


def _dedupe(kills: list[dict]) -> list[dict]:
    """Drop a kill that re-appears (same victim within 8 s) after the feed flickered."""
    out: list[dict] = []
    for k in kills:
        dup = next((o for o in out if k["timestamp"] - o["timestamp"] < 8 and k["victim"] and o["victim"]
                    and fuzz.ratio(k["victim"].lower(), o["victim"].lower()) >= 85), None)
        if dup:
            continue
        out.append(k)
    return out


def snapshot(path: str, t: float, out, width: int = 960):
    p = subprocess.run([find_tool("ffmpeg"), "-v", "quiet", "-nostdin", "-ss", f"{t:.3f}", "-i", path,
                        "-frames:v", "1", "-vf", f"scale={width}:-2", "-f", "image2pipe", "-vcodec", "mjpeg",
                        "-q:v", "4", "-"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.stdout:
        img = cv2.imdecode(np.frombuffer(p.stdout, np.uint8), cv2.IMREAD_COLOR)
        if img is not None:
            atomic_imwrite(out, img, [cv2.IMWRITE_JPEG_QUALITY, 85])
            return True
    return False
