"""How the texts on a short look: their fonts and colors, and the picture a watermark can be.

The build (build.cut_filters) and the pages (web/style.js) both go by what is here, so the preview
shows what gets built: the same fonts (web/fonts, also the thumbnail's), the same characters
drawn in them, and the same reading of a picture.
"""
from __future__ import annotations

import hashlib
import re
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
