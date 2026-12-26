"""Automatic shorts (bf6/auto.py): what an automation picks from a session, the order they run in, and when they run
by themselves. The sessions are made up: kills written to kills.csv, moments made of them by the tool."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from bf6 import auto as A
from bf6 import backup as BK
from bf6 import kills as K
from bf6 import moments as M
from bf6 import presets as PR
from bf6 import shorts as R
from bf6 import update as U
from bf6.util import CLIPS_JSON, KILLS_CSV, ROOT, atomic_write_json, load_config, read_json, write_csv
from test_home import data  # noqa: F401 - a fixture

EVENING = "2026-12-20T21:00:00"
MARAUDERS = {"name": "Marauder montage", "recipe": "marauders", "length": [30, 180]}


def burst(t: float, n: int, gap: float = 3.0, weapon: str = "M4A1") -> list[tuple]:
    return [(t + i * gap, weapon) for i in range(n)]


def at(minutes: float, start: str = EVENING) -> str:
    return (datetime.fromisoformat(start) + timedelta(minutes=minutes)).isoformat()


def library(*clips):
    """clips: (id, recorded at, seconds long, [(time, weapon)]), each one life."""
    cj, rows = {}, []
    for cid, rec, dur, kills in clips:
        end = datetime.fromisoformat(rec) + timedelta(seconds=dur)
        cj[cid] = {"name": f"{cid}.mp4", "path": f"/x/{cid}.mp4", "recorded_at": rec, "recorded_at_source": "filename", "duration": dur,
                   "mtime": int(end.timestamp()), "stages": {"detect": {"done": "x", "spawns": []}, "weapons": {"done": "x"}}}
        rows += [{"clip": cid, "timestamp": f"{t:.2f}", "recorded_at": (datetime.fromisoformat(rec) + timedelta(seconds=t)).isoformat(),
                  "weapon": w, "method": "template", "confidence": "0.95" if w else "0", "manual": "false", "victim": "", "detect_conf": "0.95",
                  "weapon_text": ""} for t, w in kills]
    atomic_write_json(CLIPS_JSON, cj)
    write_csv(KILLS_CSV, rows, K.FIELDS)
    M.run_moments(load_config())


@pytest.fixture
def lib(data):  # noqa: F811
    (ROOT / "moments.csv").unlink()
    atomic_write_json(A.AUTOMATIONS_JSON, [])        # not the examples
    return library


def add(**settings) -> dict:
    got = A.save({**A.DEFAULTS, **MARAUDERS, **settings})
    old = A.load()
    for a in old:                       # switched on before any of the sessions
        a["since"] = "2026-12-01T00:00:00"
    A._save(old)
    return next(a for a in old if a["id"] == got["id"])


def remove(name: str):
    R.trash(R.short_dir(name))


def hand(auto: dict, first: str | None = None) -> dict:
    return A.run_by_hand(auto["id"], first, remove)


def cuts(name: str) -> list[str]:
    return [r["moment_id"] for r in R.load_short(name)["cutlist"]]


def kills(name: str) -> list[int]:
    by_id = {m["id"]: m for m in M.load()}
    return [int(by_id[i]["kills"]) for i in cuts(name)]


# ---------------------------------------------------------------- what is picked
FIVE = [("a", at(0), 60, burst(20, 5)), ("b", at(10), 60, burst(20, 7)), ("c", at(20), 60, burst(20, 5, 2)),
        ("d", at(30), 60, burst(20, 6)), ("e", at(40), 60, burst(20, 3))]


@pytest.mark.parametrize("order, played", [("best_last", "acdb"), ("best_first", "bdca"), ("hook", "dacb"), ("time", "abcd")])
def test_the_best_last_or_in_another_order(lib, order, played):
    """Most kills first, then the fastest: c has as many as a, in less time."""
    lib(*FIVE)
    got = hand(add(order=order))
    assert (got["short"], got["new"], got["clips"]) == ("Marauder montage 2026-12-20", True, 4)
    assert "".join(i[0] for i in cuts(got["short"])) == played
    short = R.load_short(got["short"])
    assert R.length(short["cutlist"], {}, M.with_streaks()) == pytest.approx(got["seconds"], abs=0.1) == 17 + 13 + 20 + 23
    assert R.select(short["recipe"]) and {m["clip"] for m in R.select(short["recipe"])} == set("abcd")      # what the review page offers


@pytest.mark.parametrize("settings, made, why", [
    ({"length": [30, 45]}, [6, 7], ""),
    ({"length": [75, 180]}, None, "1:13 of the 1:15 it needs"),
    ({"length": [5, 10]}, None, "No clip that matches fits in 0:10"),
    ({"by": "clips", "clips": [1, 1]}, [7], ""),
    ({"by": "clips", "clips": [2, 3]}, [5, 6, 7], ""),
    ({"by": "clips", "clips": [5, 9]}, None, "4 of the 5 clips it needs"),
    ({"recipe": "kill-streaks-10"}, None, "No clip matches the recipe"),
])
def test_at_least_and_at_most(lib, settings, made, why):
    lib(*FIVE)
    got = hand(add(**settings))
    assert got["why"] == why
    assert (kills(got["short"]) if got["short"] else None) == made
    assert bool(R.read_shorts()[0]) == bool(made)


def test_one_that_doesnt_fit_is_passed_over(lib):
    lib(("a", at(0), 120, burst(20, 9, 7.5)), ("b", at(10), 120, burst(20, 8, 7)), ("c", at(20), 120, burst(20, 5, 2)))
    got = hand(add(length=[30, 90]))                                  # 65 s and 54 s, then 13 s
    assert (kills(got["short"]), got["seconds"]) == ([5, 9], 78)


def test_at_least_as_long_as_a_short_may_be_can_be_reached(lib):
    """"At least 3:00" was never reached (2:57 of the 3:00 it needs): it saved up forever."""
    lib(*[(f"c{i}", at(10 * i), 60, burst(20, 5)) for i in range(12)])         # 17 s each: 10 of them are 170 s
    auto = add(length=[180, 180], few="save")
    assert auto["length"] == [170, 180]
    A._save([{**auto, "length": [180, 180]}])                                  # saved by an older release
    got = hand(auto)
    assert (got["clips"], got["seconds"], got["why"]) == (10, 170, "")


def test_never_longer_than_a_short_may_be(lib):
    lib(*[(f"c{i}", at(10 * i), 120, burst(20, 9, 7.5)) for i in range(5)])
    got = hand(add(by="clips", clips=[1, 9]))
    assert (got["clips"], got["seconds"]) == (2, 130)


def test_clips_that_are_gone(lib):
    lib(*days(1, 2), *FIVE)
    clips = read_json(CLIPS_JSON)
    for c in ("b", "d1", "d2"):
        clips[c]["missing"] = True
    atomic_write_json(CLIPS_JSON, clips)
    assert [r["day"] for r in A.preview({**A.DEFAULTS, **MARAUDERS})] == ["2026-12-20"]
    assert kills(hand(add())["short"]) == [5, 5, 6]


def test_the_intro_counts(lib, monkeypatch):
    lib(*FIVE)
    style = R.load_yaml(ROOT / "styles" / "vertical-1080p.yaml")
    (ROOT / "styles" / "mine.yaml").write_text(json.dumps({**style, "intro": "intro.mp4"}), encoding="utf-8")
    monkeypatch.setattr(A.B, "probe_duration", lambda f: 5.0)
    got = hand(add(style="mine", length=[5, 26]))
    assert (kills(got["short"]), got["seconds"], R.load_short(got["short"])["recipe"]["style"]) == ([6], 25, "mine")


def test_a_streak_is_one_clip(lib):
    """A 12-kill life made of small moments: max 1 clip took one of its kills."""
    long = [10, 30, 32, 50, 70, 72, 74, 95, 110, 125, 140, 141]
    lib(("s", at(0), 180, [(t, "A") for t in long]), ("r", at(10), 180, [(t * 1.1, "A") for t in long[:10]]))
    got = hand(add(name="Streaks", recipe="kill-streaks-10", by="clips", clips=[1, 1]))
    assert (sum(kills(got["short"])), got["clips"]) == (12, 1)
    assert cuts(got["short"]) == sorted(cuts(got["short"])) and {i[0] for i in cuts(got["short"])} == {"s"}


def test_the_recipes_own_dates_dont_count(lib):
    lib(*FIVE)
    f = ROOT / "recipes" / "marauders.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("recorded: {}  ", "recorded: {to: 2026-12-01}  "), encoding="utf-8")
    got = hand(add())
    assert got["clips"] == 4
    assert len(R.select(R.load_short(got["short"])["recipe"])) == 4
    assert A.listing()["own_dates"] == ["marauders"]


@pytest.mark.parametrize("other, clips", [
    (("b", at(25 / 60), 60, burst(5, 7)), 1),                          # saved 25 s later: the same 7 kills
    (("b", at(35 / 60), 60, burst(4, 5)), 1),                          # and its end only
    (("b", at(5), 60, burst(5, 7)), 2),                                # the same pattern, minutes later
    (("b", at(25 / 60), 60, burst(5, 7, 2.2)), 2),                     # about the same time, other kills
])
def test_a_fight_saved_twice_counts_once(lib, other, clips):
    lib(("a", at(0), 60, burst(30, 7)), other)
    assert hand(add(length=[5, 180]))["clips"] == clips


def test_a_fight_saved_twice_named_after_when_it_was_saved(lib):
    """Two replays of 60 s and 30 s, saved at 21:01:00 and 21:01:10."""
    lib(("a", at(1), 60, burst(40, 5)), ("b", at(70 / 60), 30, burst(0.5, 4)), ("c", at(5), 60, burst(20, 5)))
    recipe = R.load_yaml(ROOT / "recipes" / "marauders.yaml")
    (ROOT / "recipes" / "fours.yaml").write_text(json.dumps({**recipe, "kills_min": 4}), encoding="utf-8")
    got = hand(add(recipe="fours", length=[5, 180]))
    assert sorted(i[0] for i in cuts(got["short"])) == ["a", "c"]


# ---------------------------------------------------------------- more shorts from one session
def streaks(*lengths: int):
    """A clip for each, with a streak of so many kills."""
    return [(f"s{i}", at(10 * i), 120, burst(20, n)) for i, n in enumerate(lengths)]


def all_of(auto: dict) -> dict[str, int]:
    """Runs it by hand: the shorts it says there are, with their kills."""
    got = hand(auto)
    return {r["short"]: sum(kills(r["short"])) for r in (got, *got["more"]) if r["short"]}


NIGHT = "Streaks 2026-12-20"
STREAKS = {"name": "Streaks", "recipe": "kill-streaks-10", "by": "clips", "clips": [1, 1]}


@pytest.mark.parametrize("most, made", [(1, [14]), (2, [14, 12]), (20, [14, 12, 11])])
@pytest.mark.parametrize("reuse", [False, True])
def test_a_short_of_every_great_streak(lib, most, made, reuse):
    """The best in the first. They never share a clip, whatever "used before" says."""
    lib(*streaks(11, 14, 9, 12))
    auto = add(**STREAKS, shorts=most, reuse=reuse)
    row = A.preview(auto)[0]
    assert [c["kills"] for line in (row, *row["more"]) for c in line["cuts"]] == made
    names = [NIGHT, f"{NIGHT} 2", f"{NIGHT} 3"]
    assert all_of(auto) == dict(zip(names, made))
    row = A.preview(auto)[0]
    assert [line["short"] for line in (row, *row["more"])] == names[:len(made)]
    again = hand(auto)
    assert not any(r["new"] for r in (again, *again["more"])) and shorts() == names[:len(made)]


def test_another_one_only_when_there_is_enough(lib):
    lib(*FIVE)                                                        # 7, 6, 5 and 5 kills: 23, 20, 13 and 17 s
    assert list(all_of(add(name="Long", length=[30, 45], shorts=5)).values()) == [13, 10]
    for s in shorts():
        remove(s)
    assert list(all_of(add(name="Three", by="clips", clips=[3, 3], shorts=5)).values()) == [18]


def test_the_ones_below_get_what_all_its_shorts_left(lib):
    lib(*FIVE)
    first, rest = add(name="First", by="clips", shorts=2), add(name="Rest", by="clips", clips=[1, 9])
    lib_ = A.Library()
    got = A._run([first, rest], lib_.sessions[-1], lib_, remove, by_hand=False)
    assert [(r["name"], kills(r["short"])) for r in got] == [("First", [7]), ("First", [6]), ("Rest", [5, 5])]
    assert A.state()["last"]["results"] == got and A.state()["build"] == [r["short"] for r in got]
    assert [c["kills"] for c in A.preview(rest)[0]["cuts"]] == [5, 5]


def test_played_on_makes_only_what_is_better(lib):
    auto = add(**STREAKS, shorts=3)
    lib(*streaks(11, 12))
    assert all_of(auto) == {NIGHT: 12, f"{NIGHT} 2": 11}
    lib(*streaks(11, 12, 10))                                         # room for a third
    assert all_of(auto) == {NIGHT: 12, f"{NIGHT} 2": 11, f"{NIGHT} 3": 10}
    stays = {n: (R.short_dir(n) / "auto.json").read_bytes() for n in (NIGHT, f"{NIGHT} 2")}
    lib(*streaks(11, 12, 10, 14))                                     # the least one makes way
    assert all_of(auto) == {f"{NIGHT} 3": 14, NIGHT: 12, f"{NIGHT} 2": 11}
    assert {n: (R.short_dir(n) / "auto.json").read_bytes() for n in stays} == stays
    assert all_of({**auto, **A.save({**auto, "shorts": 1})}) == {f"{NIGHT} 3": 14, NIGHT: 12, f"{NIGHT} 2": 11}       # none goes for nothing


def test_played_on_mixes_the_clips_anew(lib):
    """Two old ones have clips of the new best: neither may stay beside it."""
    auto = add(by="clips", clips=[2, 2], shorts=2)
    lib(*FIVE[:4])
    assert [kills(n) for n in all_of(auto)] == [[6, 7], [5, 5]]
    lib(*FIVE[:4], ("f", at(50), 60, burst(20, 8)))
    names = list(all_of(auto))
    assert [kills(n) for n in names] == [[7, 8], [5, 6]] and shorts() == sorted(names)


def test_one_of_several_you_touched_stays(lib):
    auto = add(**STREAKS, shorts=2)
    lib(*streaks(11, 12))
    all_of(auto)
    R.set_posted(NIGHT)
    lib(*streaks(11, 12, 14))
    assert all_of(auto) == {f"{NIGHT} 3": 14, f"{NIGHT} 2": 11}
    assert kills(NIGHT) == [12]


def test_saved_up_into_more_than_one(lib):
    auto = add(by="clips", clips=[2, 2], few="save", shorts=3)
    lib(*days(1))
    assert all_of(auto) == {}
    lib(*days(1), *[(f"e{i}", f"2026-12-12T21:{i}0:00", 60, burst(20, 5)) for i in range(3)])
    assert len(all_of(auto)) == 2
    lib(*days(1), *[(f"e{i}", f"2026-12-12T21:{i}0:00", 60, burst(20, 5)) for i in range(5)])        # played on: the first day still counts
    names = all_of(auto)
    assert len(names) == 3 and len({i for n in names for i in cuts(n)}) == 6


def test_what_was_made_before_it_went_wrong_is_said(lib, monkeypatch):
    lib(*streaks(11, 12))
    auto, make, n = add(**STREAKS, shorts=2), A._make, []

    def full(*a):
        n.append(1)
        if len(n) > 1:
            raise OSError("disk full")
        return make(*a)
    monkeypatch.setattr(A, "_make", full)
    got = hand(auto)
    assert (got["short"], got["new"], got["more"][0]["short"], got["more"][0]["why"]) == (NIGHT, True, None, "Another one could not be made: disk full")


def test_an_automation_from_before_makes_one(lib):
    lib(*streaks(11, 12))
    auto = add(**STREAKS)
    A._save([{k: v for k, v in auto.items() if k != "shorts"}])
    assert all_of(auto) == {NIGHT: 12}


# ---------------------------------------------------------------- the order they run in
STREAK = [("s", at(0), 180, [*burst(20, 6), *burst(60, 2), *burst(100, 5)]), ("m", at(10), 60, burst(20, 5))]


def two(streaks_first: bool, **settings):
    s = {"name": "Streaks", "recipe": "kill-streaks-10", "by": "clips"}
    m = {"name": "Marauders", "by": "clips", "clips": [1, 9], **settings}
    return [add(**x) for x in ([s, m] if streaks_first else [m, s])]


def run(autos: list[dict]) -> dict[str, dict]:
    lib = A.Library()
    return {r["name"]: r for r in A._run(autos, lib.sessions[-1], lib, remove, by_hand=False)}


def test_what_a_streak_took_the_next_one_doesnt_get(lib):
    lib(*STREAK)
    got = run(two(streaks_first=True))
    assert kills(got["Streaks"]["short"]) == [6, 2, 5]
    assert [i[0] for i in cuts(got["Marauders"]["short"])] == ["m"]


def test_a_streak_is_left_out_when_a_part_was_used(lib):
    lib(*STREAK)
    got = run(two(streaks_first=False))
    assert kills(got["Marauders"]["short"]) == [5, 5, 6]
    assert (got["Streaks"]["short"], got["Streaks"]["why"]) == (None, "The clip that matches is in another short")


def test_reuse(lib):
    lib(*STREAK)
    got = run(two(streaks_first=True, reuse=True))
    assert kills(got["Marauders"]["short"]) == [5, 5, 6]


def test_a_whole_streak_in_a_short_of_yours_counts_too(lib):
    lib(*STREAK)
    R.new_short("mine", "all", hint=False)
    R.save_cutlist("mine", [{"moment_id": "streak_s_002000", "in": 17, "out": 117}])
    got = hand(two(streaks_first=True)[1])
    assert [i[0] for i in cuts(got["short"])] == ["m"]
    remove(got["short"])
    got = hand(add(name="Long", length=[60, 180]))
    assert got["why"] == "0:17 of the 1:00 it needs (2 more are in another short)"


def test_move_changes_the_order(lib):
    a, b, c = (add(name=n)["id"] for n in "abc")
    A.move(c, -1)
    A.move(a, -1)
    assert [x["name"] for x in A.load()] == ["a", "c", "b"]
    A.move(a, 1)
    A.move(b, 1)
    assert [x["name"] for x in A.load()] == ["c", "a", "b"]


# ---------------------------------------------------------------- the examples
@pytest.fixture
def examples(lib):
    A.AUTOMATIONS_JSON.unlink()
    return A.load()


def test_two_examples_switched_off(examples, lib):
    streak, marauders = examples
    pick = ("name", "recipe", "by", "clips", "few", "reuse", "order", "on")
    assert [streak[k] for k in pick] == ["Streak of the night", "kill-streaks-10", "clips", [1, 1], "nothing", False, "best_last", False]
    assert [marauders[k] for k in pick] == ["Marauders", "marauders", "length", [1, 1], "save", False, "best_last", False]
    assert marauders["length"] == [45, 180]
    assert [a["problem"] for a in A.listing()["automations"]] == ["", ""]
    lib(*FIVE)
    assert A.due(A.Library())[1] == [] and not A.AUTOMATIONS_JSON.exists()
    A.save({**marauders, "on": True})                    # from now on, not for what was played before
    assert [(a["name"], a["on"]) for a in A.load()] == [("Streak of the night", False), ("Marauders", True)]
    assert A.due(A.Library())[1] == []
    for a in A.load():
        A.delete(a["id"])
    assert A.load() == []                                # deleted for good


def test_an_example_keeps_no_recipe_from_being_deleted(examples):
    assert A.users("recipe", "marauders") == []
    PR.delete("recipe", "marauders")
    assert [a["name"] for a in A.load()] == ["Streak of the night"]
    A.save({**A.load()[0], "on": True})
    with pytest.raises(PR.Invalid, match="automation Streak of the night"):
        PR.delete("recipe", "kill-streaks-10")


def test_the_streak_example_takes_the_longest_without_its_quiet_time(examples, lib):
    ten, twelve = burst(5, 5) + burst(60, 5), burst(5, 4) + burst(50, 4) + burst(100, 4)
    lib(("a", at(0), 120, ten), ("b", at(10), 150, twelve), ("c", at(20), 60, burst(5, 9)))
    got = hand(examples[0])
    assert (kills(got["short"]), got["clips"], got["seconds"]) == ([4, 4, 4], 1, 3 * 14)     # 3 s before, 9 of kills, 2 after
    assert [i[0] for i in cuts(got["short"])] == ["b"] * 3


def test_making_one_from_the_page_takes_what_it_shows(examples, lib):
    """Saved up before it was ever switched on: the sessions that the row counts."""
    lib(*days(1, 2, 3, 4, 5))
    saving = examples[1]
    rows = {r["day"][-2:]: r for r in A.preview(saving)}
    assert {d: (r["made"], r["from"][8:10]) for d, r in rows.items()} == {
        "11": (False, "11"), "12": (False, "11"), "13": (True, "11"), "14": (False, "14"), "15": (False, "14")}
    assert hand(saving, rows["13"]["first"])["short"] is None                    # that session alone has too little
    got = A.run_by_hand(saving["id"], rows["13"]["first"], remove, rows["13"]["from"])
    assert (got["clips"], got["seconds"]) == (rows["13"]["clips"], rows["13"]["seconds"]) == (3, 51)
    got = A.run_by_hand(saving["id"], None, remove, rows["11"]["from"])         # after that short: not what came before it
    assert (got["short"], got["why"]) == (None, "0:34 of the 0:45 it needs")
    remove("Marauders 2026-12-13")
    A._save([{**saving, "length": [15, 180], "since": "2026-12-01T00:00:00"}])
    got = A.run_by_hand(saving["id"], rows["12"]["first"], remove, rows["12"]["first"])         # an earlier session
    assert [i[:2] for i in cuts(got["short"])] == ["d2"]


# ---------------------------------------------------------------- saving up
def days(*n: int):
    """A session a day, each with one 5-kill moment of 17 s."""
    return [(f"d{i}", f"2026-12-{10 + i}T21:00:00", 60, burst(20, 5)) for i in n]


def test_not_enough_makes_nothing_unless_it_saves_up(lib):
    plain, saving = add(name="Plain", length=[40, 180]), add(name="Saving", length=[40, 180], few="save", reuse=True)
    for n in (1, 2, 3, 4, 5):
        lib(*days(*range(1, n + 1)))
        got = run([plain, saving])
        assert got["Plain"]["short"] is None
        if n == 2:
            assert got["Saving"]["why"] == "0:34 of the 0:40 it needs"
        if n == 3:
            assert sorted(i[:2] for i in cuts(got["Saving"]["short"])) == ["d1", "d2", "d3"]
            assert got["Saving"]["short"] == "Saving 2026-12-13"
            assert len(R.select(R.load_short(got["Saving"]["short"])["recipe"])) == 3
        if n > 3:                     # starts again after the short it made
            assert (got["Saving"]["short"], got["Saving"]["clips"]) == (None, n - 3)


def test_played_on_after_saving_up(lib):
    """The short made of three sessions is made again with what those had, not of the last one alone."""
    auto = add(length=[40, 180], few="save", reuse=True)
    lib(*days(1, 2, 3))
    assert run([auto])["Marauder montage"]["clips"] == 3
    lib(*days(1, 2, 3), ("more", "2026-12-13T22:00:00", 90, burst(20, 9)))
    got = run([auto])["Marauder montage"]
    assert (got["short"], got["new"], kills(got["short"])) == ("Marauder montage 2026-12-13", True, [5, 5, 5, 9])


def test_saving_up_starts_when_its_switched_on(lib):
    auto = add(length=[30, 180], few="save")
    A._save([{**auto, "since": "2026-12-12T12:00:00"}])
    lib(*days(1, 2))
    assert hand(auto)["why"] == "0:17 of the 0:30 it needs"
    lib(*days(1, 2, 3))
    assert hand(auto)["clips"] == 2


def test_preview(lib):
    """The last sessions as if there were no shorts yet, with those above it going first."""
    lib(*days(1, 2, 3, 4), *STREAK)
    streaks, marauders = two(streaks_first=True)
    A.save({**marauders, "by": "length", "length": [30, 180], "few": "save"})
    hand(streaks)
    rows = A.preview({**A.load()[1], "name": ""})
    assert [(r["day"], r["made"], r["clips"], r["short"]) for r in rows] == [
        ("2026-12-20", False, 1, None), ("2026-12-14", True, 2, None), ("2026-12-13", False, 1, None), ("2026-12-12", True, 2, None),
        ("2026-12-11", False, 1, None)]
    assert rows[1]["cuts"] == [{"kills": 5, "moments": 1, "weapons": "M4A1", "seconds": 17.0}] * 2
    first = A.preview(streaks)[0]
    assert (first["made"], first["short"], first["cuts"][0]["moments"]) == (True, "Streaks 2026-12-20", 3)
    new = A.preview({**A.DEFAULTS, "recipe": "marauders"}, 1)[0]        # not saved yet: it would come last
    assert (new["made"], new["why"]) == (False, "0:17 of the 0:30 it needs (2 more are in another short)")
    assert len(R.read_shorts()[0]) == 1


# ---------------------------------------------------------------- all sessions it has made nothing from
def test_all_sessions_from_before_it_was_there(lib):
    lib(*days(1, 2, 3), ("few", "2026-12-14T21:00:00", 60, burst(20, 3)), *FIVE)
    auto = add(by="clips", shorts=2)
    A._save([{**auto, "since": A._now()}])
    hand(auto, "2026-12-12T21:00:00")
    count = A.count_all(auto)
    assert (count["sessions"], count["of"], count["shorts"], count["seconds"]) == (4, 3, 4, 17 + 17 + 23 + 20) and len(shorts()) == 1
    before = (R.short_dir("Marauder montage 2026-12-12") / "auto.json").read_bytes()
    got = A.run_all(auto["id"], queue=True)
    assert got == {"shorts": [f"Marauder montage 2026-12-{d}" for d in ("11", "13", "20", "20 2")], "why": ""}
    assert A.state()["build"] == got["shorts"] and A.state()["last"] is None
    assert (R.short_dir("Marauder montage 2026-12-12") / "auto.json").read_bytes() == before
    remove("Marauder montage 2026-12-11")                             # you didn't want that one: it stays away
    assert A.run_all(auto["id"], queue=True)["shorts"] == [] and A.count_all(auto)["sessions"] == 1
    A.save({**auto, "recipe": "multi-kills"})                         # one that gave nothing can, with another recipe
    assert A.run_all(auto["id"], queue=True)["shorts"] == ["Marauder montage 2026-12-14"]
    assert A.count_all(A.load()[0])["sessions"] == 0


def test_a_new_one_counts_before_its_saved(lib):
    lib(*days(1, 2))
    got = A.count_all({**A.DEFAULTS, "recipe": "marauders", "by": "clips", "name": ""})
    assert (got["shorts"], got["above"], A.load()) == (2, [], [])
    with pytest.raises(PR.Invalid, match="gone"):
        A.run_all("", queue=True)


def test_all_sessions_leave_what_others_took(lib):
    lib(*STREAK, *days(1))
    streak, marauders = two(streaks_first=True)
    assert (A.count_all(marauders)["above"], A.count_all(streak)["above"]) == (["Streaks"], [])
    A.run_all(streak["id"], queue=True)
    assert A.count_all(marauders)["above"] == []
    got = A.run_all(marauders["id"], queue=True)["shorts"]
    assert [[i[:2] for i in cuts(n)] for n in got] == [["d1"], ["m_"]]


def test_all_sessions_saved_up(lib):
    """Two and two, and the one that is left waits for the next session."""
    auto = add(by="clips", clips=[2, 2], few="save")
    A._save([{**auto, "since": "2026-12-15T12:00:00"}])
    lib(*days(1, 2, 3, 4, 5))
    got = A.run_all(auto["id"], queue=False)["shorts"]
    assert [[i[:2] for i in cuts(n)] for n in got] == [["d2", "d1"], ["d4", "d3"]]
    assert A.state()["build"] == [] and A.count_all(auto)["sessions"] == 1
    lib(*days(1, 2, 3, 4, 5, 6))
    got = run([A.load()[0]])["Marauder montage"]
    assert sorted(i[:2] for i in cuts(got["short"])) == ["d5", "d6"]
    assert A.count_all(auto)["sessions"] == 0                         # the one it had saved up counts as used


def test_all_sessions_as_far_as_it_goes(lib, monkeypatch):
    lib(*days(1, 2, 3))
    auto, make = add(by="clips"), A._make
    monkeypatch.setattr(A, "_make", lambda a, got, pool, lib: make(a, got, pool, lib) if len(shorts()) < 2 else (_ for _ in ()).throw(OSError("disk full")))
    got = A.run_all(auto["id"], queue=True)
    assert (len(got["shorts"]), got["why"], A.state()["build"]) == (2, "disk full", got["shorts"])
    monkeypatch.undo()
    assert A.run_all(auto["id"], queue=True)["shorts"] == ["Marauder montage 2026-12-13"]


# ---------------------------------------------------------------- the list
@pytest.mark.parametrize("wrong, says", [
    ({"name": " "}, "name first"), ({"name": "a/b"}, "letters, digits"), ({"name": "x" * 61}, "at most 60"), ({"recipe": "gone"}, "no recipe"),
    ({"recipe": ""}, "Pick a recipe"), ({"style": "gone"}, "no style"), ({"length": [60, 30]}, "At least and at most"),
    ({"length": [30, 200]}, "from 5 to 180"), ({"clips": [0, 3]}, "from 1 to 20"), ({"clips": "x"}, "whole numbers"), ({"order": "z"}, "Unknown order"),
    ({"shorts": 0}, "from 1 to 20"), ({"shorts": 21}, "from 1 to 20"), ({"shorts": "x"}, "whole number"),
    ({"name": "marauder MONTAGE"}, "already an automation")])
def test_what_cant_be_saved(lib, wrong, says):
    add()
    with pytest.raises(PR.Invalid, match=says):
        A.save({**A.DEFAULTS, **MARAUDERS, "name": "Other", **wrong})
    assert len(A.load()) == 1


def test_renaming_leaves_the_shorts_it_made(lib):
    lib(*FIVE)
    auto = add()
    made = hand(auto)["short"]
    A.save({**auto, "name": "Best of the night"})
    assert [(a["id"], a["name"], a["since"]) for a in A.load()] == [(auto["id"], "Best of the night", auto["since"])]
    assert R.short_dir(made).is_dir()
    assert hand(auto) == {**hand(auto), "short": made, "new": False}           # still knows it
    lib(*FIVE, ("z", "2026-12-21T21:00:00", 90, burst(20, 9, 4)))
    assert hand(auto)["short"] == "Best of the night 2026-12-21"


def test_switching_on_starts_from_then(lib):
    auto = add(on=False)
    assert A.save({**auto, "reuse": True})["since"] == auto["since"]
    assert A.save({**auto, "on": True})["since"] > auto["since"]


def test_a_recipe_or_style_in_use(lib):
    auto = add(name="Mine", style="vertical-2k")
    with pytest.raises(PR.Invalid, match="used by the automation Mine"):
        PR.delete("recipe", "marauders")
    with pytest.raises(PR.Invalid, match="automation Mine"):
        PR.delete("style", "vertical-2k")
    A.delete(auto["id"])
    PR.delete("recipe", "marauders")
    PR.delete("style", "vertical-2k")


def test_a_recipe_that_is_gone(lib):
    lib(*FIVE)
    auto = add()
    (ROOT / "recipes" / "marauders.yaml").unlink()
    assert "No recipe 'marauders'" in A.listing()["automations"][0]["problem"]
    assert "No recipe 'marauders'" in hand(auto)["why"]


def test_a_damaged_list_is_said_and_left_alone(lib):
    (ROOT / "automations.json").write_text("[{", encoding="utf-8")
    assert "automations.json can't be read" in A.listing()["problem"]
    with pytest.raises(SystemExit, match="can't be read"):
        A.save({**A.DEFAULTS, **MARAUDERS})
    assert (ROOT / "automations.json").read_text(encoding="utf-8") == "[{"


def test_kept_by_backups_and_updates(lib):
    assert "automations.json" in U.PROTECTED
    lib(*FIVE)
    auto = add()
    made = hand(auto)["short"]
    name = BK.make("a test")
    A.delete(auto["id"])
    remove(made)
    BK.restore(name)
    assert A.load() == [auto]
    assert A.untouched(made)


# ---------------------------------------------------------------- playing on, and the shorts it made
def test_played_on_replaces_what_you_havent_touched(lib):
    auto = add(by="clips")
    lib(*FIVE[:1])
    first = run([auto])["Marauder montage"]
    lib(*FIVE)
    got = run([auto])["Marauder montage"]
    assert (got["short"], got["new"], kills(got["short"])) == (first["short"], True, [7])
    assert [p.name for p in R.SHORTS.iterdir() if (p / "recipe.yaml").exists()] == [first["short"]]
    lib(*FIVE, ("f", at(50), 60, burst(20, 5)))                     # nothing better since
    got = run([auto])["Marauder montage"]
    assert (got["short"], got["new"]) == (first["short"], False)


@pytest.mark.parametrize("touch", [
    lambda n: R.save_cutlist(n, []), lambda n: R.set_posted(n), lambda n: (R.short_dir(n) / "style.yaml").write_text("{}\n"),
    lambda n: (R.short_dir(n) / f"{n}.xml").write_text("exported"),
    lambda n: R.thumbnail_file(n).write_bytes(b"saved"), lambda n: R.rename(n, "Mine now")])
def test_one_you_touched_stays(lib, touch):
    auto = add(by="clips", reuse=True)
    lib(*FIVE[:1])
    first = run([auto])["Marauder montage"]["short"]
    assert A.untouched(first)
    touch(first)
    stays = {p: p.read_bytes() for d in R.SHORTS.iterdir() for p in d.iterdir()}
    lib(*FIVE)
    got = run([auto])["Marauder montage"]
    assert got["new"] and kills(got["short"]) == [7]
    assert {p: p.read_bytes() for p in stays} == stays


def test_one_with_a_sequel_stays(lib):
    auto, two = add(by="clips", reuse=True), ("a", at(0), 60, burst(5, 5) + burst(40, 6))
    lib(two)
    first = run([auto])["Marauder montage"]["short"]
    assert kills(first) == [6]
    sequel, left = R.sequel(first)
    assert left == 1
    lib(two, ("b", at(10), 60, burst(20, 7)))
    got = run([auto])["Marauder montage"]
    assert kills(got["short"]) == [7] and got["short"] != first
    assert kills(first) == [6] and R.sequels() == {first: [sequel]}


def test_by_hand_twice_makes_one(lib):
    lib(*FIVE)
    auto = add(by="clips", reuse=True)
    first = hand(auto)
    assert hand(auto) == {**first, "new": False}
    R.set_posted(first["short"])
    assert hand(auto)["short"] == "Marauder montage 2026-12-20 2"        # the next best: never the same clip again
    assert kills("Marauder montage 2026-12-20 2") == [6]


def test_half_a_short_doesnt_stay(lib, monkeypatch):
    lib(*FIVE)
    auto = add()
    monkeypatch.setattr(R, "save_cutlist", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    assert run([auto])["Marauder montage"]["why"] == "It could not be made: disk full"
    assert not list(R.SHORTS.iterdir())
    assert A.due(A.Library())[1] == []


# ---------------------------------------------------------------- by themselves
class Refused(Exception):
    pass


@pytest.fixture
def runner(lib, monkeypatch):
    """A Runner whose builds are .jobs that end when told to (.finish), and .told: its notifications."""
    watch = SimpleNamespace(game="", closed=None, on=True, owed=False, something_new=lambda cfg: False)
    watch.clear = lambda now: not watch.game and (watch.closed is None or now - watch.closed >= 60)
    jobs, told, order = {}, [], []

    def build(name):
        jobs[name] = SimpleNamespace(state="running", name=name)
        order.append(name)
        return jobs[name]

    def stop(name):
        jobs.pop(name).state = "stopped"
    r = A.Runner(watch, busy=lambda: r.analyzing, ready=lambda: True, build=build, job=jobs.get, stop=stop, remove=remove,
                 tell=lambda *a: told.append(a), refused=Refused)
    r.auto, r.analyzing, r.told, r.order = True, False, told, order

    def finish(name, state="done"):
        jobs[name].state = state
    r.finish = finish
    r.now = 1000.0

    def tick(seconds=20):
        r.now += seconds
        r.tick(r.now)
    r.go = tick
    return r


def ago(minutes: float) -> str:
    return (datetime.now() - timedelta(minutes=minutes)).replace(microsecond=0).isoformat()


def shorts() -> list[str]:
    return sorted(d.name for d in R.SHORTS.iterdir() if (d / "recipe.yaml").is_file()) if R.SHORTS.exists() else []


def test_runs_once_when_the_session_is_over(runner, lib):
    add(by="clips")
    lib(("a", ago(60), 60, burst(20, 5)), ("b", ago(10), 60, burst(20, 7)))
    runner.go()
    assert shorts() == [] and 600 < runner.view()["at"] - time.time() < 720        # 20 minutes after the last recording
    lib(("a", ago(80), 60, burst(20, 5)), ("b", ago(30), 60, burst(20, 7)))
    runner.go()
    name = shorts()[0]
    assert kills(name) == [7] and runner.view()["at"] is None
    runner.go()
    assert runner.order == [name]
    runner.finish(name)
    for _ in range(3):
        runner.go()
    assert (shorts(), runner.order, runner.told) == ([name], [name], [("1 short is ready", name)])
    last = runner.view()["last"]
    assert [(r["name"], r["short"]) for r in last["results"]] == [("Marauder montage", name)]


def test_all_its_shorts_are_built(runner, lib):
    add(by="clips", shorts=3)
    lib(("a", ago(60), 60, burst(20, 5)), ("b", ago(40), 60, burst(20, 7)))
    runner.go()
    runner.go()
    names = shorts()
    assert runner.order == names and len(names) == 2
    for n in names:
        runner.finish(n)
    runner.go()
    assert runner.told == [("2 shorts are ready", ", ".join(names))]


def test_waits_for_the_game_and_the_analysis(runner, lib):
    add(by="clips")
    lib(("a", ago(300), 60, burst(20, 5)))
    runner.watch.game = "Battlefield 6"
    runner.go()
    runner.watch.game, runner.watch.closed = "", runner.now
    runner.go(19 * 60)                         # it may be started again
    assert shorts() == [] and runner.view()["at"]
    runner.analyzing = True
    runner.go(2 * 60)
    runner.analyzing, runner.watch.something_new = False, lambda cfg: True
    runner.go()
    assert shorts() == []
    runner.watch.something_new = lambda cfg: False
    runner.go()
    assert len(shorts()) == 1


def test_only_what_was_played_after_it_was_switched_on(runner, lib):
    lib(("a", ago(60), 60, burst(20, 5)))
    A.save({**A.DEFAULTS, **MARAUDERS, "by": "clips"})
    off = add(name="Off", by="clips", on=False)
    A._save([{**a, "since": ago(30) if a["id"] != off["id"] else a["since"]} for a in A.load()])
    runner.go()
    assert shorts() == [] and runner.view()["on"] == 1


def test_a_build_makes_way_for_the_game(runner, lib):
    add(by="clips")
    lib(("a", ago(60), 60, burst(20, 5)))
    runner.go()
    runner.go()
    name = shorts()[0]
    runner.watch.game = "Battlefield 6"
    runner.go()
    assert runner.job(name) is None
    runner.watch.game, runner.watch.closed = "", runner.now
    runner.go(30)
    assert runner.order == [name]
    runner.go(40)
    assert runner.order == [name, name]
    runner.finish(name, "failed")
    runner.go()
    runner.go()
    assert (len(runner.order), runner.told) == (2, [("1 short could not be built", name)])


def test_the_builds_of_all_sessions_wait_for_the_game(runner, lib):
    auto = add(by="clips")
    lib(*days(1, 2), ("a", ago(60), 60, burst(20, 5)))
    runner.watch.game = "Battlefield 6"
    names = A.run_all(auto["id"], queue=True)["shorts"]
    runner.go()
    assert runner.order == [] and len(names) == 3
    runner.watch.game = ""
    runner.go()
    runner.go()
    assert runner.order == names == A.state()["build"] and len(shorts()) == 3        # nor is the last session run again


def test_a_build_goes_on_at_the_next_start(runner, lib):
    add(by="clips")
    lib(("a", ago(60), 60, burst(20, 5)))
    runner.go()
    assert A.state()["build"] == runner.order == shorts()
    runner.jobs.clear()                                        # started again
    runner.job = lambda name: None
    runner.go()
    assert runner.order == shorts() * 2


def test_a_build_you_cancelled_stays_cancelled(runner, lib):
    add(by="clips")
    lib(("a", ago(60), 60, burst(20, 5)))
    runner.go()
    runner.go()
    runner.stop(shorts()[0])
    runner.go()
    runner.go()
    assert (len(runner.order), A.state()["build"], runner.told) == (1, [], [])


def test_one_that_took_anothers_place_is_built(runner, lib):
    """The build of the short it replaced had ended: that one's end was taken for its own."""
    add(by="clips")
    lib(("a", ago(100), 60, burst(20, 5)))
    runner.go()
    runner.go()
    runner.finish(shorts()[0])
    lib(("a", ago(100), 60, burst(20, 5)), ("b", ago(50), 60, burst(20, 7)))
    runner.next_look = 0
    runner.look(runner.now)
    runner.go()
    assert runner.order == shorts() * 2


def test_weapon_recipes_wait_for_names(runner, lib):
    recipe = R.load_yaml(ROOT / "recipes" / "marauders.yaml")
    (ROOT / "recipes" / "kord.yaml").write_text(json.dumps({**recipe, "weapons": ["KORD 6P67"]}), encoding="utf-8")
    add(name="Kord", recipe="kord", by="clips")
    add(name="Any", by="clips")
    a = ago(100)
    b = ("b", ago(50), 60, burst(20, 5))
    lib(("a", a, 60, burst(20, 6, weapon="")), b)
    runner.go()
    assert [s.split(" ")[0] for s in shorts()] == ["Any"]
    assert [(w["name"], w["kills"]) for w in runner.view()["waiting"]] == [("Kord", 6)]
    for s in shorts():
        remove(s)
    lib(("a", a, 60, burst(20, 6, weapon="KORD 6P67")), b)
    runner.go()
    assert [s.split(" ")[0] for s in shorts()] == ["Kord"]
    assert {r["name"] for r in runner.view()["last"]["results"]} == {"Any", "Kord"} and runner.view()["waiting"] == []


def test_nothing_is_read_while_nothing_changed(runner, lib, monkeypatch):
    add(by="clips")
    lib(("a", ago(60), 60, burst(20, 3)))
    runner.go()
    runner.go()
    monkeypatch.setattr(A, "Library", lambda: pytest.fail("read again"))
    runner.go()
    monkeypatch.undo()
    lib(("a", ago(60), 60, burst(20, 3)), ("b", ago(40), 60, burst(20, 5)))
    os.utime(KILLS_CSV)
    runner.go()
    assert len(shorts()) == 1
    assert read_json(A.STATE_JSON)["done"]
