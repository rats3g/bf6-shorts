"""bf6/stats.py: the numbers on the stats page."""
from __future__ import annotations

from bf6 import stats as ST


def kill(clip, t, when, weapon="M4A1"):
    return {"clip": clip, "timestamp": f"{t:.2f}", "recorded_at": when, "weapon": weapon}


def moment(clip, times, when, streak="", streak_id="", weapons="M4A1"):
    n = len(times)
    return {"id": f"{clip}_{round(times[0] * 100):06d}", "clip": clip, "recorded_at": when, "start": f"{times[0] - 3:.2f}",
            "end": f"{times[-1] + 1:.2f}", "kills": str(n), "label": ST.LABELS[n - 1] if n <= 6 else f"{n}-kill",
            "weapons": weapons, "kill_times": ";".join(f"{t:.2f}" for t in times), "thumbnail": "", "preview": "",
            "clip_name": f"{clip}.mp4", "streak": str(streak), "streak_id": streak_id}


CLIPS = {"a": {"recorded_at": "2026-12-01T20:00:00", "duration": 60},
         "b": {"recorded_at": "2026-12-01T21:30:00", "duration": 120},   # same session as a (1.5 h later)
         "c": {"recorded_at": "2026-12-10T20:00:00", "duration": 60}}     # another session
KILLS = [kill("a", 10, "2026-12-01T20:00:10"), kill("a", 12, "2026-12-01T20:00:12"), kill("a", 13, "2026-12-01T20:00:13", "PW7A2"),
         kill("a", 40, "2026-12-01T20:00:40"),
         kill("b", 5, "2026-12-01T21:30:05", "PW7A2"),
         kill("c", 5, "2026-12-10T20:00:05", "PW7A2"), kill("c", 6, "2026-12-10T20:00:06", "PW7A2"),
         kill("c", 30, "2026-12-10T20:00:30", "not a kill")]
MOMENTS = [moment("a", [10, 12, 13], "2026-12-01T20:00:10", 4, "a_001000", "M4A1; PW7A2"),
           moment("a", [40], "2026-12-01T20:00:40", 4, "a_001000"),
           moment("b", [5], "2026-12-01T21:30:05", 1, "b_000500", "PW7A2"),
           moment("c", [5, 6], "2026-12-10T20:00:05", 2, "c_000500", "PW7A2")]
DEATHS = [{"clip": "a", "timestamp": "50"}, {"clip": "b", "timestamp": "9"}]


def compute(**kw):
    return ST.compute(KILLS, MOMENTS, DEATHS, CLIPS, **kw)


def test_totals():
    t = compute()["totals"]
    assert t["kills"] == 7   # "not a kill" left out
    assert (t["deaths"], t["kpd"]) == (2, 3.5)
    assert (t["moments"], t["multis"], t["kills_in_multis"]) == (4, 2, 5)
    assert (t["longest_streak"], t["best_moment"], t["lives"]) == (4, 3, 3)
    assert t["kills_per_life"] == round((4 + 1 + 2) / 3, 1)
    assert (t["sessions"], t["minutes"], t["weapons_used"]) == (2, 4.0, 2)


def test_clips_less_than_three_hours_apart_are_one_session():
    assert ST.sessions_of(CLIPS) == {"a": 0, "b": 0, "c": 1}
    s = compute()["sessions"]
    assert [(e["kills"], e["deaths"], e["clips"], e["multis"], e["best_moment"], e["best_streak"]) for e in s] == \
        [(5, 2, 2, 1, 3, 4), (2, 0, 1, 1, 2, 2)]
    assert s[0]["weapons"] == [("M4A1", 3), ("PW7A2", 2)]


def test_weapons():
    w = {e["weapon"]: e for e in compute()["weapons"]}
    assert list(w) == ["PW7A2", "M4A1"]   # most kills first
    m4, pw = w["M4A1"], w["PW7A2"]
    assert (m4["kills"], m4["in_multi"], m4["best_moment"], m4["best_streak"], m4["sessions"]) == (3, 2, 3, 4, 1)
    assert (pw["kills"], pw["in_multi"], pw["best_moment"], pw["best_streak"], pw["sessions"]) == (4, 3, 3, 4, 2)
    assert pw["by_session"] == [2, 2] and m4["by_session"] == [3, 0]
    assert m4["top"]["label"] == "triple"


def test_streaks_and_moment_counts():
    s = compute()
    assert [(x["streak"], x["moments"], x["best"]) for x in s["streaks"]] == [(4, 2, 3), (2, 1, 2), (1, 1, 1)]
    assert s["streaks"][0]["weapons"] == [("M4A1", 3), ("PW7A2", 1)]
    assert s["streak_lengths"] == [(1, 1), (2, 1), (4, 1)]
    assert [(m["label"], m["moments"]) for m in s["multis"][:3]] == [("single", 2), ("double", 1), ("triple", 1)]
    assert s["top_moments"][0]["kills"] == "3"


def test_days_keeps_the_latest_clips():
    t = compute(days=5)["totals"]
    assert (t["kills"], t["deaths"], t["sessions"], t["clips"]) == (2, 0, 1, 1)
    assert t["kpd"] is None


def test_nothing_yet():
    s = ST.compute([], [], [], {})
    assert s["totals"]["kills"] == 0 and s["weapons"] == [] and s["sessions"] == []


def test_the_review_page_gets_the_sessions_of_the_stats_page():
    clips = {**CLIPS, "bad": {"recorded_at": "2026-12-02T00:00:00", "unreadable": "empty"}, "undated": {"recorded_at": ""}}
    spans = ST.session_spans(clips)
    first = ("2026-12-01T20:00:00", "2026-12-01T21:30:00")
    assert spans == {"a": first, "b": first, "c": ("2026-12-10T20:00:00", "2026-12-10T20:00:00")}
    page = ST.compute(KILLS, MOMENTS, DEATHS, clips)["sessions"]
    assert sorted(set(spans.values())) == [(s["start"], s["end"]) for s in page]
