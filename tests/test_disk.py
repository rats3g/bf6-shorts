"""Disk use (bf6/disk.py): which work/ files clean-up may delete, the short videos that can be
deleted, the build that uses a rendered cut when its clip is gone, and the home page's routes."""
from __future__ import annotations

import os
import re
import shutil
import threading
import time
from pathlib import Path

import pytest

from bf6 import audio as A
from bf6 import build as B
from bf6 import disk as D
from bf6 import home as H
from bf6 import presets as PR
from bf6 import review as RV
from bf6 import shorts as R
from bf6 import upload as U
from bf6 import util
from bf6.kills import FIELDS as KILL_FIELDS
from bf6.moments import FIELDS as MOMENT_FIELDS
from bf6.util import ROOT, WORK, atomic_write_json, write_csv
from conftest import REPO, delete

DATA = ("shorts", "recipes", "styles", "work", "clips")
FILES = ("kills.csv", "moments.csv", "clips.json", "config.yaml")


def clean():
    for p in DATA:
        shutil.rmtree(ROOT / p, ignore_errors=True)
    for p in FILES:
        delete(ROOT / p)


def moment(mid: str, clip: str, kills: int = 1, streak_id: str = "") -> dict:
    t = int(mid.rsplit("_", 1)[1]) / 100
    times = [t + 2 * i for i in range(kills)]
    return {"id": mid, "clip": clip, "recorded_at": "2026-12-01T20:00:00", "start": f"{t - 3:.2f}",
            "end": f"{times[-1] + 2:.2f}", "kills": kills, "label": "single" if kills == 1 else "double",
            "weapons": "M4A1", "min_confidence": "0.90", "thumbnail": f"work/thumbs/{mid}.jpg",
            "preview": f"work/previews/{mid}.mp4", "kill_times": ";".join(f"{x:.2f}" for x in times),
            "preview_start": "0.00", "preview_end": "50.00", "clip_name": f"{clip}.mp4",
            "streak": "3" if streak_id else "", "streak_id": streak_id}


def put(rel: str, size: int = 10) -> str:
    p = WORK / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * size)
    return rel


def cut(short: str, rows: list[tuple]):
    R.save_cutlist(short, [{"moment_id": m, "in": a, "out": b} for m, a, b in rows])


@pytest.fixture
def lib(monkeypatch):
    """Clip "here" (its file exists) and clip "gone" (missing); moments of both, a streak of
    two moments in "here"; short "s" holds here_1000 and gone_1000. The clip file isn't a
    video: nothing asks ffprobe about its audio tracks (the unit tests run without ffmpeg)."""
    monkeypatch.setattr(A, "tracks", lambda path: [])
    clean()
    for d in ("recipes", "styles"):
        shutil.copytree(REPO / d, ROOT / d)
    (ROOT / "config.yaml").write_text("clip_sources: [clips/]\nplayer_name: Tester\n", encoding="utf-8")
    (ROOT / "clips").mkdir()
    (ROOT / "clips" / "here.mp4").write_bytes(b"not really a video")
    atomic_write_json(ROOT / "clips.json", {
        "here": {"name": "here.mp4", "path": str(ROOT / "clips" / "here.mp4"), "duration": 60},
        "gone": {"name": "gone.mp4", "path": str(ROOT / "clips" / "gone.mp4"), "duration": 60, "missing": True}})
    write_csv(ROOT / "moments.csv", [moment("here_1000", "here"), moment("here_3000", "here", streak_id="here_3000"),
                                     moment("here_4000", "here", 2, streak_id="here_3000"),
                                     moment("gone_1000", "gone"), moment("gone_2000", "gone")], MOMENT_FIELDS)
    write_csv(ROOT / "kills.csv", [{"clip": c, "timestamp": "10.00", "weapon": "M4A1", "manual": "false"}
                                   for c in ("here", "gone")], KILL_FIELDS)
    R.new_short("s", "all", hint=False)
    cut("s", [("here_1000", 7, 12), ("gone_1000", 7, 12)])
    yield ROOT
    clean()


def files_of(plan: dict) -> dict:
    return {s["id"]: s["file"] for s in plan["segs"]}


def test_a_cut_of_a_missing_clip_builds_from_the_rendered_cut_or_is_skipped(lib):
    plan = B.plan_short("s", quiet=True)
    assert [s["id"] for s in plan["segs"]] == ["here_1000"]
    assert plan["skipped"] == [("gone_1000", "its clip is missing")]

    # The cut was rendered before the clip went: build uses it.
    seg = {"src_id": "gone", "in": 7.0, "out": 12.0, "label": "single", "weapons": "M4A1", "kill_times": [10.0],
           "counter_offset": 0, "audio": []}
    style = R.find_style(R.DEFAULT_STYLE)
    f = B.cut_file(seg, style)
    put(f"cuts/{f.name}")
    plan = B.plan_short("s", quiet=True)
    assert [(s["id"], s["clip_gone"]) for s in plan["segs"]] == [("here_1000", False), ("gone_1000", True)]
    assert files_of(plan)["gone_1000"] == f and plan["skipped"] == []


def test_the_last_build_tells_a_missing_clips_audio_tracks(lib):
    style = R.find_style(R.DEFAULT_STYLE)
    seg = {"src_id": "gone", "in": 7.0, "out": 12.0, "label": "single", "weapons": "M4A1", "kill_times": [10.0],
           "counter_offset": 0, "audio": [1, 3]}
    f = put(f"cuts/{B.cut_file(seg, style).name}")
    assert B.plan_short("s", quiet=True)["skipped"]        # first-track key: not that file
    R.video("s").write_bytes(b"mp4")
    B.write_timeline("s", [{"moment_id": "gone_1000", "in": 7, "out": 12, "audio": [1, 3]}], [0.0])
    plan = B.plan_short("s", quiet=True)
    assert files_of(plan)["gone_1000"].name == f.split("/")[1] and not plan["skipped"]


def test_what_clean_up_deletes_and_keeps(lib):
    style = R.find_style(R.DEFAULT_STYLE)
    used_cut = B.plan_short("s", quiet=True)["segs"][0]["file"].name
    gone_seg = {"src_id": "gone", "in": 7.0, "out": 12.0, "label": "single", "weapons": "M4A1",
                "kill_times": [10.0], "counter_offset": 0, "audio": []}
    only_cut = B.cut_file(gone_seg, style).name
    keep = {
        put("previews/here_1000.mp4"), put("previews/here_1000.json"), put("thumbs/here_1000.jpg"),
        put("previews/here_3000.mp4"),            # a candidate: its clip is there
        put("previews/gone_1000.mp4"),            # in a cut list, clip missing: the only copy
        put(f"cuts/{used_cut}", 100), put(f"cuts/{only_cut}", 100),
        put("mix/here_1000_abcdef1234.m4a"),
        put("upload/s.jpg"), put("upload/s.json"), put("upload/strip/s.jpg"), put("upload/strip/s.json"),
        put("crops/here/00010.00.png"), put("snaps/gone/00010.00.jpg"),
        put("names/Tester_1080.png"), put("backup-2026-12-18/kills.csv"), put("home.json"), put("update/x.zip"),
    }
    drop = {
        put("previews/old_1000.mp4"), put("thumbs/old_1000.jpg"),        # moment no longer exists
        put("previews/gone_2000.mp4"),                                   # missing clip, no cut list holds it
        put("previews/streak_here_3000.mp4"),                            # a streak no cut list holds
        put("previews/here_1000.part.mp4"),
        put("cuts/0123456789abcdef.mp4", 1000), put("cuts/text/abc.txt"),  # an old cut, drawtext text
        put("mix/here_3000_abcdef1234.m4a"),                             # not in a cut list
        put("upload/deleted.jpg"), put("upload/strip/deleted.jpg"), put("upload/strip/s.part.jpg"),
        put("build/s/joined.mp4", 500),
        put("crops/nokills/00010.00.png"), put("lines/nokills/00010.00.png"),
    }
    got = D.scan(with_files=True)
    state = {p.relative_to(WORK).as_posix(): st for p, _, st, _ in got["files"]}
    assert {k for k, v in state.items() if v == "unused"} == drop
    assert state["previews/gone_1000.mp4"] == state[f"cuts/{only_cut}"] == state["snaps/gone/00010.00.jpg"] == "only copy"
    groups = {g["key"]: g for g in got["groups"]}
    assert groups["cuts"]["unused"] == 1010 and groups["cuts"]["only_copy"] == 100
    assert got["unused"] == sum(state_size for p, _, st, state_size in got["files"] if st == "unused")
    assert "Clean-up would free" in D.report(got)

    res = D.clean()
    assert res["files"] == len(drop) and res["failed"] == 0
    left = {p.relative_to(WORK).as_posix() for p in WORK.rglob("*") if p.is_file()}
    assert left == keep
    assert not (WORK / "build").exists() and not (WORK / "crops" / "nokills").exists()
    assert D.scan()["unused"] == 0


def test_a_cut_list_holding_a_streak_keeps_its_preview_and_mix(lib):
    put("previews/streak_here_3000.mp4")
    put("mix/streak_here_3000_abcdef1234.m4a")
    cut("s", [("streak_here_3000", 7, 45)])
    got = D.scan(with_files=True)
    assert {st for _, _, st, _ in got["files"]} == {"used"}


def test_a_video_is_deleted_only_while_the_short_can_be_built_again(lib):
    R.video("s").write_bytes(b"x" * 1000)
    view = next(s for s in D.scan()["shorts"] if s["name"] == "s")
    assert view["video_size"] == 1000 and not view["rebuildable"] and "clip is missing" in view["why"]
    with pytest.raises(ValueError, match="couldn't be built again"):
        D.delete_video("s")
    assert R.video("s").is_file()

    cut("s", [("here_1000", 7, 12)])
    (R.short_dir("s") / "timeline.json").write_text("{}", encoding="utf-8")
    assert D.delete_video("s") == {"ok": True, "freed": 1000}
    assert not R.video("s").exists() and not (R.short_dir("s") / "timeline.json").exists()
    assert (R.short_dir("s") / "cutlist.csv").is_file()
    with pytest.raises(ValueError, match="no video"):
        D.delete_video("s")
    with pytest.raises(LookupError):
        D.delete_video("nope")


BROKEN = {      # a file of short "s" that can't be used -> what the page says about it
    "recipe": ("shorts/s/recipe.yaml", "weapons: [M4A1\nstyle: vertical-1080p\n", "recipe.yaml: line"),
    "own style": ("shorts/s/style.yaml", "fps: [60\n", "can't be read: line"),
    "style": ("styles/vertical-1080p.yaml", "fps: [60\n", "can't be read: line"),
    "intro": ("shorts/s/style.yaml", "intro: assets/gone.mp4\n", "intro clip not found"),
    "cut length": ("shorts/s/cutlist.csv", "order,moment_id,in,out\n1,gone_1000,seven,12\n", "cutlist.csv: cut 1: in must be"),
    "cut list": ("shorts/s/cutlist.csv", "order,moment,in,out\n1,gone_1000,7,12\n", "cutlist.csv: it has no moment_id column"),
}


@pytest.mark.parametrize("broken", BROKEN)
def test_clean_up_keeps_what_a_short_that_cant_be_read_may_need(lib, broken):
    """Its rendered cuts counted as unused: the only copy when the clip is gone."""
    gone_seg = {"src_id": "gone", "in": 7.0, "out": 12.0, "label": "single", "weapons": "M4A1",
                "kill_times": [10.0], "counter_offset": 0, "audio": []}
    keep = [put(f"cuts/{B.cut_file(gone_seg, R.find_style(R.DEFAULT_STYLE)).name}", 100),
            put("previews/gone_1000.mp4"), put("mix/gone_1000_abcdef1234.m4a"), put("upload/s.jpg")]
    drop = [put("cuts/text/abc.txt"), put("cuts/0123456789abcdef.part.mp4"), put("build/s/joined.mp4"),
            put("previews/old_1000.mp4"), put("mix/here_3000_abcdef1234.m4a")]
    file, text, why = BROKEN[broken]
    was = (ROOT / file).read_text(encoding="utf-8") if (ROOT / file).exists() else None
    (ROOT / file).write_text(text, encoding="utf-8")
    R.video("s").write_bytes(b"mp4")

    got = D.scan()
    assert [s["name"] for s in got["unplanned"]] == ["s"] and why in got["unplanned"][0]["why"]
    assert got["unsure"] >= 100 and got["unused_files"] == len(drop)
    assert got["shorts"][0]["video_size"] == 3 and why in got["shorts"][0]["why"]
    assert "kept to be safe" in D.report(got) and why in D.report(got)
    with pytest.raises(ValueError, match="couldn't be built again"):
        D.delete_video("s")
    assert D.clean()["files"] == len(drop)
    assert all((WORK / f).is_file() for f in keep) and not any((WORK / f).exists() for f in drop)

    # Put right, the short builds from the cut that was kept.
    if was is None:
        (ROOT / file).unlink()
    else:
        (ROOT / file).write_text(was, encoding="utf-8")
    assert B.plan_short("s", quiet=True)["skipped"] == []
    old = put("cuts/0123456789abcdef.mp4")
    got = D.scan()
    assert got["unplanned"] == [] and got["unsure"] == 0 and got["unused_files"] == 1
    D.clean()
    assert not (WORK / old).exists() and (WORK / keep[0]).is_file()


def test_another_style_doesnt_lose_the_only_copy_of_a_cut(lib):
    """With its clip gone, the cut can't be rendered in the new style: only the old one is left."""
    seg = {"src_id": "gone", "in": 7.0, "out": 12.0, "label": "single", "weapons": "M4A1", "kill_times": [10.0],
           "counter_offset": 0, "audio": []}
    f = put(f"cuts/{B.cut_file(seg, R.find_style(R.DEFAULT_STYLE)).name}")
    own = R.short_dir("s") / "style.yaml"
    R.video("s").write_bytes(b"mp4")
    own.write_text("output: {crf: 20}\n", encoding="utf-8")
    assert D.scan()["unplanned"] == []                      # never built with it: nothing says it was rendered
    B.write_timeline("s", [{"moment_id": "gone_1000", "in": 7, "out": 12}], [0.0])
    assert "clip is missing" in D.scan()["unplanned"][0]["why"]
    D.clean()
    assert (WORK / f).is_file()
    own.unlink()
    assert B.plan_short("s", quiet=True)["skipped"] == [] and D.scan()["unplanned"] == []

    own.write_text("output: {crf: 20}\n", encoding="utf-8")
    B.write_timeline("s", [{"moment_id": "here_1000", "in": 7, "out": 12}], [0.0])      # built without it
    D.clean()
    assert not (WORK / f).exists()


@pytest.mark.parametrize("damaged", [b"\0" * 40, b"", b"PK\x03\x04 an Excel file"])
def test_a_cut_list_that_cant_be_read_keeps_only_moments_whose_clip_is_missing(lib, damaged):
    keep = [put("previews/gone_2000.mp4"), put("previews/here_1000.mp4")]
    drop = [put("previews/streak_here_3000.mp4")]           # made again when it's needed
    (R.short_dir("s") / "cutlist.csv").write_bytes(damaged)
    D.clean()
    assert all((WORK / f).is_file() for f in keep) and not any((WORK / f).exists() for f in drop)


def test_home_routes_refuse_while_jobs_run(lib, monkeypatch):
    j = H.Jobs()
    monkeypatch.setattr(H, "JOBS", j)
    put("build/s/joined.mp4")
    job = H.Job("analyse", "Analyzing")
    j.current["analyse"] = job
    with pytest.raises(H.Refused):
        H.clean_disk()
    assert (WORK / "build" / "s" / "joined.mp4").is_file()
    job.state = "done"
    assert H.clean_disk()["files"] == 1

    cut("s", [("here_1000", 7, 12)])
    R.video("s").write_bytes(b"mp4")
    j.builds["s"] = H.Job("build", "Building s", "s")
    with pytest.raises(H.Refused):
        H.delete_video("s")
    j.builds["s"].state = "done"
    with pytest.raises(LookupError):
        H.delete_video("../s")
    assert H.delete_video("s")["ok"]


def test_disk_command(lib, capsys, monkeypatch):
    import run
    put("build/s/joined.mp4")
    monkeypatch.setattr(util, "LOG_SINKS", [])
    run.cmd_disk([])
    assert (WORK / "build" / "s" / "joined.mp4").is_file()
    run.cmd_disk(["--clean"])
    assert not (WORK / "build").exists()
    out = capsys.readouterr().out
    assert "Disk use:" in out and "deleted 1 file" in out


def counted(plan: dict) -> list[str]:
    """The kill counter's texts over the whole short, in order."""
    texts = [t for s in plan["segs"] for t in re.findall(r"textfile='([^']+)'", B.cut_filters(plan["style"], s, 60, 1080, 1920, True))]
    return [(ROOT / t).read_text(encoding="utf-8") for t in texts]


@pytest.mark.parametrize("mode, texts", [("cut", ["x1", "x1"]), ("short", ["x1", "x2"])])
def test_the_kill_counter_counts_the_kills_a_cut_shows(lib, monkeypatch, mode, texts):
    """A cut trimmed past its first kill began at x1 (or, across the short, gave the next cut
    a number that had been shown)."""
    monkeypatch.setattr(B, "font_path", lambda: "font.ttf")
    (R.short_dir("s") / "style.yaml").write_text(
        f"overlays: {{kill_counter: {{enabled: true, mode: {mode}}}}}\n", encoding="utf-8")
    cut("s", [("here_4000", 41, 44), ("here_1000", 7, 12)])        # kills at 40 (trimmed off), 42 and 10
    assert counted(B.plan_short("s", quiet=True)) == texts


def test_a_split_cuts_next_part_goes_on(lib, monkeypatch):
    """The parts of a split cut (one moment, several rows) next to each other: one title card,
    and the kill counter counts on. Apart from each other they are cuts of their own."""
    monkeypatch.setattr(B, "font_path", lambda: "font.ttf")
    style = "title_cards: {enabled: true, text: '{label}'}\noverlays: {kill_counter: {enabled: true}}\n"
    (R.short_dir("s") / "style.yaml").write_text(style, encoding="utf-8")
    cut("s", [("here_4000", 37, 41), ("here_4000", 41.5, 44), ("here_1000", 7, 12)])       # kills at 40 and 42; 10
    plan = B.plan_short("s", quiet=True)
    assert counted(plan) == ["Double", "x1", "x2", "Single", "x1"]
    cut("s", [("here_4000", 37, 41), ("here_1000", 7, 12), ("here_4000", 41.5, 44)])
    apart = B.plan_short("s", quiet=True)
    assert counted(apart) == ["Double", "x1", "Single", "x1", "Double", "x1"]
    assert plan["segs"][1]["file"] != apart["segs"][2]["file"]             # another picture, another file
    assert plan["segs"][0]["file"] == apart["segs"][0]["file"]
    # Nothing drawn on it: the same file either way.
    (R.short_dir("s") / "style.yaml").unlink()
    apart = B.plan_short("s", quiet=True)["segs"][2]["file"]
    cut("s", [("here_4000", 37, 41), ("here_4000", 41.5, 44)])
    assert B.plan_short("s", quiet=True)["segs"][1]["file"] == apart


def test_a_cuts_own_text_takes_the_place_of_its_title_card(lib, monkeypatch):
    """Also with title cards off, and on a split cut's next part, which gets no title card."""
    monkeypatch.setattr(B, "font_path", lambda: "font.ttf")
    rows = [{"moment_id": "here_4000", "in": 37, "out": 41}, {"moment_id": "here_4000", "in": 41.5, "out": 44},
            {"moment_id": "here_1000", "in": 7, "out": 12}]

    def plan(*texts) -> dict:
        R.save_cutlist("s", [{**r, "text": t} for r, t in zip(rows, texts)])
        return B.plan_short("s", quiet=True)

    def files(p: dict) -> list:
        return [s["file"].name for s in p["segs"]]
    plain, typed = plan("", "", ""), plan("", "wait for {it}: 100%", "")
    assert counted(plain) == [] and counted(typed) == ["wait for {it}: 100%"]          # as typed
    assert [a == b for a, b in zip(files(plain), files(typed))] == [True, False, True]  # the others are reused
    assert files(plan("", "something else", ""))[1] != files(typed)[1]

    (R.short_dir("s") / "style.yaml").write_text("title_cards: {enabled: true, text: '{label}'}\n", encoding="utf-8")
    assert counted(plan("", "", "")) == ["Double", "Single"]
    assert counted(plan("first", "", "")) == ["first", "Single"]
    assert counted(plan("first", "then", "")) == ["first", "then", "Single"]
    assert counted(plan("", "then", "last")) == ["Double", "then", "last"]


def test_the_review_page_waits_for_a_change_being_saved(lib, monkeypatch):
    """A reload right after typing a text read the cut list while it was being replaced: Windows
    refuses that, and the page stayed empty."""
    saving, save = threading.Event(), R.save_cutlist

    def slow(name, items):
        f = R.short_dir(name) / "cutlist.csv"
        f.unlink()                      # can't be read meanwhile
        saving.set()
        time.sleep(0.3)
        save(name, items)
    monkeypatch.setattr(R, "save_cutlist", slow)
    t = threading.Thread(target=RV.post, args=("s", "cutlist", {"items": [
        {"moment_id": "here_1000", "in": 7, "out": 12, "text": "last"}]}))
    t.start()
    assert saving.wait(5)
    got = RV.state("s")["cutlist"]
    t.join()
    assert [c["text"] for c in got] == ["last"]


def test_rendered_cuts_keep_their_file_names():
    """The names v0.12 gave: they can be the only copy of a clip that's gone, so a new setting must
    not change them while it isn't used."""
    seg = {"src_id": "clip", "in": 7.0, "out": 12.0, "label": "double", "weapons": "M4A1", "kill_times": [10.0, 11.0],
           "counter_offset": 0, "audio": [1], "text": ""}
    drawn = {"title_cards": {"enabled": True, "text": "{label}"}, "overlays": {"kill_counter": {"enabled": True}}}
    assert B.cut_file(seg, {}).stem == "d19d42c1620574a9"
    assert B.cut_file(seg, drawn).stem == "ca238516e154a6f8"
    assert B.cut_file({**seg, "in": 10.5, "continues": True}, drawn).stem == "d7dc33fc3fcafd1f"
    punch = {"enabled": True, "zoom": 12, "duration": 0.35}
    assert B.cut_file(seg, {"punch_in": {**punch, "enabled": False}}).stem == "d19d42c1620574a9"
    assert B.cut_file({**seg, "in": 7.0}, {"punch_in": punch}).stem != "d19d42c1620574a9"
    no_kill = {**seg, "in": 11.5}                                          # nothing to zoom in on
    assert B.cut_file(no_kill, {"punch_in": punch}) == B.cut_file(no_kill, {})


def test_a_missing_clips_trimmed_cut_keeps_its_rendered_file(lib):
    """Its file's name covers what the counter shows; one rendered before that is all there is."""
    (R.short_dir("s") / "style.yaml").write_text("overlays: {kill_counter: {enabled: true}}\n", encoding="utf-8")
    cut("s", [("gone_1000", 10.5, 12)])
    seg = {"src_id": "gone", "in": 10.5, "out": 12.0, "label": "single", "weapons": "M4A1", "kill_times": [10.0],
           "counter_offset": 0, "audio": []}
    style = B.plan_short("s", quiet=True)["style"]
    old = B.cut_file(seg, style, before_v012=True)
    assert old != B.cut_file(seg, style)
    put(f"cuts/{old.name}")
    assert files_of(B.plan_short("s", quiet=True)) == {"gone_1000": old}


def test_the_transition_warning_is_about_the_first_kill_the_cut_shows(lib, monkeypatch):
    lines = []
    monkeypatch.setattr(B, "log", lines.append)
    for name in ("render_segment", "join_all"):
        monkeypatch.setattr(B, name, lambda *a, **k: ROOT / "cut.mp4")
    monkeypatch.setattr(B, "probe_duration", lambda p: 5.0)
    monkeypatch.setattr(B, "finish_audio", lambda src, dst, style: dst.write_bytes(b"mp4"))
    def built_with(start: float) -> bool:
        lines.clear()
        R.save_cutlist("s", [{"moment_id": "here_1000", "in": 7, "out": 12},
                             {"moment_id": "here_4000", "in": start, "out": 44, "transition": "fade:0.50"}])
        B.build_short("s")
        return any("longer than its lead-in" in s for s in lines)
    assert not built_with(40.5)        # the kill at 40 is trimmed off; the one at 42 is 1.5 s in
    assert built_with(41.8)
    assert not built_with(42.5)        # no kill left to spoil


def test_a_corrected_weapon_keeps_a_missing_clips_rendered_cut(lib):
    """The cut's file is named after what was rendered, the weapon too: with that corrected, the
    build left the cut out, and clean-up deleted the only copy of it."""
    seg = {"src_id": "gone", "in": 7.0, "out": 12.0, "label": "single", "weapons": "B36A4", "kill_times": [10.0],
           "counter_offset": 0, "audio": [1]}
    f = put(f"cuts/{B.cut_file(seg, R.find_style(R.DEFAULT_STYLE)).name}")
    R.video("s").write_bytes(b"mp4")
    B.write_timeline("s", [{**seg, "moment_id": "gone_1000"}], [0.0])
    plan = B.plan_short("s", quiet=True)           # moments.csv says M4A1 now
    assert not plan["skipped"] and files_of(plan)["gone_1000"].name == f.split("/")[1]
    D.clean()
    assert (WORK / f).exists()
    B.R.set_style("s", "vertical-2k")              # another picture: that file isn't it
    assert B.plan_short("s", quiet=True)["skipped"] == [("gone_1000", "its clip is missing")]


def test_a_cut_whose_clip_isnt_known_any_more_is_skipped(lib):
    """clips.json was deleted or lost the clip: building stopped with KeyError 'path'."""
    clips = util.read_json(util.CLIPS_JSON)
    del clips["gone"]
    atomic_write_json(util.CLIPS_JSON, clips)
    plan = B.plan_short("s", quiet=True)
    assert [s["id"] for s in plan["segs"]] == ["here_1000"]
    assert plan["skipped"] == [("gone_1000", "its clip is missing")]


@pytest.mark.parametrize("what", ["posted", "upload text", "recipe", "video"])
def test_deleting_waits_while_something_reads_the_file(lib, monkeypatch, what):
    """Windows won't delete a file that is open: with the page (or a virus scanner) reading it just then, a short
    stayed posted, and a recipe or a video there."""
    if what == "posted":
        R.set_posted("s")
        f, run = R.posted_file("s"), lambda: R.not_posted("s")
    elif what == "upload text":
        U.save_text("s", {"title": "Mine"})
        f, run = R.short_dir("s") / "upload.json", lambda: U.save_text("s", {"again": True})
    elif what == "recipe":
        f, run = ROOT / "recipes" / "spare.yaml", lambda: PR.delete("recipe", "spare")
        f.write_text("kills_min: 2\n", encoding="utf-8")
    else:
        f, run = R.video("s"), lambda: D.delete_video("s")
        f.write_bytes(b"video")
        cut("s", [("here_1000", 7, 13)])
    reader = open(f, "rb")
    if os.name != "nt":
        unlink = Path.unlink

        def as_windows(self, missing_ok=False):
            if self == f and not reader.closed:
                raise PermissionError(13, "The process cannot access the file because it is being used by another process")
            unlink(self, missing_ok=missing_ok)
        monkeypatch.setattr(Path, "unlink", as_windows)
    threading.Timer(0.3, reader.close).start()
    run()
    assert reader.closed and not f.exists()
