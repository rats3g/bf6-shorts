"""Finding clips (bf6/inventory.py, stage 1)."""
from __future__ import annotations

import os
import shutil

import pytest

from bf6 import home as H
from bf6 import inventory as I
from bf6 import pipeline as P
from bf6 import stats as ST
from bf6.util import ROOT, atomic_write_json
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
