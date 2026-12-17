from bf6.moments import build, label_for, moment_id

CFG = {"moment_gap": 8, "pad_before": 3, "pad_after": 2, "preview_margin": 10}
CLIPS = {"c1": {"duration": 60, "name": "a.mp4"}, "c2": {"duration": 30, "name": "b.mp4"}}


def kill(clip, t, weapon="M4A1", conf="0.90", rec="2026-12-15T21:00:00"):
    return {"clip": clip, "timestamp": f"{t:.2f}", "weapon": weapon, "confidence": conf, "recorded_at": rec}


def test_moment_id_and_labels():
    assert moment_id("abc", 12.345) == "abc_001234"
    assert [label_for(n) for n in (1, 3, 6, 7)] == ["single", "triple", "hexa", "7-kill"]


def test_kills_within_the_gap_form_one_moment():
    ms = build(CFG, [kill("c1", 10), kill("c1", 17.5), kill("c1", 25.5), kill("c1", 40)], CLIPS)
    assert [(m["label"], m["kill_times"]) for m in ms] == [("triple", "10.00;17.50;25.50"), ("single", "40.00")]


def test_padding_and_preview_range_stay_inside_the_clip():
    m = build(CFG, [kill("c2", 1.0), kill("c2", 29.0, rec="2026-12-15T21:00:01")], CLIPS)
    first, last = sorted(m, key=lambda m: float(m["start"]))
    assert (first["start"], first["preview_start"]) == ("0.00", "0.00")
    assert (last["end"], last["preview_end"]) == ("30.00", "30.00")


def test_not_a_kill_rows_are_ignored_and_weapons_listed_once():
    ms = build(CFG, [kill("c1", 10, "M4A1", "0.95"), kill("c1", 12, "not a kill"), kill("c1", 13, "M67", "0.60"),
                     kill("c1", 14, "M4A1")], CLIPS)
    assert len(ms) == 1
    m = ms[0]
    assert (m["kills"], m["weapons"], m["min_confidence"]) == (3, "M4A1; M67", "0.60")
    assert m["id"] == "c1_001000"
    assert (m["preview"], m["thumbnail"]) == ("work/previews/c1_001000.mp4", "work/thumbs/c1_001000.jpg")


def test_moments_are_sorted_by_recording_time():
    ms = build(CFG, [kill("c2", 5, rec="2026-12-15T20:00:00"), kill("c1", 5, rec="2026-12-15T19:00:00")], CLIPS)
    assert [m["clip"] for m in ms] == ["c1", "c2"]
