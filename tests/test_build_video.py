"""Rendering and joining cuts (bf6/build.py) with ffmpeg, on a small test clip."""
from __future__ import annotations

import subprocess

import cv2
import numpy as np
import pytest

from bf6 import build as B
from bf6 import looks as L
from bf6.util import find_tool

pytestmark = pytest.mark.media


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    out = tmp_path_factory.mktemp("video") / "clip.mp4"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=navy:s=320x180:r=30:d=4",
                    "-f", "lavfi", "-i", "sine=d=4", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(out)],
                   check=True)
    return out


def test_joining_in_a_folder_with_an_apostrophe(clip, tmp_path):
    """The tool's own folder can have one: C:\\Users\\O'Brien\\bf6-shorts."""
    folder = tmp_path / "O'Brien's"
    folder.mkdir()
    files = [folder / "a.mp4", folder / "b.mp4"]
    for f in files:
        f.write_bytes(clip.read_bytes())
    B.concat_copy(files, folder / "joined.mp4")
    assert B.probe_duration(folder / "joined.mp4") == pytest.approx(8, abs=0.2)


def frame(clip, out, text="", **style) -> bytes:
    """The picture 1 s into a rendered cut of the clip, as raw pixels."""
    seg = {"src": str(clip), "src_id": "clip", "in": 0.0, "out": 2.0, "label": "triple", "weapons": "M4A1",
           "kills": 1, "kill_times": [1.5], "audio": [1], "text": text}
    f = B.render_segment(seg, {"output": {"width": 320, "height": 180, "fps": 30, "preset": "ultrafast"}, **style})
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-ss", "1", "-i", str(f), "-frames:v", "1",
                    "-pix_fmt", "gray", "-f", "rawvideo", str(out)], check=True)
    return out.read_bytes()


@pytest.mark.parametrize("where", ["watermark", "title", "cut"])
def test_a_text_shows_as_typed(clip, tmp_path, where):
    """ffmpeg reads % and \\ in a text as its own codes unless told not to: "100% legit" failed
    the build, and "a\\b" lost its \\."""
    def with_text(text: str) -> bytes:
        if where == "cut":          # the cut's own text, with title cards off
            return frame(clip, tmp_path / "frame.raw", text, title_cards={"enabled": False, "size": 200})
        style = {"overlays": {"watermark": {"text": text, "size": 200}}} if where == "watermark" else \
                {"title_cards": {"enabled": True, "text": text, "size": 200, "duration": 2}}
        return frame(clip, tmp_path / "frame.raw", **style)
    assert with_text("100% legit") != with_text("100")
    assert with_text("a\\b") != with_text("ab")


def test_the_picture_zooms_in_on_a_kill_and_eases_back(tmp_path):
    """Measured on a white box in the middle of the picture, 100 of 320 pixels wide."""
    clip = tmp_path / "box.mp4"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=320x180:r=30:d=4",
                    "-vf", "drawbox=x=110:y=40:w=100:h=100:color=white:t=fill", "-c:v", "libx264", "-crf", "10", str(clip)], check=True)

    def widths(a: float, b: float, **punch) -> list[int]:
        """The box's width in each frame of the cut a-b, with kills at 1 s, 1.2 s and 3 s."""
        seg = {"src": str(clip), "src_id": "box", "in": a, "out": b, "label": "triple", "weapons": "M4A1",
               "kills": 3, "kill_times": [1.0, 1.2, 3.0], "audio": [1]}
        f = B.render_segment(seg, {"output": {"width": 320, "height": 180, "fps": 30, "preset": "ultrafast", "crf": 10},
                                   "punch_in": {"zoom": 20, "duration": 0.5, **punch}})
        raw = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-i", str(f), "-vf", "crop=320:2:0:90", "-pix_fmt", "gray",
                              "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
        return [sum(v > 128 for v in raw[i:i + 320]) for i in range(0, len(raw), 640)]

    w = widths(0, 4, enabled=True)
    assert len(w) == 120 and set(w[:29]) == {100}                       # the frame at a kill may round either way
    assert max(w[30:32]) == pytest.approx(120, abs=3)
    assert w[34] == pytest.approx(100 + 20 * (1 - 4 / 15) ** 2, abs=3) and w[34] > 105
    assert max(w[36:38]) == pytest.approx(120, abs=3)                     # the next kill starts it again
    assert all(a >= b - 1 for a, b in zip(w[38:51], w[39:52]))
    assert set(w[53:89]) == {100} and max(w[90:92]) == pytest.approx(120, abs=3)
    assert set(widths(0, 4, enabled=False)) == {100}
    # Split between the first kills and the last, 0.1 s after a kill: the next part goes on.
    assert widths(1.3, 2.5, enabled=True)[:3] == pytest.approx(w[39:42], abs=3)


def colors(clip, out="yuv420p", seg=None, **style) -> np.ndarray:
    """The first frame of a rendered cut (320 x 180), as bytes in ffmpeg's pixel format `out`."""
    seg = {"src": str(clip), "src_id": str(clip), "in": 0.0, "out": 1.0, "label": "triple", "weapons": "M4A1",
           "kills": 1, "kill_times": [0.0], "audio": [1], **(seg or {})}
    f = B.render_segment(seg, {"output": {"width": 320, "height": 180, "fps": 30, "preset": "ultrafast", "crf": 4}, **style})
    raw = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-i", str(f), "-frames:v", "1", "-pix_fmt", out, "-f", "rawvideo", "-"],
                         check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.uint8)


def test_ffmpeg_draws_every_shipped_font(clip):
    """They are .woff2 files, which its font reader can only take when it's built for them."""
    seen = {f: colors(clip, "gray", overlays={"watermark": {"text": "Triple x3", "size": 200, "font": f, "opacity": 1}}).tobytes()
            for f in [L.STANDARD, *L.FONTS]}
    assert len(set(seen.values())) == len(seen)
    assert B.has_picture(clip) and all(max(v) > 230 for v in seen.values())


@pytest.fixture(scope="module")
def recordings(tmp_path_factory):
    """Gray clips that say they code colors as HD video does (bt709), and that say nothing."""
    d = tmp_path_factory.mktemp("colors")
    for name, space, rng in (("hd", "bt709", "tv"), ("silent", "unknown", "unknown")):
        subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"smptehdbars=s=320x180:r=30:d=2,format=yuv420p,setparams=colorspace={space}:range={rng}",
                        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "4", str(d / f"{name}.mp4")], check=True)
    return d


@pytest.mark.parametrize("name", ["hd", "silent"])
def test_texts_and_the_picture_have_the_color_asked_for(recordings, tmp_path, name):
    """As HD video is shown (bt709): #ff8800 is Y 146, Cb 56, Cr 186. By the old TV rules it'd be 150, 51, 190."""
    clip, logo = recordings / f"{name}.mp4", tmp_path / "logo.png"
    cv2.imwrite(str(logo), np.full((10, 10, 3), (0, 0x88, 0xff), np.uint8))

    def at(x: int, y: int, **style) -> list[int]:
        raw = colors(clip, **style)
        Y, C = raw[:320 * 180].reshape(180, 320), raw[320 * 180:].reshape(2, 90, 160)
        return [int(Y[y, x]), int(C[0, y // 2, x // 2]), int(C[1, y // 2, x // 2])]
    plain = at(300, 170)
    mark = {"picture": str(logo), "picture_size": 480, "position": "top-left", "margin": 60, "opacity": 1}      # 80 px, at 10, 10
    assert at(50, 50, overlays={"watermark": mark}) == pytest.approx([146, 56, 186], abs=2)
    assert at(300, 170, overlays={"watermark": mark}) == pytest.approx(plain, abs=2)          # the game as it was
    bar = {"text": "III", "size": 400, "font": "Anton", "color": "#ff8800", "position": "center", "opacity": 1}
    raw = colors(clip, overlays={"watermark": bar})
    Y, C = raw[:320 * 180].reshape(180, 320), raw[320 * 180:].reshape(2, 90, 160)
    orange = (abs(C[0].astype(int) - 56) <= 2) & (abs(C[1].astype(int) - 186) <= 2)
    assert orange.sum() > 40 and int(np.median(Y[::2, ::2][orange])) == pytest.approx(146, abs=2)


def test_a_colored_cut_joins_an_intro_without_changing_its_colors(recordings, tmp_path):
    """Neither says how it codes colors: ffmpeg converts one of two that don't say the same."""
    seg = {"src": str(recordings / "silent.mp4"), "src_id": "join", "in": 0.0, "out": 1.0, "label": "triple", "weapons": "M4A1",
           "kills": 1, "kill_times": [0.5], "audio": [1]}
    style = {"output": {"width": 320, "height": 180, "fps": 30, "preset": "ultrafast", "crf": 4},
             "overlays": {"watermark": {"text": "me", "color": "#ff8800"}}}
    files = [B.render_segment(seg, style, overlays=False), B.render_segment(seg, style)]
    B.join_batch(files, [1.0, 1.0], [("fade", 0.2)], tmp_path / "joined.mp4", style)

    def top(f, t) -> np.ndarray:
        raw = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-ss", str(t), "-i", str(f), "-frames:v", "1", "-vf", "crop=320:60:0:0",
                              "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
        return np.frombuffer(raw, np.uint8).astype(int)
    for t in (0.3, 1.5):
        assert abs(top(tmp_path / "joined.mp4", t) - top(files[0], 0.3)).mean() < 1, t
