"""Detection from start to end on a video with a drawn kill feed (dev/synthetic.py feed_clip): finding
the player's name, their kills, deaths and spawns (bf6/names.py, bf6/detect.py), and a whole analysis
with `run.py`. How well it does on the game's own feed is dev/eval_detection.py's to say."""
from __future__ import annotations

import csv
import json
import shutil

import pytest

from bf6 import detect as D
from bf6 import names as N
from bf6 import weapon_text as WT
from bf6 import weapons as W
from bf6.util import read_json
from conftest import REPO
from dev.synthetic import feed_clip, tool

pytestmark = pytest.mark.media
PLAYER = "NightOwl_77"
CFG = {"player_name": PLAYER, "hwaccel": "none"}
LINES = [
    (0, "kill", "M60", "Before"),                   # on screen when the clip starts: not this clip's
    (2, "kill", "M4A1", "Waspinator"),
    (8, "team", "M250", "Friendly"),
    (11, "kill", "Grenade", "MAleman77"),
    (14, "kill", "M4A1", "Colinw"),
    (17, "say", "Pinged a location", ""),
    (20, "kill", "M433", "Hopper"),
    (23, "death", "M250", "BadGuy42"),
    (32, "kill", "M4A1", "Hopper"),
    (33, "kill", "M4A1", "Shopping_Cart"),
    (35, "kill", "M60", "Jorgen"),
]
KILLS = [2, 11, 14, 20, 32, 33, 35]


def info(path, height: int = 1080) -> dict:
    return {"path": str(path), "name": path.name, "width": height * 16 // 9, "height": height, "recorded_at": "2026-12-01T20:00:00"}


@pytest.fixture(scope="module")
def feed(tmp_path_factory):
    """feed(name, **options): a clip of LINES, made once."""
    made = {}

    def make(name="steady1080", lines=LINES, seconds=42, **options):
        if name not in made:
            made[name] = tmp_path_factory.mktemp("feed") / f"{name}.mp4"
            feed_clip(made[name], seconds, lines, PLAYER, dark=[27], **options)
        return made[name]
    return make


@pytest.fixture
def templates(monkeypatch, tmp_path):
    """The marker and the list of weapons the tool ships, and an empty folder for the name templates."""
    for module in (N, W):
        monkeypatch.setattr(module, "ASSETS", REPO / "assets")
    monkeypatch.setattr(N, "BUILT", tmp_path / "names")
    monkeypatch.setattr(N, "BUILT_JSON", tmp_path / "names" / "names.json")
    return tmp_path / "names"


@pytest.fixture
def sways(monkeypatch) -> list[bool]:
    """What detection took each clip's HUD for."""
    chosen, real = [], D.hud_sways
    monkeypatch.setattr(D, "hud_sways", lambda steps: chosen.append(real(steps)) or chosen[-1])
    return chosen


def found(path, height: int = 1080, cfg=CFG, **options) -> dict:
    clip = info(path, height)
    assert N.ensure(cfg, {"a": clip}, ["a"])
    return D.detect_clip(str(path), clip, cfg, lambda k: None, **options)


def times(rows: list[dict]) -> list[int]:
    """To the second they were drawn at: seen up to a sample later, and set back half a one."""
    assert all(abs(r["timestamp"] - round(r["timestamp"])) <= 0.35 for r in rows), rows
    return [round(r["timestamp"]) for r in rows]


@pytest.mark.parametrize("height", [1080, 720])
def test_kills_deaths_and_spawns(feed, templates, height, sways):
    got = found(feed(f"steady{height}", height=height), height)
    assert times(got["kills"]) == KILLS                       # not the ping, the teammate's or the first one
    assert got["preexisting"] == 1 and sways == [False]
    assert all(k["detect_conf"] >= 0.9 and k["icon"].shape == (30, 150, 3) and not k["wtext"] for k in got["kills"])
    assert times(got["deaths"]) == [23]
    assert got["spawns"] == [pytest.approx(27, abs=0.35)] == [got["deaths"][0]["respawn"]]


def test_deaths_only_for_a_clip_analyzed_before_they_were(feed, templates):
    got = found(feed("steady1080"), kills_too=False)
    assert got["kills"] == [] and times(got["deaths"]) == [23] and len(got["spawns"]) == 1


def test_a_hud_that_sways(feed, templates, sways):
    got = found(feed("swaying", sway=5))
    assert sways == [True]
    assert times(got["kills"]) == KILLS and times(got["deaths"]) == [23]


def test_weapons_written_as_text(feed, templates):
    lines = [(2, "kill", "[M67]", "Waspinator"), (6, "kill", "[SCW-10]", "Colinw"), (13, "kill", "[M4A1]", "Hopper")]
    N.ensure(CFG, {"a": info(feed("steady1080"))}, ["a"])     # finds the name: too few lines here for that
    got = found(feed("text", lines, 24))
    assert times(got["kills"]) == [2, 6, 13]
    assert [k["wtext"]["weapon"] for k in got["kills"]] == ["M67", "SCW-10", "M4A1"]


def test_a_new_weapon_written_as_text_is_flagged_then_known(feed, templates, monkeypatch):
    """[SCW-12] was silently taken for the SCW-10 on the list."""
    lines = [(2, "kill", "[SCW-12]", "Waspinator"), (6, "kill", "[SCW-10]", "Colinw"), (13, "kill", "[SCW-12]", "Hopper")]
    N.ensure(CFG, {"a": info(feed("steady1080"))}, ["a"])
    read = lambda: [(k["wtext"]["weapon"], k["wtext"]["conf"] < 0.7) for k in found(feed("new", lines, 24))["kills"]]  # noqa: E731
    assert read() == [("SCW-12", True), ("SCW-10", False), ("SCW-12", True)]
    monkeypatch.setattr(WT, "known", lambda: WT.Known([{"weapon": "SCW-12", "weapon_text": "SCW-12", "manual": "true"}]))
    assert read() == [("SCW-12", False), ("SCW-10", False), ("SCW-12", False)]


def test_the_name_template_is_made_once(feed, templates, monkeypatch):
    clip = info(feed("steady1080"))
    assert N.ensure(CFG, {"a": clip}, ["a"])
    assert sorted(p.name for p in templates.iterdir()) == [f"{PLAYER}_1080.png", f"{PLAYER}_1080_check.png", "names.json"]
    done = read_json(templates / "names.json")[f"{PLAYER}_1080"]
    assert done["ok"] and done["samples"] >= N.MIN_SAMPLES and done["clips"] == ["a"]
    monkeypatch.setattr(N, "build", lambda *a: pytest.fail("built again"))
    assert N.ensure(CFG, {"a": clip}, ["a"])
    small = info(feed("steady1080"), 720)                     # portrait: nothing to learn from, it uses the nearest
    small.update(width=1080, height=1920)
    assert N.ensure(CFG, {"a": clip, "b": small}, ["b"])


def test_a_name_that_isnt_in_the_feed(feed, templates, monkeypatch):
    cfg, clips = {**CFG, "player_name": "SomebodyElse"}, {"a": info(feed("steady1080"))}
    assert not N.ensure(cfg, clips, ["a"])
    rec = read_json(templates / "names.json")["SomebodyElse_1080"]
    assert (rec["ok"], rec["samples"], rec["tried"]) == (False, 0, ["a"])
    tried = []
    monkeypatch.setattr(N, "build", lambda player, key, pool, hw: tried.append([c for c, _ in pool])
                        or {"ok": False, "samples": 1, "tried": [c for c, _ in pool]})
    assert not N.ensure(cfg, clips, ["a"])                    # not looked at again ...
    assert tried == []
    clips["b"] = clips["a"]
    clips["gone"] = {**clips["a"], "missing": True}
    assert not N.ensure(cfg, clips, ["b"])                    # ... but a new clip is
    assert tried == [["b"]] and read_json(templates / "names.json")["SomebodyElse_1080"]["tried"] == ["a", "b"]
    assert not N.ensure(cfg, clips, ["b"], rebuild=True)
    assert sorted(tried[1]) == ["a", "b"]
    with pytest.raises(SystemExit, match="Set player_name"):
        N.ensure({}, clips, ["a"])


# ---------------------------------------------------------------- the whole tool
def test_an_analysis_from_the_clip_to_the_short(feed, tmp_path):
    root = tmp_path / "lib"
    (root / "clips").mkdir(parents=True)
    shutil.copy2(feed("steady1080"), root / "clips" / "Night 1.mp4")
    for d in ("assets", "icons", "recipes", "styles"):
        shutil.copytree(REPO / d, root / d)
    (root / "config.yaml").write_text(f"clip_sources: [clips/]\nplayer_name: {PLAYER}\nhwaccel: none\n", encoding="utf-8")
    rows = lambda f: list(csv.DictReader(open(root / f, newline="", encoding="utf-8")))      # noqa: E731, SIM115

    out = tool(root).stdout
    assert f"Finding '{PLAYER}' in the kill feed of 1080p clips" in out
    kills = rows("kills.csv")
    assert [(round(float(k["timestamp"])), k["weapon"]) for k in kills] == [
        (2, "M4A1"), (11, "Grenade"), (14, "M4A1"), (20, "M433"), (32, "M4A1"), (33, "M4A1"), (35, "M60")]
    assert [round(float(d["timestamp"])) for d in rows("deaths.csv")] == [23]
    # Kills up to 8 s apart are a moment, and the spawn at 0:27 starts another life.
    moments = rows("moments.csv")
    assert [(m["label"], m["streak"]) for m in moments] == [("single", "4"), ("triple", "4"), ("triple", "3")]
    assert all((root / m["preview"]).stat().st_size and (root / m["thumbnail"]).stat().st_size for m in moments)

    # Corrected by hand, then everything found again: the correction stays.
    tool(root, "fix", "night 1", "20", "--weapon", "SOR-556 Mk2")
    assert "SOR-556 Mk2" in rows("moments.csv")[1]["weapons"]
    tool(root, "--redo", "all")
    again = rows("kills.csv")
    assert [k["weapon"] for k in again] == [k["weapon"] if i != 3 else "SOR-556 Mk2" for i, k in enumerate(kills)]
    assert again[3]["manual"] == "true"
    clips = json.loads((root / "clips.json").read_text(encoding="utf-8"))
    assert [sorted(c["stages"]) for c in clips.values()] == [["detect", "weapons"]]
    assert "Clips: 0 new, 1 skipped, 0 redone" in tool(root).stdout        # nothing left to do
