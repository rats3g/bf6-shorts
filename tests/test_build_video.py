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
