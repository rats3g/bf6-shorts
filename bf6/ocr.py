"""Small Tesseract wrapper (CLI via stdin/stdout, no extra Python package)."""
from __future__ import annotations

import os
import subprocess

import cv2
import numpy as np

from .util import find_tool


def _tesseract(img: np.ndarray, *args: str) -> str:
    """What Tesseract prints for a picture. It gets one thread: several at once (clips are analyzed in
    parallel) otherwise wait for each other's threads, and take minutes for what one reads in seconds."""
    ok, png = cv2.imencode(".png", img)
    p = subprocess.run([find_tool("tesseract"), "stdin", "stdout", *args], input=png.tobytes(), capture_output=True,
                       env={**os.environ, "OMP_THREAD_LIMIT": "1"},
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return p.stdout.decode("utf-8", "replace")


def ocr_line(img: np.ndarray, whitelist: str | None = None, psm: int = 7) -> str:
    """OCR a single text line. `img` should be dark text on a light background."""
    if img is None or img.size == 0:
        return ""
    only = ["-c", f"tessedit_char_whitelist={whitelist}"] if whitelist else []
    return _tesseract(img, "--psm", str(psm), "-l", "eng", *only).strip()


def prep_text(mask_or_gray: np.ndarray, scale: float = 3.0) -> np.ndarray:
    """Turn a white-text mask/gray crop into black text on white, upscaled, with a margin."""
    g = mask_or_gray
    if g.ndim == 3:
        g = cv2.cvtColor(g, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    g = 255 - g
    return cv2.copyMakeBorder(g, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)


def ocr_words(img: np.ndarray, psm: int = 7) -> list[tuple[str, int, int, int, int, float]]:
    """OCR a line and return its words as (text, left, top, width, height, confidence),
    in the coordinates of `img`."""
    if img is None or img.size == 0:
        return []
    words = []
    for line in _tesseract(img, "--psm", str(psm), "-l", "eng", "tsv").splitlines()[1:]:
        f = line.split("\t")
        if len(f) < 12 or not f[11].strip():
            continue
        try:
            words.append((f[11].strip(), int(f[6]), int(f[7]), int(f[8]), int(f[9]), float(f[10])))
        except ValueError:
            continue
    return words
