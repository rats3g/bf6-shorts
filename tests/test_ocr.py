"""Reading text with Tesseract (bf6/ocr.py)."""
from __future__ import annotations

import os
import subprocess

import cv2
import numpy as np
import pytest

from bf6 import ocr


def written(text: str) -> np.ndarray:
    img = np.zeros((30, 300, 3), np.uint8)
    cv2.putText(img, text, (5, 21), cv2.FONT_HERSHEY_DUPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
    return ocr.prep_text(img)


@pytest.mark.media
def test_a_line_and_its_words():
    img = written("Night Owl 77")
    assert ocr.ocr_line(img) == "Night Owl 77"
    words = ocr.ocr_words(img)
    assert [w[0] for w in words] == ["Night", "Owl", "77"]
    left = [w[1] for w in words]
    assert left == sorted(left) and 12 <= left[0] <= 40                # where they are in the picture given
    assert ocr.ocr_line(img, whitelist="0123456789").replace(" ", "").isdigit()


def test_nothing_to_read():
    for img in (None, np.zeros((0, 10), np.uint8)):
        assert ocr.ocr_line(img) == "" and ocr.ocr_words(img) == []


def test_text_is_read_dark_on_light_with_a_margin():
    out = ocr.prep_text(np.full((10, 20), 255, np.uint8), scale=2)
    assert out.shape == (20 + 24, 40 + 24) and out[0, 0] == 255 and out[22, 30] == 0


def test_each_read_keeps_to_one_thread(monkeypatch):
    """Two clips are analyzed at once: Tesseracts with a thread per core each took minutes, not seconds."""
    seen = []
    monkeypatch.setattr(ocr, "find_tool", lambda name: name)
    monkeypatch.setattr(subprocess, "run", lambda cmd, env=None, **kw: seen.append(env) or subprocess.CompletedProcess(cmd, 0, b"", b""))
    img = np.zeros((10, 10), np.uint8)
    ocr.ocr_line(img)
    ocr.ocr_words(img)
    assert [(env or {}).get("OMP_THREAD_LIMIT") for env in seen] == ["1", "1"]
    assert all(env.get("PATH") == os.environ.get("PATH") for env in seen)
