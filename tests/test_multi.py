"""A multi-kill that goes on in the next recording: a replay saved too soon, and another one right after it. Found by the
recordings' times (moments.one_after_another), and counted, picked, accepted and titled as one."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
import yaml

from bf6 import auto as A
from bf6 import build as B
from bf6 import moments as M
from bf6 import phone as PH
from bf6 import review as RV
from bf6 import shorts as R
from bf6 import stats as ST
from bf6 import upload as UP
from bf6.inventory import recorded_span
from bf6.util import CLIPS_JSON, KILLS_CSV, ROOT, atomic_write_json, read_json
from test_auto import add, hand, lib  # noqa: F401  (lib: a fixture)
from test_home import data, jobs, server  # noqa: F401  (fixtures)
from test_phone import access, phone  # noqa: F401  (fixtures)

CFG = {"moment_gap": 8, "pad_before": 3, "pad_after": 2, "preview_margin": 10}
SAVED = datetime(2026, 12, 26, 23, 34, 46)


def clip(saved: float, length: float, written: float | None = None, **more) -> dict:
    """A recording whose name says SAVED + saved seconds; `written`: its file's own time, after that (default: the same)."""
    named = SAVED + timedelta(seconds=saved)
    return {"name": f"{saved}.mp4", "duration": length, "recorded_at": named.isoformat(), "recorded_at_source": "filename",
            "mtime": int((named + timedelta(seconds=written or 0)).timestamp()), "stages": {"detect": {"done": "x", "spawns": []}}, **more}


def kills(**of) -> list[dict]:
    return [{"clip": c, "timestamp": f"{t:.2f}", "weapon": "M4A1", "confidence": "0.90", "recorded_at": "2026-12-26T23:34:46"}
            for c, ts in of.items() for t in ts]


def parts(clips: dict, **of) -> list[list[tuple]]:
    """The multi-kills in several recordings: (clip, kills, multi, part, seconds after the first kill) of each part."""
    ms = M.by_multi(M.build(CFG, kills(**of), clips))
    return [[(m["clip"], m["kills"], m["multi"], m["multi_part"], m["multi_at"]) for m in p] for p in ms if len(p) > 1]


# ---------------------------------------------------------------- when a recording began
def test_the_time_in_a_name_is_when_it_was_saved_or_when_it_began():
    t = SAVED.timestamp()
    assert recorded_span(clip(0, 120)) == recorded_span(clip(0, 120, written=2)) == (t - 120, t)
    assert recorded_span(clip(0, 120, written=121)) == (t, t + 120)
    assert recorded_span(clip(0, 2.5)) == (t - 2.5, t)                      # shorter than what the times can be off
    assert recorded_span(clip(0, 120, written=3600)) is None                # changed since: can't be told
    assert recorded_span(clip(0, 120, recorded_at_source="creation_time")) is None
    assert recorded_span(clip(0, 0)) is None and recorded_span({}) is None


# ---------------------------------------------------------------- which go on
LAST_NIGHT = {"a": clip(0, 120.06), "b": clip(9, 9.27), "c": clip(21, 11.6), "d": clip(113, 92.04, written=1)}


def test_a_multi_kill_in_three_recordings():
    """The owner's of 2026-12-26: a quad, a double and a penta, in replays saved 9 and 12 s after each other."""
    got = parts(LAST_NIGHT, a=[89.17, 105.83, 110.17, 116.5, 117.83], b=[1.5, 7.83], c=[4.83, 9.5, 10.5, 10.51, 10.83], d=[35.17])
    assert got == [[("a", 4, 11, "1/3", "0.00"), ("b", 2, 11, "2/3", "15.73"), ("c", 5, 11, "3/3", "28.33")]]


@pytest.mark.parametrize("a, b, goes_on", [
    (117, 4, True), (116.1, 4, True), (115, 4, False),              # 7, 7.9 and 9 s from kill to kill
])
def test_kills_as_close_as_in_one_recording(a, b, goes_on):
    assert bool(parts({"x": clip(0, 120), "y": clip(20, 20)}, x=[a], y=[b])) is goes_on


@pytest.mark.parametrize("second, goes_on", [
    (clip(26, 20), False),                                          # 6 s that nobody recorded, and 5 of the kills: 11
    (clip(22, 20), True),                                           # 2 s, so 7
    (clip(30, 120), False),                                         # a recorder that keeps its buffer: the same kills again
    (clip(20, 20, written=500), False),                             # its time can't be told
    (clip(3600, 20), False),
])
def test_only_recordings_that_go_on_where_the_other_ended(second, goes_on):
    assert bool(parts({"x": clip(0, 120), "y": second}, x=[110, 118], y=[3])) is goes_on


def test_recordings_named_after_when_they_began():
    got = parts({"x": clip(0, 60, written=60), "y": clip(60, 30, written=30)}, x=[58], y=[1])
    assert [[p[0] for p in g] for g in got] == [["x", "y"]]


def test_a_recording_without_kills_in_between():
    clips = {"x": clip(0, 60), "y": clip(3, 3), "z": clip(23, 20)}
    assert [[p[0] for p in g] for g in parts(clips, x=[59], z=[2])] == [["x", "z"]]          # 6 s
    assert not parts(clips, x=[56], z=[2])                                                   # 9 s


def test_moments_in_one_recording_say_nothing_of_it():
    m = M.build(CFG, kills(a=[10, 12]), LAST_NIGHT)[0]
    assert "multi" not in m and M.part(m) == (1, 1) and M.whole([m]) is m and M.seconds_of([m]) == 2
    assert not M.goes_on(m, m) and not M.goes_on(None, m)


# ---------------------------------------------------------------- picked and accepted as one
TIMES = {"x": [30, 110, 113, 116], "y": [2, 5], "z": [40]}           # a single; 3 + 2; a single
MULTI, NEXT = "x_011000", "y_000200"


@pytest.fixture
def two(lib):  # noqa: F811
    """The same multi-kill in the tests' data folder, with a double in another evening."""
    def at(seconds):
        return (SAVED + timedelta(seconds=seconds)).isoformat()
    lib(("x", at(0), 120, [(t, "M4A1") for t in TIMES["x"]]), ("y", at(20), 20, [(t, "P90") for t in TIMES["y"]]),
        ("z", at(500), 60, [(40, "M4A1")]), ("w", at(-86400), 60, [(20, "M4A1"), (22, "M4A1")]))
    clips = read_json(CLIPS_JSON, {})
    for c in clips.values():                # replays: the name says when they were saved
        c["mtime"] = int(datetime.fromisoformat(c["recorded_at"]).timestamp())
    atomic_write_json(CLIPS_JSON, clips)
    M.run_moments(CFG)
    assert KILLS_CSV.exists()


def short(name: str, **recipe) -> str:
    d = R.short_dir(name)
    d.mkdir(parents=True)
    (d / "recipe.yaml").write_text(yaml.safe_dump({"kills_min": 1, **recipe}), encoding="utf-8")
    return name


def cuts(name: str) -> list[tuple]:
    return [(r["moment_id"], r["in"], r["out"], r["transition"]) for r in R.load_short(name)["cutlist"]]


BOTH = [(MULTI, "107.00", "120.00", ""), (NEXT, "0.00", "7.00", "cut")]


def ids(recipe: dict, order=None) -> list[str]:
    return [m["id"] for m in R.select(recipe, order=order)]


def test_a_recipe_takes_it_as_one(two):
    assert ids({"kills_min": 5}) == [MULTI, NEXT] and ids({"kills_min": 6}) == []
    assert ids({"weapons": ["P90"]}) == [MULTI, NEXT]                       # the weapon of a part, as of one moment
    assert ids({"streak_min": 4}) == ["x_003000", MULTI]                    # a streak is still one recording's


@pytest.mark.parametrize("order", ["kills_desc", "kills_asc", "newest", "chronological", "confidence", "weapon"])
def test_its_parts_stay_together_and_in_order(two, order):
    got = ids({"kills_min": 1}, order)
    assert len(got) == 5 and got.index(NEXT) == got.index(MULTI) + 1
    assert order != "kills_desc" or got[0] == MULTI


@pytest.mark.parametrize("which", [MULTI, NEXT])
def test_accepting_a_part_accepts_all(two, which):
    n = short("a")
    RV.post(n, "accept", {"id": which})
    assert cuts(n) == BOTH
    RV.post(n, "accept", {"id": NEXT})                                      # a double-click
    assert cuts(n) == BOTH
    multi = [c["multi"] for c in RV.state(n)["cutlist"]]
    assert multi == [{"id": MULTI, "kills": 5, "label": "penta", "part": i, "of": 2} for i in (1, 2)]


def test_a_skipped_part_stays_out(two):
    n = short("a")
    RV.post(n, "skip", {"id": NEXT})
    RV.post(n, "accept", {"id": MULTI})
    assert cuts(n) == [(MULTI, "107.00", "118.00", "")]                     # with the usual end


def test_a_part_whose_recording_is_gone_stays_out(two):
    clips = read_json(CLIPS_JSON, {})
    clips["y"]["missing"] = True
    atomic_write_json(CLIPS_JSON, clips)
    n = short("a")
    assert ids({"kills_min": 5}) == []
    RV.post(n, "accept", {"id": MULTI})
    assert cuts(n) == [(MULTI, "107.00", "118.00", "")]


def test_without_the_quiet_parts(two):
    """Between the recordings too: 4 + 2 s, of which 1 after a kill and 1.5 before the next stay."""
    n = short("a", leave_out_quiet=True)
    RV.post(n, "accept", {"id": MULTI})
    rows = cuts(n)
    assert [r for r in rows if r[0] == MULTI][-1][2] == "117.00"
    assert [r for r in rows if r[0] == NEXT][0][1:] == ("0.50", "3.00", "cut")


def test_a_death_in_between_does_not_end_it(two, monkeypatch):
    monkeypatch.setattr(R.DT, "by_clip", lambda: {"x": [117.0], "y": [6.0]})       # revived, and on
    n = short("a", end_before_death=True)
    RV.post(n, "accept", {"id": MULTI})
    assert cuts(n) == [BOTH[0], (NEXT, "0.00", "5.80", "cut")]


# ---------------------------------------------------------------- what is said of it
def test_the_title_and_the_numbers(two):
    n = short("a")
    RV.post(n, "accept", {"id": MULTI})
    got = UP.suggested(n)
    assert got["title"].startswith("PENTA kill with the M4A1 and P90") and got["kills"] == 5 and got["cuts"] == 1
    one = UP._as_one(UP._cuts(R.load_short(n)["cutlist"], M.with_streaks())[0])[0]
    assert one["times"] == [110, 113, 116, 122, 125]                        # on the first one's clock
    t = ST.compute()
    assert (t["totals"]["best_moment"], t["totals"]["multis"], t["totals"]["kills_in_multis"]) == (5, 2, 7)
    assert t["top_moments"][0]["id"] == MULTI and [m["moments"] for m in t["multis"]] == [2, 1, 0, 0, 1, 0]
    assert M.tally(M.wholes(M.load())) == "1 penta, 1 double"


def test_apart_in_the_cut_list_they_are_two(two):
    n = short("a")
    RV.post(n, "accept", {"id": MULTI})
    a, b = R.cards(R.load_short(n)["cutlist"])
    R.save_cutlist(n, [b, a])
    assert UP.suggested(n)["title"].startswith("2 multi-kills")


# ---------------------------------------------------------------- automatic shorts
def test_an_automation_takes_it_as_one_clip(two):
    got = hand(add(by="clips", clips=[1, 1]))
    assert (got["clips"], got["seconds"]) == (1, 20)
    assert cuts(got["short"]) == BOTH
    unit = A._units({}, R.select({"kills_min": 5}))
    assert [m["id"] for m in unit[0]] == [MULTI, NEXT] and A._block(unit[0], {"cuts": []})["moments"] == 1


# ---------------------------------------------------------------- building
def plan(name: str, monkeypatch, **style) -> list[dict]:
    monkeypatch.setattr(R, "short_style", lambda *a: style)
    monkeypatch.setattr(B.A, "resolve", lambda *a: ([1], []))
    for c in ("x", "y"):
        (ROOT / "clips").mkdir(exist_ok=True)
        (ROOT / "clips" / f"{c}.mp4").write_bytes(b"x")
    clips = read_json(CLIPS_JSON, {})
    for cid, c in clips.items():
        c["path"] = str(ROOT / "clips" / f"{cid}.mp4")
    atomic_write_json(CLIPS_JSON, clips)
    return B.plan_short(name)["segs"]


def test_the_counter_counts_on_and_there_is_one_title_card(two, monkeypatch):
    n = short("a")
    RV.post(n, "accept", {"id": MULTI})
    on = {"title_cards": {"enabled": True}, "overlays": {"kill_counter": {"enabled": True}}}
    segs = plan(n, monkeypatch, **on)
    assert [(s["label"], s["kills"], s["weapons"], s["counter_offset"], s["continues"]) for s in segs] == \
        [("penta", 5, "M4A1; P90", 0, False), ("double", 2, "P90", 3, True)]
    assert [s["label"] for s in plan(n, monkeypatch)] == ["triple", "double"]          # nothing shows it: the cut keeps its name


def test_a_cut_rendered_before_they_were_one_is_still_found(two, monkeypatch):
    """Its recording is gone: what was rendered is the only copy."""
    n = short("a")
    RV.post(n, "accept", {"id": MULTI})
    on = {"title_cards": {"enabled": True}, "overlays": {"kill_counter": {"enabled": True}}}
    was = []
    for s, (label, count, weapons) in zip(plan(n, monkeypatch, **on), (("triple", 3, "M4A1"), ("double", 2, "P90"))):
        f = B.cut_file({**s, "label": label, "kills": count, "weapons": weapons, "counter_offset": 0, "continues": False}, on)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"rendered")
        was.append(f)
    clips = read_json(CLIPS_JSON, {})
    for c in ("x", "y"):
        clips[c]["missing"] = True
    atomic_write_json(CLIPS_JSON, clips)
    monkeypatch.setattr(R, "short_style", lambda *a: on)
    got = B.plan_short(n)
    assert [s["file"] for s in got["segs"]] == was and not got["skipped"]


# ---------------------------------------------------------------- on the phone
def test_the_phone_accepts_and_undoes_all_of_it(phone, two):  # noqa: F811
    st, s = phone.json("/api/accept", {"name": "a", "id": NEXT})
    assert st == 200 and cuts("a") == BOTH and s["undo"]["text"] == "Accepted Penta · M4A1, P90"
    assert not {MULTI, NEXT} & {m["id"] for m in s["moments"]}
    assert [c["multi"]["part"] for c in s["cuts"]] == [1, 2]
    st, s = phone.json("/api/undo", {"name": "a", "undo": s["undo"]["id"]})
    assert st == 200 and cuts("a") == [] and {MULTI, NEXT} <= {m["id"] for m in s["moments"]}
    assert PH.rev([]) == s["rev"]
