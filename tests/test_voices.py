"""Removing voices from a cut's sound (bf6/voices.py): which cuts, the sound itself with a stand-in for the model
(dev/synthetic.py fake_voices: to it 500 to 600 Hz is a voice), and that a build uses it."""
from __future__ import annotations

import subprocess

import numpy as np
import pytest

from bf6 import build as B
from bf6 import settings as SE
from bf6 import shorts as R
from bf6 import voices as V
from bf6.util import find_tool, load_config
from dev.synthetic import fake_voices

SEG = {"src_id": "abc", "in": 2.0, "out": 3.5, "label": "", "weapons": "", "kills": 0, "kill_times": [], "audio": [1]}


# ---------------------------------------------------------------- which cuts
def test_a_cuts_own_choice_goes_before_the_default():
    assert [V.off({"voices": v}, d) for v in ("", "remove", "keep", " Remove ", "nonsense", None) for d in (False, True)] == \
           [False, True, True, True, False, False, True, True, False, True, False, True]
    assert V.off({}, True) and not V.off({}, False)
    assert V.by_default({"remove_voices": True}) and not V.by_default({"remove_voices": "no"}) and not V.by_default({})


def cut(**more):
    return {"moment_id": "a_1000", "in": 1.0, "out": 5.0, "transition": "", "audio": "", "text": "", **more}


def test_the_column_is_only_in_a_cut_list_that_needs_it(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "SHORTS", tmp_path)
    (tmp_path / "s").mkdir()
    f = tmp_path / "s" / "cutlist.csv"
    head = lambda: f.read_text(encoding="utf-8-sig").splitlines()[0].split(",")  # noqa: E731
    R.save_cutlist("s", [cut(), cut(voices="")])
    assert head() == R.CUT_FIELDS              # as ever: else every short that is built would count as changed
    R.save_cutlist("s", [cut(voices="remove"), cut(voices="something")])
    assert head() == [*R.CUT_FIELDS, "voices"]
    rows = R.read_csv(f, "moment_id")
    assert [r["voices"] for r in rows] == ["remove", ""]
    R.save_cutlist("s", [cut(voices="keep", parts=[(1.0, 2.0), (3.0, 5.0)])])
    rows = R.read_csv(f, "moment_id")
    assert head() == [*R.CUT_FIELDS, "voices", "quiet"] and [r["voices"] for r in rows] == ["keep", "keep"]
    card, = R.cards(rows)                      # one cut still, with its choice
    assert card["voices"] == "keep" and len(card["parts"]) == 2


def test_a_cut_without_voices_has_a_name_of_its_own():
    plain, without = B.cut_file(SEG, {}), B.cut_file({**SEG, "no_voices": True, "around": (0.0, 9.0)}, {})
    assert plain != without
    assert B.cut_file({**SEG, "no_voices": False}, {}) == plain                    # cuts rendered before are still found
    assert B.cut_file({**SEG, "no_voices": True, "around": (1.0, 5.0)}, {}) == without


def test_the_setting_is_saved_with_the_others(tmp_path, monkeypatch):
    f = tmp_path / "config.yaml"
    f.write_text("clip_sources:\n  - clips/   # mine\nplayer_name: Tester\n", encoding="utf-8")
    monkeypatch.setattr(SE, "CONFIG", f)
    monkeypatch.setattr(SE, "load_config", lambda: {**load_config(), **SE.yaml.safe_load(f.read_text(encoding="utf-8"))})
    assert "sound" not in SE.save("Tester", ["clips/"], None, False)
    assert "remove_voices" not in f.read_text(encoding="utf-8")
    assert SE.save("Tester", ["clips/"], None, True)["sound"]
    assert "remove_voices: true" in f.read_text(encoding="utf-8") and "# mine" in f.read_text(encoding="utf-8")
    SE.save("Tester", ["clips/"])              # (a page from before this setting)
    assert "remove_voices: true" in f.read_text(encoding="utf-8")
    with pytest.raises(SE.Refused):
        SE.save("Tester", ["clips/"], None, "yes")


# ---------------------------------------------------------------- the sound
def tone(hz: float, seconds: float, loud: float = 0.2) -> np.ndarray:
    return (loud * np.sin(2 * np.pi * hz * np.arange(int(seconds * V.RATE)) / V.RATE)).astype(np.float32)


def level(x: np.ndarray, hz: float) -> float:
    """How loud a tone is in a sound."""
    t = np.arange(len(x)) / V.RATE
    return 2 * abs(np.mean(x * np.exp(-2j * np.pi * hz * t)))


@pytest.mark.parametrize("seconds", [0.3, 4.0, 11.7])
def test_the_pieces_go_together_again_without_a_seam(seconds):
    """A model that takes everything for speech gives back the sound, one that hears none nothing: at any length."""
    x = np.stack([tone(440, seconds), tone(700, seconds, 0.4)])
    assert np.abs(V.speech_in(x, lambda s: s) - x).max() < 1e-3
    assert not V.speech_in(x, np.zeros_like).any()
    assert V.speech_in(x, lambda s: s).shape == x.shape


@pytest.fixture
def remover(tmp_path, monkeypatch):
    home = fake_voices(tmp_path / "voices")
    for k, v in {"HOME": home, "NOW": tmp_path / "now", "MIXES": tmp_path / "mix"}.items():
        monkeypatch.setattr(V, k, v)
    return home / f"engine-{V.VERSION}" / "onnxruntime"


@pytest.fixture
def clip(tmp_path):
    """8 s of a game (440 Hz) that gets louder at 5 s, a friend (550 Hz) from 2 to 6 s."""
    f = tmp_path / "game.mp4"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=8", "-f", "lavfi", "-i",
                    "aevalsrc='(0.1+0.2*gt(t,5))*sin(2*PI*440*t)+0.2*between(t,2,6)*sin(2*PI*550*t)':s=48000:d=8:c=stereo", "-c:v", "libx264", "-preset",
                    "ultrafast", "-c:a", "aac", "-b:a", "192k", str(f)], check=True)
    return f


def heard(f) -> np.ndarray:
    raw = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-i", str(f), "-map", "0:a:0", "-af", "pan=mono|c0=c0", "-ar", str(V.RATE), "-f", "f32le", "-"],
                         check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype="<f4")


@pytest.mark.media
def test_a_recording_without_its_voice_stays_in_step(remover, clip):
    f = V.cleaned("m_1", "c", str(clip), [1], 1.0, 7.0)
    x = heard(f)
    assert len(x) == 6 * V.RATE
    at = lambda a, b, hz: level(x[int(a * V.RATE):int(b * V.RATE)], hz)  # noqa: E731
    assert at(1.5, 3.5, 550) < 0.004 and at(1.5, 3.5, 440) == pytest.approx(0.1, abs=0.01)
    assert at(3.7, 3.95, 440) < 0.13 and at(4.05, 4.3, 440) > 0.27          # louder at 5 s of the recording: 4 s of this
    assert V.cleaned("m_1", "c", str(clip), [1], 1.0, 7.0) == f and (remover / "runs.txt").read_text().split() == ["card"]        # made once
    assert not list(V.NOW.iterdir())


@pytest.mark.media
def test_when_the_card_fails_the_processor_does_it(remover, clip):
    (remover / "fails").write_text("card")
    assert V.cleaned("m_1", "c", str(clip), [1], 0.0, 3.0).exists()
    assert (remover / "runs.txt").read_text().split() == ["card", "processor"]


@pytest.mark.media
def test_a_failure_says_why_and_leaves_nothing(remover, clip):
    (remover / "fails").write_text("always")
    with pytest.raises(SystemExit, match="couldn't be removed: .*no memory for that"):
        V.cleaned("m_1", "c", str(clip), [1], 0.0, 3.0)
    assert not list(V.MIXES.iterdir()) and not list(V.NOW.iterdir())


@pytest.mark.media
def test_while_the_game_runs_the_card_is_left_to_it(remover, clip, monkeypatch):
    monkeypatch.setattr(V.SP, "busy_card", lambda: True)
    V.cleaned("m_1", "c", str(clip), [1], 0.0, 2.0)
    assert (remover / "runs.txt").read_text().split() == ["processor"]


@pytest.mark.media
def test_a_built_cut_has_no_voice(remover, clip, tmp_path, monkeypatch):
    monkeypatch.setattr(B, "CUTS", tmp_path / "cuts")
    style = {"output": {"width": 320, "height": 180, "fps": 30, "preset": "ultrafast"}}
    seg = {**SEG, "id": "m_1", "src": str(clip), "in": 4.5, "out": 5.5}
    plain, x = heard(B.render_segment(seg, style)), heard(B.render_segment({**seg, "no_voices": True, "around": (1.0, 7.0)}, style))
    assert level(plain, 550) > 0.15 and level(x, 550) < 0.01
    half = V.RATE // 2
    for a, b in ((0.1, 0.45), (0.55, 0.9)):                 # the game as in the other cut, in step
        part = slice(int(a * V.RATE), int(b * V.RATE))
        assert level(x[part], 440) == pytest.approx(level(plain[part], 440), rel=0.05)
    assert level(x[:half - 4800], 440) < 0.6 * level(x[half + 4800:], 440)


def test_without_the_download_a_build_stops(tmp_path, monkeypatch):
    """Never with the voices still in it: that is what was asked for."""
    monkeypatch.setattr(V, "HOME", tmp_path / "none")
    monkeypatch.setattr(V, "MIXES", tmp_path / "mix")
    with pytest.raises(SystemExit, match="has to be downloaded first"):
        V.cleaned("m_1", "c", "x.mp4", [1], 0.0, 3.0)


def test_what_is_downloaded_is_pinned():
    for p in V.PARTS:
        assert p["url"].startswith("https://") and len(p["sha256"]) == 64 and p["size"] > 10**7
    assert not V.PARTS or "/resolve/main/" not in V.PARTS[-1]["url"]
