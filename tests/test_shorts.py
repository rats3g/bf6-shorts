from datetime import date

import pytest

from bf6 import shorts as R
from bf6.util import write_csv
from conftest import delete

M = {"recorded_at": "2026-12-15T21:00:00", "kills": "3", "min_confidence": "0.80", "weapons": "M4A1; M67",
     "kill_times": "10.00;12.00;15.00", "clip": "c1", "start": "7.00"}


@pytest.mark.parametrize("recipe, ok", [
    ({}, True),
    ({"kills_min": 3}, True),
    ({"kills_min": 4}, False),
    ({"confidence_min": 0.9}, False),
    ({"weapons": ["m67"]}, True),
    ({"weapons": "SCW-10"}, False),
    ({"recorded": {"from": "2026-12-15", "to": "2026-12-16"}}, True),
    ({"recorded": {"from": "2026-12-16"}}, False),
    ({"recorded": {"to": "2026-12-15"}}, True),            # a day: all of it, as in New short
    ({"recorded": {"from": "2026/12/15", "to": "2026/12/15"}}, True),
    ({"recorded": {"to": "2026-12-14"}}, False),
    ({"recorded": {"to": "2026-12-15T00:00"}}, False),
])
def test_matches(recipe, ok):
    assert R.matches(recipe, M) is ok


@pytest.mark.parametrize("given, out", [
    (None, None),
    ("any", "any"),
    (["P90", "any"], "any"),
    ("P90", ["P90"]),
    ([" P90 ", "M4A1", "p90", ""], ["P90", "M4A1"]),
])
def test_weapons_override(given, out):
    assert R.weapons_arg(given) == out


@pytest.mark.parametrize("given", [[], ["", " "]])
def test_weapons_override_needs_a_weapon(given):
    with pytest.raises(SystemExit, match="Pick at least one weapon"):
        R.weapons_arg(given)


def test_default_in_out_pads_and_clamps_to_the_clip():
    assert R.default_in_out({"padding": {"before": 3, "after": 2}}, M, {"c1": {"duration": 100}}) == (7.0, 17.0)
    assert R.default_in_out({"padding": {"before": 20, "after": 2}}, M, {"c1": {"duration": 16}}) == (0.0, 16.0)


def test_a_padding_left_empty_is_the_usual_one():
    """`padding: {before: , after: 1}`: accepting a moment failed."""
    recipe = R.check_recipe(R.parse_yaml("padding: {before: , after: 1}"))
    assert R.default_in_out(recipe, M, {}, {}) == (7.0, 16.0)
    assert R.default_in_out({"padding": {"before": 0, "after": None}}, M, {}, {}) == (10.0, 17.0)


@pytest.mark.parametrize("deaths, out", [
    ([], 17.0),
    ([16.5], 16.3),                       # just before it
    ([15.1], 15.5),                       # right after the last kill: that is still shown
    ([15.0, 9.0, 11.0], 17.0),            # with or before the last kill: nothing to cut off after it
    ([16.8, 16.0], 15.8),                 # the first after it
    ([17.1], 16.9),                       # so close after the end that it could show
    ([30.0], 17.0),
])
def test_a_cut_can_end_before_i_die(deaths, out):
    clips, deaths = {"c1": {"duration": 100}}, {"c1": deaths, "c2": [15.8]}
    recipe = {"padding": {"before": 3, "after": 2}}
    assert R.default_in_out({**recipe, "end_before_death": True}, M, clips, deaths) == (7.0, out)
    for off in ({}, {"end_before_death": False}, {"end_before_death": None}):         # off unless asked for
        assert R.default_in_out({**recipe, **off}, M, clips, deaths) == (7.0, 17.0)


def test_ending_before_i_die_never_makes_a_cut_longer():
    recipe = {"padding": {"before": 3, "after": 0.2}, "end_before_death": True}
    assert R.default_in_out(recipe, M, {}, {"c1": [15.1]}) == (7.0, 15.2)
    recipe["padding"]["after"] = 2
    assert R.default_in_out(recipe, M, {"c1": {"duration": 15.3}}, {"c1": [15.1]}) == (7.0, 15.3)


def test_the_deaths_come_from_deaths_csv():
    from bf6 import deaths as DT
    from bf6.util import DEATHS_CSV
    try:
        DT.save([{"clip": "c1", "timestamp": "16.00"}, {"clip": "c1", "timestamp": "40.00"}, {"clip": "c2", "timestamp": "15.50"}])
        assert R.default_in_out({"end_before_death": True}, M, {}) == (7.0, 15.8)
    finally:
        delete(DEATHS_CSV)


def test_end_before_death_written_as_text_is_refused():
    assert R.check_recipe({"end_before_death": True}) and R.check_recipe({"end_before_death": None})
    with pytest.raises(ValueError, match="end_before_death must be true or false, not 'false'"):
        R.check_recipe({"end_before_death": "false"})


def moment(id, recorded_at, start, kills, conf, weapons):
    return {**M, "id": id, "recorded_at": recorded_at, "start": start, "kills": kills, "min_confidence": conf,
            "weapons": weapons}


SORTABLE = [moment("early", "2026-12-15T21:00:00", "40.00", "2", "0.95", "SCW-10"),
            moment("first", "2026-12-15T21:00:00", "7.00", "3", "0.60", "M4A1; M67"),
            moment("late", "2026-12-15T22:00:00", "5.00", "4", "0.80", "B36A4")]


@pytest.mark.parametrize("order, ids", [
    ("chronological", ["first", "early", "late"]),
    ("newest", ["late", "early", "first"]),
    ("kills_desc", ["late", "first", "early"]),
    ("kills_asc", ["early", "first", "late"]),
    ("confidence", ["first", "late", "early"]),
    ("weapon", ["late", "first", "early"]),
])
def test_select_sorts_by_every_order(order, ids):
    assert list(R.ORDERS) == ["chronological", "newest", "kills_desc", "kills_asc", "confidence", "weapon",
                             "streak_desc"]
    assert [m["id"] for m in R.select({}, SORTABLE, order)] == ids
    assert [m["id"] for m in R.select({"order": order}, SORTABLE)] == ids   # the same, as a recipe's default


def test_select_falls_back_to_the_recipe_then_chronological():
    assert [m["id"] for m in R.select({"order": "kills_desc"}, SORTABLE, "nonsense")] == ["late", "first", "early"]
    assert [m["id"] for m in R.select({"order": "nonsense"}, SORTABLE)] == ["first", "early", "late"]
    assert R.order_of({}) == "chronological"


def make_short(name):
    d = R.short_dir(name)
    d.mkdir(parents=True)
    (d / "recipe.yaml").write_text("kills_min: 1\n", encoding="utf-8")
    return d


def test_cutlist_round_trip_keeps_audio_and_order():
    make_short("round-trip")
    R.save_cutlist("round-trip", [
        {"moment_id": "b_1", "in": 1, "out": 9.555, "transition": "fade:0.50", "audio": "Battlefield+Mic"},
        {"moment_id": "a_1", "in": 2, "out": 8, "transition": "", "audio": ""},
    ])
    cut = R.load_short("round-trip")["cutlist"]
    assert [(r["order"], r["moment_id"], r["out"], r["transition"], r["audio"]) for r in cut] == [
        ("1", "b_1", "9.55", "fade:0.50", "Battlefield+Mic"), ("2", "a_1", "8.00", "", "")]


def test_old_cutlist_without_audio_column_still_loads():
    d = make_short("old-cutlist")
    write_csv(d / "cutlist.csv", [{"order": 1, "moment_id": "a_1", "in": "1.00", "out": "5.00", "transition": ""}],
              ["order", "moment_id", "in", "out", "transition"])
    (r,) = R.load_short("old-cutlist")["cutlist"]
    assert r.get("audio") is None      # read as "use the config default"


@pytest.mark.parametrize("recipe, streak, ok", [
    ({"streak_min": 5}, "7", True),
    ({"streak_min": 8}, "7", False),
    ({"streak_min": 5}, "", False),            # clip not searched for deaths: unknown
    ({"streak_min": 0}, "", True),
    ({"kills_min": 3, "streak_min": 7}, "7", True),
    ({"kills_min": 4, "streak_min": 7}, "7", False),
])
def test_matches_streak_min(recipe, streak, ok):
    assert R.matches(recipe, {**M, "streak": streak}) is ok


def test_streak_desc_puts_longest_streaks_first_with_their_moments_together():
    def m(mid, streak, sid, rec, start):
        return {**M, "id": mid, "clip": mid[0], "streak": streak, "streak_id": sid, "recorded_at": rec, "start": start}
    ms = [m("a1", "3", "a_s1", "2026-12-15T20:00:00", "5"),
          m("b1", "6", "b_s1", "2026-12-15T21:00:00", "5"),
          m("a2", "3", "a_s1", "2026-12-15T20:00:30", "35"),
          m("c1", "6", "c_s1", "2026-12-14T21:00:00", "5"),
          m("b2", "6", "b_s1", "2026-12-15T21:00:20", "25"),
          m("c2", "6", "c_s1", "2026-12-14T21:00:50", "55")]
    got = [x["id"] for x in R.select({"order": "streak_desc"}, ms)]
    assert got == ["c1", "c2", "b1", "b2", "a1", "a2"]


@pytest.mark.parametrize("recorded, frm, to, why", [
    ("{}", "2026-12-20", "2026-12-10", r'"from" \(2026-12-20\) is after "to" \(2026-12-10\)'),
    ("{}", "2026-12-20T18:00", "2026-12-20T17:00", r'\(2026-12-20 18:00\) is after "to" \(2026-12-20 17:00\)'),
    ("{to: 2026-12-10}", "2026-12-20", None, r"after \"to\" \(2026-12-10 in the recipe\)"),
    ("{}", "2026-12-20", "2026-12-20", None),            # one day
    ("{}", "2026-12-20", None, None),
])
def test_a_range_that_ends_before_it_starts_is_refused(tmp_path, recorded, frm, to, why):
    recipe = tmp_path / "all.yaml"
    recipe.write_text(f"recorded: {recorded}\n", encoding="utf-8")
    if why:
        with pytest.raises(SystemExit, match=why):
            R.make_recipe(str(recipe), from_date=frm, to_date=to)
    else:
        assert R.make_recipe(str(recipe), from_date=frm, to_date=to)[2]["recorded"]["from"] == "2026-12-20T00:00:00"


@pytest.mark.parametrize("given, to", [("2026-12-31", "2026-12-31T23:59:59"), ("2026/12/31", "2026-12-31T23:59:59"),
                                       ("2026-12-31T18:00", "2026-12-31T18:00:00"), ("2026-12-31 00:00", "2026-12-31T00:00:00")])
def test_to_date_includes_that_day(tmp_path, given, to):
    recipe = tmp_path / "all.yaml"
    recipe.write_text("kills_min: 1\n", encoding="utf-8")
    assert R.make_recipe(str(recipe), to_date=given)[2]["recorded"] == {"to": to}


def test_mark_a_short_as_posted_and_take_it_back():
    make_short("posted")
    assert R.posted("posted") is None
    assert R.set_posted("posted") == {"date": date.today().isoformat(), "link": ""}      # today, no link
    R.set_posted("posted", "2026-12-20", " youtube.com/shorts/abc ")
    assert R.posted("posted") == {"date": "2026-12-20", "link": "https://youtube.com/shorts/abc"}
    R.not_posted("posted")
    assert R.posted("posted") is None
    R.not_posted("posted")                                                               # twice is fine


@pytest.mark.parametrize("day, link, why", [
    ("20 December", "", "isn't a date"), ("2026-13-01", "", "isn't a date"),
    ("", "javascript:alert(1)", "isn't a web address"), ("", "my video", "isn't a web address"),
    ("", "http://[", "isn't a web address"),
])
def test_a_wrong_date_or_link_isnt_saved(day, link, why):
    if not R.short_dir("wrong-post").exists():
        make_short("wrong-post")
    with pytest.raises(SystemExit, match=why):
        R.set_posted("wrong-post", day, link)
    assert R.posted("wrong-post") is None


@pytest.mark.parametrize("text, got", [
    ("nonsense", {"date": "", "link": ""}),
    ('{"date": "2026-12-20"}', {"date": "2026-12-20", "link": ""}),
    ('{"date": "soon", "link": "https://youtu.be/abc"}', {"date": "", "link": "https://youtu.be/abc"}),
    ('{"date": "2026-12-20", "link": "javascript:alert(1)"}', {"date": "2026-12-20", "link": ""}),
])
def test_a_posted_json_edited_by_hand_still_counts(text, got):
    if not R.short_dir("by-hand").exists():
        make_short("by-hand")
    R.posted_file("by-hand").write_text(text, encoding="utf-8")
    assert R.posted("by-hand") == got


FADE = {"transition": {"type": "fade", "duration": 0.5}}


@pytest.mark.parametrize("style, transitions, secs", [
    ({}, ["", ""], 15),                         # hard cuts
    (FADE, ["", ""], 14),                       # each overlaps the cut before it
    (FADE, ["", "cut"], 14.5),
    ({}, ["fade:2.00", "wipeleft"], 12.5),      # a cut's own; without a length, the style's
    (FADE, ["fade:9", ""], 9.55),               # never longer than the shorter of the two
])
def test_a_shorts_length_is_what_the_build_makes(style, transitions, secs):
    cuts = [{"moment_id": "a", "in": "10.00", "out": "15.00", "transition": tr} for tr in ["fade:3", *transitions]]
    gone = {"moment_id": "gone", "in": "0.00", "out": "60.00", "transition": ""}
    assert R.length(cuts, style, {"a": {}}) == pytest.approx(secs)
    assert R.length([gone, *cuts], style, {"a": {}}) == pytest.approx(secs)      # the build skips it
    assert R.length([gone], style, {"a": {}}) == 0


def test_a_transition_of_no_length_is_a_cut():
    """The review page counted 0 s as the style says, the build and the home page made 0.5 s of it."""
    from bf6.review import default_transition
    style = {"transition": {"type": "fade", "duration": 0}}
    assert R.parse_transition("", style) == R.parse_transition("fade", style) == ("fade", 0.0)
    assert default_transition(style)["transition_duration"] == 0
    cuts = [{"moment_id": "a", "in": "10.00", "out": "15.00", "transition": ""}] * 3
    assert R.length(cuts, style, {"a": {}}) == 15
    for unset in ({"type": "fade"}, {"type": "fade", "duration": None}):
        assert R.parse_transition("", {"transition": unset}) == ("fade", 0.5)


def test_the_cards_length_follows_the_shorts_style():
    d = make_short("faded")
    (d / "style.yaml").write_text("transition: {type: fade, duration: 1}\n", encoding="utf-8")
    R.STYLES.mkdir(exist_ok=True)
    plain = R.STYLES / "vertical-1080p.yaml"
    plain.write_text("transition: {type: cut}\n", encoding="utf-8")
    try:
        R.save_cutlist("faded", [{"moment_id": m, "in": 1, "out": 6} for m in ("a", "a", "a")])
        card = lambda: next(s for s in R.list_shorts([{**M, "id": "a"}]) if s["name"] == "faded")  # noqa: E731
        assert card()["length"] == 13
        plain.unlink()                              # it can't build: still listed, as plain cuts
        assert card()["length"] == 15
    finally:
        plain.unlink(missing_ok=True)


def test_a_cuts_own_text_is_saved_on_one_line_and_old_cut_lists_still_load(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "SHORTS", tmp_path)
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "recipe.yaml").write_text("kills_min: 1\n", encoding="utf-8")
    old = {"moment_id": "a_100", "in": "1.00", "out": "2.00"}
    write_csv(tmp_path / "s" / "cutlist.csv", [{**old, "order": 1}], ["order", "moment_id", "in", "out", "transition", "audio"])
    assert not R.load_short("s")["cutlist"][0].get("text")
    R.save_cutlist("s", [{**old, "text": '  wait, "for"\n the   grenade '}, old, {**old, "text": "x" * 150}])
    assert [r["text"] for r in R.load_short("s")["cutlist"]] == ['wait, "for" the grenade', "", "x" * R.CUT_TEXT_MAX]


@pytest.mark.parametrize("quote", ["", '"'])
def test_a_date_with_a_time_zone_is_read_as_local_time(quote):
    """Clips' times are local ones without a zone: comparing them with such a date failed."""
    from datetime import datetime, timedelta, timezone
    at = datetime(2026, 12, 15, 20, 30, tzinfo=timezone.utc)
    recipe = R.check_recipe(R.parse_yaml(f"recorded: {{from: {quote}2026-12-15T20:30:00Z{quote}}}"))
    for minutes, ok in ((-1, False), (0, True), (1, True)):
        when = (at + timedelta(minutes=minutes)).astimezone().replace(tzinfo=None)
        assert R.matches(recipe, {**M, "recorded_at": when.isoformat()}) is ok
