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
