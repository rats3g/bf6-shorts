"""The commands of run.py, as typed: what they change, and what they say when they can't."""
from __future__ import annotations

import csv
import shutil

import pytest

import run
from bf6 import kills as K
from bf6 import lowconf as L
from bf6 import moments as M
from bf6 import names as N
from bf6 import shorts as R
from bf6 import weapons as W
from bf6.util import ROOT, atomic_write_json
from conftest import REPO
from test_kill_review import CLIP, lib, weapons  # noqa: F401 - lib is a fixture


@pytest.fixture
def tool(lib, monkeypatch):  # noqa: F811
    """tool("fix", ...): runs a command on the kills of test_kill_review; returns what it said."""
    (ROOT / "config.yaml").write_text("player_name: Tester\nclip_sources: [clips/]\n", encoding="utf-8")
    atomic_write_json(ROOT / "clips.json", {CLIP: {"name": "Night.mp4", "path": "/x/Night.mp4", "duration": 60,
                                                   "stages": {"detect": {"done": "x", "kills": 6}}}})
    said = []
    for module in (run, L, W, M, R):
        monkeypatch.setattr(module, "log", lambda *a: said.append(" ".join(map(str, a))))

    def call(*args):
        said.clear()
        monkeypatch.setattr(run.sys, "argv", ["run.py", *args])
        run.main()
        return "\n".join(said)
    yield call
    for d in ("shorts", "recipes", "styles"):
        shutil.rmtree(ROOT / d, ignore_errors=True)


def everything() -> dict:
    files = [ROOT / "kills.csv", ROOT / "moments.csv", W.GROUPS_JSON, *(ROOT / "icons").glob("*.png")]
    return {p.name: p.read_bytes() for p in files if p.exists()}


def test_name_groups_until_all_are_named(tool):
    said = tool("name", "--list")
    assert "group_01: 3 kill(s)" in said and "group_02: 2 kill(s)" in said and "overview.png" in said
    assert tool("name") == said                                  # without a name it lists them too
    assert "group_02: labeled 2 kill(s) as PW7A2" in tool("name", "group_02", "PW7A2")     # group and name apart
    assert tool("name", "--list").count("kill(s)") == 1
    tool("name", "group_01=M4A1")
    assert sorted(w for w, _ in weapons().values()) == ["M4A1"] * 4 + ["PW7A2"] * 2
    assert tool("name", "--list") == "No unnamed icon groups."
    assert {W.icon_name(p.stem)[0] for p in (ROOT / "icons").glob("*.png")} == {"M4A1", "PW7A2"}
    assert {m["weapons"] for m in M.load()} == {"M4A1", "PW7A2"}


def test_skip_names_a_group_unknown_and_saves_no_icon(tool):
    tool("name", "group_02=skip")
    assert [w for w, _ in weapons().values()].count("unknown") == 2
    assert not list((ROOT / "icons").glob("*.png"))


@pytest.mark.parametrize("args, why", [
    (["name", "group_09=M4A1"], "No group group_09"),
    (["name", "group_01"], "usage: "),
    (["name", "group_01=", "M4A1"], "No weapon name"),           # a space too many: "group_01= M4A1"
    (["name", "group_01", " "], "No weapon name"),
    (["fix", "Night", "10", "--weapon", ""], "No weapon name"),
    (["name", "group_01=a/b"], "can't hold"),
    (["fix", "Night", "10", "--weapon", "A; B"], "can't hold"),
    (["fix", "Day", "10", "--weapon", "M4A1"], "No clip matches 'Day'"),
    (["fix", "Night", "15", "--not-a-kill"], "No kill within 0.6 s of 15.0"),
    (["new", "x", "--from", "nothing"], "No recipe 'nothing'"),
    (["build", "nothing"], "nothing"),
])
def test_a_command_that_cant_be_done_says_why_and_changes_nothing(tool, args, why):
    before = everything()
    with pytest.raises(SystemExit) as e:
        tool(*args)
    assert why in str(e.value)
    assert everything() == before


@pytest.mark.parametrize("text, why", [
    ("- a\n- b\n", "not a list of settings"),
    ("kills_min: two\n", "kills_min must be a whole number, not 'two'"),
    ("weapons: [P90\n", "line"),
])
def test_a_new_short_from_a_damaged_recipe_says_what_is_wrong(tool, text, why):
    """It ended in a traceback, and the home page said "'list' object has no attribute 'update'"."""
    shutil.copytree(REPO / "styles", ROOT / "styles")
    (ROOT / "recipes").mkdir()
    (ROOT / "recipes" / "typo.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        tool("new", "mine", "--from", "typo")
    assert str(e.value.code).startswith("The recipe typo.yaml can't be read: ") and why in e.value.code
    assert not R.short_dir("mine").exists()


@pytest.mark.parametrize("args, why", [
    (["--since", "5"], "'5' isn't a length of time, such as 18h"), (["--since", "99999999999d"], "isn't a length of time"),
    (["--from-date", "2026-13-01"], "'2026-13-01' isn't a date, such as"), (["--to-date", "1 December"], "isn't a date"),
])
def test_a_new_short_with_a_mistyped_time(tool, args, why):
    """It ended in a Python error, and left no short."""
    shutil.copytree(REPO / "recipes", ROOT / "recipes")
    with pytest.raises(SystemExit) as e:
        tool("new", "x", "--from", "all", *args)
    assert why in str(e.value) and not (ROOT / "shorts" / "x").exists()


def test_a_short_with_a_mistake_in_its_recipe_says_so(tool):
    R.short_dir("mine").mkdir(parents=True)
    (R.short_dir("mine") / "recipe.yaml").write_text("weapons: [P90\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="recipe.yaml can't be read: line"):
        tool("build", "mine")


@pytest.mark.parametrize("args", [("home",), ("review", "x"), ("review-kills",)])
@pytest.mark.parametrize("port", ["99999", "-5", "abc"])
def test_a_port_that_cant_be(tool, capsys, args, port):
    with pytest.raises(SystemExit) as e:
        tool(*args, "--no-browser", f"--port={port}")
    assert e.value.code == 2 and "is no port: use a number from 1 to 65535" in capsys.readouterr().err


def test_not_a_kill_leaves_no_moment(tool):
    tool("name", "group_01=M4A1", "group_02=PW7A2")
    assert sum(int(m["kills"]) for m in M.load()) == 6
    assert "not a kill (manual)" in tool("fix", "night", "10.3", "--not-a-kill")
    assert sum(int(m["kills"]) for m in M.load()) == 5
    assert next(r for r in K.load() if r["timestamp"] == "10.00")["manual"] == "true"


def test_a_new_short_with_its_own_weapons_and_days(tool):
    for d in ("recipes", "styles"):
        shutil.copytree(REPO / d, ROOT / d)
    tool("name", "group_01=M4A1", "group_02=PW7A2")
    said = tool("new", "mine", "--from", "all", "--weapon", "pw7a2", "--from-date", "2026-12-01", "--to-date", "2026-12-01")
    assert "Created" in said and "2 matching moment(s)" in said
    recipe = R.load_short("mine")["recipe"]
    assert [w.lower() for w in R.recipe_weapons(recipe)] == ["pw7a2"]
    assert "0 matching moment(s)" in tool("new", "later", "--from", "all", "--from-date", "2026-12-02")
    with pytest.raises(SystemExit):
        tool("new", "mine", "--from", "all")                     # there is one already


def test_find_name_says_where_the_templates_are(tool, monkeypatch):
    asked = []
    monkeypatch.setattr("bf6.inventory.run_inventory", lambda cfg, sources: {"clips": {}, "active": [], "writing": []})
    monkeypatch.setattr(N, "ensure", lambda cfg, clips, todo, rebuild: asked.append(rebuild) or True)
    monkeypatch.setattr(N, "available", lambda player: {1080: "b.png", 720: "a.png"})
    assert tool("find-name", "--rebuild") == "720p: a.png\n1080p: b.png"
    monkeypatch.setattr(N, "ensure", lambda *a, **k: False)
    with pytest.raises(SystemExit) as e:
        tool("find-name")
    assert asked == [True] and "Could not find" in e.value.code


def test_the_version_and_an_analysis_by_default(tool, monkeypatch, capsys):
    monkeypatch.setattr(run, "cmd_analyse", lambda argv, ask=False: run.log(f"analyse {argv}"))
    assert tool("--stage", "4") == "analyse ['--stage', '4']"
    tool("--version")
    assert capsys.readouterr().out.startswith("bf6-shorts ")
