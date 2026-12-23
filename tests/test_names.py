"""The player's name template (bf6/names.py): finding the name in the kill feed and saving it."""
from __future__ import annotations

import shutil

import cv2
import numpy as np
import pytest

from bf6 import names as N
from bf6 import weapons as W
from conftest import REPO


@pytest.fixture
def built(monkeypatch, tmp_path):
    """An empty folder for name templates, in one whose name isn't ASCII."""
    d = tmp_path / "Größe" / "names"
    d.mkdir(parents=True)
    monkeypatch.setattr(N, "BUILT", d)
    monkeypatch.setattr(W, "_NAME_TPLS", None)
    yield d
    W._NAME_TPLS = None


def template(h: int = 20, w: int = 90) -> np.ndarray:
    img = np.zeros((h, w), np.uint8)
    cv2.putText(img, "Tester", (4, h - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, 255, 1, cv2.LINE_AA)
    return img


def save(folder, name: str, img: np.ndarray):
    (folder / name).write_bytes(cv2.imencode(".png", img)[1].tobytes())


def test_templates_in_a_folder_whose_name_isnt_ascii(built, monkeypatch, tmp_path):
    """OpenCV on Windows opens no such path: C:\\Users\\Jörg\\... had no kill detected."""
    real = cv2.imread
    monkeypatch.setattr(cv2, "imread", lambda p, *a: real(p, *a) if str(p).isascii() else None)
    shutil.copytree(REPO / "assets", tmp_path / "Größe" / "assets")
    monkeypatch.setattr(N, "ASSETS", tmp_path / "Größe" / "assets")
    save(built, "Tester_1080.png", template())
    assert N.marker_template(1080).ndim == 2
    assert np.array_equal(N.template_for("Tester", 1080), template())
    W.shows_my_name(np.zeros((30, 150, 3), np.uint8))
    assert len(W._NAME_TPLS) == 3         # the marker, the name, and the name's end
