"""Building with the graphics card (bf6/encode.py): when it's used, what its cuts are called and when they are found, and
joining them with the processor's. The tests that need a card are skipped on a PC without one."""
from __future__ import annotations

import subprocess

import pytest

from bf6 import build as B
from bf6 import disk as D
from bf6 import encode as E
from bf6 import settings as SE
from bf6 import shorts as R
from bf6.serving import Refused
from bf6.util import ROOT, CommandFailed, find_tool, load_config
from dev.synthetic import make_clip
from test_disk import files_of, lib, put  # noqa: F401
from test_home import call, data, jobs, server  # noqa: F401

OUT = {"width": 360, "height": 640, "fps": 60, "preset": "ultrafast"}
SEG = {"src_id": "abc", "in": 2.0, "out": 3.5, "label": "", "weapons": "", "kills": 0, "kill_times": [], "audio": [1]}
GONE = {"src_id": "gone", "in": 7.0, "out": 12.0, "label": "single", "weapons": "M4A1", "kill_times": [10.0], "counter_offset": 0, "audio": []}


@pytest.fixture
def card(monkeypatch):
    """The card is asked for, and there is one; no game runs. card(False): not asked for."""
    asked = [True]
    monkeypatch.setattr(E, "wanted", lambda: asked[0])
    monkeypatch.setattr(E, "running_game", lambda cfg: "")
    monkeypatch.setattr(E, "find", lambda: "h264_nvenc")
    return lambda on: asked.__setitem__(0, on)


# ---------------------------------------------------------------- when it's used
def test_the_processor_builds_unless_asked_and_while_the_game_runs(card, monkeypatch):
    assert E.card_now() == "h264_nvenc"
    monkeypatch.setattr(E, "running_game", lambda cfg: "Battlefield 6")
    assert E.card_now() == ""

    def cant(cfg):
        raise OSError("can't list the running programs")
    monkeypatch.setattr(E, "running_game", cant)
    assert E.card_now() == ""
    card(False)
    monkeypatch.setattr(E, "find", lambda: pytest.fail("looked for a card nobody asked for"))
    assert E.card_now() == ""


def test_the_setting(lib):  # noqa: F811
    f = ROOT / "config.yaml"
    for text, on in (("", False), ("build_on_card: true\n", True), ("build_on_card: false\n", False), ("build_on_card: 1.5\n", False)):
        f.write_text("player_name: me\n" + text, encoding="utf-8")
        assert E.wanted() is on, text
    f.unlink()
    assert E.wanted() is False and not f.exists()           # (load_config would make one)


@pytest.mark.parametrize("seconds, found, tried", [
    ({"h264_nvenc": 1, "libx264": 4}, "h264_nvenc", ["h264_nvenc", "libx264"]),
    ({"h264_amf": 1, "libx264": 4}, "h264_amf", ["h264_nvenc", "h264_qsv", "h264_amf", "libx264"]),
    ({"h264_qsv": 5, "h264_amf": 1, "libx264": 4}, "h264_amf", ["h264_nvenc", "h264_qsv", "libx264", "h264_amf"]),
    ({"h264_amf": 3.9, "libx264": 4}, "", ["h264_nvenc", "h264_qsv", "h264_amf", "libx264"]),
    ({}, "", ["h264_nvenc", "h264_qsv", "h264_amf"])])
def test_a_card_is_used_when_it_works_and_is_quicker(monkeypatch, seconds, found, tried):
    did = []

    def took(args):
        did.append(args[1])
        if args[1] not in seconds:
            raise CommandFailed(["ffmpeg"], 1, "no such card")
        return seconds[args[1]]
    monkeypatch.setattr(E, "_seconds", took)
    monkeypatch.setattr(E, "_found", None)
    assert E.known() == "" and E.find() == found and did == tried
    assert E.find() == found and did == tried                 # looked for once
    assert E.known() == E.CARDS.get(found, "")


def test_the_processor_does_what_the_card_cant(card):
    did = []

    def make(options, encoder):
        did.append(encoder or options[1])
        if encoder or "18" not in options:
            raise CommandFailed(["ffmpeg"], 1, f"{encoder or 'x264'} says no")
        return "made"
    assert B.encoded({}, 18, make) == "made" and did == ["h264_nvenc", "libx264"]
    with pytest.raises(CommandFailed, match="x264 says no"):        # what is wrong with a recording is told as without a card
        B.encoded({}, 20, make)
    did.clear()
    assert B.encoded({"draft_of": 1080}, 18, make) == "made" and did == ["libx264"]


@pytest.mark.parametrize("encoder", E.CARDS)
def test_the_quality_stays_in_the_encoders_scale(encoder):
    for crf in (0, 18, 51):
        args = E.card_args(encoder, crf)
        numbers = [int(args[i + 1]) for i, a in enumerate(args) if a in ("-cq", "-global_quality", "-qp_i", "-qp_p", "-qp_b")]
        assert numbers and all(1 <= n <= 51 for n in numbers)
        assert crf != 18 or numbers[0] == 18 + E.EXTRA[encoder]


# ---------------------------------------------------------------- which rendered cut is used
def test_a_cut_of_the_card_is_found_and_the_processors_comes_first(lib, card):  # noqa: F811
    style = R.find_style(R.DEFAULT_STYLE)
    plan = lambda: files_of(B.plan_short("s", quiet=True))  # noqa: E731
    ours = plan()["here_1000"]
    seg = B.plan_short("s", quiet=True)["segs"][0]
    cards = B.cut_file(seg, style, card=True)
    assert ours == B.cut_file(seg, style) != cards
    put(f"cuts/{cards.name}")
    assert plan()["here_1000"] == cards and cards.name in D.Facts().cut_files
    card(False)                                 # the processor makes its own; clean-up may delete the card's
    assert plan()["here_1000"] == ours and cards.name not in D.Facts().cut_files
    card(True)
    put(f"cuts/{ours.name}")
    assert plan()["here_1000"] == ours


@pytest.mark.parametrize("on", [True, False])
def test_the_cards_cut_of_a_missing_clip_is_used_whatever_the_setting(lib, card, on):  # noqa: F811
    card(on)
    f = B.cut_file(GONE, R.find_style(R.DEFAULT_STYLE), card=True)
    put(f"cuts/{f.name}")
    plan = B.plan_short("s", quiet=True)
    assert files_of(plan)["gone_1000"] == f and plan["skipped"] == []
    assert D.Facts().cut_files[f.name] is True                # the only copy there is


# ---------------------------------------------------------------- the tick on the home page
def test_the_tick_is_saved_when_there_is_a_card(server, lib, monkeypatch):  # noqa: F811
    f = ROOT / "config.yaml"
    f.write_text("player_name: me   # mine\nclip_sources: [clips/]\n", encoding="utf-8")
    monkeypatch.setattr(E, "_found", "")
    assert call(server + "api/home")[1]["config"]["card"] == {"on": False, "name": ""}
    code, got = call(server + "api/build-on-card", {"on": True})
    assert code == 409 and "No graphics card" in got["error"] and "build_on_card" not in f.read_text(encoding="utf-8")
    monkeypatch.setattr(E, "_found", "h264_amf")
    assert call(server + "api/build-on-card", {"on": True}) == (200, {"on": True, "name": "AMD"})
    assert load_config()["build_on_card"] is True and "# mine" in f.read_text(encoding="utf-8")
    assert call(server + "api/home")[1]["config"]["card"] == {"on": True, "name": "AMD"}
    assert call(server + "api/build-on-card", {"on": False})[0] == 200 and load_config()["build_on_card"] is False
    assert call(server + "api/build-on-card", {"on": "yes"})[0] == 409
    with pytest.raises(Refused):
        SE.build_on_card(None)


# ---------------------------------------------------------------- with ffmpeg
def frames(path) -> list[str]:
    p = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-i", str(path), "-map", "0:v", "-fps_mode", "passthrough", "-f", "framemd5", "-"],
                       check=True, capture_output=True, text=True)
    assert not p.stderr
    return [line.split(",")[-1].strip() for line in p.stdout.splitlines() if not line.startswith("#")]


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    f = tmp_path_factory.mktemp("encode") / "clip.mp4"
    make_clip(f, 8, [None])
    return f


# A stand-in where there is no card: a stream with other settings (no B-frames, one reference, another profile).
STAND_IN = ["-c:v", "libx264", "-preset", "ultrafast", "-profile:v", "main", "-bf", "0", "-refs", "1", "-g", "40", "-crf", "24"]


@pytest.mark.media
@pytest.mark.parametrize("encoder", ["stand-in", *E.CARDS])
def test_cuts_of_the_card_and_the_processor_join_without_rendering(clip, card, monkeypatch, tmp_path, encoder):
    if encoder == "stand-in":
        monkeypatch.setattr(E, "card_args", lambda *a: STAND_IN)
    else:
        try:
            E.run([find_tool("ffmpeg"), "-v", "error", "-nostdin", "-f", "lavfi", "-i", "testsrc2=s=360x640:r=60:d=0.2",
                   *E.card_args(encoder, 18), "-pix_fmt", "yuv420p", "-f", "null", "-"])
        except CommandFailed:
            pytest.skip(f"no {E.CARDS[encoder]} graphics here")
    monkeypatch.setattr(E, "find", lambda: encoder)
    style, files = {"output": OUT}, []
    for i, on in enumerate((False, True, False, True, True)):
        card(on)
        seg = {**SEG, "src": str(clip), "src_id": f"{encoder}{i}", "in": 1 + i / 2, "out": 2.5 + i / 2}
        files.append(B.render_segment(seg, style))
        assert files[-1] == B.cut_file(seg, style, card=on)
        assert B.render_segment(seg, style) == files[-1]                 # made once
    dst = tmp_path / "joined.mp4"
    B.join_all(files, [("cut", 0.0)] * 4, dst, style, tmp_path)
    parts = [frames(f) for f in files]
    assert [len(p) for p in parts] == [90] * 5 and frames(dst) == sum(parts, [])
    B.join_all(files, [("fade", 0.2)] * 4, dst, style, tmp_path)             # ... and with transitions, by the card
    assert B.picture_length(dst) == pytest.approx(5 * 1.5 - 4 * 0.2, abs=0.05)
