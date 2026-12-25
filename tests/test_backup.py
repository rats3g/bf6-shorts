"""Backups of what was done by hand (bf6/backup.py): when one is made, what it holds, which are
kept, and going back to one."""
from __future__ import annotations

import shutil
import threading
from datetime import datetime, timedelta

import pytest

from bf6 import backup as BK
from bf6 import home as H
from bf6 import kills as K
from bf6 import pipeline as P
from bf6 import shorts as R
from bf6 import stars as ST
from bf6.inventory import load_clips
from bf6.moments import load as load_moments
from bf6.moments import run_moments
from bf6.util import ROOT, WORK, atomic_write_json, read_json
from conftest import REPO, delete

DATA = ("shorts", "recipes", "styles", "work")
FILES = ("kills.csv", "deaths.csv", "moments.csv", "clips.json", "config.yaml", "stars.txt")


def clean():
    for p in DATA:
        shutil.rmtree(ROOT / p, ignore_errors=True)
    for p in FILES:
        delete(ROOT / p)


def kill(clip: str, t: float, weapon: str = "", manual: bool = False) -> dict:
    return {"clip": clip, "timestamp": f"{t:.2f}", "recorded_at": f"2026-12-0{clip[-1]}T20:00:00", "weapon": weapon,
            "method": "manual" if manual else "", "confidence": "1.00" if manual else "0.90",
            "manual": "true" if manual else "false", "victim": "", "detect_conf": "0.90", "weapon_text": ""}


def clip(cid: str, analysed: bool = True) -> dict:
    return {"name": f"{cid}.mp4", "path": f"/x/{cid}.mp4", "duration": 60, "recorded_at": f"2026-12-0{cid[-1]}T20:00:00",
            "stages": {"detect": {"done": "x", "kills": 1, "deaths": 0, "spawns": []}} if analysed else {}}


@pytest.fixture
def lib():
    """Two analysed clips, one kill named by hand, and short "s" with a cut."""
    clean()
    for d in ("recipes", "styles"):
        shutil.copytree(REPO / d, ROOT / d)
    (ROOT / "config.yaml").write_text("clip_sources: [clips/]\nplayer_name: Tester\n", encoding="utf-8")
    atomic_write_json(ROOT / "clips.json", {c: clip(c) for c in ("c1", "c2")})
    K.save([kill("c1", 10, "M4A1", manual=True), kill("c2", 10, "P90")])
    run_moments({})
    R.new_short("s", "all", hint=False)
    R.save_cutlist("s", [{"moment_id": "c1_001000", "in": 7, "out": 12}])
    yield ROOT
    clean()


def weapons() -> dict:
    return {K.key(r): r["weapon"] for r in K.load()}


def name_kill(key: str, weapon: str):
    rows = K.load()
    next(r for r in rows if K.key(r) == key).update(weapon=weapon, method="manual", manual="true")
    K.save(rows)


# ---------------------------------------------------------------- making them
def test_a_backup_holds_what_was_done_by_hand(lib):
    R.video("s").write_bytes(b"mp4")
    name = BK.make("before a test")
    d = WORK / name
    assert BK.NAME.fullmatch(name)
    got = {p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file()}
    assert {"kills.csv", "clips.json", "config.yaml", "recipes/all.yaml", "styles/vertical-1080p.yaml",
            "shorts/s/recipe.yaml", "shorts/s/cutlist.csv", "backup.json"} <= got
    assert "shorts/s/s.mp4" not in got                              # videos are big, and can be built again
    b, = BK.listing()
    assert (b["why"], b["kills"], b["named"], b["shorts"]) == ("before a test", 2, 1, 1) and b["size"] > 0


def test_nothing_changed_makes_no_second_backup(lib):
    assert BK.make("a")
    assert BK.make("b") is None
    clips = load_clips()
    clips["c1"]["missing"] = True
    atomic_write_json(ROOT / "clips.json", clips)
    atomic_write_json(R.short_dir("s") / "timeline.json", {})
    assert BK.make("c") is None                                     # the tool's own bookkeeping
    name_kill("c2@10.00", "SCW-10")
    assert BK.make("d") and len(BK.listing()) == 2


def test_a_weapon_typed_into_kills_csv_counts_as_named_by_you(lib):
    f = ROOT / "kills.csv"
    f.write_text(f.read_text(encoding="utf-8").replace("P90", "SCW-10"), encoding="utf-8")
    BK.make("x")
    assert BK.listing()[0]["named"] == 2


def test_nothing_to_back_up_on_a_new_install(lib):
    shutil.rmtree(ROOT / "shorts")
    (ROOT / "kills.csv").unlink()
    assert BK.make("x") is None and BK.listing() == []


def test_the_last_ten_are_kept_and_folders_made_by_hand_left_alone(lib):
    mine = [WORK / "backup-2026-12-18", WORK / "backup-20261218-101010", WORK / "backup-before-redetect.part"]
    for d in mine:
        d.mkdir(parents=True)
        (d / "kills.csv").write_text("mine", encoding="utf-8")
    (WORK / "backup-20261201-101010.part").mkdir()                  # one that was interrupted
    made = []
    for i in range(12):
        name_kill("c2@10.00", f"W{i}")
        made.append(BK.make(f"n{i}"))
    assert [b["name"] for b in BK.listing()] == made[:1:-1]          # newest first, also within a second
    assert all((d / "kills.csv").read_text(encoding="utf-8") == "mine" for d in mine)
    assert {d.name for d in WORK.glob("backup-*")} == {d.name for d in mine} | set(made[2:])


def test_an_analysis_that_changes_data_makes_one_else_once_a_day(lib):
    BK.before_analysis(None)                                        # the first there is
    assert [b["why"] for b in BK.listing()] == ["first analysis of the day"]
    name_kill("c2@10.00", "SCW-10")
    BK.before_analysis(None)                                        # the same day, nothing new to find
    assert len(BK.listing()) == 1
    BK.before_analysis("before analyzing 1 new clip")
    assert len(BK.listing()) == 2
    name_kill("c2@10.00", "M67")
    for b in BK.listing():                                          # ... and the next day
        f = WORK / b["name"] / BK.INFO
        info = read_json(f)
        info["made"] = (datetime.fromisoformat(info["made"]) - timedelta(days=1)).isoformat()
        atomic_write_json(f, info)
    BK.before_analysis(None)
    assert len(BK.listing()) == 3


def test_a_backup_that_fails_doesnt_stop_the_analysis(lib, monkeypatch, capsys):
    monkeypatch.setattr(BK, "make", lambda *a, **kw: (_ for _ in ()).throw(OSError("no space left")))
    BK.before_analysis("x")
    assert "could not back up your data (no space left)" in capsys.readouterr().out


@pytest.mark.parametrize("redo, stage, why", [
    (None, None, "before analyzing 1 new clip"),
    (None, 3, None), (None, 4, None),
    ("all", None, "before finding the kills in 2 clips again"),
    ("all", 3, "before identifying the weapons in 2 clips again"),
    ("all", 4, None)])
def test_what_an_analysis_changes(redo, stage, why):
    clips = {"c1": clip("c1"), "c2": clip("c2", analysed=False)}
    assert P.what_changes(P.plan(clips, ["c1", "c2"], redo, stage), redo, stage) == why


def test_the_analysis_backs_up_before_it_writes(lib, monkeypatch):
    clips = {**load_clips(), "c3": clip("c3", analysed=False)}
    monkeypatch.setattr(P, "run_inventory", lambda cfg, sources: {"clips": clips, "active": list(clips), "new": ["c3"]})
    monkeypatch.setattr("bf6.names.ensure", lambda *a: True)

    def detect(clips, todo, cfg, workers, deaths_only=False):
        if not deaths_only:
            assert todo == ["c3"] and BK.listing()[0]["why"] == "before analyzing 1 new clip"
            raise SystemExit("detecting")

    monkeypatch.setattr(P, "run_detection", detect)
    with pytest.raises(SystemExit, match="detecting"):
        P.run_all({})


# ---------------------------------------------------------------- going back
def test_go_back_after_a_mistake(lib):
    cutlist = (R.short_dir("s") / "cutlist.csv").read_bytes()
    then = BK.make("before the mistake")
    name_kill("c1@10.00", "WRONG")                                  # a weapon named wrongly
    rows = K.load() + [kill("c2", 30, "WRONG")]                     # re-detection found something else
    K.save(rows)
    (ROOT / "config.yaml").write_text("player_name: Oops\n", encoding="utf-8")
    R.save_cutlist("s", [])
    (R.short_dir("s") / "style.yaml").write_text("output: {fps: 30}\n", encoding="utf-8")
    R.new_short("later", "all", hint=False)

    got = BK.restore(then)
    assert weapons() == {"c1@10.00": "M4A1", "c2@10.00": "P90"}
    assert [r["manual"] for r in K.load()] == ["true", "false"]     # not taken for edits by hand
    assert "Tester" in (ROOT / "config.yaml").read_text(encoding="utf-8")
    assert (R.short_dir("s") / "cutlist.csv").read_bytes() == cutlist
    assert not (R.short_dir("s") / "style.yaml").exists()           # it had none then
    assert (R.short_dir("later") / "recipe.yaml").is_file()         # a short made since stays
    assert [m["id"] for m in load_moments()] == ["c1_001000", "c2_001000"]

    BK.restore(got["undo"])                                         # and forward again
    assert weapons() == {"c1@10.00": "WRONG", "c2@10.00": "P90", "c2@30.00": "WRONG"}
    assert R.load_short("s")["cutlist"] == [] and (R.short_dir("s") / "style.yaml").is_file()


def test_a_clip_that_has_grown_since_is_analyzed_again(lib):
    then = BK.make("x")
    clips = load_clips()
    clips["c1"]["size"] = 2000
    atomic_write_json(ROOT / "clips.json", clips)
    K.save(K.load() + [kill("c1", 40, "P90")])
    BK.restore(then)
    assert weapons() == {"c1@10.00": "M4A1", "c2@10.00": "P90"}
    assert load_clips()["c1"]["stages"] == {} and load_clips()["c2"]["stages"]["detect"]


def test_clips_analysed_since_keep_their_kills(lib):
    then = BK.make("x")
    clips = {**load_clips(), "c3": clip("c3")}
    clips["c1"].update(path="/moved/c1.mp4", stages={"detect": {"done": "later", "kills": 5}})
    atomic_write_json(ROOT / "clips.json", clips)
    K.save(K.load() + [kill("c3", 5, "M67", manual=True)])
    BK.restore(then)
    assert weapons() == {"c1@10.00": "M4A1", "c2@10.00": "P90", "c3@5.00": "M67"}
    clips = load_clips()
    assert clips["c1"]["path"] == "/moved/c1.mp4" and clips["c1"]["stages"]["detect"]["done"] == "x"
    assert clips["c3"]["stages"]["detect"]


@pytest.mark.parametrize("damage", ["gone", "garbled"])
def test_go_back_when_kills_csv_is_lost(lib, damage):
    """The clips analysed since have lost their kills with it: they're analysed again."""
    then = BK.make("x")
    atomic_write_json(ROOT / "clips.json", {**load_clips(), "c3": clip("c3")})
    if damage == "gone":
        (ROOT / "kills.csv").unlink()
    else:
        (ROOT / "kills.csv").write_bytes(b"\xff\xfe\x00broken")
    BK.restore(then)
    assert weapons() == {"c1@10.00": "M4A1", "c2@10.00": "P90"}
    p = P.plan(load_clips(), ["c1", "c2", "c3"], None, None)
    assert p["detect"] == ["c3"]


def test_a_deleted_short_comes_back(lib):
    then = BK.make("x")
    shutil.rmtree(R.short_dir("s"))
    BK.restore(then)
    assert [r["moment_id"] for r in R.load_short("s")["cutlist"]] == ["c1_001000"]


def test_going_back_restores_when_a_short_was_posted(lib):
    first = BK.make("not posted yet")
    R.set_posted("s", "2026-12-20", "https://youtu.be/abc")
    second = BK.make("posted")                                      # marking it is a change by hand
    assert second
    R.not_posted("s")
    BK.restore(second)
    assert R.posted("s") == {"date": "2026-12-20", "link": "https://youtu.be/abc"}
    BK.restore(first)
    assert R.posted("s") is None


def test_going_back_leaves_an_unchanged_short_current(lib):
    R.video("s").write_bytes(b"mp4")
    assert R.built("s")["stale"] is False
    then = BK.make("x")
    BK.restore(then)
    assert R.built("s")["stale"] is False


def test_the_oldest_can_be_gone_back_to(lib):
    """The backup made first is the eleventh: it must not push out the one gone back to."""
    names = []
    for i in range(BK.KEEP):
        name_kill("c2@10.00", f"W{i}")
        names.append(BK.make(str(i)))
    name_kill("c2@10.00", "now")
    BK.restore(names[0])
    assert weapons()["c2@10.00"] == "W0"
    assert names[0] in {b["name"] for b in BK.listing()}


def test_a_damaged_backup_changes_nothing(lib):
    then = BK.make("x")
    (WORK / then / "kills.csv").write_text("nonsense\n1\n", encoding="utf-8")
    name_kill("c1@10.00", "NOW")
    with pytest.raises(BK.Unreadable, match="can't be read"):
        BK.restore(then)
    assert weapons()["c1@10.00"] == "NOW" and len(BK.listing()) == 1
    for bad in ("nope", "", "../work", "backup-2026-12-18"):
        with pytest.raises(LookupError):
            BK.restore(bad)


def test_the_home_page_goes_back_only_while_nothing_runs(lib, monkeypatch):
    j = H.Jobs()
    monkeypatch.setattr(H, "JOBS", j)
    then = BK.make("x")
    name_kill("c1@10.00", "NOW")
    job = j.current["analyse"] = H.Job("analyse", "Analyzing")
    with pytest.raises(H.Refused, match="Wait until"):
        H.restore_backup(then)
    job.state = "done"
    H._kill_states[(None, None)] = "a list of the kills as they were"
    assert H.restore_backup(then)["ok"] and not H._kill_states
    assert weapons()["c1@10.00"] == "M4A1"
    with pytest.raises(LookupError):
        H.restore_backup(None)
    (WORK / then / "kills.csv").write_text("nonsense\n1\n", encoding="utf-8")
    with pytest.raises(H.Refused, match="can't be read"):
        H.restore_backup(then)


def test_going_back_waits_for_an_automation_that_makes_a_short(lib, monkeypatch):
    """It writes shorts and automations.json without a job of its own: done meanwhile, it would undo what came back."""
    monkeypatch.setattr(H, "JOBS", H.Jobs())
    then, got = BK.make("x"), []
    name_kill("c1@10.00", "NOW")
    with H.AU.resting():
        t = threading.Thread(target=lambda: got.append(H.restore_backup(then)))
        t.start()
        t.join(0.5)
        assert t.is_alive() and weapons()["c1@10.00"] == "NOW"
    t.join(20)
    assert got[0]["ok"] and weapons()["c1@10.00"] == "M4A1"


def test_stars_are_backed_up_and_come_back(lib):
    before = BK.make("no stars yet")
    ST.put("c1_001000", True)
    starred = BK.make("one star")                                   # a star alone is reason enough
    assert starred and (WORK / starred / "stars.txt").is_file()
    ST.put("c1_001000", False)
    ST.put("c2_001000", True)
    BK.restore(starred)
    assert ST.load() == ["c1_001000"]
    BK.restore(before)                                              # from before there were any: yours stay
    assert ST.load() == ["c1_001000"]
