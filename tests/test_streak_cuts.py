"""The review page's actions: accepting a whole kill streak (each of its moments, or one cut),
skipping and undoing a skip."""
import json
import shutil

import pytest

from bf6 import moments as MO
from bf6 import review as RV
from bf6 import shorts as R
from bf6.util import CLIPS_JSON, MOMENTS_CSV, write_csv

CFG = {"moment_gap": 8, "pad_before": 3, "pad_after": 2, "preview_margin": 10}
# One clip, two lives: a triple (10-15 s) and a single (40 s) in the first; a single (90 s)
# after spawning at 60 s.
CLIPS = {"c1": {"name": "a.mp4", "duration": 120, "recorded_at": "2026-12-15T21:00:00",
                "stages": {"detect": {"done": "x", "spawns": [60.0]}}}}
KILLS = [(10, "M4A1"), (12.5, "M4A1"), (15, "M67"), (40, "SCW-10"), (90, "M4A1")]
STREAK = "c1_001000"


@pytest.fixture
def library():
    rows = [{"clip": "c1", "timestamp": f"{t:.2f}", "weapon": w, "confidence": "0.90",
             "recorded_at": "2026-12-15T21:00:00"} for t, w in KILLS]
    write_csv(MOMENTS_CSV, MO.build(CFG, rows, CLIPS), MO.FIELDS)
    CLIPS_JSON.write_text(json.dumps(CLIPS), encoding="utf-8")
    yield
    MOMENTS_CSV.unlink()
    CLIPS_JSON.unlink()


def short(name, recipe="kills_min: 1\n"):
    d = R.short_dir(name)
    d.mkdir(parents=True)
    (d / "recipe.yaml").write_text(recipe, encoding="utf-8")
    return name


@pytest.fixture(autouse=True)
def no_shorts():
    yield
    shutil.rmtree(R.SHORTS, ignore_errors=True)


def cuts(name):
    return [(r["moment_id"], r["in"], r["out"], r["transition"]) for r in R.load_short(name)["cutlist"]]


def test_a_streak_of_several_moments_is_also_one_moment(library):
    by_id = MO.with_streaks()
    whole = by_id["streak_" + STREAK]
    assert (whole["label"], whole["kills"], whole["kill_times"], whole["weapons"], whole["moments"]) == (
        "4-kill streak", "4", "10.00;12.50;15.00;40.00", "M4A1; M67; SCW-10", ["c1_001000", "c1_004000"])
    assert (whole["start"], whole["end"], whole["preview_start"], whole["preview_end"]) == (
        "7.00", "42.00", "0.00", "52.00")
    assert "streak_c1_009000" not in by_id          # a life of one moment is just that moment


def test_accept_streak_adds_each_moment_in_order(library):
    n = short("each")
    RV.post(n, "accept_streak", {"streak_id": STREAK})
    assert cuts(n) == [("c1_001000", "7.00", "17.00", ""), ("c1_004000", "37.00", "42.00", "")]
    st = RV.state(n)
    assert [c["id"] for c in st["candidates"]] == ["c1_009000"]


def test_accept_streak_takes_all_its_moments_also_those_the_recipe_leaves_out(library):
    n = short("triples", "kills_min: 3\n")
    RV.post(n, "accept_streak", {"streak_id": STREAK})
    assert [c[0] for c in cuts(n)] == ["c1_001000", "c1_004000"]   # the single too


def test_accept_streak_leaves_out_moments_skipped_or_already_accepted(library):
    n = short("partly")
    RV.post(n, "accept", {"id": "c1_004000"})
    RV.post(n, "accept_streak", {"streak_id": STREAK})
    assert [c[0] for c in cuts(n)] == ["c1_004000", "c1_001000"]
    m = short("skipped")
    RV.post(m, "skip", {"id": "c1_004000"})
    RV.post(m, "accept_streak", {"streak_id": STREAK})
    assert [c[0] for c in cuts(m)] == ["c1_001000"]


def test_padded_moments_that_overlap_are_joined_without_repeating(library):
    # 12 s before and 15 s after: the triple runs to 30 s, the single would start at 28 s.
    n = short("padded", "kills_min: 1\npadding: {before: 12, after: 15}\n")
    RV.post(n, "accept_streak", {"streak_id": STREAK})
    assert cuts(n) == [("c1_001000", "0.00", "30.00", ""), ("c1_004000", "30.00", "55.00", "cut")]


def test_accepting_one_moment_also_joins_an_overlap(library):
    n = short("one-by-one", "kills_min: 1\npadding: {before: 12, after: 15}\n")
    RV.post(n, "accept", {"id": "c1_001000"})
    RV.post(n, "accept", {"id": "c1_004000"})
    assert cuts(n)[1] == ("c1_004000", "30.00", "55.00", "cut")


def test_accepting_after_a_split_leaves_its_parts_alone(library):
    n = short("split", "kills_min: 1\npadding: {before: 12, after: 15}\n")
    parts = [("c1_001000", "0.00", "11.00", ""), ("c1_001000", "12.00", "30.00", "cut")]
    R.save_cutlist(n, [{"moment_id": m, "in": a, "out": b, "transition": t} for m, a, b, t in parts])
    assert [c["id"] for c in RV.state(n)["candidates"]] == ["c1_004000", "c1_009000"]
    RV.post(n, "accept", {"id": "c1_001000"})                              # already there
    RV.post(n, "accept", {"id": "c1_004000"})                              # would start inside the last part
    assert cuts(n) == [*parts, ("c1_004000", "30.00", "55.00", "cut")]


def test_accept_streak_as_one_cut_replaces_its_moments(library):
    n = short("whole")
    RV.post(n, "accept", {"id": "c1_009000"})
    RV.post(n, "accept", {"id": "c1_004000"})
    RV.post(n, "accept_streak", {"streak_id": STREAK, "as_one": True})
    assert cuts(n) == [("c1_009000", "87.00", "92.00", ""), ("streak_c1_001000", "7.00", "42.00", "")]
    st = RV.state(n)
    assert st["candidates"] == []                   # the triple is in the streak's cut
    whole = st["cutlist"][1]
    assert (whole["label"], whole["kills"], whole["kill_times"]) == ("4-kill streak", 4, [10.0, 12.5, 15.0, 40.0])


def test_cards_offer_the_whole_streak_only_when_there_is_more_to_it(library):
    st = RV.state(short("cards"))
    assert {c["id"]: c["whole_streak"] for c in st["candidates"]} == {
        "c1_001000": True, "c1_004000": True, "c1_009000": False}


def test_unskip_brings_back_one_skipped_moment(library):
    n = short("unskip")
    RV.post(n, "skip", {"id": "c1_001000"})
    RV.post(n, "skip", {"id": "c1_004000"})
    assert RV.post(n, "unskip", {"id": "c1_001000"}) == {"ok": True}
    assert R.load_short(n)["skipped"] == ["c1_004000"]
    assert [c["id"] for c in RV.state(n)["candidates"]] == ["c1_001000", "c1_009000"]
    RV.post(n, "unskip", {"id": "c1_001000"})        # not skipped (any more): nothing changes
    assert R.load_short(n)["skipped"] == ["c1_004000"]


@pytest.mark.parametrize("recorded, picked", [
    ("{from: 2026-12-01T18:00, to: 2026-12-16}", 3),                       # as in the README
    ("{from: 2026-12-16}", 0),
    ("{from: 2026-12-15 20:00:00, to: 2026-12-15 22:00:00}", 3),
])
def test_a_recipe_with_plain_dates_shows_on_the_pages(library, recorded, picked):
    """YAML makes dates of these, which the pages' JSON can't hold: neither page loaded."""
    n = short("dates", f"recorded: {recorded}\nkills_min: 1\n")
    st = json.loads(json.dumps(RV.state(n)))
    assert len(st["candidates"]) == picked
    want = dict(p.split(": ", 1) for p in recorded.strip("{}").split(", "))
    assert st["recipe"]["recorded"] == want                                # as written
    assert json.loads(json.dumps(R.list_shorts()))[0]["recipe"]["recorded"] == want


# ---------------------------------------------------------------- used in other shorts
def test_candidates_say_which_other_shorts_use_them(library):
    a, b, c = short("friday"), short("saturday"), short("new")
    RV.post(a, "accept", {"id": "c1_009000"})
    RV.post(b, "accept", {"id": "c1_009000"})
    RV.post(b, "accept_streak", {"streak_id": STREAK, "as_one": True})     # holds both its moments
    used = lambda n: {m["id"]: m["used_in"] for m in RV.state(n)["candidates"]}  # noqa: E731
    assert used(c) == {"c1_001000": ["saturday"], "c1_004000": ["saturday"], "c1_009000": ["friday", "saturday"]}
    assert used(a) == {"c1_001000": ["saturday"], "c1_004000": ["saturday"]}
    RV.post(a, "skip", {"id": "c1_001000"})                                # skipped there isn't used
    R.trash(R.short_dir(b))                                                # a deleted short doesn't count
    assert used(c) == {"c1_001000": [], "c1_004000": [], "c1_009000": ["friday"]}


# ---------------------------------------------------------------- sequels
def test_a_sequel_offers_what_the_short_left_over(library):
    a = short("top 10", "# mine\nkills_min: 1\nstyle: vertical-2k\n")
    RV.post(a, "accept", {"id": "c1_001000"})
    RV.post(a, "skip", {"id": "c1_009000"})
    (R.short_dir(a) / "style.yaml").write_text("fps: 30\n", encoding="utf-8")       # its own changes
    assert R.sequel(a) == ("top 10 2", 1)
    assert not (R.short_dir("top 10 2") / "style.yaml").exists()     # the base style, plain
    s = R.load_short("top 10 2")
    assert (s["cutlist"], s["skipped"], s["used"]) == ([], ["c1_009000"], ["c1_001000"])
    assert (s["dir"] / "recipe.yaml").read_text() == (R.short_dir(a) / "recipe.yaml").read_text()
    state = RV.state("top 10 2")
    assert [c["id"] for c in state["candidates"]] == ["c1_004000"] and state["used"] == 1
    assert not state["candidates"][0]["whole_streak"]       # one cut would show the triple again
    assert {x["name"]: x["candidates"] for x in R.list_shorts()} == {"top 10": 1, "top 10 2": 1}

    # Restoring what was skipped brings back only that; accepting a streak adds nothing used.
    RV.post("top 10 2", "unskip_all", {})
    assert [c["id"] for c in RV.state("top 10 2")["candidates"]] == ["c1_004000", "c1_009000"]
    RV.post("top 10 2", "accept_streak", {"streak_id": STREAK})
    assert [c[0] for c in cuts("top 10 2")] == ["c1_004000"]

    # The next one leaves out what both used, and counts on.
    assert R.sequel("top 10 2") == ("top 10 3", 1)
    assert R.load_short("top 10 3")["used"] == ["c1_001000", "c1_004000"]
    assert R.sequel(a)[0] == "top 10 4"          # never over an existing short


def test_a_sequel_leaves_out_the_moments_of_a_streak_used_as_one_cut(library, monkeypatch):
    monkeypatch.setattr(RV.P, "ensure", lambda *a: None)
    a = short("a")
    RV.post(a, "accept_streak", {"streak_id": STREAK, "as_one": True})
    assert R.list_shorts()[0]["candidates"] == 1
    assert R.sequel(a) == ("a 2", 1)
    assert R.load_short("a 2")["used"] == ["c1_001000", "c1_004000"]


def test_no_sequel_when_nothing_is_left(library):
    a = short("a")
    for m in RV.state(a)["candidates"]:
        RV.post(a, "accept", {"id": m["id"]})
    with pytest.raises(SystemExit, match="No moments left"):
        R.sequel(a)
    assert not R.short_dir("a 2").exists()


def test_a_short_knows_its_sequels_also_renamed(library):
    a = short("a")
    RV.post(a, "accept", {"id": "c1_001000"})
    assert R.sequels() == {}
    assert [R.sequel(n)[0] for n in ("a", "a", "a 2")] == ["a 2", "a 3", "a 4"]
    assert R.sequels() == {"a": ["a 2", "a 3"], "a 2": ["a 4"]}
    R.rename("a", "b.1")
    R.rename("a 2", "c")
    assert R.sequels() == {"b.1": ["c", "a 3"], "c": ["a 4"]}
    assert R.load_short("a 4")["used"] == ["c1_001000"]                      # only its first line changed
    R.trash(R.short_dir("a 4"))
    assert R.sequels() == {"b.1": ["c", "a 3"]}


def test_a_sequels_name_fits(library):
    assert R.check_name(R.sequel_name("x" * 80, False)) == "x" * 78 + " 2"
