"""Joining cuts (bf6/build.py): transitions, a few files at a time, and the sound staying with the picture."""
from __future__ import annotations

import subprocess

import numpy as np
import pytest

from bf6 import build as B
from bf6.shorts import timeline
from bf6.util import find_tool

pytestmark = pytest.mark.media
FPS = 60
STYLE = {"output": {"width": 160, "height": 90, "fps": FPS, "preset": "ultrafast"}, "audio": {"loudnorm": False}}


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    """8 s of black and silence; from 2 s on, a tenth of a second of white with a beep."""
    out = tmp_path_factory.mktemp("join") / "flash.mp4"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=160x90:r=60:d=8",
                    "-f", "lavfi", "-i", "aevalsrc='between(t,2,2.1)*sin(2*PI*1000*t)*0.8':s=48000:d=8", "-vf",
                    "drawbox=color=white:t=fill:enable='between(t,1.995,2.095)'", "-c:v", "libx264", "-preset", "ultrafast",
                    "-g", "30", "-c:a", "aac", str(out)], check=True)
    return out


def raw(path, *args) -> bytes:
    return subprocess.run([find_tool("ffmpeg"), "-v", "error", "-i", str(path), *args, "-"], check=True, capture_output=True).stdout


def starts(x: np.ndarray, rate: int) -> list[float]:
    """When each burst in x starts (s): over 40 % of the highest, half a second after the one before."""
    on = np.flatnonzero(x > x.max() * 0.4) / rate
    return [t for t, before in zip(on, [-9, *on]) if t - before > 0.5]


def flashes(path) -> list[float]:
    return starts(np.frombuffer(raw(path, "-vf", "scale=1:1", "-pix_fmt", "gray", "-f", "rawvideo"), np.uint8), FPS)


def beeps(path) -> list[float]:
    """By the sound's timestamps, as a player goes."""
    pcm = raw(path, "-af", "aresample=async=1:min_hard_comp=0.001:first_pts=0", "-ac", "1", "-ar", "48000", "-f", "f32le")
    return starts(np.abs(np.frombuffer(pcm, np.float32)), 48000)


def joined(clip, tmp_path, trans):
    """len(trans) + 1 cuts of the clip, no two as long; returns the file and the cuts' lengths."""
    files, durs = [], []
    for i in range(len(trans) + 1):
        seg = {"src": str(clip), "src_id": "flash", "in": 1.135 - i * 0.01, "out": 3.01 + i * 0.01, "label": "", "weapons": "",
               "kills": 0, "kill_times": [], "audio": [1]}
        files.append(B.render_segment(seg, STYLE))
        durs.append(seg["out"] - seg["in"])
    out = tmp_path / "joined.mp4"
    B.join_all(files, trans, out, STYLE, tmp_path)
    return out, durs


@pytest.mark.parametrize("trans", [[("cut", 0.0)] * 9, [("fade", 0.4)] * 9, [("wipeleft", 0.33), ("cut", 0.0), ("fade", 0.0)] * 3],
                         ids=["cuts", "fades", "mixed"])
def test_the_sound_stays_with_the_picture(clip, tmp_path, trans):
    """With transitions it ran ahead of it, by a few ms more at every cut."""
    out, durs = joined(clip, tmp_path, trans)
    seen, heard = flashes(out), beeps(out)
    assert len(seen) == len(heard) == 10                    # every cut is in it, also over several joins
    off = [h - s for h, s in zip(heard, seen)]
    assert max(off) - min(off) < 0.03, off                  # (a frame or so: where in one a flash falls)
    # ... and each where the timeline says, but for cuts rounded up to whole frames.
    want = [t + 2 - (1.135 - i * 0.01) for i, t in enumerate(timeline(durs, trans))]
    assert all(-0.04 < s - w < (i + 1) / FPS + 0.04 for i, (s, w) in enumerate(zip(seen, want)))
