"""Small Tesseract wrapper (CLI via stdin/stdout, no extra Python package)."""
from __future__ import annotations

import subprocess

import cv2
import numpy as np

from .util import find_tool


def ocr_line(img: np.ndarray, whitelist: str | None = None, psm: int = 7) -> str:
    """OCR a single text line. `img` should be dark text on a light background."""
    if img is None or img.size == 0:
        return ""
    ok, png = cv2.imencode(".png", img)
    cmd = [find_tool("tesseract"), "stdin", "stdout", "--psm", str(psm), "-l", "eng"]
    if whitelist:
        cmd += ["-c", f"tessedit_char_whitelist={whitelist}"]
    p = subprocess.run(cmd, input=png.tobytes(), capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return p.stdout.decode("utf-8", "replace").strip()


def prep_text(mask_or_gray: np.ndarray, scale: float = 3.0) -> np.ndarray:
    """Turn a white-text mask/gray crop into black text on white, upscaled, with a margin."""
    g = mask_or_gray
    if g.ndim == 3:
        g = cv2.cvtColor(g, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    g = 255 - g
    return cv2.copyMakeBorder(g, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
