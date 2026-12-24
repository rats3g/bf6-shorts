"""Recordings you're done with (bf6/recordings.py): which are offered, all that keeps one off the list, and what is
checked again when they're moved. The files are test copies, and BF6_RECYCLE=0 (conftest) moves them to recycled/
in the tests' folder: the Recycle Bin itself is in test_recycle.py."""
from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path

import pytest

from bf6 import home as H
from bf6 import inventory as I
from bf6 import kills as K
from bf6 import moments as M
from bf6 import recordings as RC
from bf6 import recycle as RB
from bf6 import shorts as R
from bf6 import stars as ST
from bf6 import stats
from bf6.util import DEFAULTS, ROOT, atomic_write_json, load_config, read_json
from conftest import REPO, delete
from test_home import call, jobs, server  # noqa: F401 - fixtures

HOUR_AGO = time.time() - 3600


def clean():
    for p in ("shorts", "recipes", "styles", "work", "clips", "recycled", "assets"):
        shutil.rmtree(ROOT / p, ignore_errors=True)
    for p in ("kills.csv", "moments.csv", "clips.json", "config.yaml", "stars.txt"):
        delete(ROOT / p)


@pytest.fixture
def data():
    """Four recordings: "none" has no kills, "marked" one that you said is no kill, "two" has two moments (at 10 and
    40 s) and "other" one (at 10 s). Nothing is posted."""
    clean()
    for d in ("recipes", "styles"):
        shutil.copytree(REPO / d, ROOT / d)
    (ROOT / "config.yaml").write_text("clip_sources: [clips/]\nplayer_name: Tester\n", encoding="utf-8")
    (ROOT / "clips").mkdir()
    clips = {}
    for n, (cid, kills) in enumerate({"none": 0, "marked": 1, "two": 2, "other": 1}.items()):
        f = ROOT / "clips" / f"Replay {cid}.mp4"
        f.write_bytes(cid.encode() * 100 * (n + 1))
        os.utime(f, (HOUR_AGO, HOUR_AGO))
        clips[cid] = {"name": f.name, "path": str(f.resolve()), "source": "clips/", "missing": False, "size": f.stat().st_size,
                      "mtime": int(HOUR_AGO), "fingerprint": I.fingerprint(f), "duration": 60.0, "codec": "h264", "recorded_at": f"2026-12-0{n + 1}T20:00:00",
                      "stages": {"detect": {"done": "x", "kills": kills, "deaths": 0, "spawns": []}, "weapons": {"done": "x"}}}
    atomic_write_json(ROOT / "clips.json", clips)
    save_kills([kill("marked", 10, "not a kill", manual="true"), kill("two", 10), kill("two", 40), kill("other", 10)])
    yield ROOT
    clean()


def kill(clip: str, t: float, weapon: str = "M4A1", **more) -> dict:
    return {"clip": clip, "timestamp": f"{t:.2f}", "recorded_at": "2026-12-01T20:00:00", "weapon": weapon, "method": "icon-match",
            "confidence": "0.95", "manual": "false", "detect_conf": "0.95", **more}


def save_kills(rows: list[dict]):
    K.save(rows)
    M.run_moments(DEFAULTS)


def edit(cid: str, **changes):
    clips = read_json(ROOT / "clips.json")
    clips[cid].update(changes)
    atomic_write_json(ROOT / "clips.json", clips)


def short(name: str, *cuts: str, skip: tuple = (), posted: bool = False):
    R.new_short(name, "all", hint=False)
    R.save_cutlist(name, [{"moment_id": m, "in": 7, "out": 12} for m in cuts])
    R.save_skipped(name, list(skip))
    if posted:
        R.set_posted(name)


def done_with_two():
    short("up", "two_001000", skip=("two_004000",), posted=True)


def listed() -> dict[str, str]:
    """The recordings offered, with their group."""
    return {r["id"]: g["key"] for g in RC.listing()["groups"] for r in g["rows"]}


def kept() -> dict[str, int]:
    return {k["why"]: k["n"] for k in RC.listing()["kept"]}


def file(cid: str) -> Path:
    return Path(read_json(ROOT / "clips.json")[cid]["path"])


def stays(cid: str, why: str):
    """It isn't offered, the page says why, and asking for it all the same leaves it where it is."""
    f, got = file(cid), RC.move([cid])
    assert cid not in listed() and RC.KEPT[why] in kept()
    assert got["moved"] == [] and RC.KEPT[why] in got["refused"][0]["why"]
    assert f.is_file() and not (ROOT / "recycled").exists()


# ---------------------------------------------------------------- what is offered
def test_what_can_go_and_what_it_says(data):
    done_with_two()
    got = RC.listing()
    assert (got["recordings"], got["size"]) == (4, 400 + 1200 + 900 + 2000)
    none, done = (g["rows"] for g in got["groups"])
    assert [(r["id"], r["kills"], r["why"]) for r in none] == [("none", 0, "No kills found"),
                                                               ("marked", 0, "No kills: you marked the one found as not a kill")]
    assert [(r["id"], r["kills"], r["size"], r["why"]) for r in done] == [("two", 2, 900, "2 moments: 1 posted in up, 1 skipped")]
    assert done[0]["recorded_at"] == "2026-12-03T20:00:00" and done[0]["name"] == "Replay two.mp4"
    assert kept() == {"moments still to pick or skip": 1} and got["trouble"] == []


def test_a_skip_in_any_short_is_enough_and_a_posted_streak_counts_for_its_moments(data):
    short("open", skip=("two_001000", "two_004000"))
    assert listed()["two"] == "done"
    R.save_skipped("open", [])
    assert "two" not in listed()
    short("up", "streak_two_001000", posted=True)
    assert listed()["two"] == "done"


# ---------------------------------------------------------------- never listed
def test_never_one_with_a_starred_moment(data):
    done_with_two()
    ST.put("two_004000", True)
    stays("two", "starred")
    ST.put("two_004000", False)
    assert "two" in listed()


def test_never_one_with_a_star_on_a_moment_that_changed_since(data):
    """The star stays in stars.txt under the id the moment had: it's still a recording you starred something in."""
    (ROOT / "stars.txt").write_text("two_000990\n", encoding="utf-8")
    done_with_two()
    stays("two", "starred")


@pytest.mark.parametrize("change", [{"weapon": ""}, {"weapon": "", "manual": "true"}, {"confidence": "0.40"}, {"weapon": "unknown", "confidence": "0.30"}])
def test_never_one_with_kills_still_to_name_or_check(data, change):
    done_with_two()
    rows = K.read()
    next(r for r in rows if r["clip"] == "two").update(change)
    save_kills(rows)
    stays("two", "check")
    next(r for r in rows if r["clip"] == "two").update(weapon="M4A1", confidence="0.95", manual="true")
    save_kills(rows)
    assert "two" in listed()


@pytest.mark.parametrize("stages", [{}, {"detect": {"kills": 0, "spawns": []}}, {"weapons": {"done": "x"}},
                                    {"detect": {"done": "x"}, "weapons": {"done": "x"}},                       # doesn't say how many it found
                                    {"detect": {"kills": 3, "spawns": []}, "weapons": {"done": "x"}}])         # more than kills.csv has
def test_never_one_that_isnt_fully_analyzed(data, stages):
    edit("none", stages=stages)
    stays("none", "analyze")


def test_never_one_whose_moments_arent_made_or_deaths_arent_looked_for(data):
    """An analysis that was stopped halfway: its kills are there, but no moments, so none that is still to pick."""
    done_with_two()
    rows = M.load()
    (ROOT / "moments.csv").unlink()
    stays("two", "analyze")
    M.write_csv(M.MOMENTS_CSV, rows, M.FIELDS)
    edit("two", stages={"detect": {"kills": 2}, "weapons": {"done": "x"}})
    stays("two", "analyze")


def test_never_one_that_changed_since_it_was_analyzed(data):
    f = file("none")
    f.write_bytes(b"longer than it was" * 100)
    os.utime(f, (HOUR_AGO, HOUR_AGO))
    stays("none", "analyze")


def test_never_another_file_with_the_same_name_size_and_time(data):
    f = file("none")
    f.write_bytes(b"x" * f.stat().st_size)
    os.utime(f, (HOUR_AGO, HOUR_AGO))
    got = RC.move(["none"])             # (the list doesn't read the files)
    assert got["moved"] == [] and "not fully analyzed" in got["refused"][0]["why"] and f.is_file()


def test_never_an_unreadable_one(data):
    edit("none", unreadable="cut off: the recording didn't finish")
    stays("none", "unreadable")


def test_never_one_that_is_still_being_written(data, monkeypatch):
    monkeypatch.setattr(RC, "being_written", lambda path, mtime: path.name == "Replay none.mp4")
    stays("none", "writing")
    monkeypatch.undo()
    os.utime(file("none"))              # changed just now
    stays("none", "writing")


def test_never_one_that_a_short_which_isnt_posted_needs(data):
    done_with_two()
    short("next", "two_001000")         # posted in one, and used again in another
    stays("two", "needed")
    R.set_posted("next")
    assert "two" in listed()
    R.not_posted("next")
    R.save_cutlist("next", [{"moment_id": "two_000990", "in": 7, "out": 12}])        # a moment that has another id now
    stays("two", "needed")


def test_never_one_with_a_moment_left(data):
    short("up", "two_001000", posted=True)
    stays("two", "open")


def test_never_a_file_that_a_style_uses(data):
    """An intro that lies among the recordings, also when the style that names it has a mistake in it."""
    (ROOT / "styles" / "mine.yaml").write_text("fps: [60\nintro: 'C:\\clips\\Replay\n  none.mp4'\n", encoding="utf-8")
    stays("none", "used")


def test_none_while_a_short_cant_be_read(data):
    """It may need any of them."""
    done_with_two()
    short("next", "other_001000")
    f = R.short_dir("next") / "cutlist.csv"
    was = f.read_bytes()
    for damaged in (b"", b"\0" * 40, b"order,moment\n1,other_001000\n", b"order,moment_id,in,out\n1,gone_001000,7,12\n"):
        f.write_bytes(damaged)
        got = RC.listing()
        assert listed() == {} and [s["name"] for s in got["trouble"]] == ["next"], damaged
        assert "The short next can't be read" in RC.move(["none"])["refused"][0]["why"] and file("none").is_file()
    f.write_bytes(was)
    (R.short_dir("next") / "recipe.yaml").unlink()          # half a short: its cut list still counts
    edit("other", stages=read_json(ROOT / "clips.json")["other"]["stages"])
    assert "in a short that isn't posted" in kept() and set(listed()) == {"none", "marked", "two"}


def test_a_posted_short_that_cant_be_read_posts_nothing(data):
    done_with_two()
    (R.short_dir("up") / "cutlist.csv").write_bytes(b"\0" * 40)
    assert "two" not in listed() and "none" in listed()


def test_a_missing_recording_isnt_counted(data):
    file("none").unlink()
    edit("other", missing=True)
    assert RC.listing()["recordings"] == 2 and set(listed()) == {"marked"}


# ---------------------------------------------------------------- the Recycle Bin says no
def test_one_that_the_recycle_bin_cant_take_is_shown_but_refused(data, monkeypatch):
    def no_bin(path, known=None):
        raise RB.NoBin("N: is a network drive, which has no Recycle Bin")
    for m in (RC, RB):
        monkeypatch.setattr(m, "bin_of", no_bin)
    row = RC.listing()["groups"][0]["rows"][0]
    assert row["id"] == "none" and "network drive" in row["refused"]
    assert "network drive" in RC.move(["none"])["refused"][0]["why"] and file("none").is_file()

    for m in (RC, RB):
        monkeypatch.setattr(m, "bin_of", lambda path, known=None: RB.Bin("C:", 300, 100))
    rows = {r["id"]: r["refused"] for r in RC.listing()["groups"][0]["rows"]}       # 400 and 1200 bytes
    assert "bigger" in rows["none"] and "bigger" in rows["marked"]
    for m in (RC, RB):
        monkeypatch.setattr(m, "bin_of", lambda path, known=None: RB.Bin("C:", 1000, 700))
    assert RC.listing()["groups"][0]["rows"][0]["refused"] == ""                    # it could, with less in the bin
    assert "too full" in RC.move(["none"])["refused"][0]["why"] and file("none").is_file()


# ---------------------------------------------------------------- moving
def test_moving_keeps_everything_else_and_put_back_it_is_the_same_clip(data):
    done_with_two()
    before = {f: (ROOT / f).read_bytes() for f in ("kills.csv", "moments.csv", "shorts/up/cutlist.csv", "shorts/up/skipped.txt", "shorts/up/posted.json")}
    numbers, f = stats.compute(), file("two")
    mtime = f.stat().st_mtime
    got = RC.move(["two", "two"])
    assert [(m["id"], m["size"]) for m in got["moved"]] == [("two", 900)] and got["refused"] == []
    assert not f.exists() and (ROOT / "recycled" / f.name).is_file()
    assert "two" not in listed() and RC.listing()["recordings"] == 3
    assert RC.move(["two"])["refused"][0]["why"] == "Its file is gone already."
    assert stats.compute() == numbers
    I.run_inventory(load_config())
    assert {p: (ROOT / p).read_bytes() for p in before} == before

    shutil.move(ROOT / "recycled" / f.name, f)               # as the Recycle Bin's Restore does
    assert f.stat().st_mtime == mtime
    inv = I.run_inventory(load_config())
    assert inv["new"] == [] and "two" in inv["active"] and inv["clips"]["two"]["stages"]["detect"]["kills"] == 2
    assert listed()["two"] == "done"


def test_the_page_can_only_name_clips_of_the_list(server, data):  # noqa: F811
    outside = ROOT / "clips" / "mine.mp4"
    outside.write_bytes(b"x")
    os.utime(outside, (HOUR_AGO, HOUR_AGO))
    for bad in (str(outside), str(file("none")), "../clips/mine.mp4", "", "no"):        # ("no": the start of one)
        st, got = call(server + "disk/api/recycle", {"clips": [bad]})
        assert st == 200 and got["moved"] == [] and got["refused"][0]["why"] == "It isn't in the clip list.", bad
        assert call(server + "disk/api/recording?clip=" + bad.replace("\\", "%5C").replace(" ", "%20"))[0] == 404
    for bad in (None, "none", [], [1], {"none": 1}):
        assert call(server + "disk/api/recycle", {"clips": bad})[0] == 409, bad
    assert outside.is_file() and file("none").is_file()
    assert call(server + "disk/api/recordings")[1]["recordings"] == 4


def test_not_while_an_analysis_or_a_build_runs(server, jobs, data):  # noqa: F811
    for lane in ("analyse", "build"):
        job = jobs.current[lane] = H.Job(lane, "Busy")
        st, got = call(server + "disk/api/recycle", {"clips": ["none"]})
        assert st == 409 and got["error"] == "Wait until analysis and builds have finished"
        assert call(server + "disk/api/recordings")[1]["busy"] is True and file("none").is_file()
        job.state = "done"
    assert call(server + "disk/api/recycle", {"clips": ["none"]})[1]["moved"][0]["id"] == "none"


def test_not_while_an_automation_picks_its_clips(data):
    """It could take one that is just being moved: it has no job of its own."""
    f, got = file("none"), []
    with H.AU.resting():
        t = threading.Thread(target=lambda: got.append(H.recycle_recordings(["none"])))
        t.start()
        t.join(0.5)
        assert t.is_alive() and f.is_file()
    t.join(10)
    assert got[0]["moved"] and not f.exists()


def test_put_back_it_is_looked_at_without_starting_the_tool_again(data, monkeypatch):
    f, cfg = file("none"), load_config()
    H.WATCH.note(cfg)
    assert not H.WATCH.something_new(cfg)
    assert H.recycle_recordings(["none"])["moved"]
    assert not H.WATCH.something_new(cfg)
    shutil.move(ROOT / "recycled" / f.name, f)
    assert H.WATCH.something_new(cfg)
