"""The texts' fonts and colors, and a picture as the watermark (bf6/looks.py), without ffmpeg."""
from __future__ import annotations

import hashlib
import json
import re

import cv2
import numpy as np
import pytest
import yaml

from bf6 import build as B
from bf6 import looks as L
from bf6 import presets as P
from bf6.util import ROOT
from conftest import REPO

SEG = {"src_id": "clip", "in": 7.0, "out": 12.0, "label": "triple", "weapons": "M4A1", "kill_times": [10.0],
       "counter_offset": 0, "audio": [1]}
ALL_ON = {"title_cards": {"enabled": True, "text": "{label}"},
          "overlays": {"kill_counter": {"enabled": True}, "watermark": {"text": "me", "size": 40}}}


@pytest.fixture
def logo():
    """logo.png in the data folder: a red half, and a transparent one that is green underneath."""
    img = np.zeros((40, 80, 4), np.uint8)
    img[:, :40], img[:, 40:] = (0, 0, 255, 255), (0, 255, 0, 0)
    f = ROOT / "logo.png"
    cv2.imwrite(str(f), img)
    yield f
    f.unlink(missing_ok=True)


def style(**looks) -> dict:
    """ALL_ON with looks on every text."""
    ov = ALL_ON["overlays"]
    return {"title_cards": {**ALL_ON["title_cards"], **looks},
            "overlays": {"kill_counter": {**ov["kill_counter"], **looks}, "watermark": {**ov["watermark"], **looks}}}


def test_styles_without_a_font_or_color_keep_their_rendered_cuts():
    """The names v0.12 gave them: a rendered cut can be the only copy of a clip that's gone."""
    shipped = yaml.safe_load((REPO / "styles" / "vertical-1080p.yaml").read_text(encoding="utf-8"))
    assert B.cut_file(SEG, shipped).stem == "1174c1bf3b00ece6"
    assert B.cut_file(SEG, ALL_ON).stem == "67436417601b10bd"
    # Saved since then, with the new settings written out as they were all along.
    written = style(font="Standard", color="#FFFFFF")
    written["overlays"]["watermark"].update(picture=None, picture_size=200)
    assert B.cut_file(SEG, written).stem == "67436417601b10bd"
    assert B.cut_file(SEG, style(font=None, color=None)).stem == "67436417601b10bd"
    # And the video built from it isn't out of date (shorts.fingerprint).
    for s in (ALL_ON, written):
        assert hashlib.sha1(P.build_settings(s).encode()).hexdigest()[:16] == "8a4b9386bc3d4077"


def test_the_medals_settings_only_count_where_they_do_something():
    def name(**out):
        return B.cut_file(SEG, {"output": {"width": 1080, "height": 1920, **out}}).stem
    for framing in ("crop", "crop-feed", "blur"):
        assert name(framing=framing) == name(framing=framing, medals_width=0.5, medals_top=0.2)
    assert len({name(framing="crop"), name(framing="crop-medals"), name(framing="crop-medals", medals_top=0.2)}) == 3


def test_the_medals_show_after_each_kill():
    assert B.medal_times([]) == [] == B.medal_times([-3.7])
    # Before the cut starts: what is left of it. A next kill meanwhile keeps them there.
    assert B.medal_times([20.0, -1.0, 9.0, 6.0]) == [pytest.approx(x) for x in ((0, 2.6), (6.2, 12.6), (20.2, 23.6))]
    out = {"framing": "crop-medals"}
    assert B.framing_filters(out, 1080, 1920) == B.framing_filters({"framing": "crop"}, 1080, 1920)      # an intro
    assert B.framing_filters(out, 1080, 1920, [2.0]).endswith(":enable='gte(t,2.200)*lt(t,5.600)'")


def test_the_preview_pastes_the_same_parts_of_the_picture():
    js = (REPO / "bf6" / "web" / "style.js").read_text(encoding="utf-8")
    for name in ("FEED_BOX", "MEDAL_BOX", "MEDAL_TIME"):
        assert tuple(json.loads(re.search(rf"const {name} = (\[.*?\]);", js)[1])) == getattr(B, name), name


def test_a_font_or_color_renders_the_cut_again():
    names = {B.cut_file(SEG, s).stem for s in (ALL_ON, style(font="Anton"), style(font="Oswald"), style(color="#ffd54a"))}
    assert len(names) == 4
    assert B.cut_file(SEG, style(font="Anton"), overlays=False) == B.cut_file(SEG, ALL_ON, overlays=False)


def test_a_picture_counts_by_what_is_in_it(logo):
    def named(path):
        return B.cut_file(SEG, {"overlays": {"watermark": {"picture": str(path)}}})
    first = named("logo.png")
    moved = ROOT / "other.png"
    moved.write_bytes(logo.read_bytes())
    assert named(moved) == first == named(logo)
    cv2.imwrite(str(moved), np.zeros((7, 7, 3), np.uint8))
    assert named(moved) != first
    moved.unlink()
    with pytest.raises(SystemExit, match="The watermark's picture can't be used: no file .*other.png"):
        named(moved)


def test_a_text_the_font_cant_draw_is_in_the_standard_one():
    for text in ("Triple", "x3", "100% légit — “œuf” €5…", ""):
        assert L.font_for({"font": "Anton"}, text) == "Anton", text
    for text in ("Привет", "三連", "gg 🔥", "Łódź"):
        assert L.font_for({"font": "Anton"}, text) == "Standard", text
    assert L.font_for({}, "Triple") == "Standard"
    with pytest.raises(SystemExit, match="Unknown font 'Comic Sans'"):
        L.font_for({"font": "Comic Sans"}, "x")
    with pytest.raises(SystemExit, match="Unknown color 'red'"):
        L.color({"color": "red"})


def test_every_font_is_on_the_pages_too():
    css = (REPO / "bf6" / "web" / "fonts.css").read_text(encoding="utf-8")
    for f in L.FONTS:
        assert L.font_file(f).is_file()
        assert f"font-family: 'T {f}'; src: url('/fonts/{L.font_file(f).stem}.woff2')" in css


def test_reading_a_picture(logo, tmp_path):
    assert L.picture("logo.png").shape == (40, 80, 4)
    small = L.picture_scaled("logo.png", 10, 0.5)
    assert small.shape == (10, 20, 4)
    assert small[5, 2].tolist() == [0, 0, 255, 128] and small[5, 17, 3] == 0
    edge = L.picture_scaled("logo.png", 13, 1)[6]
    assert not edge[edge[:, 3] > 0][:, 1].any()                    # the transparent part's green doesn't bleed in
    for name, pixels in (("gray.png", np.full((5, 5), 90, np.uint8)), ("deep.png", np.full((5, 5, 4), 0xFFFF, np.uint16)),
                         ("photo.jpg", np.full((5, 5, 3), 90, np.uint8)), ("é ü.png", np.full((5, 5, 3), 90, np.uint8))):
        (tmp_path / name).write_bytes(cv2.imencode(name[-4:], pixels)[1].tobytes())
        got = L.picture(tmp_path / name)
        assert got.shape == (5, 5, 4) and got.dtype == np.uint8 and got[0, 0, 3] == 255, name
    (tmp_path / "bad.png").write_bytes(b"not a picture")
    (tmp_path / "empty.png").write_bytes(b"")
    for name, why in (("bad.png", "can't be read as a picture"), ("empty.png", "can't be read as a picture"),
                      ("none.png", "no file"), ("logo.svg", "isn't a PNG, JPG, WebP or BMP picture")):
        with pytest.raises(L.NoPicture, match=why):
            L.picture(tmp_path / name)
