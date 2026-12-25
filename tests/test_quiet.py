"""Leaving out the quiet parts of a cut (shorts.without_quiet): what is quiet, how a cut list keeps it, and that all
that builds, measures, counts or moves cuts goes along. On the pages: tests/test_quiet_page.py."""
from __future__ import annotations

import json
import re
import shutil

import pytest

from bf6 import auto as A
from bf6 import build as B
from bf6 import disk as D
from bf6 import export as E
from bf6 import moments as MO
from bf6 import rename as RN
from bf6 import review as RV
from bf6 import shorts as R
from bf6 import upload as UP
from bf6.util import CLIPS_JSON, KILLS_CSV, ROOT, load_config, read_csv, write_csv
from bf6.kills import FIELDS as KILL_FIELDS
from test_auto import add, at, burst, hand, lib, remove  # noqa: F401  (lib: a fixture)
from test_home import call, data, jobs, server  # noqa: F401  (fixtures)
from test_phone import access, phone, undo  # noqa: F401  (fixtures)

FIVE = [10.0, 15.0, 20.0, 25.0, 30.0]
WHOLE = "order,moment_id,in,out,transition,audio,text\n1,a_001000,7.00,32.00,,,\n"
PARTS = [("7.00", "11.00"), ("13.50", "16.00"), ("18.50", "21.00"), ("23.50", "26.00"), ("28.50", "32.00")]      # of FIVE


# ---------------------------------------------------------------- what is quiet
@pytest.mark.parametrize("a, b, kills, parts", [
    (7, 32, FIVE, [(float(x), float(y)) for x, y in PARTS]),
    (7, 12, [10], [(7, 12)]),                                                    # one kill: before and after it is padding
    (0, 60, [30], [(0, 60)]),
    (7, 17, [10, 12.5, 15], [(7, 17)]),                                          # close together
    (7, 15, [10, 12.99], [(7, 15)]),                                             # 0.49 s saved: left alone
    (7, 15, [10, 13], [(7, 11), (11.5, 15)]),                                    # 0.5 s
    (12, 32, FIVE, [(12, 16), (18.5, 21), (23.5, 26), (28.5, 32)]),              # trimmed past the first kill: starts there
    (7, 22.5, FIVE, [(7, 11), (13.5, 16), (18.5, 22.5)]),
    (7, 32, [], [(7, 32)]),
    (7, 32, FIVE[::-1], [(float(x), float(y)) for x, y in PARTS]),
])
def test_what_is_quiet(a, b, kills, parts):
    assert R.without_quiet(a, b, kills) == parts


# ---------------------------------------------------------------- the cut list
RECIPE = "kills_min: 1\nleave_out_quiet: true\n"


def recorded(*clips, spawns=()):
    """clips: (id, [kill times]), each one life; times apart from spawns."""
    write_csv(KILLS_CSV, [{"clip": c, "timestamp": f"{t:.2f}", "recorded_at": f"2026-12-20T21:{i:02d}:00", "weapon": "M4A1", "method": "template",
                           "confidence": "0.95", "manual": "false"} for i, (c, times) in enumerate(clips) for t in times], KILL_FIELDS)
    CLIPS_JSON.write_text(json.dumps({c: {"name": f"{c}.mp4", "path": str(ROOT / f"{c}.mp4"), "duration": 120, "recorded_at": f"2026-12-20T21:{i:02d}:00",
                                          "stages": {"detect": {"done": "x", "spawns": list(spawns)}, "weapons": {"done": "x"}}}
                                      for i, (c, _) in enumerate(clips)}), encoding="utf-8")
    for c, _ in clips:
        (ROOT / f"{c}.mp4").write_bytes(b"not really a video")
    MO.run_moments(load_config())


@pytest.fixture
def clips(data, monkeypatch):  # noqa: F811
    """Clip a: five kills 5 s apart, and one at 60 s in the same life. b: one kill. c: four close together."""
    monkeypatch.setattr(RV.A, "tracks", lambda path: [])
    monkeypatch.setattr(RV.P, "ensure", lambda *a: None)
    recorded(("a", [*FIVE, 60]), ("b", [10]), ("c", [10, 12, 14, 16.5]))
    yield
    for c in "abc":
        (ROOT / f"{c}.mp4").unlink(missing_ok=True)


def short(name: str, recipe: str = RECIPE) -> str:
    d = R.short_dir(name)
    d.mkdir(parents=True)
    (d / "recipe.yaml").write_text(recipe + "style: vertical-1080p\n", encoding="utf-8")
    return name


def text(name: str) -> str:
    return (R.short_dir(name) / "cutlist.csv").read_text(encoding="utf-8")


def rows(name: str) -> list[tuple]:
    return [(r["moment_id"], r["in"], r["out"], r["transition"], r.get("quiet", "")) for r in read_csv(R.short_dir(name) / "cutlist.csv")]


def five(mid: str = "a_001000", transition: str = "") -> list[tuple]:
    return [(mid, a, b, "cut" if i else transition, "left out" if i else "") for i, (a, b) in enumerate(PARTS)]


def cards(name: str) -> list[tuple]:
    return [(c["moment_id"], c["in"], c["out"], len(c["parts"] or [1])) for c in RV.state(name)["cutlist"]]


def items(name: str) -> list[dict]:
    """As the review page sends its cut list."""
    return [{k: c[k] for k in ("moment_id", "in", "out", "transition", "audio", "text", "parts")} for c in RV.state(name)["cutlist"]]


def test_the_switch_leaves_them_out_of_what_is_accepted(clips):
    n = short("s")
    for mid in ("a_001000", "b_001000", "c_001000"):
        RV.post(n, "accept", {"id": mid})
    assert rows(n) == [*five(), ("b_001000", "7.00", "12.00", "", ""), ("c_001000", "7.00", "18.50", "", "")]
    assert cards(n) == [("a_001000", 7, 32, 5), ("b_001000", 7, 12, 1), ("c_001000", 7, 18.5, 1)]


@pytest.mark.parametrize("off", ["kills_min: 1\n", "kills_min: 1\nleave_out_quiet: false\n", "kills_min: 1\nleave_out_quiet:\n"])
def test_off_nothing_changes(clips, off):
    """Also not a byte of the cut list's file: a built short would count as changed, and be built again."""
    n = short("s", off)
    RV.post(n, "accept", {"id": "a_001000"})
    assert text(n) == WHOLE
    RV.post(n, "cutlist", {"items": items(n)})
    assert text(n) == WHOLE


def test_the_switch_is_for_what_is_accepted_after(clips):
    n = short("s", "kills_min: 1\n")
    RV.post(n, "accept", {"id": "a_001000"})
    RV.post(n, "picks", {"data": {"leave_out_quiet": True}})
    assert text(n) == WHOLE
    assert R.load_short(n)["recipe"]["leave_out_quiet"] is True
    RV.post(n, "accept", {"id": "c_001000"})
    assert rows(n)[0] == ("a_001000", "7.00", "32.00", "", "")


def test_the_page_takes_them_out_and_puts_them_back(clips):
    n = short("s", "kills_min: 1\n")
    RV.post(n, "accept", {"id": "a_001000"})
    whole = B.plan_short(n)["segs"][0]["file"]
    got = items(n)
    got[0]["parts"] = R.without_quiet(7, 32, FIVE)
    got[0].update(transition="fade:0.5", audio="2", text="clutch")
    RV.post(n, "cutlist", {"items": got})
    assert rows(n) == five(transition="fade:0.5")
    assert [(r["audio"], r["text"]) for r in R.load_short(n)["cutlist"]] == [("2", "clutch")] + [("2", "")] * 4
    assert items(n) == [{**got[0], "parts": [[float(a), float(b)] for a, b in PARTS]}]              # and comes back as it was
    got[0].update(parts=None, transition="", audio="", text="")
    RV.post(n, "cutlist", {"items": got})
    assert text(n) == WHOLE and B.plan_short(n)["segs"][0]["file"] == whole


def test_cuts_split_by_hand_stay_cuts_of_their_own(clips):
    """Each can have its own quiet parts left out."""
    n = short("s")
    split = [{"moment_id": "a_001000", "in": 7, "out": 21}, {"moment_id": "a_001000", "in": 23.5, "out": 32, "transition": "cut"}]
    RV.post(n, "cutlist", {"items": split})
    assert cards(n) == [("a_001000", 7, 21, 1), ("a_001000", 23.5, 32, 1)] and "quiet" not in text(n)
    split[0]["parts"] = R.without_quiet(7, 21, FIVE)
    RV.post(n, "cutlist", {"items": split})
    assert cards(n) == [("a_001000", 7, 21, 3), ("a_001000", 23.5, 32, 1)]
    assert [r[4] for r in rows(n)] == ["", "left out", "left out", ""]


@pytest.mark.parametrize("change", [{"text": "own"}, {"transition": "fade"}, {"transition": ""}, {"audio": "Mic"}, {"in": "10.50"}, {"moment_id": "b_001000"}])
def test_a_part_changed_in_the_file_is_a_cut_of_its_own(clips, change):
    """What it was given isn't lost with the next change on the page."""
    n = short("s")
    RV.post(n, "accept", {"id": "a_001000"})
    f = R.short_dir(n) / "cutlist.csv"
    got = read_csv(f)
    got[1].update(change)
    write_csv(f, got, [*R.CUT_FIELDS, "quiet"])
    assert len(RV.state(n)["cutlist"]) > 1
    RV.post(n, "cutlist", {"items": items(n)})
    row = R.load_short(n)["cutlist"][1]
    assert {k: row[k] for k in change} == change


def test_a_whole_streak_as_one_cut(clips):
    n = short("s")
    RV.post(n, "accept", {"id": "b_001000"})
    RV.post(n, "accept", {"id": "a_001000"})
    RV.post(n, "accept_streak", {"streak_id": "a_001000", "as_one": True})
    assert cards(n) == [("b_001000", 7, 12, 1), ("streak_a_001000", 7, 62, 6)]             # in the place of its moment
    assert rows(n)[-2:] == [("streak_a_001000", "28.50", "31.00", "cut", "left out"), ("streak_a_001000", "58.50", "62.00", "cut", "left out")]
    m = short("each")
    RV.post(m, "accept_streak", {"streak_id": "a_001000"})
    assert cards(m) == [("a_001000", 7, 32, 5), ("a_006000", 57, 62, 1)]


def test_a_cut_after_one_without_its_quiet_parts(clips):
    """With so much padding that it would begin inside that one, of which it knows the first In and the last Out."""
    n = short("s", RECIPE + "padding: {before: 40, after: 15}\n")
    RV.post(n, "accept", {"id": "a_001000"})
    RV.post(n, "accept", {"id": "a_006000"})
    assert cards(n) == [("a_001000", 0, 45, 5), ("a_006000", 45, 75, 1)]
    assert rows(n)[-1] == ("a_006000", "45.00", "75.00", "cut", "")


# ---------------------------------------------------------------- how long, and how many
def test_lengths_and_numbers_count_the_cut_once_without_them(clips):
    n = short("s", "kills_min: 1\n")
    (R.short_dir(n) / "style.yaml").write_text("transition: {type: fade, duration: 0.5}\n", encoding="utf-8")
    for mid in ("b_001000", "a_001000", "c_001000"):
        RV.post(n, "accept", {"id": mid})
    card = lambda: {k: v for k, v in R.list_shorts()[0].items() if k in ("cuts", "length", "missing")}  # noqa: E731
    assert card() == {"cuts": 3, "length": 5 + 25 + 11.5 - 2 * 0.5, "missing": 0}
    got = items(n)
    got[1]["parts"] = R.without_quiet(7, 32, FIVE)
    RV.post(n, "cutlist", {"items": got})
    assert card() == {"cuts": 3, "length": 5 + 15 + 11.5 - 2 * 0.5, "missing": 0}             # the fades: around it only
    assert [n for n, _ in R.numbered(R.load_short(n)["cutlist"])] == [1, 2, 2, 2, 2, 2, 3]
    suggested = UP.suggest(R.load_short(n)["cutlist"], MO.with_streaks())
    assert (suggested["kills"], suggested["cuts"]) == (10, 3)
    (ROOT / "moments.csv").write_text((ROOT / "moments.csv").read_text(encoding="utf-8").replace("a_001000", "a_000999"), encoding="utf-8")
    assert card()["missing"] == 1 and len(B.plan_short(n)["skipped"]) == 1


def test_the_thumbnails_frame_is_picked_from_what_stays(clips):
    """The strip follows the short, so it has no quiet part; a frame picked in one that is taken out later is let go."""
    n = short("s", "kills_min: 1\n")
    RV.post(n, "accept", {"id": "a_001000"})
    quiet, later = {"moment": "a_001000", "t": 12.0}, {"moment": "a_001000", "t": 24.0}
    UP.save_thumbnail_text(n, {"frame": quiet})
    assert UP.thumbnail_source(n)["own"] is True
    got = items(n)
    got[0]["parts"] = R.without_quiet(7, 32, FIVE)
    RV.post(n, "cutlist", {"items": got})
    seen = UP.frames_view(n)
    assert (seen["start"], seen["end"], seen["own"], seen["kills"]) == (0, 15, False, [3, 5.5, 8, 10.5, 13])
    assert [(c["start"], c["in"]) for c in seen["cuts"]] == [(0, 7), (4, 13.5), (6.5, 18.5), (9, 23.5), (11.5, 28.5)]
    assert UP.in_short(n, later) and not UP.in_short(n, quiet)
    UP.save_thumbnail_text(n, {"frame": later})
    assert (UP.thumbnail_source(n)["t"], UP.thumbnail_source(n)["at"]) == (24, 9.5)


# ---------------------------------------------------------------- the build
def test_it_builds_as_a_cut_split_by_hand(clips, monkeypatch):
    """The same files: a rendered cut is found by its name, which can't change."""
    monkeypatch.setattr(B, "font_path", lambda: "font.ttf")
    by_hand, n = short("hand"), short("s")
    for x in (by_hand, n):
        (R.short_dir(x) / "style.yaml").write_text("title_cards: {enabled: true}\n"
                                                   "transition: {type: fade, duration: 0.4}\n", encoding="utf-8")
    R.save_cutlist(by_hand, [{"moment_id": "b_001000", "in": 7, "out": 12},
                             *({"moment_id": "a_001000", "in": a, "out": b, "transition": "cut" if i else ""} for i, (a, b) in enumerate(PARTS)),
                             {"moment_id": "c_001000", "in": 7, "out": 18.5}])
    for mid in ("b_001000", "a_001000", "c_001000"):
        RV.post(n, "accept", {"id": mid})
    one, two = B.plan_short(by_hand), B.plan_short(n)
    assert [s["file"] for s in one["segs"]] == [s["file"] for s in two["segs"]]
    assert [(s["n"], s["continues"], s["transition"]) for s in two["segs"]] == [(1, False, ""), (2, False, ""), *[(2, True, "cut")] * 4, (3, False, "")]
    assert [s["n"] for s in one["segs"]] == [1, 2, 3, 4, 5, 6, 7]


@pytest.mark.parametrize("mode, first", [("cut", 0), ("short", 1)])
def test_the_kill_counter_stays_over_what_is_left_out(clips, monkeypatch, mode, first):
    """As it does in the whole cut: not gone until the next kill. A cut split by hand keeps its look, and its files."""
    monkeypatch.setattr(B, "font_path", lambda: "font.ttf")
    n = short("s")
    (R.short_dir(n) / "style.yaml").write_text(f"overlays: {{kill_counter: {{enabled: true, mode: {mode}}}}}\n", encoding="utf-8")
    for mid in ("b_001000", "a_001000", "c_001000"):
        RV.post(n, "accept", {"id": mid})

    def counter() -> list[list[tuple]]:
        plan = B.plan_short(n, quiet=True)
        shown = [re.findall(r"textfile='([^']+)'.*?between\(t,([\d.]+),", B.cut_filters(plan["style"], s, 60, 1080, 1920, True))
                 for s in plan["segs"]]
        return [[((ROOT / t).read_text(encoding="utf-8"), float(at)) for t, at in s] for s in shown]
    x = lambda i: f"x{first + i}"  # noqa: E731
    assert counter()[:4] == [[("x1", 3)], [(x(1), 3)], [(x(1), 0), (x(2), 1.5)], [(x(2), 0), (x(3), 1.5)]]
    names = [s["file"] for s in B.plan_short(n)["segs"]]
    f = R.short_dir(n) / "cutlist.csv"
    f.write_text(f.read_text(encoding="utf-8").replace("left out", ""), encoding="utf-8")
    assert counter()[:4] == [[("x1", 3)], [(x(1), 3)], [(x(2), 1.5)], [(x(3), 1.5)]]
    by_hand = [s["file"] for s in B.plan_short(n)["segs"]]
    assert [a == b for a, b in zip(names, by_hand)] == [True, True, False, False, False, False, True]


def test_a_cut_of_a_clip_that_is_gone(clips):
    """Built from what was rendered of its parts, also after its weapon got another name; none of it is cleaned away."""
    n = short("s")
    RV.post(n, "accept", {"id": "a_001000"})
    for i, s in enumerate(B.plan_short(n)["segs"]):
        s["file"].parent.mkdir(parents=True, exist_ok=True)
        s["file"].write_bytes(b"part %d" % i)
    (ROOT / "a.mp4").unlink()
    found = lambda: [s["file"].read_bytes() for s in B.plan_short(n)["segs"]]  # noqa: E731
    parts = [b"part %d" % i for i in range(5)]
    assert found() == parts
    RN.rename("M4A1", "M4")
    D.clean()
    assert found() == parts
    for s in B.plan_short(n)["segs"]:
        s["file"].unlink()
    assert B.plan_short(n)["skipped"] == [("a_001000", B.CLIP_MISSING)]                     # said once


def test_an_export_has_one_video_of_it(clips, monkeypatch):
    monkeypatch.setattr(E, "recording", lambda path: {"path": path})
    n = short("s")
    for mid in ("b_001000", "a_001000", "c_001000"):
        RV.post(n, "accept", {"id": mid})
    (ROOT / "b.mp4").unlink()
    got, left_out = E.cuts_of(n)
    assert left_out == [{"n": 1, "why": "its recording is missing", "id": "b_001000"}]
    assert [(c["n"], c["of"], len(c["kills"])) for c in got] == [(2, 3, 1)] * 5 + [(3, 3, 4)]                 # on the timeline
    whole = E.whole_cuts(got)
    assert [(E.video_name(c), c["in"], c["out"], E.seconds(c)) for c in whole] == [("02 penta M4A1.mp4", 7, 32, 15), ("03 quad M4A1.mp4", 7, 18.5, 11.5)]


# ---------------------------------------------------------------- automatic shorts
QUIET = {"name": "Slow", "recipe": "slow"}


@pytest.fixture
def slow(lib):  # noqa: F811
    """Three clips of five kills 10 s apart: 45 s each, 17 without their quiet parts. `slow` has the switch on, `whole` hasn't."""
    base = (ROOT / "recipes" / "marauders.yaml").read_text(encoding="utf-8")
    (ROOT / "recipes" / "whole.yaml").write_text(base, encoding="utf-8")
    (ROOT / "recipes" / "slow.yaml").write_text(base.replace("leave_out_quiet: false", "leave_out_quiet: true "), encoding="utf-8")
    config = (ROOT / "config.yaml").read_text(encoding="utf-8")
    (ROOT / "config.yaml").write_text(config + "moment_gap: 12\n", encoding="utf-8")
    lib(*((c, at(10 * i), 90, burst(20, 5, 10)) for i, c in enumerate("abc")))


@pytest.mark.parametrize("settings, seconds, clips, why", [
    ({"length": [30, 180]}, 45, 3, ""),
    ({"length": [30, 40]}, 30, 2, ""),                                                        # at most
    ({"length": [50, 180]}, None, 3, "0:45 of the 0:50 it needs"),                            # at least
    ({"recipe": "whole", "length": [50, 180]}, 135, 3, ""),
    ({"recipe": "whole", "length": [30, 40]}, None, 0, "No clip that matches fits in 0:40"),
])
def test_an_automation_counts_without_them(slow, settings, seconds, clips, why):
    auto = add(**{**QUIET, **settings})
    got = hand(auto)
    assert (got["seconds"] if got["short"] else None, got["clips"], got["why"]) == (seconds, clips, why)
    if got["short"]:
        s = R.load_short(got["short"])
        assert R.list_shorts()[0]["length"] == seconds and R.list_shorts()[0]["cuts"] == clips
        assert len(s["cutlist"]) == clips * (5 if auto["recipe"] == "slow" else 1)
        assert A.untouched(got["short"])
    shown = A.preview(auto)[0]
    assert [c["seconds"] for c in shown["cuts"]] == [15 if auto["recipe"] == "slow" else 45] * clips


def test_more_shorts_from_one_session(slow):
    got = A.pick_all({**add(**{**QUIET, "length": [30, 180]}), "shorts": 3, "length": [15, 20]}, A.Library().moments, set(), A.Library())
    assert [(g["clips"], g["seconds"], len(g["cuts"])) for g in got] == [(1, 15, 5)] * 3


def test_many_small_parts_stay_under_three_minutes(lib):  # noqa: F811
    """A build makes every part up to a frame longer: 50 of them at 25 frames a second come to 2 s, more than what is
    kept free for that. Ten of these clips are 179 s."""
    (ROOT / "recipes" / "slow.yaml").write_text((ROOT / "recipes" / "all.yaml").read_text(encoding="utf-8")
                                                .replace("leave_out_quiet: false", "leave_out_quiet: true "), encoding="utf-8")
    (ROOT / "styles" / "slowly.yaml").write_text("output: {fps: 25}\n", encoding="utf-8")
    lib(*((f"c{i}", at(10 * i), 120, [*burst(20, 5, 6), (46.9, "M4A1")]) for i in range(12)))
    got = hand(add(**{**QUIET, "style": "slowly", "length": [30, 180]}))
    assert (got["clips"], got["seconds"], len(R.load_short(got["short"])["cutlist"])) == (9, 161.1, 45)
    remove(got["short"])
    assert hand(add(**{**QUIET, "name": "Fast", "length": [30, 180]}))["seconds"] == 179                     # 60 a second: 0.8 s


# ---------------------------------------------------------------- the phone
def view(phone) -> dict:  # noqa: F811
    return phone.json("/api/short?name=s")[1]


def test_on_the_phone_it_is_one_cut(phone, monkeypatch):  # noqa: F811
    monkeypatch.setattr(RV.A, "tracks", lambda path: [])
    recorded(("a", FIVE), ("b", [10]), ("c", [10, 12, 14, 16.5]))
    n = short("s")
    m = view(phone)["moments"][0]
    assert (m["seconds"], len(m["parts"]), m["from"], m["to"]) == (15, 5, 7, 32)             # what it would get
    for mid in ("a_001000", "b_001000"):
        s = phone.json("/api/accept", {"name": n, "id": mid})[1]
    c = s["cuts"][0]
    assert (len(s["cuts"]), c["seconds"], c["parts"], c["kill_times"], s["length"]) == (2, 15, [[float(a), float(b)] for a, b in PARTS], FIVE, 20)
    assert {x["name"]: x["cuts"] for x in phone.json("/api/shorts")[1]["shorts"]} == {"a": 0, "s": 2}
    was = text(n)

    s = phone.json("/api/order", {"name": n, "rev": s["rev"], "order": [1, 0]})[1]
    assert rows(n) == [("b_001000", "7.00", "12.00", "", ""), *five()]
    assert phone.json("/api/order", {"name": n, "rev": s["rev"], "order": [0, 1, 2, 3, 4, 5]})[0] == 400
    s = phone.json("/api/remove", {"name": n, "rev": s["rev"], "cut": 1})[1]
    assert rows(n) == [("b_001000", "7.00", "12.00", "", "")] and s["undo"]["text"] == "Removed Penta · M4A1"
    back = lambda s: phone.json("/api/undo", {"name": n, "undo": s["undo"]["id"]})[1]  # noqa: E731
    s = back(s)
    s = back(s)
    assert text(n) == was
    s = back(back(s))                                                                       # both accepted ones
    assert rows(n) == [] and len(s["moments"]) == 3


def test_put_back_on_the_pc_meanwhile(phone, monkeypatch):  # noqa: F811
    monkeypatch.setattr(RV.A, "tracks", lambda path: [])
    recorded(("a", FIVE))
    n = short("s")
    s = phone.json("/api/accept", {"name": n, "id": "a_001000"})[1]
    R.save_cutlist(n, [{"moment_id": "a_001000", "in": 7, "out": 32}])
    assert phone.json("/api/remove", {"name": n, "rev": s["rev"], "cut": 0})[0] == 409
    assert phone.json("/api/undo", {"name": n, "undo": s["undo"]["id"]})[0] == 409
    assert text(n) == WHOLE


@pytest.fixture(autouse=True)
def nothing_left():
    yield
    for p in ("shorts", "work"):
        shutil.rmtree(ROOT / p, ignore_errors=True)
    for c in "abc":
        (ROOT / f"{c}.mp4").unlink(missing_ok=True)
