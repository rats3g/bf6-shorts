"""Subtitles (bf6/speech.py): the download, words to lines, a short's subtitles.json, and what a build makes of them.
The speech model itself isn't tried here: dev/synthetic.py fake_speech stands in for it."""
from __future__ import annotations

import hashlib
import http.server
import json
import shutil
import threading
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest
import yaml

from bf6 import audio as A
from bf6 import auto as AU
from bf6 import backup as BK
from bf6 import build as B
from bf6 import disk as D
from bf6 import home as H
from bf6 import looks as L
from bf6 import presets as PR
from bf6 import shorts as R
from bf6 import speech as SP
from bf6.moments import FIELDS as MOMENT_FIELDS
from bf6.util import ROOT, WORK, Stopped, atomic_write_json, working, write_csv
from conftest import REPO
from dev.synthetic import fake_speech, make_clip
from test_disk import clean, moment
from test_draft import picture

FULL = [{"n": 1, "label": "Full Mix"}, {"n": 2, "label": "Battlefield"}, {"n": 3, "label": "Discord"}, {"n": 4, "label": "Mic"}]


# ---------------------------------------------------------------- words to lines
def sound(*loud, seconds=10.0):
    """How loud it is: quiet but for the (from, to) given."""
    out = np.full(int(seconds / SP.STEP), -75.0)
    for a, b in loud:
        out[int(a / SP.STEP):int(b / SP.STEP)] = -25
    return out


def test_a_word_is_timed_by_its_sound():
    """The model starts one after a pause early, and lets the last one before a pause run on."""
    words = [[1.0, 2.0, "push"], [2.0, 7.5, "now."], [7.5, 8.2, "Nice"]]
    got = SP.spoken(words, sound((1.4, 2.4), (7.8, 8.2)))
    assert [w for *_, w in got] == ["push", "now.", "Nice"]
    assert [a for a, *_ in got] == pytest.approx([1.4, 2.0, 7.8], abs=0.05)
    assert got[1][1] == pytest.approx(2.4, abs=0.05)
    assert SP.spoken([[1, 2, " "]], sound()) == [] and SP.spoken([[1, 1.2, "hm"]], np.zeros(0))


def test_music_doesnt_keep_a_line_there():
    (a, b, _), = SP.spoken([[1.0, 9.0, "word"]], sound((0, 10)))
    assert (a, b) == (1.0, pytest.approx(1.0 + 0.6 + 0.07 * 4))


def words(text: str, at=0.0, each=0.3, pauses=None):
    out = []
    for i, w in enumerate(text.split()):
        at += (pauses or {}).get(i, 0)
        out.append((round(at, 2), round(at + each - 0.02, 2), w))
        at += each
    return out


def test_lines_end_at_a_pause_and_at_a_sentence():
    got = SP.lines_of(words("he is behind the wall. I got him, I got him", pauses={9: 2.0}))
    assert [x["text"] for x in got] == ["he is behind the wall.", "I got him, I", "got him"]
    assert got[2]["start"] == pytest.approx(9 * 0.3 + 2)
    assert all(x["end"] > x["start"] for x in got) and got[0]["end"] <= got[1]["start"]
    assert SP.lines_of([]) == []


def test_a_long_line_is_divided_into_about_equal_parts():
    text = "so what I would do is go around the back of the building, and then we push them from both sides at once"
    got = [x["text"] for x in SP.lines_of(words(text))]
    assert " ".join(got) == text and len(got) == 3
    assert all(len(x) <= SP.LINE_MAX for x in got) and min(map(len, got)) > 20
    assert [x["text"] for x in SP.lines_of(words("x" * 90))] == ["x" * 90]          # one word is never cut


def line(voice, a, b, text="hi", **more):
    return {"id": hashlib.sha1(f"{voice}{a}{text}".encode()).hexdigest()[:8], "voice": f"voice_{voice}", "start": a, "end": b, "text": text, **more}


def test_what_a_cut_shows():
    lines = [line(1, 1, 4, "a"), line(1, 3, 6, "b"), line(2, 3, 5, "c"), line(1, 9.9, 12, "d"), line(2, 20, 21, "e")]
    got = [(x["voice"][-1], x["start"], x["end"], x["text"]) for x in SP.shown(lines, 2, 10)]
    assert got == [("1", 2, 3, "a"), ("1", 3, 6, "b"), ("2", 3, 5, "c")]          # one voice's next line takes over; "d" would only flash up


# ---------------------------------------------------------------- rows
def test_rows_are_balanced_and_fit():
    wide = L.advances(L.font_file("Anton"))
    text = "I can not believe that he did not see me standing right there"
    room = 9000
    rows = L.wrap(text, wide, room)
    size = lambda r: sum(wide[ord(c)] for c in r)  # noqa: E731
    assert " ".join(rows) == text and all(size(r) <= room for r in rows)
    assert len(rows) == 3 and min(map(size, rows)) > max(map(size, rows)) * 0.6
    assert L.wrap("short", wide, room) == ["short"] and L.wrap("", wide, room) == []
    assert L.wrap("a " + "W" * 60 + " b", wide, room) == ["a", "W" * 60, "b"]


def test_a_font_that_cant_be_measured(tmp_path):
    (tmp_path / "x.ttf").write_bytes(b"no font at all")
    assert L.advances(tmp_path / "x.ttf") == {} and L.wrap("still two words", {}, 5100) == ["still two", "words"]


# ---------------------------------------------------------------- the download
@pytest.fixture
def shop(tmp_path, monkeypatch):
    """A place to download from, with a small program and model."""
    files, asked = {}, []
    for name, inside in (("transcribe_cpp-0.whl", "transcribe_cpp/__init__.py"), ("native-0.whl", "transcribe_cpp_native/lib.txt")):
        with zipfile.ZipFile(tmp_path / name, "w") as z:
            z.writestr(inside, "x = 1\n")
        files[name] = (tmp_path / name).read_bytes()
    files[SP.MODEL] = bytes(range(256)) * 20000

    class Shop(http.server.BaseHTTPRequestHandler):
        ranges, cut = True, None

        def do_GET(self):
            data, since = files[self.path[1:]], self.headers.get("Range")
            asked.append((self.path[1:], since, self.headers["User-Agent"]))
            at = int(since[6:-1]) if since and Shop.ranges else 0
            self.send_response(206 if at else 200)
            self.end_headers()
            self.wfile.write(data[at:][:Shop.cut])

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Shop)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(SP, "HOME", tmp_path / "speech")
    monkeypatch.setattr(SP, "PARTS", [{"url": f"http://127.0.0.1:{server.server_address[1]}/{n}", "name": n, "size": len(b),
                                       "sha256": hashlib.sha256(b).hexdigest(), "zip": n.endswith(".whl")} for n, b in files.items()])
    yield SimpleNamespace(files=files, asked=asked, handler=Shop)
    server.shutdown()


def test_the_download(shop):
    told = []
    assert not SP.installed()
    SP.install(lambda done, total, left: told.append(done))
    assert SP.installed() and told == sorted(told) and told[-1] == sum(map(len, shop.files.values()))
    assert (SP.engine() / "transcribe_cpp" / "__init__.py").is_file() and (SP.engine() / "transcribe_cpp_native" / "lib.txt").is_file()
    assert sorted(p.name for p in SP.HOME.iterdir()) == [SP.engine().name, SP.MODEL]          # nothing half-done stays
    assert {agent for *_, agent in shop.asked} == {"bf6-shorts"} and len(shop.asked) == 3
    SP.install()
    assert len(shop.asked) == 3
    assert SP.remove() > len(shop.files[SP.MODEL]) and not SP.installed() and SP.remove() == 0


@pytest.mark.parametrize("ranges", [True, False])
def test_a_download_that_broke_off_goes_on(shop, ranges):
    shop.handler.cut = 1_500_000
    with pytest.raises(SystemExit, match="goes on where it was"):
        SP.install()
    assert not SP.installed()
    shop.handler.cut, shop.handler.ranges = None, ranges
    SP.install()
    assert SP.installed() and (SP.HOME / SP.MODEL).read_bytes() == shop.files[SP.MODEL]
    assert shop.asked[-1][:2] == (SP.MODEL, "bytes=1500000-")


def test_a_damaged_download_is_refused(shop):
    shop.files[SP.MODEL] = b"!" + shop.files[SP.MODEL][1:]
    with pytest.raises(SystemExit, match="damaged"):
        SP.install()
    assert not SP.installed() and not list(SP.HOME.glob(f"{SP.MODEL}*"))


def test_a_download_can_be_cancelled(shop, monkeypatch):
    monkeypatch.setattr(working, "stop", SimpleNamespace(asked=True), raising=False)
    with pytest.raises(Stopped):
        SP.install()
    assert not SP.installed()


def test_no_room_and_no_program(shop, monkeypatch):
    monkeypatch.setattr(SP.shutil, "disk_usage", lambda p: SimpleNamespace(free=1000))
    with pytest.raises(SystemExit, match="MB is free"):
        SP.install()
    monkeypatch.setattr(SP, "PARTS", [])
    with pytest.raises(SystemExit, match="this system"):
        SP.install()
    assert not SP.installed()


# ---------------------------------------------------------------- a short's lines
@pytest.fixture
def lib(monkeypatch, tmp_path):
    """Clips "here" and "other" with the usual tracks; short "s" with a cut of each, in a style with subtitles on. What is
    heard is a word every 5 s: the number of the track that was listened to."""
    clean()
    SP.TRACKS_JSON.unlink(missing_ok=True)
    for d in ("recipes", "styles"):
        shutil.copytree(REPO / d, ROOT / d)
    (ROOT / "config.yaml").write_text("clip_sources: [clips/]\nplayer_name: Tester\n", encoding="utf-8")
    (ROOT / "clips").mkdir()
    for c in ("here", "other"):
        (ROOT / "clips" / f"{c}.mp4").write_bytes(b"not really a video")
    atomic_write_json(ROOT / "clips.json", {c: {"name": f"{c}.mp4", "path": str(ROOT / "clips" / f"{c}.mp4"), "duration": 60} for c in ("here", "other")})
    write_csv(ROOT / "moments.csv", [{**moment("here_1000", "here"), "preview_start": "2.00", "preview_end": "18.00"},
                                     {**moment("other_1000", "other"), "preview_start": "2.00", "preview_end": "18.00"}], MOMENT_FIELDS)
    monkeypatch.setattr(A, "tracks", lambda path: FULL)
    monkeypatch.setattr(SP, "HOME", fake_speech(tmp_path / "speech"))
    monkeypatch.setattr(H, "JOBS", H.Jobs())
    heard = []

    def listen(pieces, words, cpu):
        heard.extend((p["clip"], p["voice"], p["track"], p["from"], p["to"]) for p in pieces)
        return [([[t, t + 0.5, f"track{p['track']}"] for t in np.arange(1, p["to"] - p["from"], 5)], np.full(1000, -20.0)) for p in pieces]
    monkeypatch.setattr(SP, "_listen", listen)
    R.new_short("s", "all", hint=False)
    R.save_cutlist("s", [{"moment_id": "here_1000", "in": 7, "out": 12}, {"moment_id": "other_1000", "in": 7, "out": 12}])
    style({"enabled": True})
    yield heard
    SP.TRACKS_JSON.unlink(missing_ok=True)
    clean()


def style(subtitles: dict):
    (R.short_dir("s") / "style.yaml").write_text(yaml.safe_dump({"subtitles": subtitles}), encoding="utf-8")


def lines(clip="here", voice=None):
    return [(x["start"], x["text"]) for x in SP.load("s")["clips"].get(clip, {}).get("lines", []) if voice in (None, x["voice"])]


def test_make_listens_to_what_a_cut_can_show(lib):
    got = SP.make("s")
    assert sorted(lib) == [(c, v, t, 2, 18) for c in ("here", "other") for v, t in (("voice_1", 4), ("voice_2", 3))]
    assert got["lines"] == 12 and got["without"] == []
    assert lines(voice="voice_1") == [(3, "track4"), (8, "track4"), (13, "track4")]
    assert SP.make("s")["lines"] == 0 and len(lib) == 4                     # all there
    R.save_cutlist("s", [{"moment_id": "here_1000", "in": 7, "out": 12, "parts": [[7, 8], [9, 12]]}])
    assert SP.make("s")["pieces"] == 0


def test_only_one_cut(lib):
    SP.make("s", only=["other_1000"])
    assert {c for c, *_ in lib} == {"other"} and not lines()


def test_a_corrected_line_stays(lib):
    SP.make("s")
    x = SP.load("s")["clips"]["here"]["lines"][0]
    SP.edit("s", {"clip": "here", "put": [{**x, "text": "  my own\n words ", "start": 3.456}]})
    SP.make("s")
    SP.fill("s")
    mine = SP.load("s")["clips"]["here"]["lines"]
    assert [y for y in mine if y.get("hand")] == [{**x, "text": "my own words", "start": 3.46, "hand": True}]
    n = len(mine)
    SP.make("s", only=["here_1000"], redo=True)                              # asked for: in place of all there is
    mine = SP.load("s")["clips"]["here"]["lines"]
    assert len(mine) == n and not any(y.get("hand") for y in mine)


def test_a_longer_cut_gets_only_what_is_new(lib):
    SP.make("s", voices=("voice_1",))
    SP.edit("s", {"clip": "here", "remove": [SP.load("s")["clips"]["here"]["lines"][0]["id"]]})
    before = lines()
    rows = [{**moment("here_1000", "here"), "preview_start": "2.00", "preview_end": "30.00"}]
    write_csv(ROOT / "moments.csv", rows, MOMENT_FIELDS)
    SP.make("s", voices=("voice_1",))
    assert lib[-1][3:] == (2, 30)
    assert lines()[:len(before)] == before and max(t for t, _ in lines()) > 18      # what you removed doesn't come back


def test_edits_that_cant_be(lib):
    ok = line(1, 1, 2)
    for bad in ({"clip": "nope", "put": [ok]}, {"clip": "here", "put": [{**ok, "text": " "}]}, {"clip": "here", "put": [{**ok, "end": 1}]},
                {"clip": "here", "put": [{**ok, "end": "nan"}]}, {"clip": "here", "put": [{**ok, "voice": "voice_3"}]}, {"clip": "here", "put": [{**ok, "id": "../x"}]},
                {"clip": "here", "put": [{"id": "abcd"}]}, {"clip": "here", "put": "x"}, {"clip": ["here"], "put": []}):
        with pytest.raises(SP.Wrong):
            SP.edit("s", bad)
    assert not R.subtitles_file("s").exists()
    SP.edit("s", {"clip": "here", "put": [ok]})
    SP.edit("s", {"clip": "here", "put": [ok]})
    assert lines() == [(1, "hi")]
    SP.edit("s", {"clip": "here", "remove": [ok["id"]]})
    assert lines() == []


def test_a_damaged_file_says_so(lib):
    R.subtitles_file("s").write_text('{"clips": {"here": {"lines": [{"id": "a"}]}}}', encoding="utf-8")
    with pytest.raises(SystemExit, match="subtitles.json"):
        SP.make("s")


# ---------------------------------------------------------------- tracks with the wrong name
def test_another_track_for_a_voice(lib):
    """As in Fluffalufugas' older recordings, whose "Mic" is Discord and whose microphone has no name."""
    SP.make("s")
    x = SP.load("s")["clips"]["other"]["lines"][-1]
    SP.edit("s", {"clip": "other", "put": [{**x, "voice": "voice_1", "text": "mine"}]})
    SP.pick_track("s", {"clip": "here", "voice": "voice_1", "track": 1})
    assert lines(voice="voice_1") == [] and lines(voice="voice_2")
    assert "mine" in [t for _, t in lines("other")]                       # corrected there: that stays as it is
    SP.make("s")
    assert {t for _, t in lines(voice="voice_1")} == {"track1"}
    # Another short, with the same track names: the same track.
    assert SP.track_of({}, "x.mp4", "voice_1", "Mic") == 1 and SP.track_of({}, "x.mp4", "voice_2", "Discord") == 3
    SP.pick_track("s", {"clip": "here", "voice": "voice_1", "track": 0})
    assert SP.track_of({}, "x.mp4", "voice_1", "Mic") in (0, None) and not lines(voice="voice_1")
    assert SP.view("s")["clips"]["here"]["voices"]["voice_1"]["track"] in (0, None)
    for bad in (9, "1", None, True and "x"):
        with pytest.raises(SP.Wrong):
            SP.pick_track("s", {"clip": "here", "voice": "voice_1", "track": bad})


def test_recordings_without_the_tracks(lib, monkeypatch):
    monkeypatch.setattr(A, "tracks", lambda path: [{"n": 1, "label": ""}])
    got = SP.make("s")
    assert got == {"lines": 0, "pieces": 0, "without": ["here.mp4", "other.mp4"]} and not lib
    assert SP.view("s")["clips"]["here"]["voices"]["voice_1"]["track"] is None


def test_a_voice_without_a_name_is_off(lib):
    style({"enabled": True, "voice_2": {"track": ""}})
    SP.make("s")
    assert {v for _, v, *_ in lib} == {"voice_1"}


# ---------------------------------------------------------------- in the build
SEG = {"src_id": "abc", "in": 7.0, "out": 12.0, "label": "double", "weapons": "M4A1", "kills": 2, "kill_times": [10.0, 11.0], "counter_offset": 0, "audio": [1]}


def segs():
    s = R.short_style("s", R.load_short("s")["recipe"])
    return B.plan_short("s")["segs"], s


def test_the_plan_has_the_lines_and_the_cuts_name_changes_with_them(lib):
    was = segs()[0][0]
    SP.make("s")
    now, st = segs()
    assert [(x["voice"], x["start"], x["text"]) for x in now[0]["subtitles"]] == [("voice_1", 8, "track4"), ("voice_2", 8, "track3")]
    assert now[0]["file"] != was["file"]
    x = next(x for x in SP.load("s")["clips"]["here"]["lines"] if x["start"] > 12)
    SP.edit("s", {"clip": "here", "put": [{**x, "text": "out of the cut"}]})
    assert segs()[0][0]["file"] == now[0]["file"]
    style({"enabled": False})
    assert segs()[0][0]["file"] == was["file"] and "subtitles" not in segs()[0][0]


def test_without_subtitles_a_cut_keeps_its_name():
    plain = {"output": {"width": 1080, "height": 1920}}
    want = B.cut_file(SEG, plain)
    assert B.cut_file(SEG, {**plain, "subtitles": {**L.SUBTITLES, "enabled": True}}) == want == B.cut_file({**SEG, "subtitles": []}, plain)


def test_a_drawtext_for_each_row():
    st = {"output": {"width": 1080, "height": 1920}, "subtitles": {"enabled": True, "font": "Anton", "size": 60,
          "voice_2": {"position": "top", "margin": {"x": 0, "y": 100}, "color": "#123456"}}}
    seg = {**SEG, "subtitles": [line(1, 8, 9.5, "one two three four five six seven eight nine ten eleven twelve"), line(2, 8, 9, "yes")]}
    got = B.subtitle_filters(st, seg, 1080, 1920)
    assert len(got) == 3 and all("enable='gte(t,1.000)*lt(t,2" in f for f in got)
    assert ":y=1393:" in got[0] and ":y=1465:" in got[1]                    # 1920 - 440 - 2 rows of 72, and 57 down to where the letters stand
    assert ":y=157:" in got[2] and "0x123456" in got[2].lower()
    big = B.subtitle_filters({**st, "output": {"width": 2160, "height": 3840}}, seg, 2160, 3840)
    assert len(big) == 3 and ":y=2786:" in big[0]


def test_changed_since_the_build_only_when_it_shows(lib):
    made = lambda: R.fingerprint("s")  # noqa: E731
    without = made()
    SP.make("s")
    with_ = made()
    assert with_ != without
    x = SP.load("s")["clips"]["here"]["lines"][0]
    SP.edit("s", {"clip": "here", "put": [{**x, "text": "else"}]})
    assert made() != with_
    style({"enabled": False})
    off = made()
    SP.edit("s", {"clip": "here", "put": [{**x, "text": "again"}]})
    assert made() == off


def test_a_build_makes_what_is_missing(lib, monkeypatch):
    SP.fill("s", cpu=True)
    assert len(lib) == 4 and lines()
    monkeypatch.setattr(SP, "HOME", ROOT / "nothing")
    R.subtitles_file("s").unlink()
    SP.fill("s")                       # not enabled on this PC: goes on without
    assert len(lib) == 4 and not lines()
    style({"enabled": False})
    SP.fill("s")


def test_an_automatic_short_stays_untouched(lib, monkeypatch):
    monkeypatch.setattr(AU, "untouched", lambda name: True)
    marked = []
    monkeypatch.setattr(AU, "as_made", marked.append)
    SP.fill("s")
    assert marked == ["s"]
    SP.fill("s")
    assert marked == ["s"]


def test_a_backup_holds_the_corrections(lib):
    SP.make("s")
    SP.pick_track("s", {"clip": "here", "voice": "voice_1", "track": 1})
    names = {str(x) for x in BK._sources()}
    assert any("subtitles.json" in n for n in names) and any("voice-tracks.json" in n for n in names)


def test_the_download_is_shown_and_kept_on_the_disk_page(lib, monkeypatch):
    home = WORK / "speech"
    monkeypatch.setattr(SP, "HOME", home)
    fake_speech(home)
    g = next(g for g in D.scan()["groups"] if g["key"] == "speech")
    assert g["size"] and not g["unused"]
    D.clean()
    assert SP.installed()
    assert H.remove_speech()["freed"] and not SP.installed()


# ---------------------------------------------------------------- the style
def test_the_styles_settings(lib):
    good = PR.defaults("style")
    PR.check_style(PR.normalized("style", good))
    for wrong in ({"size": 5}, {"font": "Comic"}, {"voice_1": {"color": "red"}}, {"voice_2": {"position": "left"}}, {"voice_1": {"margin": {"x": -4, "y": 0}}}):
        with pytest.raises(PR.Invalid):
            PR.check_style(PR.normalized("style", {**good, "subtitles": wrong}))


# ---------------------------------------------------------------- all of it, with the stand-in
@pytest.mark.media
def test_from_a_recording_to_the_video(lib, monkeypatch, tmp_path):
    monkeypatch.undo()
    monkeypatch.setattr(SP, "HOME", tmp_path / "speech")
    monkeypatch.setattr(H, "JOBS", H.Jobs())
    make_clip(ROOT / "clips" / "here.mp4", 20, ["Full Mix", "Battlefield", "Discord", "Mic"])
    R.save_cutlist("s", [{"moment_id": "here_1000", "in": 7, "out": 12}])
    assert SP.make("s")["lines"]
    said = {x["voice"]: x["text"] for x in SP.load("s")["clips"]["here"]["lines"]}
    assert said == {"voice_1": "Tone of 660 hertz.", "voice_2": "Tone of 550 hertz."}
    assert not list(SP.NOW.glob("*"))
    video = shutil.copy(B.draft_short("s"), tmp_path / "with.mp4")
    style({"enabled": False})
    plain = B.draft_short("s")
    first = next(x for x in SP.load("s")["clips"]["here"]["lines"] if x["voice"] == "voice_1" and x["start"] > 7)
    drawn = lambda t: np.abs(picture(video, t) - picture(plain, t)).mean(axis=(1, 2))         # noqa: E731  (of each row of the picture)
    now = drawn(first["start"] - 7 + 0.3)
    assert now[700:740].mean() > 10 > 3 > now[:600].mean() and now[760:].mean() < 3        # 220 above the bottom of 960, and the other voice's above that
    assert drawn(first["end"] - 7 + 0.3).max() < 6
