from bf6.pipeline import keep_manual, plan


def row(t, weapon="", manual="false"):
    return {"timestamp": f"{t:.2f}", "weapon": weapon, "method": "", "confidence": "0.50", "manual": manual}


def test_keep_manual_carries_corrections_to_kills_within_a_second():
    old = [row(10.0, "SCW-10", "true"), row(30.0, "M67", "true"), row(50.0, "M4A1")]
    new = keep_manual(old, [row(10.6), row(31.5), row(50.0)])
    assert [(r["weapon"], r["manual"]) for r in new] == [("SCW-10", "true"), ("", "false"), ("", "false")]


def test_keep_manual_uses_each_correction_once():
    new = keep_manual([row(10.0, "SCW-10", "true")], [row(9.8), row(10.1)])
    assert [r["weapon"] for r in new] == ["", "SCW-10"]


def test_keep_manual_prefers_the_weapon_over_a_duplicates_not_a_kill():
    old = [row(63.83, "not a kill", "true"), row(63.84, "PW7A2", "true")]
    assert [r["weapon"] for r in keep_manual(old, [row(63.83)])] == ["PW7A2"]
    assert sorted(r["weapon"] for r in keep_manual(old, [row(63.83), row(63.84)])) == ["PW7A2", "not a kill"]


def test_keep_manual_looks_at_every_correction_within_a_second():
    """Pairs go by the distance to a tenth, names first: 1.04 s with a name came before 0.96 s without
    one, and as it's too far, the search ended there."""
    old = [row(11.04, "M4A1", "true"), row(20.96, "not a kill", "true")]
    assert [r["weapon"] for r in keep_manual(old, [row(10.0), row(20.0)])] == ["", "not a kill"]


def test_keep_manual_can_keep_kills_that_werent_found_again():
    old = [row(10.0, "SCW-10", "true"), row(30.0, "not a kill", "true"), row(50.0, "M4A1")]
    assert keep_manual(old, [row(20.0)]) == [row(20.0)]
    assert [r["weapon"] for r in keep_manual(old, [row(20.0)], keep_all=True)] == ["", "SCW-10"]


def clips():
    done = {"detect": {"done": "x"}, "weapons": {"done": "x"}}
    return {"a": {"name": "a.mp4", "path": "/a.mp4", "stages": dict(done)},
            "b": {"name": "b.mp4", "path": "/b.mp4", "stages": {"detect": {"done": "x"}}},
            "c": {"name": "c.mp4", "path": "/c.mp4", "stages": {}}}


def test_plan_runs_only_unfinished_clips():
    p = plan(clips(), ["a", "b", "c"], None, None)
    assert (p["detect"], sorted(p["weapons"]), p["skipped"], p["new"]) == (["c"], ["b", "c"], ["a"], ["c"])


def test_plan_redo_all_detection():
    p = plan(clips(), ["a", "b", "c"], "all", 2)
    assert (sorted(p["detect"]), p["redo"], p["new"]) == (["a", "b", "c"], ["a", "b", "c"], [])


def test_plan_redo_weapons_only_by_name():
    p = plan(clips(), ["a", "b", "c"], "a.mp4", 3)
    assert (p["detect"], sorted(p["weapons"]), p["redo"]) == (["c"], ["a", "b", "c"], ["a"])


def test_plan_redo_of_a_clips_exact_name_leaves_others_alone():
    """"a.mp4" is part of "banana.mp4" too."""
    cs = {**clips(), "d": {"name": "banana.mp4", "path": "/banana.mp4", "stages": dict(clips()["a"]["stages"])}}
    for redo, ids in (("a.mp4", ["a"]), ("/a.mp4", ["a"]), ("a", ["a"]), ("ANA", ["d"]), (".mp4", ["a", "b", "c", "d"])):
        assert plan(cs, list(cs), redo, 2)["redo"] == ids, redo


def test_plan_searches_clips_analysed_before_deaths_and_spawns_were_once():
    cs = {"old": {"name": "old.mp4", "path": "/old.mp4", "stages": {"detect": {"done": "x", "kills": 3}}},
          "none": {"name": "none.mp4", "path": "/none.mp4", "stages": {"detect": {"done": "x", "kills": 0}}},
          "new": {"name": "new.mp4", "path": "/new.mp4", "stages": {"detect": {"done": "x", "kills": 3, "deaths": 1, "spawns": [40.5]}}}}
    p = plan(cs, list(cs), None, None)
    assert (p["detect"], p["deaths"]) == ([], ["old"])
    p = plan(cs, list(cs), "all", 2)       # redone in full: deaths come with the kills
    assert (sorted(p["detect"]), p["deaths"]) == (["new", "none", "old"], [])
