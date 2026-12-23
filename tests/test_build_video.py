"""Rendering and joining cuts (bf6/build.py) with ffmpeg, on a small test clip."""
from __future__ import annotations

import subprocess

import pytest

from bf6 import build as B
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
