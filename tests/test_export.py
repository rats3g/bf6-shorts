"""Exporting a short for a video editor (bf6/export.py): the timeline file and one video per cut."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from fractions import Fraction

import pytest

from bf6 import audio as A
from bf6 import build as B
from bf6 import export as E
from bf6 import shorts as R
from bf6.kills import FIELDS as KILL_FIELDS
from bf6.moments import FIELDS as MOMENT_FIELDS
from bf6.util import ROOT, atomic_write_json, find_tool, write_csv
from conftest import delete


@pytest.mark.parametrize("avg, aim, rate", [
    ("60/1", "60/1", 60), ("60000/1001", "60000/1001", Fraction(60000, 1001)), ("30000/1001", "0/0", Fraction(30000, 1001)),
    ("5998/100", "60/1", 60), ("5996/100", "60/1", 60),            # a frame dropped now and then
    ("595/10", "90000/1", 60),                                     # an uneven recording: its aim says nothing
    ("120/1", "120/1", 120), ("37/1", "37/1", 37), ("0/0", "0/0", 30)])
def test_the_frame_rate_a_recording_was_meant_to_have(avg, aim, rate):
    assert E.frame_rate({"avg_frame_rate": avg, "r_frame_rate": aim}) == rate


@pytest.mark.parametrize("path, url", [
    ("C:\\Videos\\My clip #1 (é).mp4", "file://localhost/C:/Videos/My%20clip%20%231%20%28%C3%A9%29.mp4"),
    ("\\\\nas\\clips\\a.mp4", "file://nas/clips/a.mp4"), ("/home/x/a.mp4", "file://localhost/home/x/a.mp4")])
def test_where_a_recording_is(path, url):
    assert E.path_url(path) == url


def a_cut(n=1, of=5, label="triple", weapons=("M4A1",), **more) -> dict:
    return {"n": n, "of": of, "label": label, "weapons": list(weapons), **more}


def test_what_a_cuts_video_is_called():
    assert E.video_name(a_cut()) == "01 triple M4A1.mp4"
    assert E.video_name(a_cut(12, 120, "quad", ["M4A1", "M67"])) == "012 quad M4A1, M67.mp4"
    assert E.video_name(a_cut(weapons=[])) == "01 triple.mp4"
    assert E.video_name(a_cut(weapons=['a/b:c"?'])) == "01 triple a_b_c__.mp4"           # what Windows refuses
    assert len(E.video_name(a_cut(weapons=[f"Weapon {i}" for i in range(40)]))) <= E.NAME_MAX + 7


def file(name="a.mp4", rate=Fraction(60), size=(2560, 1440), tracks=2, **more) -> dict:
    from pathlib import Path
    return {"path": Path("/v") / name, "rate": rate, "width": size[0], "height": size[1], "duration": 60.0, "deep": False,
            "timecode": "00:00:00:00", "audio": [{"channels": 2, "rate": 48000}] * tracks, "labels": [""] * tracks, **more}


def seq(cuts) -> ET.Element:
    return ET.fromstring(E.timeline_xml("friday", cuts)).find("sequence")


def items(track) -> list[tuple]:
    return [tuple(int(c.find(t).text) for t in ("start", "end", "in", "out")) for c in track]


def test_the_timeline_has_the_cuts_in_order_with_every_track_and_a_marker_at_each_kill():
    a, b = file("a.mp4", tracks=3), file("b.mp4", Fraction(30), (1920, 1080), tracks=1)
    s = seq([a_cut(1, kills=[(12.0, "M4A1"), (13.5, "")], file=a, audio=[2], **{"in": 10.0, "out": 15.0}),
             a_cut(2, label="single", kills=[(3.0, "M67")], file=b, audio=[1], **{"in": 1.5, "out": 4.0}),
             a_cut(3, kills=[(30.0, "P90")], file=a, audio=[1, 3], **{"in": 29.99, "out": 31.0})])
    assert (s.findtext("name"), s.findtext("duration"), s.findtext("rate/timebase")) == ("friday", str(300 + 150 + 61), "60")
    size = s.find("media/video/format/samplecharacteristics")
    assert (size.findtext("width"), size.findtext("height")) == ("2560", "1440")                # as most of the footage

    video = s.find("media/video/track")
    # In and out in the recording's own frames: 30 a second for the second cut.
    assert items(video) == [(0, 300, 600, 900), (300, 450, 45, 120), (450, 511, 1799, 1860)]
    assert [c.findtext("rate/timebase") for c in video] == ["60", "30", "60"]
    tracks = s.findall("media/audio/track")
    assert [items(t) for t in tracks] == [items(video), [items(video)[0], items(video)[2]], [items(video)[0], items(video)[2]]]
    assert [{c.findtext("sourcetrack/trackindex") for c in t} for t in tracks] == [{"1"}, {"2"}, {"3"}]
    # On: what the short uses. The rest is there, off.
    assert [[c.findtext("enabled") for c in t] for t in tracks] == [["FALSE", "TRUE", "TRUE"], ["TRUE", "FALSE"], ["FALSE", "TRUE"]]

    marks = [(m.findtext("name"), m.findtext("comment"), int(m.findtext("in"))) for m in s.findall("marker")]
    assert marks == [("Kill 1: M4A1", "Cut 1, triple", 120), ("Kill 2", "Cut 1, triple", 210),
                     ("Kill 3: M67", "Cut 2, single", 390), ("Kill 4: P90", "Cut 3, triple", 451)]

    clips = list(s.iter("clipitem"))
    ids = [c.get("id") for c in clips]
    assert len(set(ids)) == len(ids) == 3 + 4 + 0 + 3
    for c in clips:                         # each is linked with the picture and sound of its cut
        mine = {i for i in ids if i.startswith(c.get("id").rsplit("-", 2)[0] + "-")}
        assert {ln.findtext("linkclipref") for ln in c.findall("link")} == mine
    files = [f for f in s.iter("file") if len(f)]
    assert [f.findtext("pathurl") for f in files] == ["file://localhost/v/a.mp4", "file://localhost/v/b.mp4"]  # told once each
    assert [len(f.findall("media/audio")) for f in files] == [3, 1]


def test_cuts_follow_each_other_without_gaps_at_5994():
    f = file(rate=Fraction(60000, 1001))
    s = seq([a_cut(i, kills=[], file=f, audio=[1], **{"in": 1.03 * i, "out": 1.03 * i + 2.34}) for i in range(1, 30)])
    got = items(s.find("media/video/track"))
    assert s.findtext("rate/ntsc") == "TRUE" and got[0][0] == 0
    assert all(p[1] == q[0] for p, q in zip(got, got[1:])) and all(e - b == y - x == 140 for b, e, x, y in got)


def test_a_timeline_of_recordings_without_sound():
    s = seq([a_cut(kills=[], file=file(tracks=0), audio=[], **{"in": 0.0, "out": 1.0})])
    assert s.findall("media/audio/track") == [] and len(s.findall("media/video/track/clipitem")) == 1


# ---------------------------------------------------------------- whole exports, on a small library
@pytest.fixture(scope="module")
def recordings(tmp_path_factory):
    d = tmp_path_factory.mktemp("recordings")
    make = [find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=12", "-f", "lavfi", "-i", "sine=300:d=12",
            "-f", "lavfi", "-i", "sine=600:d=12", "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "libx264", "-preset", "ultrafast",
            "-g", "300", "-pix_fmt", "yuv420p", "-c:a", "aac", "-metadata:s:a:0", "title=Full Mix", "-metadata:s:a:1", "title=Mic"]
    subprocess.run([*make, str(d / "a.mp4")], check=True)
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-i", str(d / "a.mp4"), "-map", "0:v", "-c:v", "libx265", "-preset", "ultrafast",
                    "-x265-params", "log-level=error", "-pix_fmt", "yuv420p10le",
                    "-vf", "setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc", str(d / "hdr.mp4")], check=True)
    return d


@pytest.fixture
def short(recordings):
    def clean():
        for p in ("shorts", "recipes", "styles", "work"):
            shutil.rmtree(ROOT / p, ignore_errors=True)
        for p in ("kills.csv", "moments.csv", "clips.json", "config.yaml"):
            delete(ROOT / p)
    clean()
    (ROOT / "config.yaml").write_text("clip_sources: [clips/]\nplayer_name: Tester\naudio_tracks: [Mic]\n", encoding="utf-8")
    atomic_write_json(ROOT / "clips.json", {
        "a": {"name": "a.mp4", "path": str(recordings / "a.mp4"), "duration": 12},
        "hdr": {"name": "hdr.mp4", "path": str(recordings / "hdr.mp4"), "duration": 12},
        "gone": {"name": "gone.mp4", "path": str(recordings / "gone.mp4"), "duration": 12, "missing": True}})
    write_csv(ROOT / "moments.csv", [
        {"id": f"{c}_0300", "clip": c, "recorded_at": "2026-12-01T20:00:00", "start": "0", "end": "9", "kills": 3, "label": "triple",
         "weapons": "M4A1; M67", "min_confidence": "0.9", "kill_times": "3.00;5.00;6.50"} for c in ("a", "hdr", "gone")], MOMENT_FIELDS)
    write_csv(ROOT / "kills.csv", [{"clip": "a", "timestamp": t, "weapon": w} for t, w in (("3.00", "M4A1"), ("5.00", "M67"), ("6.50", "M4A1"))],
              KILL_FIELDS)
    d = R.short_dir("friday")
    d.mkdir(parents=True)
    (d / "recipe.yaml").write_text("style: gone\n", encoding="utf-8")            # no style is needed
    yield d
    clean()


def cutlist(*cuts):
    R.save_cutlist("friday", [{"moment_id": f"{c}_0300", "in": a, "out": b} for c, a, b in cuts])


def streams(f) -> list[dict]:
    return E.ffprobe(f)["streams"]


@pytest.mark.media
def test_export_the_timeline(short):
    cutlist(("a", 4.5, 8), ("gone", 1, 8), ("a", 2, 4))
    got = E.export("friday", "resolve")
    assert got == {"file": "friday.xml", "files": 1, "left_out": [{"n": 2, "why": "its recording is missing"}], "tracks": "1 Full Mix, 2 Mic"}
    s = ET.parse(short / "friday.xml").getroot().find("sequence")
    assert items(s.find("media/video/track")) == [(0, 105, 135, 240), (105, 165, 60, 120)]
    assert [[c.findtext("enabled") for c in t] for t in s.findall("media/audio/track")] == [["FALSE"] * 2, ["TRUE"] * 2]
    assert [(m.findtext("name"), m.findtext("comment"), m.findtext("in")) for m in s.findall("marker")] == \
        [("Kill 1: M67", "Cut 1, triple", "15"), ("Kill 2: M4A1", "Cut 1, triple", "60"), ("Kill 3: M4A1", "Cut 3, triple", "135")]
    assert E.made("friday")["resolve"] and E.made("friday")["cuts"] is None


@pytest.mark.media
def test_export_one_video_per_cut(short, recordings):
    cutlist(("a", 4.5, 6.0), ("hdr", 1, 2))
    got = E.export("friday", "cuts")
    assert (got["file"], got["files"], got["left_out"]) == ("cuts", 2, [])
    a, hdr = short / "cuts" / "01 triple M4A1, M67.mp4", short / "cuts" / "02 triple M4A1, M67.mp4"
    assert sorted((short / "cuts").iterdir()) == [a, hdr]
    v, *sound = streams(a)
    assert (v["width"], v["height"], v["r_frame_rate"], v["nb_frames"]) == (320, 180, "30/1", "45")
    assert [t["label"] for t in A.tracks(str(a))] == ["Full Mix", "Mic"]
    assert [float(s["duration"]) for s in sound] == [pytest.approx(1.5, abs=0.03)] * 2
    # It starts at the very frame, though the recording has no keyframe there.
    raw = lambda f, at: subprocess.run([find_tool("ffmpeg"), "-v", "error", "-ss", str(at), "-i", str(f), "-frames:v", "1", "-pix_fmt", "gray",  # noqa: E731
                                        "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
    off = lambda x, y: sum(abs(p - q) for p, q in zip(x, y)) / len(x)  # noqa: E731
    first = raw(a, 0)
    assert off(first, raw(recordings / "a.mp4", 4.5)) < 2 < off(first, raw(recordings / "a.mp4", 4.6))
    v, = streams(hdr)
    assert (v["codec_name"], v["pix_fmt"], v["color_transfer"]) == ("hevc", "yuv420p10le", "smpte2084")       # HDR stays HDR
    assert not (ROOT / "work" / "build" / "friday").exists()


@pytest.mark.media
def test_a_cut_without_its_quiet_parts_is_one_video(short, recordings):
    """All its tracks, each part from its very first frame."""
    R.save_cutlist("friday", [{"moment_id": f"{c}_0300", "in": a, "out": b, **more} for c in ("a", "hdr") for a, b, more in (
        (1.1, 2.6, {}), (4.5, 5.5, {"transition": "cut", "quiet": "left out"}), (8, 9, {"transition": "cut", "quiet": "left out"}))])
    got = E.export("friday", "cuts")
    assert (got["files"], got["left_out"]) == (2, [])
    a, hdr = short / "cuts" / "01 triple M4A1, M67.mp4", short / "cuts" / "02 triple M4A1, M67.mp4"
    v, *sound = streams(a)
    assert (v["width"], v["height"], v["r_frame_rate"], v["nb_frames"]) == (320, 180, "30/1", "105")
    assert [t["label"] for t in A.tracks(str(a))] == ["Full Mix", "Mic"]
    assert [float(s["duration"]) for s in sound] == [pytest.approx(3.5, abs=0.05)] * 2
    raw = lambda f, at: subprocess.run([find_tool("ffmpeg"), "-v", "error", "-ss", str(at), "-i", str(f), "-frames:v", "1", "-pix_fmt", "gray",  # noqa: E731
                                        "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
    off = lambda x, y: sum(abs(p - q) for p, q in zip(x, y)) / len(x)  # noqa: E731
    for at, was in ((0, 1.1), (1.5, 4.5), (2.5, 8)):
        assert off(raw(a, at), raw(recordings / "a.mp4", was)) < 2 < off(raw(a, at), raw(recordings / "a.mp4", was + 0.1)), at
    v, = streams(hdr)
    assert (v["codec_name"], v["pix_fmt"], v["color_transfer"], v["nb_frames"]) == ("hevc", "yuv420p10le", "smpte2084", "105")
    s = ET.parse((E.export("friday", "resolve"), short / "friday.xml")[1]).getroot().find("sequence")       # there: a clip per part
    assert items(s.find("media/video/track"))[:3] == [(0, 45, 33, 78), (45, 75, 135, 165), (75, 105, 240, 270)]


@pytest.mark.media
def test_a_next_export_takes_away_what_the_last_one_made(short, monkeypatch):
    monkeypatch.setattr(E, "render_cut", lambda c, dst: dst.write_bytes(b"%d" % c["n"]))
    d = short / "cuts"
    cutlist(("a", 1, 2), ("a", 2, 3), ("a", 4, 5), ("a", 6, 7))
    E.export("friday", "cuts")
    (d / "03 triple M4A1, M67.mp4").write_bytes(b"edited since")
    (d / "05 mine.mp4").write_bytes(b"mine")
    cutlist(("a", 1, 2))
    E.export("friday", "cuts")
    assert sorted(p.name for p in d.iterdir()) == ["01 triple M4A1, M67.mp4", "03 triple M4A1, M67.mp4", "05 mine.mp4"]
    shutil.rmtree(d)
    assert E.made("friday")["cuts"] is None


@pytest.mark.media
@pytest.mark.parametrize("noted", [True, False])        # False: exported by a release up to v0.15
def test_the_video_of_a_cut_whose_recording_is_gone_since_stays(short, monkeypatch, noted):
    """It can't be made again."""
    monkeypatch.setattr(E, "render_cut", lambda c, dst: dst.write_bytes(f"{c['id']} {c['in']:g}".encode()))
    d, triple = short / "cuts", "triple M4A1, M67.mp4"
    cutlist(("hdr", 1, 2), ("a", 1, 2), ("a", 4, 5))
    E.export("friday", "cuts")
    if not noted:
        rec = json.loads((short / "export.json").read_text(encoding="utf-8"))
        for x in rec["cuts"]["files"]:
            del x["moment"]
        atomic_write_json(short / "export.json", rec)
    clips = json.loads((ROOT / "clips.json").read_text(encoding="utf-8"))
    there = clips["hdr"]["path"]
    clips["hdr"].update(path="gone.mp4", missing=True)
    atomic_write_json(ROOT / "clips.json", clips)
    texts = lambda: {p.name: p.read_text() for p in d.iterdir()}  # noqa: E731

    cutlist(("hdr", 1, 2), ("a", 1, 3))                       # and the last cut was taken out
    got = E.export("friday", "cuts")
    assert texts() == {f"01 {triple}": "hdr_0300 1", f"02 {triple}": "a_0300 1",
                       **({} if noted else {f"03 {triple}": "a_0300 4"})}         # called the same: to be sure, it stays too
    assert got["files"] == 1 and got["left_out"][0]["n"] == 1 and got["left_out"][0]["why"].startswith("its recording is missing")
    if noted:
        assert got["left_out"] == [{"n": 1, "why": "its recording is missing, but its video from before stays"}]
        cutlist(("a", 1, 2), ("hdr", 1, 2), ("a", 2, 3))      # another cut gets its name
        E.export("friday", "cuts")
        assert texts() == {f"01 {triple}": "a_0300 1", "02 triple M4A1, M67 (2).mp4": "hdr_0300 1", f"03 {triple}": "a_0300 2"}
    clips["hdr"].update(path=there, missing=False)            # it's back: the last export's videos, and no others
    atomic_write_json(ROOT / "clips.json", clips)
    cutlist(("hdr", 3, 4),)
    E.export("friday", "cuts")
    assert texts() == {f"01 {triple}": "hdr_0300 3"}


@pytest.mark.media
def test_an_export_that_fails_leaves_the_last_one(short, recordings, tmp_path):
    cutlist(("a", 1, 2))
    E.export("friday", "cuts")
    f = short / "cuts" / "01 triple M4A1, M67.mp4"
    was = f.read_bytes()
    bad = tmp_path / "bad.mp4"
    bad.write_bytes((recordings / "a.mp4").read_bytes()[:20000])            # its index is at the end: gone
    os.utime(bad, (time.time() - 3600,) * 2)
    clips = json.loads((ROOT / "clips.json").read_text(encoding="utf-8"))
    clips["hdr"]["path"] = str(bad)
    atomic_write_json(ROOT / "clips.json", clips)
    cutlist(("a", 3, 4), ("hdr", 1, 2))
    with pytest.raises(B.NotBuilt) as e:
        E.export("friday", "cuts")
    assert e.value.code == ("Cut 2 (triple · M4A1, M67) couldn't be made: its recording is cut off, it never finished. "
                            "Remove that cut to export the rest.")
    assert [p.name for p in f.parent.iterdir()] == [f.name] and f.read_bytes() == was


@pytest.mark.media
def test_nothing_to_export(short):
    cutlist()
    with pytest.raises(SystemExit, match="is empty: accept some moments first"):
        E.export("friday", "resolve")
    cutlist(("gone", 1, 8))
    with pytest.raises(SystemExit, match="the recordings of all cuts are missing"):
        E.export("friday", "cuts")
    assert [p.name for p in short.iterdir() if p.name not in ("recipe.yaml", "cutlist.csv")] == []
