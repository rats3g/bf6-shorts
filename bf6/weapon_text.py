"""Weapon names written in the kill feed.

BF6 can show the weapon as text instead of an icon (a HUD option):
"▸ Fluffalufugas [M67] 0HTL". The name is in brackets, in the killer's colour, between the
killer and the red victim name. Lines are read one by one, so clips with icons, with
text, or with both work the same; a line with no bracketed text is an icon line.

A read is snapped to assets/weapons.txt (aliases first, then a close spelling). A name
that isn't in the list is kept as the game wrote it, with low confidence, so it shows up
in the low-confidence review.
"""
from __future__ import annotations

import re
from collections import Counter

import cv2
import numpy as np
from rapidfuzz import fuzz

from .ocr import ocr_line, prep_text

# "[...]" as Tesseract reads it: brackets sometimes come out as ( ) or { }.
BRACKET = re.compile(r"[\[\(\{]\s*([^\[\]\(\)\{\}]{1,30}?)\s*[\]\)\}]")
TEXT_W = 260            # px at 1080p after the name: the longest "[weapon]" plus a margin
SNAP_MIN = 80           # fuzzy ratio to snap a read to a listed weapon name
READS = 4               # observations read per kill at most


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 .\-/]", "", text)).strip()


def read_groups(line: np.ndarray, name_w: int, s: float) -> list[str]:
    """OCR the part of a feed line after the killer's name; return the bracketed texts.
    `line` starts 6*s px left of the name (as detect.py saves it)."""
    from .detect import red_mask, tophat, tophat_kernel

    rest = line[:, int(6 * s) + name_w:][:, :int(TEXT_W * s)]
    if rest.shape[1] < 8:
        return []
    th = tophat(rest, tophat_kernel(int(round(s * 1080))))
    # The victim's name is red; drop it so only the killer-coloured text is read.
    red = cv2.dilate((red_mask(rest) > 0).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    th[red] = 0
    if th.max() == 0:
        return []
    img = cv2.normalize(th, None, 0, 255, cv2.NORM_MINMAX)
    txt = ocr_line(prep_text(img, float(np.clip(3 / s, 3, 5))))
    return [g for g in (m.group(1) for m in BRACKET.finditer(txt)) if _norm(g)]


def snap(raw: str) -> tuple[str, float]:
    """(weapon name, quality 0..1) for a bracketed read."""
    from .weapons import aliases, weapon_list

    al = aliases()
    if raw.strip().lower() in al:
        return al[raw.strip().lower()], 1.0
    n = _norm(raw)
    names = [w for w in weapon_list() if w not in ("not a kill", "unknown")]
    best, ratio = None, 0.0
    for w in names:
        r = fuzz.ratio(_norm(w), n)
        if r > ratio:
            best, ratio = w, r
    if best and ratio >= 100:
        return best, 1.0
    if best and ratio >= SNAP_MIN:
        return best, 0.85
    return _clean(raw), 0.5


def read_weapon(lines: list[np.ndarray], name_w: int, s: float, sure_text: bool = False) -> dict | None:
    """Read the weapon from up to READS observations of one feed line (best first).
    Returns {"weapon", "text", "conf"}, or None for an icon line. With `sure_text` (other
    lines of the clip were text) an unreadable line still counts as text."""
    votes: list[tuple[str, float, str]] = []
    tries = 0
    for line in lines[:READS]:
        tries += 1
        groups = read_groups(line, name_w, s)
        if groups:
            # A clan tag is bracketed too ("Name [TAG] [weapon]"): take the group that
            # looks most like a weapon.
            raw = max(groups, key=lambda g: snap(g)[1])
            name, q = snap(raw)
            votes.append((name, q, raw))
        elif not votes and tries >= 2 and not sure_text:
            return None                    # two reads without "[...]": an icon line
        if len(votes) >= 2 and votes[0][0] == votes[1][0] and tries == 2:
            break                          # two agreeing reads are enough
    if not votes:
        return {"weapon": "unknown", "text": "?", "conf": 0.3} if sure_text else None
    count = Counter(v[0] for v in votes)
    name, n = max(count.items(), key=lambda kv: (kv[1], sum(v[1] for v in votes if v[0] == kv[0])))
    quality = max(v[1] for v in votes if v[0] == name)
    raw = Counter(v[2] for v in votes if v[0] == name).most_common(1)[0][0]
    conf = quality * n / len(votes)
    if len(votes) == 1:
        conf = min(conf, 0.9)
    return {"weapon": name, "text": _clean(raw) or "?", "conf": round(conf, 2)}
