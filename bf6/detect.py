"""Stage 2: find my kills (and deaths) in the kill feed.

The BF6 kill feed (top right) lists "killer [weapon icon] victim" lines. New lines are
added at the bottom and older ones scroll up and fade. My own name is drawn in white
with a small "▸" marker in front of it; everyone else's name is tinted by team. A line
where I am the killer starts with "▸ rats3g"; when I am the victim "▸ rats3g" sits at the
right-hand end of the line instead: those lines are my deaths. Spawning fades the screen to
black; after a death without that I was revived and the life goes on.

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
from .util import atomic_imwrite, find_tool, log, paused, program_flags, wait_while_paused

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
NO_VICTIM_RED = 15        # min red columns (1080p px) for a line to have a victim name ("+5" has ~21)
# "Pinged a location", "Canceled ping", as roughly as they're read; not "ping" alone, which is in players'
# names ("Shopping_Cart").
NOT_A_KILL_TEXT = re.compile(r"\bping[a-z]{0,4}\s*a?\s*loc|cancel\w*\s*pin", re.I)
# Spawning fades the screen to black for 0.5-0.75 s (seen in 24 clips: after every death
# that wasn't revived, after the loadout menu before a match); being revived doesn't. The
# feed corner is never this dark in play (it always has HUD text over it).
DARK_MEAN = 3.0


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
    """Yield (t, feed_crop_bgr) at `fps` samples per second, decoded by ffmpeg.

    While the thread's work is paused no ffmpeg runs, so nothing of the graphics card is taken. Then it
    starts over and skips the samples given before: seeking there could give slightly other ones."""
    x0, y0, cw, ch = feed_rect(w, h)
    frame_bytes = cw * ch * 3
    i = 0           # samples given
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
        while True:
            wait_while_paused()
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=program_flags())
            n, held = 0, False           # samples read from this ffmpeg
            try:
                while not (held := paused()):
                    buf = p.stdout.read(frame_bytes)
                    if len(buf) < frame_bytes:
                        break
                    n += 1
                    if n > i:
                        yield i / fps, np.frombuffer(buf, np.uint8).reshape(ch, cw, 3)
                        i = n
            finally:
                if held:
                    p.kill()
                p.stdout.close()
                p.wait()
            if not held:
                break
        if i > 0 and n >= i:         # (fewer than before a pause: it can't be decoded this way now)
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


SIG_W = 300          # px at 1080p after the name: weapon + victim name
SIG_SHIFT = 4        # px of misalignment allowed when comparing
SAME_LINE = 0.55     # same line from sample to sample: 0.7-1.0; different lines: 0.3-0.45
                     # (up to ~0.7 when both have the red headshot skull)


def signature(band: np.ndarray, s: float = 1.0) -> np.ndarray | None:
    """Thin red strokes (the victim's name) of a line's right-hand part, full resolution.
    Tells two of my lines apart when their positions don't (HUD sway, scrolling)."""
    if band is None or band.size == 0 or band.shape[1] < 30:
        return None
    b = band.astype(np.int16)
    rg = np.clip(b[..., 2] - np.maximum(b[..., 1], b[..., 0]), 0, 255).astype(np.uint8)
    k = max(5, int(round(9 * s)) | 1)
    f = cv2.morphologyEx(rg, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    f = f.astype(np.float32)
    return f if f.std() >= 1 else None


def sig_sim(a, b, shift: int = SIG_SHIFT) -> float | None:
    """Best normalised correlation of two signatures within ±shift px; None if unknown."""
    if a is None or b is None:
        return None
    w = min(a.shape[1], b.shape[1]) - 2 * shift
    h = min(a.shape[0], b.shape[0]) - 2 * shift
    if w < 20 or h < 6:
        return None
    t = b[shift:shift + h, shift:shift + w]
    if t.std() < 1:
        return None
    return float(cv2.matchTemplate(a[:h + 2 * shift, :w + 2 * shift], t, cv2.TM_CCOEFF_NORMED).max())


COARSE_W, COARSE_H = 120, 12


def coarse_signature(band: np.ndarray) -> np.ndarray | None:
    """Red (victim name) pixels of a line's right-hand part, blurred and normalised. A weak
    cue for a steady HUD: it only has to tell lines apart after one was hidden a moment."""
    if band is None or band.size == 0:
        return None
    m = (red_mask(band) > 0).astype(np.float32)
    m = cv2.resize(m, (COARSE_W, COARSE_H), interpolation=cv2.INTER_AREA)
    m = cv2.GaussianBlur(m, (5, 3), 0)
    m -= m.mean()
    n = np.linalg.norm(m)
    return m / n if n > 1e-6 else None


def coarse_sim(a, b) -> float:
    if a is None or b is None:
        return 0.0
    return float((a * b).sum())


def find_hits(crop: np.ndarray, tpl: np.ndarray, frame_w: int, x0: int, k: int = 9,
              victims: list | None = None) -> list[tuple[int, int, float]]:
    """My name's lines where I am the killer; lines where I am the victim go to `victims`."""
    r = cv2.matchTemplate(tophat(crop, k), tpl, cv2.TM_CCOEFF_NORMED)
    th, tw = tpl.shape
    hits, vic = [], []
    near = lambda y, x, pts: any(abs(y - hy) < th * 0.8 and abs(x - hx) < tw * 0.6 for hy, hx, _ in pts)
    ys, xs = np.where(r >= MATCH_MIN)
    for y, x in sorted(zip(ys.tolist(), xs.tolist()), key=lambda p: -r[p[0], p[1]]):
        if (x0 + x + tw) / frame_w > VICTIM_END_X:
            if not near(y, x, hits + vic):
                vic.append((y, x, float(r[y, x])))   # I'm the victim on this line
            continue
        if near(y, x, hits):
            continue
        hits.append((y, x, float(r[y, x])))
    if victims is not None:
        victims += sorted(vic)
    return sorted(hits)


def detect_clip(path: str, info: dict, cfg: dict, out_dir_cb, kills_too: bool = True) -> dict:
    """Return {"kills": [...], "deaths": [...], "spawns": [s, ...], "preexisting": n}. Saves
    icon/line crops via out_dir_cb(ts). kills_too=False only looks for deaths and spawns
    (clips analysed before those were)."""
    w, h = info["width"], info["height"]
    fps = float(cfg.get("sample_fps", 3))
    tpl, s = load_template(h, cfg.get("player_name", ""))
    th, tw = tpl.shape
    kern = tophat_kernel(h)
    x0, y0, cw, ch = feed_rect(w, h)
    band_pad = int(5 * s)
    icon_w = int(ICON_MAX_W * s)
    line_end = int(0.99 * w) - x0

    # Follow each line from sample to sample. Some players' HUD sways with their movement
    # (a game option), which needs looser, look-based matching than a steady HUD. Which one
    # a clip has is only clear once it's been seen whole, so both trackers run side by side
    # (sharing the crops) and the clip's measured sway picks one at the end.
    steady, swaying = SteadyTracker(s), SwayingTracker(s)
    # My deaths: lines that end in my name. Followed the same way, apart from my kills.
    dsteady, dswaying = SteadyTracker(s), SwayingTracker(s)
    steps: list[int] = []      # sample-to-sample x movement of lines that stayed put
    prev = None
    first_t = t = None
    dark: list[float] = []     # samples where the screen is black: spawning
    for t, crop in iter_feed(path, w, h, fps, cfg.get("hwaccel", "auto")):
        if first_t is None:
            first_t = t
        if float(crop.mean()) < DARK_MEAN:
            dark.append(t)
        found = []             # (y, x, score, fine_sig, coarse_sig, obs or None)
        victims: list = []
        for (y, x, sc) in find_hits(crop, tpl, w, x0, kern, victims):
            by0, by1 = max(0, y - band_pad), min(ch, y + th + band_pad)
            fine = signature(crop[by0:by1, x + tw:min(line_end, x + tw + int(SIG_W * s))], s)
            coarse = coarse_signature(crop[by0:by1, x + tw:line_end])
            obs = None
            bx0, bx1 = x + tw, min(cw, x + tw + icon_w)
            if y - band_pad >= 0 and y + th + band_pad <= ch and bx1 > bx0:
                band = crop[y - band_pad:y + th + band_pad, bx0:bx1]
                # A long name on a short line leaves less than a full window before the
                # feed's right edge: pad it so every observation has the same size.
                band = cv2.copyMakeBorder(band, 0, 0, 0, icon_w - band.shape[1], cv2.BORDER_CONSTANT, value=0)
                line = crop[y - band_pad:y + th + band_pad, max(0, x - int(6 * s)):].copy()
                name = crop[max(0, y - 2):y + th + 2, x:x + tw].copy()
                obs = (sc, t, y, x, band, line, name)
            found.append((y, x, sc, fine, coarse, obs))
        if prev is not None:
            for y, x, *_ in found:
                near = [abs(x - px) for py, px, *_ in prev if abs(y - py) <= 3 * s and abs(x - px) <= 20 * s]
                if near:
                    steps.append(min(near))
        prev = found
        steady.step(t, found)
        swaying.step(t, found)
        died = [death_hit(crop, y, x, sc, t, s, th, tw) for y, x, sc in victims]
        dsteady.step(t, died)
        dswaying.step(t, died)
    if first_t is None:
        return {"kills": [], "deaths": [], "spawns": [], "preexisting": 0}
    sway = cfg.get("hud_sway", "auto")
    sway = hud_sways(steps) if sway in (None, "auto") else bool(sway)
    done = (swaying if sway else steady).result()
    deaths = _deaths((dswaying if sway else dsteady).result(), first_t, t, fps, s, sway, cfg)
    spawns = spawn_times(dark, fps)
    add_respawns(deaths, spawns)
    if not kills_too:
        return {"kills": [], "deaths": deaths, "spawns": spawns, "preexisting": 0}

    kills, pre = [], 0
    for tr in sorted(done, key=lambda tr: tr.first_t):
        if first_t is not None and tr.first_t <= first_t + 1e-6:
            pre += 1          # already on screen when the clip starts: kill happened before it
            continue
        if sway and tr.hits < 2 and tr.last_t < t - 1e-6:
            continue          # seen once (a half-drawn frame mid-animation); a real line stays for seconds
        k = _finish_track(tr, fps, s, cfg)
        if k:
            kills.append(k)
    kills = _dedupe(kills)
    settle_hud_text(kills)
    for k in kills:
        k.pop("_lines", None)
        k.pop("_until", None)
    # Kills that show up in the same sample (collaterals) still need distinct timestamps:
    # media files and kill keys are named by clip + time.
    for a, b in zip(kills, kills[1:]):
        if b["timestamp"] <= a["timestamp"]:
            b["timestamp"] = round(a["timestamp"] + 0.01, 2)
    for k in kills:
        out_dir_cb(k)
    return {"kills": kills, "deaths": deaths, "spawns": spawns, "preexisting": pre}


def death_hit(crop: np.ndarray, y: int, x: int, sc: float, t: float, s: float, th: int, tw: int) -> tuple:
    """A tracker hit for a line ending in my name. Its look is the killer's red name and
    weapon to the left of my name (nothing follows it)."""
    pad = int(5 * s)
    by0, by1 = max(0, y - pad), min(crop.shape[0], y + th + pad)
    left = crop[by0:by1, max(0, x - int(SIG_W * s)):x]
    name = crop[max(0, y - 2):y + th + 2, x:x + tw].copy()
    return (y, x, sc, signature(left, s), coarse_signature(left), (sc, t, y, x, None, left.copy(), name))


def _deaths(tracks: list, first_t: float, last_t: float, fps: float, s: float, sway: bool, cfg: dict) -> list[dict]:
    out = []
    for tr in sorted(tracks, key=lambda tr: tr.first_t):
        if tr.first_t <= first_t + 1e-6:
            continue          # already on screen when the clip starts: died before it
        if sway and tr.hits < 2 and tr.last_t < last_t - 1e-6:
            continue          # seen once (a half-drawn frame mid-animation)
        d = _finish_death(tr, fps, s, cfg)
        if d:
            out.append(d)
    out = _dedupe_deaths(out)
    for d in out:
        d.pop("_until", None)
    return out


def _finish_death(tr: Track, fps: float, s: float, cfg: dict) -> dict | None:
    """A death, or None when the line isn't surely mine. A wrong death would cut a kill
    streak in two, so a weak match needs my name read back by OCR."""
    if not tr.obs:
        return None
    conf = float(np.clip((tr.best - 0.50) / 0.25, 0, 1))
    if tr.hits >= 3:
        conf = min(1.0, conf + 0.15)
    if conf < 0.75:
        txt = ocr_line(prep_text(white_mask(tr.obs[0][6])))
        if fuzz.partial_ratio(cfg.get("player_name", "").lower(), txt.lower()) < 75:
            return None
        conf = max(conf, 0.8)
    # A squadmate's green or a teammate's blue name can match the template: only my own
    # name has the "▸" marker (see _finish_track).
    if np.median([team_coloured(o[6]) for o in tr.obs]) > 0.5 and not has_marker(tr.obs, s):
        return None
    return {"timestamp": round(max(0.0, tr.first_t - 0.5 / fps), 2), "detect_conf": round(conf, 2),
            "_until": tr.last_t}


def spawn_times(dark: list[float], fps: float) -> list[float]:
    """The start of each run of black samples: a spawn, where a new life begins."""
    out: list[float] = []
    for i, t in enumerate(dark):
        if i == 0 or t - dark[i - 1] > 1.5 / fps:
            out.append(round(t, 2))
    return out


def add_respawns(deaths: list[dict], spawns: list[float]):
    """Sets each death's "respawn": the spawn after it (and before the next death), else
    None: I was revived, or the clip ended first."""
    for i, d in enumerate(deaths):
        nxt = deaths[i + 1]["timestamp"] if i + 1 < len(deaths) else float("inf")
        d["respawn"] = next((t for t in spawns if d["timestamp"] < t < nxt), None)


def _dedupe_deaths(deaths: list[dict]) -> list[dict]:
    """One line seen as two (it was hidden a moment, or a swaying HUD moved it past the
    steady tracker's reach): drop a death that starts after an earlier one was last seen,
    within one line's lifetime. Two lines on screen together are two deaths."""
    out: list[dict] = []
    for d in deaths:
        if any(o["_until"] < d["timestamp"] + 0.25 and d["_until"] - o["timestamp"] <= LINE_LIFE for o in out):
            continue
        out.append(d)
    return out



KEEP_AFTER_MISS = 8.0   # s a line may go unseen (a feed line lives ~9 s; bright backgrounds hide it)
JOLT = 14               # px at 1080p: being hit or dying jolts the whole feed for a moment, any way (12 px seen);
                        # lines are 30 px apart, so a line seen just now is still told from the next
LINE_STAYS = 9.8        # s: lines seen well stay 9.3-9.7 s; what is in an older one's place is the next line
LINE_LIFE = 11.0        # s: no feed line stays longer (they last ~9.7 s); older tracks are finished


def hud_sways(steps: list) -> bool:
    """Does the HUD sway? `steps`: how far (frame px) lines that stayed put moved sideways
    from one sample to the next. A steady HUD: 75% of steps 0 px, 90% within 1 px; a
    swaying one: 1-4 px. In frame pixels, as matching is exact to about a pixel anyway."""
    if len(steps) < 20:
        return False
    return float(np.percentile(steps, 75)) >= 1.5 or float(np.percentile(steps, 90)) >= 2.5


def _add_hit(tr: "Track", hit, t: float, fine: bool):
    y, x, sc, fine_sig, coarse_sig, obs = hit
    tr.y, tr.x, tr.last_t = y, x, t
    tr.hits += 1
    tr.best = max(tr.best, sc)
    sig = fine_sig if fine else coarse_sig
    if sig is not None and (tr.sig is None or sc >= 0.6):
        tr.sig = sig
    if obs is not None:
        tr.obs.append(obs)
        tr.obs = sorted(tr.obs, key=lambda o: -o[0])[:6]


class SteadyTracker:
    """Tracking for a steady HUD. Feed lines never change order: older lines only move up
    and new ones enter at the bottom. So match tracks to hits top-down, each track taking
    the topmost compatible hit below the previous match; hits left over are new lines."""

    def __init__(self, s: float):
        self.s = s
        self.tol = int(5 * s)          # lines only ever move up (older lines expire above them)
        self.active: list[Track] = []
        self.done: list[Track] = []

    def _retire(self, t: float):
        """Finishes tracks whose line can't be on screen any more. Otherwise a track kept
        through a gap (KEEP_AFTER_MISS) could claim a newer line that scrolled into its place."""
        self.done += [tr for tr in self.active if t - tr.first_t > LINE_LIFE]
        self.active = [tr for tr in self.active if t - tr.first_t <= LINE_LIFE]

    def step(self, t: float, found: list):
        self._retire(t)
        tracks = sorted(self.active, key=lambda tr: tr.y)
        hit_track: dict[int, Track] = {}
        next_hit = 0
        for tr in tracks:
            for hi in range(next_hit, len(found)):
                if found[hi][0] > tr.y + self.tol:
                    break
                if self._continues(tr, found[hi], t):
                    hit_track[hi] = tr
                    next_hit = hi + 1
                    break
        self._jolted(t, found, tracks, hit_track)
        self._apply(t, found, hit_track, fine=False)

    def _continues(self, tr: Track, hit, t: float) -> bool:
        s = self.s
        dx, gap = hit[1] - tr.x, t - tr.last_t
        if t - tr.first_t < 1.0:
            ok = -int(3 * s) <= dx <= int(80 * s)          # still sliding in from the left
        else:
            # Settled lines keep their x; explosions shake the HUD by ~5 px for a
            # moment, so allow that for a line seen just now, not after a long gap.
            ok = abs(dx) <= int((6 if gap <= 1.0 else 3) * s)
        if ok and gap > 1.0 and abs(dx) > int(2 * s) + 1:
            sim = coarse_sim(hit[4], tr.sig) if tr.sig is not None and hit[4] is not None else 0.5
            ok = sim >= 0.3
        return ok

    def _jolted(self, t: float, found: list, tracks: list, hit_track: dict):
        """Being hit or dying jolts the whole feed further than that. Only for hits that would start
        a new line, and lines seen just now that have no hit and can still be there: on its own, the
        wider reach would let an old line claim a newer one that came into its place. Keeps the
        lines' order."""
        reach = int(JOLT * self.s)
        place = {id(tr): i for i, tr in enumerate(tracks)}
        for hi, (y, x, *_) in enumerate(found):
            if hi in hit_track:
                continue
            above = max((place[id(tr)] for h, tr in hit_track.items() if h < hi), default=-1)
            below = min((place[id(tr)] for h, tr in hit_track.items() if h > hi), default=len(tracks))
            for tr in tracks[above + 1:below]:
                if (t - tr.last_t <= 1.0 and t - tr.first_t <= LINE_STAYS
                        and y <= tr.y + reach and abs(x - tr.x) <= reach):
                    hit_track[hi] = tr
                    break

    def _apply(self, t: float, found: list, hit_track: dict, fine: bool):
        for hi, hit in enumerate(found):
            tr = hit_track.get(hi)
            if tr is None:
                tr = Track(y=hit[0], x=hit[1], first_t=t, last_t=t)
                self.active.append(tr)
            _add_hit(tr, hit, t, fine)
        still = []
        for tr in self.active:
            (still if t - tr.last_t <= KEEP_AFTER_MISS else self.done).append(tr)
        self.active = still

    def result(self) -> list:
        return self.done + self.active


class SwayingTracker(SteadyTracker):
    """Tracking for a swaying HUD: up to ~10 px sideways and ~6 px down between samples
    (lines are 30 px apart, so this stays unambiguous). Positions alone can't tell two of
    my lines apart then, so each sample's hits are matched to tracks as a whole, keeping
    their order and preferring pairs whose victim names look alike (see _match)."""

    def __init__(self, s: float):
        super().__init__(s)
        self.tol, self.sway = int(10 * s), int(14 * s)

    def step(self, t: float, found: list):
        self._retire(t)
        hits = [(f[0], f[1], f[2]) for f in found]
        sigs = [f[3] for f in found]
        hit_track = _match(sorted(self.active, key=lambda tr: tr.y), hits, sigs, t, self.s, self.tol, self.sway)
        self._apply(t, found, hit_track, fine=True)

NEW_LINE_COST = 0.3     # starting a new line instead of continuing one
UNKNOWN_LOOK = 0.2      # pair score when the lines' look can't be compared
INSERTED_LINE = 0.2     # extra cost for a new line above one that continues (they enter at the bottom)
WORST_PAIR = -0.25      # a possible pair never scores below this: looks only decide between
                        # tracks competing for a hit, never split a line (small text compares badly)


def _pair_score(tr: "Track", hit, sig, t: float, s: float, tol: int, sway: int) -> float | None:
    """How well a hit continues a track, or None if it can't."""
    y, x, sc = hit
    if y > tr.y + tol:
        return None                     # lines never move down (beyond HUD sway)
    dx = x - tr.x
    gap = t - tr.last_t
    young = t - tr.first_t < 1.0
    if young:
        if not -sway <= dx <= int(80 * s):        # still sliding in from the left
            return None
    else:
        # Settled lines keep their x apart from HUD sway. A weak track (one or two
        # sightings, maybe a false match) only takes a hit at its exact x after a gap.
        solid = tr.hits >= 3 and tr.best >= 0.7
        if abs(dx) > (sway if gap <= 1.0 or solid else int(3 * s)):
            return None
    if young:
        # A line still sliding and fading in changes its look too much to compare; it is
        # neutral, so an established line that looks right wins a contested hit.
        score = 0.0
    else:
        sim = sig_sim(sig, tr.sig)
        score = UNKNOWN_LOOK if sim is None else sim - SAME_LINE
    # Lines mostly stay put: moving (up only when the feed scrolls) costs a little, which
    # settles near-ties between look-alike lines. Sliding in from the left is expected.
    score -= (0.002 * (0 if young else abs(dx)) + 0.002 * max(0, y - tr.y) + 0.004 * max(0, tr.y - y)) / s
    return max(WORST_PAIR, score)


def _match(tracks: list, hits: list, sigs: list, t: float, s: float, tol: int, sway: int) -> dict:
    """Order-preserving assignment of hits to tracks (both sorted top-down), maximising the
    summed pair scores. New lines enter at the bottom, so a leftover hit above a matched one
    costs more. Returns {hit index: track}."""
    T, H = len(tracks), len(hits)
    tr_up, hit_up = tracks[::-1], list(range(H))[::-1]      # bottom-up
    dp: dict = {(0, 0, 0): 0.0}
    back: dict = {}

    def relax(state, val, prev, pair):
        if val > dp.get(state, -1e9):
            dp[state] = val
            back[state] = (prev, pair)

    for i in range(T + 1):
        for j in range(H + 1):
            for f in (0, 1):                 # f: a hit below has been matched already
                cur = dp.get((i, j, f))
                if cur is None:
                    continue
                if i < T:                                            # track unseen this sample
                    relax((i + 1, j, f), cur, (i, j, f), None)
                if j < H:                                            # hit starts a new line
                    cost = NEW_LINE_COST + (INSERTED_LINE if f else 0.0)
                    relax((i, j + 1, f), cur - cost, (i, j, f), None)
                if i < T and j < H:
                    hj = hit_up[j]
                    sc = _pair_score(tr_up[i], hits[hj], sigs[hj], t, s, tol, sway)
                    if sc is not None:
                        relax((i + 1, j + 1, 1), cur + sc, (i, j, f), (hj, tr_up[i]))
    state = max(((T, H, f) for f in (0, 1) if (T, H, f) in dp), key=lambda st: dp[st])
    out = {}
    while state != (0, 0, 0):
        prev, pair = back[state]
        if pair:
            out[pair[0]] = pair[1]
        state = prev
    return out


TEXT_SURE = 0.9   # a weapon-text read this confident is text even among icon lines


def settle_hud_text(kills: list[dict], reread=read_weapon):
    """The HUD setting (weapon icons or names) doesn't change within a clip, so settle each
    kill's `wtext` by the clip's majority:
    - most lines text (one read confidently, or the same each time): a line that couldn't be read (bright
      background) is text too, never an icon to match or group;
    - a few weak text reads among icon lines: OCR noise on icons ("[A]", "es"), so they are
      icon lines."""
    texts = [k for k in kills if k["wtext"]]
    if not texts:
        return
    if 2 * len(texts) >= len(kills) and any(k["wtext"]["conf"] >= 0.75 or k["wtext"].get("clear") for k in texts):
        for k in kills:
            if not k["wtext"]:
                k["wtext"] = reread(*k["_lines"], sure_text=True)
    elif 2 * len(texts) < len(kills) and not any(k["wtext"]["conf"] >= TEXT_SURE for k in texts):
        for k in texts:
            k["wtext"] = None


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
    # The game drew my own name green too until mid-2026, so a green or blue line is only
    # someone else's when it lacks the "▸" marker that only my own name gets.
    if np.median([team_coloured(o[6]) for o in tr.obs]) > 0.5 and not has_marker(tr.obs, s):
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
            "wtext": wtext, "_lines": (lines, name_w, s), "_until": tr.last_t}


MARKER_MIN_MEDIAN = 0.45   # median "▸" score over a line's sightings: my lines ~0.7, others ~0


def has_marker(obs: list, s: float) -> bool:
    """Do these sightings (their name crops start where the marker would be) show the "▸"
    marker drawn only in front of my own name?"""
    from .names import marker_template
    mk = marker_template(int(round(s * 1080)))
    k = tophat_kernel(int(round(s * 1080)))
    scores = []
    for o in obs:
        th = tophat(o[6], k)[:, :mk.shape[1] + int(6 * s)]
        if th.shape[0] >= mk.shape[0] and th.shape[1] >= mk.shape[1]:
            scores.append(float(cv2.matchTemplate(th, mk, cv2.TM_CCOEFF_NORMED).max()))
    return bool(scores) and float(np.median(scores)) >= MARKER_MIN_MEDIAN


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
    """Drop a kill that re-appears (same victim within 8 s) after the feed flickered: one
    line seen as two, one after the other. Lines on screen at the same time are different
    lines, and both together must fit in one line's lifetime; a later line with the same
    victim (downed, revived, killed again) is a kill of its own. (Victim names are read
    roughly, so they alone can't tell.)"""
    out: list[dict] = []
    for k in kills:
        dup = next((o for o in out if k["timestamp"] - o["timestamp"] < 8 and k["victim"] and o["victim"]
                    and o.get("_until", o["timestamp"]) < k["timestamp"] + 0.25
                    and k.get("_until", k["timestamp"]) - o["timestamp"] <= LINE_LIFE
                    and fuzz.ratio(k["victim"].lower(), o["victim"].lower()) >= 85), None)
        if dup:
            continue
        out.append(k)
    return out


def snapshot(path: str, t: float, out, width: int = 960):
    """The clip's picture at t, saved to out; a little earlier when the clip ends before t."""
    for at in (t, max(0.0, t - 0.5), max(0.0, t - 1.0)):
        p = subprocess.run([find_tool("ffmpeg"), "-v", "quiet", "-nostdin", "-ss", f"{at:.3f}", "-i", path,
                            "-frames:v", "1", "-vf", f"scale={width}:-2", "-f", "image2pipe", "-vcodec", "mjpeg",
                            "-q:v", "4", "-"], capture_output=True,
                           creationflags=program_flags())
        if p.stdout:
            img = cv2.imdecode(np.frombuffer(p.stdout, np.uint8), cv2.IMREAD_COLOR)
            if img is not None:
                atomic_imwrite(out, img, [cv2.IMWRITE_JPEG_QUALITY, 85])
                return True
    return False
