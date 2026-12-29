"""How the texts on a short look: their fonts and colors, and the picture a watermark can be.

The build (build.cut_filters) and the pages (web/style.js) both go by what is here, so the preview
shows what gets built: the same fonts (web/fonts, also the thumbnail's), the same characters
drawn in them, and the same reading of a picture.
"""
from __future__ import annotations

import hashlib
import math
import re
import struct
from functools import lru_cache
from pathlib import Path

from .util import ROOT, imread

WEB_FONTS = Path(__file__).resolve().parent / "web" / "fonts"
STANDARD = "Standard"       # the PC's own: build.FONT_CANDIDATES (Segoe UI Bold on Windows)
FONTS = ["Roboto", "Open Sans", "Montserrat", "Oswald", "Anton", "Bebas Neue", "Bangers"]   # web/fonts/
WHITE = "#ffffff"
# The characters every one of FONTS has (they are cut down to the Latin ones). A text with another
# one is drawn in the standard font: ffmpeg would draw a box for it. Also a JavaScript pattern.
FONT_CHARS = (r"^[\n -~\u00a0-\u00ac\u00ae-\u00ff\u0131\u0152\u0153\u02c6\u02da\u02dc\u2013\u2014\u2018-\u201a"
              r"\u201c-\u201e\u2022\u2026\u2039\u203a\u2044\u20ac\u2122\u2212]*$")
PICTURES = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
PICTURE_SIZE = 120          # a picture's height in pixels at 1080p
# Settings styles didn't have up to v0.12, with the values that look the same as without them.
ADDED = {"font": STANDARD, "color": WHITE, "picture": None, "picture_size": PICTURE_SIZE}

# Subtitles (bf6/speech.py): two voices, each with the track it's on, a color and a place of its own, so that two people
# talking at once are two lines that don't jump. The bottom of a Short is under YouTube's own texts, about a fifth of it.
VOICES = ("voice_1", "voice_2")
SUBTITLES = {"enabled": False, "size": 52, "font": STANDARD,
             "voice_1": {"track": "Mic", "color": "#ffd54a", "position": "bottom", "margin": {"x": 70, "y": 440}},
             "voice_2": {"track": "Discord", "color": "#6ec1ff", "position": "bottom", "margin": {"x": 70, "y": 600}}}


def subtitles(style: dict) -> dict:
    """A style's subtitle settings, each there."""
    own = style.get("subtitles") or {}
    out = {**SUBTITLES, **{k: v for k, v in own.items() if v is not None}}
    for v in VOICES:
        out[v] = {**SUBTITLES[v], **{k: x for k, x in (own.get(v) or {}).items() if x is not None}}
        m = out[v]["margin"]
        out[v]["margin"] = {"x": m.get("x", 0), "y": m.get("y", 0)} if isinstance(m, dict) else {"x": m, "y": m}
    return out


def as_before(cfg):
    """A title card's, kill counter's or watermark's settings without the ADDED ones that change
    nothing: cuts rendered before those existed keep their names (build.cut_file)."""
    if not isinstance(cfg, dict):
        return cfg
    def same(k, v) -> bool:
        if k == "picture_size" and not cfg.get("picture"):
            return True
        return k in ADDED and (v in (None, ADDED[k]) or k == "color" and str(v).lower() == WHITE)
    return {k: v for k, v in cfg.items() if not same(k, v)}


# ---------------------------------------------------------------- fonts and colors
def font_file(font: str) -> Path:
    """The font for ffmpeg. The pages use the .woff2 it was unpacked from: the Windows ffmpeg crashes on those."""
    return WEB_FONTS / f"{font.lower().replace(' ', '-')}.ttf"


def font_for(cfg: dict, text: str) -> str:
    """The font a text is drawn in: the chosen one, or STANDARD when that lacks one of its characters."""
    font = cfg.get("font") or STANDARD
    if font != STANDARD and font not in FONTS:
        raise SystemExit(f"Unknown font {font!r} in the style; use one of {', '.join([STANDARD, *FONTS])}")
    return font if re.search(FONT_CHARS, text) else STANDARD


@lru_cache(maxsize=16)
def _advances(path: str, mtime: int) -> dict[int, int]:
    """How wide a font's characters are, in thousandths of its size: {code point: width}. Of a TrueType or OpenType
    file's own tables; {} for one that has them some other way."""
    try:
        data = Path(path).read_bytes()
        at = struct.unpack(">I", data[12:16])[0] if data[:4] == b"ttcf" else 0       # a collection: its first font
        tables = {data[i:i + 4]: struct.unpack(">I", data[i + 8:i + 12])[0]
                  for i in range(at + 12, at + 12 + 16 * struct.unpack(">H", data[at + 4:at + 6])[0], 16)}
        em, = struct.unpack(">H", data[tables[b"head"] + 18:][:2])
        n, = struct.unpack(">H", data[tables[b"hhea"] + 34:][:2])
        wide = [struct.unpack(">H", data[tables[b"hmtx"] + 4 * g:][:2])[0] for g in range(n)]
        cmap, out = tables[b"cmap"], {}
        for i in range(struct.unpack(">H", data[cmap + 2:cmap + 4])[0]):
            sub = cmap + struct.unpack(">I", data[cmap + 4 + 8 * i + 4:][:4])[0]
            if struct.unpack(">H", data[sub:sub + 2])[0] != 4:         # the format every font has for these characters
                continue
            segs = struct.unpack(">H", data[sub + 6:sub + 8])[0] // 2
            part = lambda k, sign="H": struct.unpack(f">{segs}{sign}", data[sub + 14 + 2 * segs * k + (2 if k else 0):][:2 * segs])  # noqa: E731, B023
            for j, (end, start, delta, ro) in enumerate(zip(part(0), part(1), part(2, "h"), part(3))):
                for c in range(start, min(end, 0xFFFE) + 1):
                    g = c
                    if ro:
                        where = sub + 16 + 6 * segs + 2 * j + ro + 2 * (c - start)
                        g, = struct.unpack(">H", data[where:where + 2])
                    if g or not ro:
                        out[c] = math.floor(wide[min((g + delta) % 65536, n - 1)] * 1000 / em + 0.5)
            return out
    except (OSError, KeyError, IndexError, struct.error):
        pass
    return {}


def advances(path) -> dict[int, int]:
    return _advances(str(path), Path(path).stat().st_mtime_ns)


def ranges(chars) -> str:
    """Characters (code points) as what goes between the [ ] of a JavaScript regular expression: "\\u{20}-\\u{7e}"."""
    out: list[list[int]] = []
    for c in sorted(chars):
        if out and c == out[-1][1] + 1:
            out[-1][1] = c
        else:
            out.append([c, c])
    return "".join(f"\\u{{{a:x}}}-\\u{{{b:x}}}" for a, b in out)


def wrap(text: str, wide: dict[int, int], room: int) -> list[str]:
    """The rows of a subtitle: as few as fit in `room` (thousandths of the text's size), and about as long as each other.
    A word that doesn't fit is a row of its own. (web/style.js wrapRows is the same: whole numbers, so both pages and build
    break a text at the same words.)"""
    words = text.split()
    size = [sum(wide.get(ord(c), 600) for c in w) for w in words]
    space = wide.get(32, 250)

    def rows(limit: int) -> list[str]:
        out, length = [], 0
        for w, n in zip(words, size):
            if out and length + space + n <= limit:
                out[-1].append(w)
                length += space + n
            else:
                out.append([w])
                length = n
        return [" ".join(r) for r in out]
    best = rows(room)
    lo, hi = max(size, default=0), room
    while lo < hi:                      # the narrowest that takes no more rows
        mid = (lo + hi) // 2
        if len(rows(mid)) <= len(best):
            hi = mid
        else:
            lo = mid + 1
    return rows(hi) if hi <= room else best


def color(cfg: dict) -> str:
    c = str(cfg.get("color") or WHITE).lower()
    if not re.fullmatch("#[0-9a-f]{6}", c):
        raise SystemExit(f"Unknown color {cfg['color']!r} in the style; write it like '#ffd54a'")
    return c


def colored(style: dict) -> bool:
    """Something on the picture has a color: its exact shade depends on how the video codes colors."""
    ov = style.get("overlays") or {}
    wm = ov.get("watermark") or {}
    return bool(wm.get("picture")) or any(color(c or {}) != WHITE for c in (style.get("title_cards"), ov.get("kill_counter"), wm))


# ---------------------------------------------------------------- a picture as the watermark
class NoPicture(ValueError):
    """The picture can't be used; the message says why."""


def _stamp(path) -> tuple[str, int, int]:
    p = Path(str(path))
    p = p if p.is_absolute() else ROOT / p
    if p.suffix.lower() not in PICTURES:
        raise NoPicture(f"{path} isn't a PNG, JPG, WebP or BMP picture")
    if not p.is_file():
        raise NoPicture(f"no file {path}")
    st = p.stat()
    return str(p), st.st_mtime_ns, st.st_size


@lru_cache(maxsize=4)
def _pixels(path: str, mtime: int, size: int):
    import cv2
    try:
        img = imread(path, cv2.IMREAD_UNCHANGED)
        if img is not None and not (img.ndim == 3 and img.shape[2] == 4):
            img = imread(path, cv2.IMREAD_COLOR)            # turned upright, as a phone's photo says
    except (cv2.error, OSError):
        img = None
    if img is None:
        raise NoPicture(f"{path} can't be read as a picture")
    if img.dtype != "uint8":
        img = (img // 257).astype("uint8")                  # 16 bits per color
    return img if img.shape[2] == 4 else cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)


@lru_cache(maxsize=16)
def _hash(path: str, mtime: int, size: int) -> str:
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()


def picture(path):
    """The picture's pixels, blue, green, red and alpha. Raises NoPicture."""
    return _pixels(*_stamp(path))


def picture_hash(path) -> str:
    return _hash(*_stamp(path))


def picture_png(path) -> bytes:
    """For the pages: exactly what the build puts on the video, whatever the file's own format."""
    import cv2
    return cv2.imencode(".png", picture(path))[1].tobytes()


def picture_scaled(path, height: int, opacity: float):
    """The picture at a height, see-through by opacity. Scaled with its colors weighed by alpha, as
    browsers do: what is under the transparent parts (often black) would give it a dark edge."""
    import cv2
    import numpy as np
    img = picture(path).astype(np.float32)
    h, w = img.shape[:2]
    height = max(1, height)
    img[:, :, :3] *= img[:, :, 3:] / 255
    img = cv2.resize(img, (max(1, round(w * height / h)), height), interpolation=cv2.INTER_AREA if height < h else cv2.INTER_LINEAR)
    img[:, :, :3] /= np.maximum(img[:, :, 3:], 1e-3) / 255
    img[:, :, 3] *= opacity
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)
