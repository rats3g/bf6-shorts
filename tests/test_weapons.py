"""Naming weapons from kill-feed icons: matching that tolerates where the icon sits, which crops
become icons, faint crops never named for sure, and the check on kills with a known weapon."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from bf6 import weapons as W
from bf6.util import ROOT
from conftest import delete

REPO = Path(__file__).resolve().parent.parent


def icon(shape: str, x: int = 20, bg: int = 30, seed: int = 0, barrel: int = 70) -> np.ndarray:
    """A kill-feed crop: a pale weapon-like shape at column x over a background of level bg."""
    rng = np.random.default_rng(seed)
    img = rng.integers(max(0, bg - 10), bg + 10, (30, 150, 3), dtype=np.uint8)
    white = (235, 235, 235)
    if shape == "rifle":
        cv2.rectangle(img, (x, 12), (x + barrel, 17), white, -1)
        cv2.rectangle(img, (x + 25, 17), (x + 32, 27), white, -1)
    elif shape == "smg":
        cv2.rectangle(img, (x, 10), (x + 45, 17), white, -1)
        cv2.rectangle(img, (x + 8, 17), (x + 16, 27), white, -1)
        cv2.rectangle(img, (x + 30, 17), (x + 36, 25), white, -1)
    return img


def test_an_icon_that_starts_further_along_the_line_still_matches():
    a, b = W.feature(icon("rifle", x=8)), W.feature(icon("rifle", x=30, seed=1))
    assert W.similarity(a, b) >= W.MATCH_OK
    assert W.similarity(a, W.feature(icon("smg", x=8, seed=2))) < W.MATCH_OK


def test_faint_crops_are_not_named_for_sure():
    templates = [("SCW-10", W.feature(icon("rifle")), 1.0, Path("SCW-10.png"))]
    clear, faint = icon("rifle", seed=3), icon("rifle", bg=200, seed=4)
    assert W.contrast(clear) >= W.ICON_CONTRAST_MIN > W.contrast(faint)
    r = {"weapon": "", "method": "", "confidence": "0.90", "detect_conf": "0.90"}
    assert W.match_icon(r, clear, templates) == "SCW-10" and float(r["confidence"]) >= 0.7
    r = dict(r, weapon="", confidence="0.90")
    if W.match_icon(r, faint, templates):
        assert float(r["confidence"]) < 0.7      # named only as a guess: you're asked


def test_pick_icons_keeps_clear_typical_examples_without_near_copies():
    ex = [("SCW-10", W.feature(icon("rifle", seed=i, barrel=60 + 4 * i)), W.contrast(icon("rifle", seed=i)))
          for i in range(6)]
    ex.append(("SCW-10", W.feature(icon("rifle", seed=9)), 40.0))            # faint: never an icon
    ex.append(("SCW-10", ex[0][1].copy(), ex[0][2]))                         # a copy of the first
    picked = W.pick_icons(ex, per_weapon=12)
    assert 6 not in picked and not {0, 7} <= set(picked)
    assert len(W.pick_icons(ex, per_weapon=2)) == 2


@pytest.fixture
def library():
    def clean():
        for p in ("work", "icons"):
            shutil.rmtree(ROOT / p, ignore_errors=True)
        delete(ROOT / "kills.csv")
    clean()
    yield ROOT
    clean()


def test_only_weapons_you_named_add_icons(library):
    import csv
    from bf6 import kills as K
    from bf6.util import atomic_imwrite

    rows = []
    for t, manual, shape in ((10.0, "true", "rifle"), (20.0, "false", "smg"), (30.0, "true", "rifle")):
        atomic_imwrite(K.crop_path("c1", t), icon(shape, x=20 + int(t) // 10, seed=int(t)))
        rows.append({"clip": "c1", "timestamp": f"{t:.2f}", "recorded_at": "", "weapon": "SCW-10",
                     "method": "manual" if manual == "true" else "icon-match", "confidence": "0.95",
                     "manual": manual, "victim": "x", "detect_conf": "0.95", "weapon_text": ""})
    with open(library / "kills.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, K.FIELDS)
        w.writeheader()
        w.writerows(rows)
    W.save_template("SCW-10", icon("rifle", seed=99))
    W.enrich_templates()
    feats = [t[1] for t in W.load_templates()]
    smg = W.feature(icon("smg", x=22, seed=20))
    assert all(W.similarity(smg, f) < 0.9 for f in feats)    # the tool's own (wrong) guess taught nothing


def test_the_weapon_check_names_no_kill_wrongly():
    """dev/eval_weapons.py on the kills with a known weapon: a fresh start names none wrongly."""
    import os
    env = {k: v for k, v in os.environ.items() if k != "BF6_ROOT"}    # the program's assets/
    out = subprocess.run([sys.executable, str(REPO / "dev" / "eval_weapons.py")], capture_output=True, text=True,
                         cwd=REPO, env=env)
    assert out.returncode == 0, out.stdout + out.stderr


def test_a_crop_showing_my_name_is_no_icon():
    """A crop window that started too early shows "▸ <my name>": never an icon or a sure name."""
    from bf6.names import marker_template

    (ROOT / "assets").mkdir(exist_ok=True)
    shutil.copy(REPO / "assets" / "marker_1080.png", ROOT / "assets" / "marker_1080.png")
    W._NAME_TPLS = None
    img = icon("rifle", seed=5)
    assert W.icon_quality(img) >= W.ICON_CONTRAST_MIN
    mk = marker_template(1080)
    early = icon("rifle", x=60, seed=6)
    early[5:5 + mk.shape[0], 4:4 + mk.shape[1]] = np.where(mk[..., None] > 100, 235, early[5:5 + mk.shape[0], 4:4 + mk.shape[1]])
    try:
        assert W.shows_my_name(early) and W.icon_quality(early) == 0.0
        assert not W.shows_my_name(img)
    finally:
        shutil.rmtree(ROOT / "assets", ignore_errors=True)
        W._NAME_TPLS = None


def test_odd_crops_from_one_clip_do_not_vouch_for_each_other():
    good = [("SCW-10", W.feature(icon("rifle", seed=i, barrel=62 + 3 * i)), 200.0, f"clip{i}") for i in range(4)]
    odd = [("SCW-10", W.feature(icon("smg", seed=10 + i, x=20 + 2 * i)), 200.0, "odd") for i in range(3)]
    picked = W.pick_icons(good + odd, per_weapon=4)
    assert sorted(picked) == [0, 1, 2, 3]


def _icons(files: dict[str, bytes]):
    (ROOT / "icons").mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (ROOT / "icons" / name).write_bytes(data)


def _on_disk() -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in (ROOT / "icons").iterdir()}


def test_renaming_onto_a_weapon_with_a_gap_in_its_icons_loses_none(library):
    """X.png and X (3).png (X (2) deleted): Y's icons fill the gap and go after, never over X (3)."""
    _icons({"X.png": b"x1", "X (3).png": b"x3", "Y.png": b"y1", "Y (2).png": b"y2", "Y (3).png": b"y3"})
    assert W.move_icons("Y", "X") == [("Y.png", "X (2).png"), ("Y (2).png", "X (4).png"), ("Y (3).png", "X (5).png")]
    got = _on_disk()
    assert sorted(got.values()) == [b"x1", b"x3", b"y1", b"y2", b"y3"]          # nothing lost
    assert got["X.png"] == b"x1" and got["X (3).png"] == b"x3"                   # X's own untouched
    assert got == {"X.png": b"x1", "X (2).png": b"y1", "X (3).png": b"x3", "X (4).png": b"y2", "X (5).png": b"y3"}


def test_renaming_a_weapon_to_itself_changes_no_icon(library):
    _icons({"X.png": b"x1", "X (3).png": b"x3"})
    W.move_icons("X", "X")
    assert _on_disk() == {"X.png": b"x1", "X (3).png": b"x3"}


def test_renaming_only_the_case_of_a_weapon_keeps_its_numbers(library):
    _icons({"x.png": b"x1", "x (3).png": b"x3"})
    W.move_icons("x", "X")
    assert _on_disk() == {"X.png": b"x1", "X (3).png": b"x3"}


@pytest.mark.skipif(sys.platform == "win32", reason="there x.png and X.png are one file")
def test_two_spellings_that_differ_in_case_lose_no_icon(library):
    _icons({"x.png": b"x1", "x (2).png": b"x2", "X.png": b"X1"})
    W.move_icons("x", "X")
    assert _on_disk() == {"X.png": b"X1", "X (2).png": b"x1", "X (3).png": b"x2"}


def test_one_icon_that_cant_be_renamed_renames_none(library, monkeypatch):
    _icons({"Y.png": b"y1", "Y (2).png": b"y2", "X.png": b"x1"})
    before, rename = _on_disk(), W.os.rename

    def refuse(a, b):
        if a.name == "Y (2).png":
            raise OSError("in use")
        rename(a, b)
    monkeypatch.setattr(W.os, "rename", refuse)
    with pytest.raises(OSError, match="in use"):
        W.move_icons("Y", "X")
    assert _on_disk() == before


def test_renaming_onto_a_weapon_without_icons_keeps_their_order(library):
    _icons({"Y.png": b"y1", "Y (2).png": b"y2", "Y (3).png": b"y3", "Y (10).png": b"y10"})
    assert len(W.move_icons("Y", "X")) == 4
    assert _on_disk() == {"X.png": b"y1", "X (2).png": b"y2", "X (3).png": b"y3", "X (4).png": b"y10"}


def test_renaming_a_weapon_with_icons_of_the_old_names(library):
    _icons({"Y.png": b"y1", "Y~2.png": b"y2", "Y~3.png": b"y3"})
    assert len(W.move_icons("Y", "X")) == 3
    assert _on_disk() == {"X.png": b"y1", "X (2).png": b"y2", "X (3).png": b"y3"}
