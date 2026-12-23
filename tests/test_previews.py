"""Moment thumbnails and previews (bf6/previews.py, stage 6)."""
from __future__ import annotations

import subprocess

import pytest

from bf6 import previews as P
from bf6.util import ROOT, find_tool

M = {"id": "c1_1000", "clip": "c1", "kill_times": "3.80", "preview_start": "0.00", "preview_end": "4.00",
     "thumbnail": "work/thumbs/c1_1000.jpg", "preview": "work/previews/c1_1000.mp4"}


@pytest.mark.parametrize("left", ["", '{"a": 0.0, "b"', "[]"])
def test_a_damaged_preview_record_means_making_it_again(left):
    """The PC went off while it was written: every later analysis stopped at stage 6."""
    folder = ROOT / "work" / "previews"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "c1_1000.mp4").write_bytes(b"mp4")
    (folder / "c1_1000.json").write_text(left, encoding="utf-8")
    try:
        assert P.job(M, {"path": "/x/c1.mp4"}, None)[6] is True         # needs its preview
    finally:
        for f in folder.glob("c1_1000.*"):
            f.unlink()


@pytest.mark.media
def test_a_kill_at_the_very_end_of_a_clip_gets_its_thumbnail(tmp_path):
    """The picture is taken a little after the kill, which can be past the clip's last frame."""
    clip, thumb = tmp_path / "clip.mp4", tmp_path / "thumb.jpg"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=4",
                    "-c:v", "libx264", "-preset", "ultrafast", str(clip)], check=True)
    P.work((M, str(clip), thumb, None, None, None, False, True))
    assert thumb.is_file() and thumb.stat().st_size > 1000
