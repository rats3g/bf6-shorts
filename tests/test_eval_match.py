"""dev/eval_detection.py's comparison of reported lines with expected kills."""
from dev.eval_detection import match, report


def e(t, kind="kill", weapon="M4A1", detected="M4A1", clip="a.mp4"):
    return {"player": "p", "clip": clip, "time": t, "kind": kind, "weapon": weapon, "detected": detected,
            "checked": "yes", "note": ""}


def g(t, weapon="M4A1", clip="a.mp4"):
    return {"player": "p", "clip": clip, "time": t, "weapon": weapon}


def test_match_pairs_closest_within_a_second_and_same_clip_only():
    pairs, missed, extra = match([e(10.0), e(10.6), e(20.0)], [g(10.5), g(10.1), g(20.0, clip="b.mp4")])
    assert [(x["time"], y["time"]) for x, y in pairs] == [(10.0, 10.1), (10.6, 10.5)]
    assert [x["time"] for x in missed] == [20.0] and [y["clip"] for y in extra] == ["b.mp4"]


def test_report_passes_with_known_non_kill_lines(capsys):
    assert report([e(10.0), e(30.0, kind="not-a-kill", weapon="")], [g(10.0), g(30.0)])
    assert "1 known non-kill" in capsys.readouterr().out


def test_report_passes_when_a_weapon_changes_to_the_true_one(capsys):
    assert report([e(10.0, weapon="PW7A2", detected="")], [g(10.0, weapon="PW7A2")])
    assert "BETTER" in capsys.readouterr().out


def test_report_fails_on_missed_extra_or_changed_weapon():
    assert not report([e(10.0)], [])
    assert not report([], [g(5.0)])
    assert not report([e(10.0)], [g(10.0, weapon="SGX")])
