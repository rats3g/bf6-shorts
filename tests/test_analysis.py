"""run_all: which stages run for what, and what happens to the kills when a clip fails (whole clips:
test_detect_feed.py)."""
from __future__ import annotations

import numpy as np
import pytest

from bf6 import kills as K
from bf6 import pipeline as P
from bf6.util import CLIPS_JSON, WORK, atomic_write_json, read_json
from bf6.util import DEFAULTS
from test_kill_review import CLIP, lib, weapons  # noqa: F401 - lib is a fixture

CFG = {**DEFAULTS, "player_name": "Tester"}


@pytest.fixture
def clips(lib, monkeypatch, tmp_path):  # noqa: F811
    """The kills of test_kill_review, all named, in one analyzed clip that detection is about to redo."""
    path = tmp_path / "Night.mp4"
    path.write_bytes(b"not a video")
    got = {CLIP: {"name": "Night.mp4", "path": str(path), "duration": 60, "width": 1920, "height": 1080,
                  "recorded_at": "2026-12-01T20:00:00", "stages": {"detect": {"done": "x", "kills": 6, "spawns": []},
                                                                  "weapons": {"done": "x"}}}}
    atomic_write_json(CLIPS_JSON, got)
    rows = K.load()
    for r in rows:
        r.update(weapon="M4A1", method="icon-match")
    K.save(rows)
    monkeypatch.setattr(P, "run_inventory", lambda cfg, sources: {"clips": got, "active": list(got), "writing": []})
    monkeypatch.setattr("bf6.names.ensure", lambda *a, **k: True)
    monkeypatch.setattr(P, "snapshot", lambda path, t, out: None)
    return got


def crops() -> list[str]:
    return sorted(p.name for p in (WORK / "crops" / CLIP).glob("*"))


def kill(t: float) -> dict:
    return {"timestamp": t, "detect_conf": 1.0, "victim": "", "wtext": None, "icon": np.full((30, 150, 3), 90, np.uint8),
            "line": np.zeros((30, 300, 3), np.uint8)}


def detects(monkeypatch, *kills, fail: str = ""):
    """detect_clip finds these kills, and then fails."""
    def fake(path, entry, cfg, save_media, kills_too=True):
        for k in kills:
            save_media(k)
        if fail:
            raise RuntimeError(fail)
        return {"kills": list(kills), "deaths": [], "spawns": [], "preexisting": 0}
    monkeypatch.setattr(P, "detect_clip", fake)


def test_finding_kills_again_that_fails_changes_nothing(clips, monkeypatch, capsys):
    before, pictures = weapons(), crops()
    assert len(pictures) == 5
    detects(monkeypatch, kill(10.0), fail="ffmpeg could not decode it")
    P.run_all(CFG, stage=2, redo="all")
    assert "Night.mp4: FAILED (ffmpeg could not decode it)" in capsys.readouterr().out
    assert weapons() == before and crops() == pictures              # the kills stay, and so do their pictures


def test_finding_kills_again_replaces_their_pictures(clips, monkeypatch):
    detects(monkeypatch, kill(10.0), kill(33.0))
    P.run_all(CFG, stage=2, redo="all")
    assert crops() == ["00010.00.png", "00033.00.png"] and list(weapons()) == [f"{CLIP}@10.00", f"{CLIP}@33.00"]


def test_a_new_clip_that_fails_is_tried_again(clips, monkeypatch):
    del clips[CLIP]["stages"]
    detects(monkeypatch, fail="no")
    P.run_all(CFG, stage=2)
    assert not read_json(CLIPS_JSON)[CLIP].get("stages")
    detects(monkeypatch, kill(10.0))
    P.run_all(CFG, stage=2)
    assert read_json(CLIPS_JSON)[CLIP]["stages"]["detect"]["kills"] == 1

def test_identifying_weapons_again(clips):
    rows = K.load()
    rows[1].update(weapon="PW7A2", method="manual", manual="true")
    rows[2].update(weapon="SCW-10", method="text", weapon_text="SCW-10", confidence="0.95")
    K.save(rows)
    text, manual = K.key(rows[2]), K.key(rows[1])
    P.run_all(CFG, stage=3, redo="all")
    got = weapons()
    assert got[manual] == ("PW7A2", "manual")
    assert got[text] == ("SCW-10", "text")                         # the kill feed said so: no icon can tell better
    assert all(method != "icon-match" for k, (_, method) in got.items() if k not in (text, manual))    # no icons here

@pytest.mark.parametrize("plan, stage, what", [
    ({"redo": ["a", "b"]}, None, "before finding the kills in 2 clips again"),
    ({"redo": ["a"]}, 3, "before identifying the weapons in 1 clip again"),
    ({"redo": ["a"]}, 4, None),
    ({"detect": ["a"]}, 2, "before analyzing 1 new clip"),
    ({"deaths": ["a", "b"]}, None, "before looking for deaths in 2 clips"),
    ({"detect": ["a"]}, 5, None),
    ({}, None, None),
])
def test_what_an_analysis_backs_up_for(plan, stage, what):
    assert P.what_changes({"redo": [], "detect": [], "deaths": [], **plan}, stage and "all", stage) == what


def test_an_analysis_without_the_players_name_stops_there(clips, monkeypatch):
    monkeypatch.setattr("bf6.names.ensure", lambda *a, **k: False)
    monkeypatch.setattr(P, "detect_clip", lambda *a, **k: pytest.fail("looked for kills"))
    before = weapons(), crops()
    with pytest.raises(SystemExit) as e:
        P.run_all(CFG, redo="all")
    assert "Could not find 'Tester'" in e.value.code and (weapons(), crops()) == before
