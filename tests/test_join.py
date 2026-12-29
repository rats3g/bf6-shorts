"""Joining cuts (bf6/build.py): transitions, a few files at a time, and the sound staying with the picture;
intro, outro, music and framing."""
from __future__ import annotations

import json
import shutil
import subprocess

import numpy as np
import pytest
import yaml

from bf6 import build as B
from bf6.shorts import CUT_FIELDS, timeline
from bf6.util import find_tool, read_csv, write_csv
from dev.synthetic import tool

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


# ---------------------------------------------------------------- a whole build
def color_clip(path, color: str, secs: float, freq: int, size: str = "320x180"):
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s={size}:r=30:d={secs}",
                    "-f", "lavfi", "-i", f"sine=f={freq}:d={secs}", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(path)], check=True)


def tone(path, freq: int, at: float, secs: float = 0.8) -> float:
    """How loud one tone is from `at` on (the size of its part in the spectrum)."""
    x = np.frombuffer(raw(path, "-ss", str(at), "-t", str(secs), "-ac", "1", "-ar", "48000", "-f", "f32le"), np.float32)
    return float(np.abs(np.fft.rfft(x * np.hanning(len(x))))[round(freq * len(x) / 48000)] / len(x) * 4)


def pixel(path, at: float, x: int, y: int) -> tuple[int, ...]:
    return tuple(raw(path, "-ss", f"{at:.3f}", "-frames:v", "1", "-vf", f"crop=2:2:{x}:{y},scale=1:1", "-pix_fmt", "rgb24", "-f", "rawvideo"))


@pytest.fixture
def short(library, tmp_path):
    """short(style): the library's short built in that style; returns the video and its timeline."""
    root = tmp_path / "lib"
    shutil.copytree(library, root)
    name = next(p.name for p in (root / "shorts").iterdir() if p.is_dir())
    cuts = [{"order": i, "moment_id": m["id"], "in": float(m["start"]) - 1, "out": float(m["start"]) + 2}
            for i, m in enumerate(read_csv(root / "moments.csv")[:2], 1)]
    write_csv(root / "shorts" / name / "cutlist.csv", cuts, CUT_FIELDS)
    color_clip(root / "start.mp4", "red", 2, 440)
    color_clip(root / "end.mp4", "lime", 2, 440, "180x320")
    color_clip(root / "song.m4a.mp4", "black", 3, 3000)           # shorter than the short: it starts again

    def build(style: dict):
        base = {"output": {"width": 180, "height": 320, "fps": 30, "preset": "ultrafast", "framing": "blur"}}
        (root / "shorts" / name / "style.yaml").write_text(yaml.safe_dump({**base, **style}), encoding="utf-8")
        said = tool(root, "build", name).stdout
        return root / "shorts" / name / f"{name}.mp4", json.loads((root / "shorts" / name / "timeline.json").read_text("utf-8")), said
    return build


def test_an_intro_an_outro_and_music(short):
    video, tl, said = short({"intro": "start.mp4", "outro": "end.mp4", "transition": {"type": "fade", "duration": 0.5},
                             "audio": {"music": "song.m4a.mp4", "music_volume": 0.5, "duck": 0.2}})
    cuts = tl["cuts"]
    length = B.probe_duration(video)
    assert cuts[0]["start"] == pytest.approx(1.5, abs=0.05)                    # the intro, less the fade
    end = cuts[-1]["start"] + cuts[-1]["out"] - cuts[-1]["in"]
    assert length == pytest.approx(end + 1.5, abs=0.2)
    red, middle, lime = (pixel(video, t, 90, 160) for t in (0.5, 3, length - 0.5))
    assert red[0] > 200 > 80 > red[1] and lime[1] > 200 > 80 > lime[0]
    assert middle[0] - middle[1] < 150
    assert "mixing audio with music" in said
    for t in (2, 5, length - 4):                                                # all through, louder than the game
        assert tone(video, 3000, t) > 0.02, t
    assert tone(video, 3000, 2) > 1.5 * tone(video, 440, 0.7)


def test_blur_shows_the_whole_picture_over_a_blurred_one(tmp_path, clip):
    src = tmp_path / "bars.mp4"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=blue:s=320x180:r=30:d=2", "-vf",
                    "drawbox=x=0:w=40:color=red:t=fill,drawbox=x=280:w=40:color=lime:t=fill", "-pix_fmt", "yuv420p", str(src)], check=True)
    seg = {"src": str(src), "src_id": "bars", "in": 0.0, "out": 1.0, "label": "", "weapons": "", "kills": 0, "kill_times": [], "audio": [1]}

    def at(framing, x, y):
        style = {"output": {"width": 180, "height": 320, "fps": 30, "preset": "ultrafast", "crf": 10, "framing": framing}}
        return [i for i, v in enumerate(pixel(B.render_segment(seg, style), 0.5, x, y)) if v > 100]
    red, green, blue = [0], [1], [2]
    # 180 x 101 in the middle, both edges of the recording in it; cropped, neither shows.
    assert at("blur", 6, 160) == red and at("blur", 172, 160) == green and at("blur", 90, 20) == blue
    assert at("fit", 6, 160) == red and at("fit", 90, 20) == []
    assert at("crop", 6, 160) == at("crop", 172, 160) == blue
    assert at("crop-feed", 6, 160) == blue
    with pytest.raises(SystemExit, match="Unknown output.framing 'zoom'"):
        at("zoom", 0, 0)


def test_the_medals_are_pasted_in_after_a_kill(tmp_path):
    src, (x0, y0, x1, y1) = tmp_path / "medals.mp4", B.MEDAL_BOX
    w, h = 640, 360
    # Red where the medal's name stands, which a center crop leaves out.
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=blue:s={w}x{h}:r=30:d=12", "-vf",
                    f"drawbox=x={x0 * w:.0f}:y={y0 * h:.0f}:w={0.09 * w:.0f}:h={(y1 - y0) * h:.0f}:color=red:t=fill", "-pix_fmt", "yuv420p", str(src)], check=True)
    seg = {"src": str(src), "src_id": "medals", "in": 1.0, "out": 11.0, "label": "", "weapons": "", "kills": 2, "kill_times": [0.0, 5.0], "audio": [1]}

    def red(framing, t, y=50):
        style = {"output": {"width": 180, "height": 320, "fps": 30, "preset": "ultrafast", "crf": 10, "framing": framing, "medals_top": 0.1}}
        r, _, b = pixel(B.render_segment(seg, style), t, 30, y)
        return r > 100 > b
    assert not red("crop", 5)
    assert [t for t in (0.2, 2.4, 2.8, 4.0, 4.4, 6, 7.4, 7.8) if red("crop-medals", t)] == [0.2, 2.4, 4.4, 6, 7.4]
    assert not red("crop-medals", 5, 25) and not red("crop-medals", 5, 120)         # and only there
