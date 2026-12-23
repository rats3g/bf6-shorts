"""The loudness step on game-like audio: quiet stretches with sharp, loud bursts. A heavily
limited mix like this is what pushed true peaks over 0 dBTP after AAC encoding once."""
import json
import subprocess

import pytest

from bf6 import build as B
from bf6.util import find_tool

pytestmark = pytest.mark.media

# 20 s: a quiet tone, plus a full-scale noise burst ("gunshot") every 0.6 s in the middle.
GAME = ("0.05*sin(2*PI*220*t)"
        "+between(t,5,15)*lt(mod(t,0.6),0.03)*(random(0)*2-1)*exp(-mod(t,0.6)*80)*1.0")


def loudness(path) -> tuple[float, float]:
    p = subprocess.run([find_tool("ffmpeg"), "-hide_banner", "-nostdin", "-i", str(path), "-af",
                        "loudnorm=print_format=json", "-f", "null", "-"], capture_output=True, text=True)
    js = json.loads(p.stderr[p.stderr.rindex("{"):p.stderr.rindex("}") + 1])
    return float(js["input_i"]), float(js["input_tp"])


@pytest.fixture(scope="module")
def game_clip(tmp_path_factory):
    out = tmp_path_factory.mktemp("audio") / "game.mp4"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=320x240:r=30:d=20",
                    "-f", "lavfi", "-i", f"aevalsrc='{GAME}|{GAME}':s=48000:d=20", "-map", "0:v", "-map", "1:a",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-b:a", "320k", str(out)], check=True)
    return out


def test_finished_audio_is_at_target_with_true_peaks_under_the_maximum(game_clip, tmp_path):
    dst = tmp_path / "short.mp4"
    B.finish_audio(game_clip, dst, {"audio": {"target_lufs": -14}})
    lufs, peak = loudness(dst)
    assert peak <= B.PEAK_MAX, f"true peak {peak} dBTP"
    # On target, or a little under when the peaks don't allow more.
    assert -15.5 <= lufs <= -14 + B.LOUDNESS_TOL, f"{lufs} LUFS"
    assert not list(tmp_path.glob("*.audio*.m4a")), "temporary encodes were left behind"


def test_video_is_copied_untouched(game_clip, tmp_path):
    dst = tmp_path / "short.mp4"
    B.finish_audio(game_clip, dst, {"audio": {}})
    assert abs(B.probe_duration(dst) - B.probe_duration(game_clip)) < 0.1


def test_a_silent_short_stays_silent(tmp_path):
    """Nothing to normalize: the gain to the target used to be infinite, and the short came out
    with noise at almost full volume."""
    src, dst = tmp_path / "silent.mp4", tmp_path / "short.mp4"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=320x240:r=30:d=4",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "4", "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", str(src)], check=True)
    B.finish_audio(src, dst, {"audio": {"target_lufs": -14}})
    lufs, peak = loudness(dst)
    assert lufs < -60 and peak < -60, f"{lufs} LUFS, {peak} dBTP"
    assert B.has_audio(dst) and abs(B.probe_duration(dst) - 4) < 0.1
