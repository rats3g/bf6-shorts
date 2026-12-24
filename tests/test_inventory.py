"""Finding clips (bf6/inventory.py, stage 1)."""
from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from bf6 import home as H
from bf6 import inventory as I
from bf6 import kills as K
from bf6 import pipeline as P
from bf6 import stats as ST
from bf6.moments import load as load_moments
from bf6.util import ROOT, WORK, atomic_write_json
from dev.synthetic import make_clip


def names(*sources) -> list[str]:
    return [p.name for p, _ in I.discover([str(s) for s in sources], [], ["mp4"])]


def test_a_folder_or_file_with_brackets_in_its_name(tmp_path):
    """[ ] also mean something in a pattern, so such a folder was searched as one: nothing found."""
    folder = tmp_path / "Clips [BF6]"
    folder.mkdir()
    (folder / "a [1].mp4").write_bytes(b"a")
    (folder / "b.mp4").write_bytes(b"b")
    assert names(folder) == ["a [1].mp4", "b.mp4"]
    assert names(folder / "a [1].mp4") == ["a [1].mp4"]


def test_patterns_still_work(tmp_path):
    for n in ("a1.mp4", "a2.mp4", "b1.mp4"):
        (tmp_path / n).write_bytes(b"x")
    assert names(tmp_path / "a*.mp4") == ["a1.mp4", "a2.mp4"]
    assert names(tmp_path / "[ab]1.mp4") == ["a1.mp4", "b1.mp4"]


# ---------------------------------------------------------------- clips that can't be read
@pytest.fixture
def folder(tmp_path):
    (ROOT / "clips.json").unlink(missing_ok=True)
    d = tmp_path / "clips"
    d.mkdir()
    yield d
    (ROOT / "clips.json").unlink(missing_ok=True)


def look(folder) -> dict:
    """Stage 1 on the folder: {"active": names, "unreadable": {name: why}, "probed": names}."""
    for f in folder.iterdir():                       # finished a while ago, unless a test says when
        if abs(time.time() - f.stat().st_mtime) < I.SETTLED:
            os.utime(f, (int(time.time()) - 600,) * 2)
    probed, real = [], I.ffprobe
    I.ffprobe = lambda path: (probed.append(path.name), real(path))[1]
    try:
        got = I.run_inventory({"clip_sources": [str(folder)], "extensions": ["mp4", "mkv"]})
    finally:
        I.ffprobe = real
    clips = I.load_clips()
    assert clips == got["clips"]
    return {"active": sorted(clips[c]["name"] for c in got["active"]), "probed": sorted(probed),
            "unreadable": {clips[c]["name"]: clips[c]["unreadable"] for c in got["unreadable"]}, "ids": set(clips)}


@pytest.mark.media
def test_clips_that_cant_be_read_say_why_and_are_left_alone(folder, capsys):
    good = folder / "good.mp4"
    make_clip(good, 2, [None])
    whole = good.read_bytes()
    (folder / "empty.mp4").write_bytes(b"")
    (folder / "empty too.mp4").write_bytes(b"")                  # not a copy of the other
    (folder / "cut.mp4").write_bytes(whole[:len(whole) // 2])
    (folder / "text.mkv").write_bytes(b"not a video " * 500)
    first = look(folder)
    assert first["active"] == ["good.mp4"]
    assert first["unreadable"] == {"empty.mp4": "empty file", "empty too.mp4": "empty file",
                                   "cut.mp4": "cut off: the recording didn't finish",
                                   "text.mkv": "damaged, or not a video"}
    assert "cut.mp4: cut off" in capsys.readouterr().out
    assert P.plan(I.load_clips(), [c for c in first["ids"] if not I.load_clips()[c].get("unreadable")],
                  None, None)["detect"]                          # only the good one goes on

    assert look(folder) == {**first, "probed": []}               # not looked at again

    # The recording finished after all: another size, so it's tried again, and is a clip like any other.
    shutil.copy(good, folder / "cut.mp4")
    with open(folder / "cut.mp4", "ab") as f:
        f.write(b"\0" * 64)
    (folder / "text.mkv").unlink()                               # and one was deleted
    got = look(folder)
    assert got["active"] == ["cut.mp4", "good.mp4"] and got["probed"] == ["cut.mp4"]
    assert set(got["unreadable"]) == {"empty.mp4", "empty too.mp4"}
    assert len(got["ids"]) == 4 and not any(c.get("missing") for c in I.load_clips().values())


@pytest.mark.media
def test_a_file_of_the_same_size_but_another_time_is_tried_again(folder):
    """A recorder that sets the size aside first; its first 4 MB (the clip's id) may not change."""
    f = folder / "a.mp4"
    f.write_bytes(b"")
    look(folder)
    os.utime(f, (1_800_000_000, 1_800_000_000))
    assert look(folder)["probed"] == ["a.mp4"]
    assert look(folder)["probed"] == []


@pytest.mark.media
def test_a_clip_not_readable_before_reasons_were_kept_is_looked_at_once_more(folder):
    (folder / "a.mp4").write_bytes(b"")
    look(folder)
    clips = I.load_clips()
    for c in clips.values():
        del c["unreadable"]
    atomic_write_json(ROOT / "clips.json", clips)
    got = look(folder)
    assert got["probed"] == ["a.mp4"] and got["unreadable"] == {"a.mp4": "empty file"} and got["active"] == []
    assert look(folder)["probed"] == []


@pytest.mark.media
def test_a_clip_that_goes_or_is_locked_while_the_folder_is_looked_through(folder, monkeypatch, capsys):
    """It stopped the whole analysis, and what was read of the other clips was lost."""
    for i, name in enumerate(("a", "b", "c", "d"), start=1):
        make_clip(folder / f"{name}.mp4", i, [None])
    look(folder)
    known = {c["name"]: cid for cid, c in I.load_clips().items()}
    for name in ("a", "c", "d"):                                 # looked at again: another time
        os.utime(folder / f"{name}.mp4", (1_800_000_000, 1_800_000_000))
    real, listed = open, I.discover

    def goes(*args, **kw):
        got = listed(*args, **kw)
        (folder / "b.mp4").unlink()
        return got

    def locked(path, *args, **kw):
        if Path(str(path)).name == "c.mp4":
            raise PermissionError(13, "The process cannot access the file")
        return real(path, *args, **kw)
    monkeypatch.setattr(I, "discover", goes)
    monkeypatch.setattr("builtins.open", locked)
    got = I.run_inventory({"clip_sources": [str(folder)], "extensions": ["mp4"]})
    clips = I.load_clips()
    assert sorted(clips[c]["name"] for c in got["active"]) == ["a.mp4", "d.mp4"] and got["writing"] == ["c.mp4"]
    assert {c["name"] for c in clips.values() if c["missing"]} == {"b.mp4"} and set(clips) == set(known.values())
    assert "c.mp4 can't be opened now" in capsys.readouterr().out


@pytest.mark.media
def test_two_files_that_swapped_names(folder):
    (folder / "a.mp4").write_bytes(b"not a video " * 500)
    look(folder)
    (folder / "a.mp4").rename(folder / "0.mp4")                  # found first, under its new name ...
    (folder / "a.mp4").write_bytes(b"nor is this " * 400)       # ... then the file that took the old one
    assert set(look(folder)["unreadable"]) == {"0.mp4", "a.mp4"}


@pytest.mark.parametrize("error", ["Permission denied", "No such file or directory", ""])
def test_a_drive_that_went_away_isnt_held_against_the_clip(tmp_path, error):
    f = tmp_path / "a.mp4"
    f.write_bytes(b"x")
    assert I.why_unreadable(f, {"error": f"{f}: {error}"}) == ""


def test_unreadable_clips_on_the_home_and_stats_pages(folder, monkeypatch):
    bad = {"name": "bad.mp4", "path": str(folder / "bad.mp4"), "recorded_at": "2026-12-01T20:00:00", "duration": 0,
           "unreadable": "empty file", "stages": {}}
    atomic_write_json(ROOT / "clips.json", {"b": bad, "g": {**bad, "name": "good.mp4", "unreadable": ""}})
    c = H.counts()
    assert c["unreadable"] == [{"id": "b", "name": "bad.mp4", "why": "empty file"}] and c["clips"] == 1
    assert ST.compute()["totals"]["clips"] == 1
    opened = []
    monkeypatch.setattr(H, "open_folder", lambda d, f: opened.append((d, f)))
    assert H.show_clip("b") == {"ok": True} and opened == [(folder, folder / "bad.mp4")]
    for unknown in ("nope", None, ["b"]):
        with pytest.raises(LookupError):
            H.show_clip(unknown)


def test_redoing_a_clip_that_cant_be_read_says_so():
    clips = {"b": {"name": "bad.mp4", "path": "/bad.mp4", "unreadable": "empty file", "stages": {}}}
    with pytest.raises(SystemExit, match="bad.mp4 can't be read .empty file."):
        P.plan(clips, [], "bad", None)
    with pytest.raises(SystemExit, match="no clip matches"):
        P.plan(clips, [], "other", None)


# ---------------------------------------------------------------- recordings that grow
@pytest.fixture
def analysis(folder, monkeypatch):
    """analysis(): stages 1-4 on the folder, where a clip's kills are at `analysis.kills` (seconds),
    those its file is long enough for (100 kB a second). Returns {clip: [(time, weapon)]}."""
    data = [ROOT / n for n in ("kills.csv", "deaths.csv", "moments.csv")]

    def clean():
        for f in data:
            f.unlink(missing_ok=True)
        shutil.rmtree(WORK, ignore_errors=True)

    clean()
    line = np.zeros((30, 150, 3), np.uint8)

    def detect(path, entry, cfg, save, kills_too=True):
        kills = [{"timestamp": t, "detect_conf": 0.9, "victim": "x", "icon": None, "line": line}
                 for t in run.kills if t * 100_000 <= os.path.getsize(path)]
        for k in kills:
            save(k)
        return {"kills": kills, "deaths": [], "spawns": [], "preexisting": 0}

    monkeypatch.setattr(P, "detect_clip", detect)
    monkeypatch.setattr(P, "snapshot", lambda *a: True)
    monkeypatch.setattr("bf6.names.ensure", lambda *a: True)

    def run() -> dict:
        cfg = {"clip_sources": [str(folder)], "extensions": ["mp4", "mkv"]}
        for stage in (2, 3, 4):
            P.run_all(cfg, stage=stage)
        out = {c: [] for c in I.load_clips()}
        for r in K.load():
            out[r["clip"]].append((float(r["timestamp"]), r["weapon"]))
        return out

    run.kills = [1.0, 5.0, 9.0]
    yield run
    clean()


@pytest.fixture(scope="module")
def recording(tmp_path_factory) -> bytes:
    f = tmp_path_factory.mktemp("rec") / "r.mkv"
    make_clip(f, 12, [None], crf=18)
    data = f.read_bytes()
    assert len(data) > 1_000_000
    return data


def written(f, data: bytes, size: int | None = None, ago: float = 600):
    """The .mkv as it is once `size` bytes are written (None: finished). Its length and
    duration are only filled in when a recording ends, so its first bytes change then."""
    if size:
        at = data.index(b"\x18\x53\x80\x67") + 4                  # the segment's size: unknown until then
        data = data[:at] + b"\x01" + b"\xff" * 7 + data[at + 8:]
        at = data.index(b"\x44\x89\x88")                          # the duration: left empty
        data = (data[:at] + b"\xec\x89" + b"\0" * 9 + data[at + 11:])[:size]
    f.write_bytes(data)
    os.utime(f, (time.time() - ago,) * 2)


def name(clip: str, t: float, weapon: str):
    rows = K.load()
    next(r for r in rows if r["clip"] == clip and float(r["timestamp"]) == t).update(
        weapon=weapon, method="manual", manual="true")
    K.save(rows)


@pytest.mark.media
@pytest.mark.parametrize("file", ["my clip.mkv", "2026-12-01 20-00-00.mkv"])
def test_a_recording_that_grew_stays_one_clip(folder, analysis, recording, file):
    """Analyzed three times while it grew, it became three clips with the same kill three times."""
    f = folder / file
    written(f, recording, 200_000)
    (cid, kills), = analysis().items()
    assert kills == [(1.0, "unknown")]
    name(cid, 1.0, "M4A1")
    moment = load_moments()[0]["id"]

    written(f, recording, 600_000)
    assert analysis() == {cid: [(1.0, "M4A1"), (5.0, "unknown")]}
    written(f, recording)
    assert analysis() == {cid: [(1.0, "M4A1"), (5.0, "unknown"), (9.0, "unknown")]}
    e = I.load_clips()[cid]
    assert (e["size"], round(e["duration"]), e["missing"]) == (len(recording), 12, False)
    assert load_moments()[0]["id"] == moment                    # what cut lists know it by
    copy = folder / "0.mkv"                                     # one made while it was being recorded ...
    written(copy, recording, 200_000)
    assert set(analysis()) == {cid}
    copy.unlink()
    f.rename(folder / "renamed.mkv")                            # ... and the clip is known by what it is now
    assert set(analysis()) == {cid} and I.load_clips()[cid]["name"] == "renamed.mkv"


@pytest.mark.media
def test_a_kill_named_by_hand_stays_when_a_longer_recording_doesnt_show_it(folder, analysis, recording):
    f = folder / "a.mkv"
    written(f, recording, 600_000)
    (cid, _), = analysis().items()
    name(cid, 1.0, "M4A1")
    name(cid, 5.0, "not a kill")
    analysis.kills = [9.0]
    written(f, recording)
    assert analysis() == {cid: [(1.0, "M4A1"), (9.0, "unknown")]}


@pytest.mark.media
def test_a_clip_analyzed_while_it_grew_before_samples_were_kept(folder, analysis, recording):
    f = folder / "2026-12-01 20-00-00.mkv"                      # its name says which recording it is
    written(f, recording, 200_000)
    (cid, _), = analysis().items()
    clips = I.load_clips()
    del clips[cid]["sample"]
    atomic_write_json(ROOT / "clips.json", clips)
    written(f, recording)
    assert set(analysis()) == {cid}


@pytest.mark.media
def test_another_recording_in_a_clips_place_is_a_clip_of_its_own(folder, analysis, recording):
    """A recorder that uses one name over and over: the first clip and its kills aren't lost."""
    f = folder / "Replay.mkv"
    written(f, recording, 200_000)
    (cid, _), = analysis().items()
    name(cid, 1.0, "M4A1")
    make_clip(f, 15, [None, None], crf=16)
    assert f.stat().st_size > len(recording)
    got = analysis()
    assert len(got) == 2 and got[cid] == [(1.0, "M4A1")]
    assert {i for i, c in I.load_clips().items() if c["missing"]} == {cid}


@pytest.mark.media
def test_a_recording_still_being_written_waits_for_the_next_run(folder, analysis, recording, capsys):
    f = folder / "a.mkv"
    written(f, recording, 200_000, ago=20)
    assert analysis() == {} and "still being written" in capsys.readouterr().out
    assert P.run_all({"clip_sources": [str(folder)], "extensions": ["mkv"]}, stage=2) == ["a.mkv"]
    written(f, recording, 200_000)                              # paused, say: analyzed ...
    before = analysis()
    (cid, kills), = before.items()
    assert kills == [(1.0, "unknown")]
    written(f, recording, 600_000, ago=20)                      # ... and it goes on: what was found stays
    assert analysis() == before and not I.load_clips()[cid]["missing"]
    written(f, recording)
    assert list(analysis()) == [cid]


@pytest.mark.parametrize("ago, writing", [(0, True), (59, True), (61, False), (-2, True), (-86400, False)])
def test_changed_in_the_last_minute(tmp_path, ago, writing):
    """Also when the file's clock is a little ahead; one far ahead is just wrong."""
    f = tmp_path / "a.mkv"
    f.write_bytes(b"x")
    assert I.being_written(f, time.time() - ago) is writing


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows says who has a file open")
def test_a_file_another_program_writes_to_is_still_being_written(tmp_path):
    """However long ago it says it changed: Windows doesn't keep that up to date while it's open."""
    f = tmp_path / "a.mkv"
    f.write_bytes(b"x")
    old = time.time() - 600
    with open(f, "ab"):
        assert I.being_written(f, old)
    with open(f, "rb"):                                         # a player, say
        assert not I.being_written(f, old)
    assert not I.being_written(f, old)


def test_a_clip_with_brackets_in_its_path_can_be_excluded(tmp_path):
    """As with clip_sources: [ ] in a real path are no pattern."""
    folder = tmp_path / "Clips [BF6]"
    folder.mkdir()
    for n in ("a [1].mp4", "a 1.mp4", "b_trimmed.mp4", "c.mp4"):
        (folder / n).write_bytes(b"x")

    def left(*exclude):
        return [p.name for p, _ in I.discover([str(folder)], [str(e) for e in exclude], ["mp4"])]

    assert left(folder / "a [1].mp4") == ["a 1.mp4", "b_trimmed.mp4", "c.mp4"]
    assert left("a [1].mp4") == ["b_trimmed.mp4", "c.mp4"]            # by name, it's both
    assert left("**/*_trimmed.mp4", "[c].mp4") == ["a 1.mp4", "a [1].mp4"]


# ---------------------------------------------------------------- when a clip was recorded
def _tags(**tags) -> dict:
    return {"format": {"tags": tags}}


@pytest.mark.parametrize("name", ["Battlefield 6 2026.01.07 - 20.30.11.07.DVR", "2026-01-07_20-30-11", "Replay 2026-01-07 20-30-11",
                                  "clip 2026-01-07T20:30:11 (2)"])
def test_the_time_in_a_clips_name_is_when_it_was_recorded(tmp_path, name):
    from bf6.inventory import recorded_at
    assert recorded_at(tmp_path / f"{name}.mp4", _tags(creation_time="2026-02-02T00:00:00Z")) == ("2026-01-07T20:30:11", "filename")


@pytest.mark.parametrize("created, source", [("2026-01-07T20:30:11.000000Z", "creation_time"), ("1970-01-01T00:00:00Z", "mtime"),
                                             ("1904-01-01T00:00:00Z", "mtime"), ("yesterday", "mtime"), (None, "mtime")])
@pytest.mark.parametrize("name", ["Night", "Build 2026.13.45 - 99.99.99"])
def test_without_one_the_files_own_time_counts(tmp_path, name, created, source):
    from datetime import datetime, timezone

    from bf6.inventory import recorded_at
    p = tmp_path / f"{name}.mp4"
    p.write_bytes(b"x")
    os.utime(p, (1767000000, 1767000000))
    want = datetime(2026, 1, 7, 20, 30, 11, tzinfo=timezone.utc).timestamp() if source == "creation_time" else 1767000000
    got = recorded_at(p, _tags(creation_time=created) if created else {})
    assert got == (datetime.fromtimestamp(want).isoformat(), source)
