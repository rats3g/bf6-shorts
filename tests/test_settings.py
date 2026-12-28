"""The clip folders and the player's name, asked for on the home page (bf6/settings.py), and reading a name
that isn't known yet (names.suggest)."""
from __future__ import annotations

import os
import shutil
import threading
import time

import numpy as np
import pytest
import yaml

from bf6 import home as H
from bf6 import names as N
from bf6 import settings as SE
from bf6.serving import Refused
from bf6.util import DEFAULTS, ROOT, load_config
from conftest import REPO, wait_until
from dev.synthetic import feed_clip
from test_home import call, clean, data, jobs, server  # noqa: F401  (fixtures)

EXAMPLE = (REPO / "config.example.yaml").read_text(encoding="utf-8")


@pytest.fixture
def config():
    """config.yaml as the first run makes it."""
    clean()
    (ROOT / "config.yaml").write_text(EXAMPLE, encoding="utf-8")
    yield ROOT / "config.yaml"
    clean()


@pytest.fixture
def pc(monkeypatch, tmp_path):
    """pc(folder, *files): makes a folder of videos in this user's Videos."""
    top = tmp_path / "Videos"
    top.mkdir()
    monkeypatch.setenv("BF6_VIDEOS", str(top))

    def make(folder, *files):
        (top / folder).mkdir(parents=True, exist_ok=True)
        for i, f in enumerate(files):
            (top / folder / f).write_bytes(b"x")
            os.utime(top / folder / f, (time.time() - 3600 - i,) * 2)
        return (top / folder).as_posix()
    return make


# ---------------------------------------------------------------- the default sound
def test_the_default_tracks_are_saved_and_taken_away(config):
    before = config.read_text(encoding="utf-8")
    assert "sound" not in SE.save("me", ["a"]) and "sound" not in SE.save("me", ["a"], [])      # nothing was set
    assert SE.save("me", ["a"], ["Battlefield", 4])["sound"] is True
    assert load_config()["audio_tracks"] == ["Battlefield", 4]
    text = config.read_text(encoding="utf-8")
    assert "sound" not in SE.save("me", ["a"], [4, "battlefield"]) and config.read_text(encoding="utf-8") == text
    SE.save("me", ["a"])                                 # a page that says nothing of them
    assert load_config()["audio_tracks"] == ["Battlefield", 4]
    assert SE.save("me", ["a"], [])["sound"] is True
    assert load_config()["audio_tracks"] == []
    kept = [line for line in before.splitlines() if line.startswith("#")]
    assert [line for line in config.read_text(encoding="utf-8").splitlines() if line.startswith("#")] == kept


@pytest.mark.parametrize("audio", ["Mic", [""], [0], [True], [None], {"a": 1}])
def test_what_are_no_tracks(config, audio):
    with pytest.raises(Refused):
        SE.save("me", ["a"], audio)


def test_the_tracks_to_pick_from(monkeypatch, tmp_path):
    have = {"new": ["Full Mix", "Mic", ""], "old": ["mic", "Same", "Same"], "one": ["Alone"]}
    for f in have:
        (tmp_path / f).write_bytes(b"x")
    monkeypatch.setattr(SE, "load_clips", lambda: {f: {"path": str(tmp_path / f), "recorded_at": f"2026-0{9 - i}"} for i, f in enumerate(have)})
    monkeypatch.setattr(SE.A, "tracks", lambda p: [{"n": i, "label": x} for i, x in enumerate(have[os.path.basename(p)], 1)])
    got = SE.audio_choices({"audio_tracks": ["MIC", "Gone"]})
    assert [(t["pick"], t["on"]) for t in got] == [("Full Mix", False), ("Mic", True), (3, False), (2, False), ("Gone", True)]
    monkeypatch.setattr(SE, "load_clips", dict)
    assert SE.audio_choices({}) == []


# ---------------------------------------------------------------- config.yaml
def test_both_are_written_and_the_rest_of_the_file_stays(config):
    got = SE.save("  NightOwl_77 ", ["C:/Users/me/Videos/Battlefield 6", "D:/More #1"])
    assert got == {"name": "NightOwl_77", "folders": ["C:/Users/me/Videos/Battlefield 6", "D:/More #1"], "renamed": ""}
    text = config.read_text(encoding="utf-8")
    cfg = load_config()
    assert (cfg["player_name"], cfg["clip_sources"]) == ("NightOwl_77", got["folders"])
    assert cfg["exclude"] == ["**/*_trimmed.mp4"] and cfg["moment_gap"] == 8
    comments = [line for line in EXAMPLE.splitlines() if "#" in line]
    assert [line for line in text.splitlines() if "#" in line and "More" not in line] == comments
    assert SE.save("rats3g", ["D:/More #1"])["renamed"] == "NightOwl_77"
    before = config.stat().st_mtime_ns
    assert SE.save("rats3g", ["D:/More #1"])["renamed"] == "" and config.stat().st_mtime_ns == before      # nothing to write


@pytest.mark.parametrize("name", ["12345", "007", "No", "null", "1e5", "a: b", "#1", "- x", "Jörg_77", "it's", "x" * 64])
def test_a_name_comes_back_as_it_was_typed(config, name):
    SE.save(name, ["clips/"])
    assert load_config()["player_name"] == name


@pytest.mark.parametrize("text", [
    "clip_sources: [a/, b/]   # mine\nplayer_name: Old  # me\nmoment_gap: 5\n",
    "clip_sources: a/\nplayer_name:\n",
    "moment_gap: 5",
    "",
    "{clip_sources: [a/], player_name: Old}\n",
    "player_name: Old\nclip_sources:\n- a/   # the first\n- b/",
    "clip_sources:   # where\n  - a/\n\n  # - off/\n  - b/\nmoment_gap: 5\n",
])
def test_however_the_file_is_written(text):
    want = {**(yaml.safe_load(text) or {}), "clip_sources": ["b/", "E:/new"], "player_name": "New One"}
    got = SE.with_setting(SE.with_setting(text, "clip_sources", want["clip_sources"]), "player_name", "New One")
    assert yaml.safe_load(got) == want
    if not text.startswith("{"):
        assert [c for c in ("# mine", "# me", "# where", "# - off/") if c in text and c not in got] == []


@pytest.mark.parametrize("name, folders, why", [
    ("", ["a"], "Type your name"), (" \u25b8 ", ["a"], "Type your name"), ("x" * 65, ["a"], "can't be a name"),
    ("a\x07b", ["a"], "can't be a name"), ("Игрок", ["a"], "letters a to z"), ("me", [], "Add the folder"), ("me", [" "], "Add the folder"),
    (None, ["a"], "Send a name"), ("me", "a", "Send a name"), ("me", [1], "Send a name")])
def test_what_isnt_saved(config, name, folders, why):
    with pytest.raises(Refused, match=why):
        SE.save(name, folders)
    assert config.read_text(encoding="utf-8") == EXAMPLE


def test_a_name_pasted_with_its_marker_and_a_folder_given_twice(config):
    got = SE.save("\u25b8 rats3g\n", ["clips/", "./clips", " clips "])
    assert got["name"] == "rats3g" and got["folders"] == ["clips/"]


# ---------------------------------------------------------------- folders
def test_the_folder_with_the_games_name_is_there_from_the_start(config, pc):
    pc("Holiday", "a.mp4", "b.mp4", "c.mp4")
    pc("NVIDIA/Desktop")
    game = pc("NVIDIA/Battlefield 6", "a.mp4", "a_trimmed.mp4", "notes.txt")
    replays = pc("Replays", "Battlefield 6 2026.01.07.mp4")
    pc(".hidden/Battlefield 6", "a.mp4")
    pc("NVIDIA/Battlefield 2042", "a.mp4")
    got = SE.look()
    assert got["name"] == "" and got["folders"] == [{"path": game, "clips": 1, "missing": False}]       # not the empty clips/
    assert [s["path"].split("/Videos/")[1] for s in got["suggested"]] == ["Replays", "Holiday", "NVIDIA/Battlefield 2042"]
    SE.save("Me", [replays, "E:/unplugged"])
    got = SE.look()          # from then on, what is set
    assert [(f["path"], f["clips"], f["missing"]) for f in got["folders"]] == [(replays, 1, False), ("E:/unplugged", 0, True)]
    assert game in [s["path"] for s in got["suggested"]]


def test_no_folder_is_guessed_without_the_games_name(config, pc):
    pc("Holiday", "a.mp4")
    got = SE.look()
    assert got["folders"] == [] and len(got["suggested"]) == 1
    (ROOT / "clips").mkdir()
    try:
        (ROOT / "clips" / "a.mp4").write_bytes(b"x")
        assert [f["path"] for f in SE.look()["folders"]] == DEFAULTS["clip_sources"]     # the default, once there's a clip in it
    finally:
        shutil.rmtree(ROOT / "clips")


def test_the_folder_picker(config, pc, tmp_path):
    game = pc("NVIDIA/Battlefield 6", "a.mp4", "b.mkv")
    pc("NVIDIA/.hidden")
    top = SE.browse(None)
    assert top["path"] == (tmp_path / "Videos").as_posix() and [f["name"] for f in top["folders"]] == ["NVIDIA"] and top["clips"] == 0
    nvidia = SE.browse(top["folders"][0]["path"])
    assert nvidia["folders"] == [{"name": "Battlefield 6", "path": game}] and nvidia["up"] == top["path"]
    assert SE.browse(game)["clips"] == 2
    assert SE.browse(f' "{game}/a.mp4" ')["path"] == game                  # a file's path, as Explorer copies it
    root = top
    while root["up"]:
        root = SE.browse(root["up"])
    assert root["up"] == "" and SE.browse("")["up"] is None and SE.browse("")["folders"]
    with pytest.raises(Refused, match="There is no folder"):
        SE.browse(game + "/nope")
    with pytest.raises(Refused, match="There is no folder"):
        SE.browse("a\0b")
    with pytest.raises(Refused):
        SE.browse(3)


# ---------------------------------------------------------------- the name in the clips
def read(text, conf, clip="a"):
    return N.Read(text, conf, clip, np.zeros((20, 90, 3), np.uint8))


def test_an_l_taken_for_another_sign(monkeypatch):
    line = N._Line(np.zeros((60, 300, 3), np.uint8), np.full((60, 300), 255, np.uint8), 20, 20)
    monkeypatch.setattr(N, "ocr_words", lambda img: [("'Night", 0, 0, 0, 0, 80.0), ("Ow!_|7.", 0, 0, 0, 0, 60.0)])
    got = N._read_any(line, 1.0, 20, "a")
    assert (got.text, got.conf) == ("Night Owl_l7", 0.6)


def test_misread_names_count_for_the_one_they_are():
    got = N._same_names([read("rats3g", 0.9), read("fats3g", 0.5), read("rats3g", 0.8, "b"), read("rats3qg", 0.4), read("NightOwl", 0.9), read("7 RAINE: FT", 0.1)])
    assert [(n["name"], n["reads"], n["clips"], n["sure"]) for n in got] == [("rats3g", 4, 2, True), ("NightOwl", 1, 1, False), ("7 RAINE: FT", 1, 1, False)]


def test_what_is_suggested(monkeypatch):
    reads = {}
    monkeypatch.setattr(N, "_lines", lambda path, *a: iter(reads[path]))
    monkeypatch.setattr(N, "_read_any", lambda line, s, mh, clip: line and read(*line, clip))
    monkeypatch.setattr(N, "marker_template", lambda h: np.zeros((20, 20), np.uint8))
    suggest = lambda: [n["name"] for n in N.suggest([(c, {"name": c, "height": 1080}) for c in reads], "none")]  # noqa: E731
    reads.update(a=[None, ("rats3g", 0.9), ("rats3g", 0.9)], b=[("Other_1", 0.8), ("Other_1", 0.7), ("x!", 0.2), ("x!", 0.2)])
    assert suggest() == ["rats3g", "Other_1"]            # no noise beside them
    reads = {"a": [("rats3g", 0.6)]}
    assert suggest() == ["rats3g"]                       # seen once: when it's all there is
    reads = {"a": [("rats3g", 0.3)]}
    assert suggest() == []
    reads = {c: [("rats3g", 0.9)] * 40 for c in "abc"} | {"d": None}        # sure by then: d isn't opened
    assert suggest() == ["rats3g"]


@pytest.mark.media
@pytest.mark.parametrize("height, sway", [(1080, 0), (720, 0), (1080, 5)])
def test_the_name_is_read_from_a_clip(config, monkeypatch, tmp_path, height, sway):
    monkeypatch.setattr(N, "ASSETS", REPO / "assets")
    config.write_text(EXAMPLE + "hwaccel: none\n", encoding="utf-8")
    lines = [(1, "team", "M250", "Friendly"), (2, "kill", "M4A1", "Waspinator"), (5, "death", "M250", "BadGuy42"), (8, "kill", "[M67]", "Colinw")]
    feed_clip(tmp_path / "new.mp4", 16, lines, "NightOwl77", height=height, sway=sway)
    (tmp_path / "notavideo.mp4").write_bytes(b"x" * 100)
    os.utime(tmp_path / "notavideo.mp4", (time.time() - 100,) * 2)
    seen = []
    got = SE.find_names([str(tmp_path)], lambda done, total: seen.append((done, total)))
    assert got["looked"] == 1 and seen == [(0, 1)]
    assert [n["name"] for n in got["names"]] == ["NightOwl77"]         # not a teammate, victim or weapon
    assert got["names"][0]["sure"] and got["names"][0]["picture"].startswith("data:image/jpeg;base64,")


@pytest.mark.media
def test_no_name_in_clips_without_kills(config, monkeypatch, tmp_path):
    monkeypatch.setattr(N, "ASSETS", REPO / "assets")
    config.write_text(EXAMPLE + "hwaccel: none\n", encoding="utf-8")
    feed_clip(tmp_path / "a.mp4", 6, [(1, "team", "M250", "Friendly")])
    assert SE.find_names([str(tmp_path), str(tmp_path / "gone")]) == {"looked": 1, "names": []}
    assert SE.find_names([]) == {"looked": 0, "names": []}


# ---------------------------------------------------------------- the home page's server
@pytest.fixture
def search(monkeypatch):
    """Searches that last until `go` is set; .asked: the folders of each."""
    class S:
        go, asked = threading.Event(), []

    def find(folders, progress):
        S.asked.append(folders)
        progress(1, 4)
        while not S.go.wait(0.02):
            if H.working.stop.asked:
                raise H.Stopped
        return {"looked": 4, "names": [{"name": "rats3g"}]}
    S.go, S.asked = threading.Event(), []
    monkeypatch.setattr(SE, "find_names", find)
    monkeypatch.setattr(H, "_found", {})
    yield S
    S.go.set()


def test_a_search_is_followed_and_another_takes_its_place(server, config, search):  # noqa: F811
    api = server + "api/settings"
    assert call(api + "/found", {})[1]["state"] == ""
    got = call(api + "/find-name", {"folders": ["a"]})[1]
    assert got["state"] == "running" and got["folders"] == ["a"]
    wait_until(lambda: call(api + "/found", {})[1]["clip"] == "clip 2 of 4", what="its progress")
    assert "names" not in call(server + "api/home")[1]["jobs"]
    first = H._found["job"]
    call(api + "/find-name", {"folders": ["b"]})
    assert first.state == "stopped"
    wait_until(lambda: search.asked == [["a"], ["b"]], what="the second search")       # it's answered before that begins
    search.go.set()
    got = wait_until(lambda: (g := call(api + "/found", {})[1])["state"] == "done" and g, what="the search")
    assert (got["folders"], got["looked"], got["names"]) == (["b"], 4, [{"name": "rats3g"}])
    assert call(api + "/find-name", {"folders": "a"})[0] == 409


def test_saving_stops_the_search_and_analyzes(server, config, search, monkeypatch):  # noqa: F811
    st = call(server + "api/home")[1]["config"]
    assert st["setup"] and "home page" in st["problem"]
    ran, go = [], threading.Event()
    monkeypatch.setattr(H, "analyse", lambda mode: (ran.append(load_config()["player_name"]), go.wait(10))[0])
    call(server + "api/settings/find-name", {"folders": ["a"]})
    assert call(server + "api/settings/save", {"name": "", "folders": ["a"]})[0] == 409
    code, got = call(server + "api/settings/save", {"name": "rats3g", "folders": ["a"]})
    assert code == 200 and got == {"name": "rats3g", "folders": ["a"], "renamed": "", "analyzing": True}
    assert H._found["job"].state == "stopped"
    st = call(server + "api/home")[1]["config"]
    assert not st["setup"] and st["problem"] == "" and (st["name"], st["folders"]) == ("rats3g", ["a"])
    wait_until(lambda: ran == ["rats3g"], what="the analysis")
    code, got = call(server + "api/settings/save", {"name": "other", "folders": ["a"]})
    assert code == 409 and "analysis has finished" in got["error"] and load_config()["player_name"] == "rats3g"
    assert H.JOBS.current["analyse"].anyway                # a button was pressed: not paused for a game
    go.set()


def test_an_analysis_that_was_first_is_the_one_asked_for(server, config, search, monkeypatch):  # noqa: F811
    """New recordings are analyzed by themselves (bf6/watch.py) from the moment the name is saved."""
    go, real = threading.Event(), SE.save
    monkeypatch.setattr(H, "analyse", lambda mode: go.wait(10))
    monkeypatch.setattr(SE, "save", lambda *a: (real(*a), H.start_analysis("new"))[0])
    code, got = call(server + "api/settings/save", {"name": "rats3g", "folders": ["a"]})
    assert code == 200 and got["analyzing"] is True and "why" not in got
    go.set()


def test_what_a_folder_holds_is_told_to_no_other_page(server, config):  # noqa: F811
    """Any page can make the browser GET an address here: a path of a network share in it would be opened."""
    for path in ("api/settings", "api/settings/browse?path=/", "api/settings/folder?path=/", "api/settings/found"):
        assert call(server + path)[0] == 404
    assert call(server + "api/settings/browse", {"path": "/"})[0] == 200


def test_a_broken_config_isnt_the_setups_to_mend(server, config):  # noqa: F811
    config.write_text("clip_sources: [a\nplayer_name: x", encoding="utf-8")
    st = call(server + "api/home")[1]["config"]
    assert "can't be read" in st["problem"] and st["setup"] is False
