"""A new short from the phone, and a short's look (bf6/phone.py): what it can be made of, that nothing but that
short's own folder changes, that no file on the PC can be named from a phone, and that what the phone switches off
comes back as it was."""
from __future__ import annotations

import json
import re

import cv2
import numpy as np
import pytest
import yaml

from bf6 import home as H
from bf6 import phone as PH
from bf6 import presets as PR
from bf6 import shorts as R
from bf6.util import RECIPES, ROOT, SHORTS, STYLES, atomic_write_json, read_json
from test_home import call, data, jobs, server, slow_builds  # noqa: F401  (fixtures)
from test_phone import access, cut, files, phone  # noqa: F401  (fixtures)

LOOK = {"style": "vertical-1080p", "changes": {}, "files": {}}
NEW = {"recipe": "all", "when": "all", "kills": 1, "weapons": "any", "name": "mine", **LOOK}


@pytest.fixture
def mine(phone):  # noqa: F811
    """The owner's own recipe and style: with music, an intro and a picture as watermark, in a folder of the PC."""
    d = ROOT / "work" / "private stuff"
    d.mkdir(parents=True, exist_ok=True)
    (d / "song.mp3").write_bytes(b"song")
    (d / "intro.mp4").write_bytes(b"film")
    cv2.imwrite(str(d / "logo.png"), np.full((20, 40, 4), 200, np.uint8))
    s = PR.defaults("style")
    s["title_cards"].update(enabled=True, font="Anton", size=90)
    s["audio"]["music"], s["intro"] = str(d / "song.mp3"), "work/private stuff/intro.mp4"
    s["overlays"]["watermark"] = {"text": "rats", "picture": str(d / "logo.png"), "opacity": 0.5}
    PR.save("style", "my-style", s, "Mine.", new=True)
    PR.save("recipe", "my-recipe", {"kills_min": 3, "weapons": ["P90"], "recorded": {"since": "2w"}, "style": "my-style"}, "Mine.", new=True)
    return d


def presets() -> dict:
    return {k: v for k, v in files().items() if k.startswith((str(RECIPES), str(STYLES)))}


def look(phone, name="a", **q):  # noqa: F811
    return phone.json("/api/look?" + "&".join(f"{k}={v}" for k, v in {"name": name, **q}.items()))[1]


def save(phone, got, name="a", **over):  # noqa: F811
    """Saves a look as the page does: all its changes, and every switch."""
    return phone.json("/api/look", {"name": name, "stamp": got["stamp"], "style": got["style"], "changes": got["changes"],
                                    "files": {k: f["on"] for k, f in got["files"].items()}, **over})


# ---------------------------------------------------------------- what to pick
def test_what_a_short_can_be_made_of(phone, mine):  # noqa: F811
    (RECIPES / "broken.yaml").write_text("kills_min: [", encoding="utf-8")
    st, got = phone.json("/api/start")
    by = {r["name"]: r for r in got["recipes"]}
    assert st == 200 and {"all", "multi-kills", "my-recipe"} <= set(by) and got["unreadable"] == ["broken"]
    r = by["my-recipe"]
    assert (r["about"], r["kills"], r["weapons"], r["own_time"], r["style"]) == ("Mine.", 3, ["P90"], True, "my-style")
    assert not by["all"]["own_time"] and re.fullmatch(r"my-recipe-\d{4}-\d\d-\d\d", r["suggest"])
    R.new_short(r["suggest"], "all", hint=False)
    again = {r["name"]: r["suggest"] for r in phone.json("/api/start")[1]["recipes"]}
    assert again["my-recipe"] == r["suggest"] + "-2"
    assert str(ROOT) not in json.dumps(got)


def test_a_suggested_name_is_one_a_short_can_have(data):  # noqa: F811
    for odd in ("(best) of!", "...", "x" * 90, "é tude"):
        assert R.check_name(PH._suggested(odd))


def count(phone, **q):  # noqa: F811
    st, got = phone.json("/api/count?" + "&".join(f"{k}={v}" for k, v in {"recipe": "all", "when": "all", **q}.items()))
    return got["moments"] if st == 200 else st


def test_counting_the_moments(phone, mine):  # noqa: F811
    assert count(phone) == 3 and count(phone, kills=3) == 2 and count(phone, kills=4) == 1 and count(phone, kills=6) == 0
    assert count(phone, weapons="P90") == 1 and count(phone, weapons="P90;M4A1") == 3 and count(phone, weapons="any") == 3
    assert count(phone, recipe="multi-kills") == 2 and count(phone, recipe="multi-kills", kills=1) == 3
    assert count(phone, recipe="my-recipe", kills=1, weapons="any") == 3            # all time, not the recipe's own two weeks
    for bad in ({"kills": 0}, {"kills": 100}, {"kills": "x"}, {"when": "5y"}, {"weapons": ";"}):
        assert count(phone, **bad) == 400, bad
    s = phone.json("/api/count?recipe=all&when=all&kills=3")[1]["sample"]
    assert (s["label"], s["from"], s["to"], s["kill_times"]) == ("triple", 7.0, 16.0, [10.0, 12.0, 14.0])
    assert str(ROOT) not in json.dumps(s)


def test_the_last_session(phone):  # noqa: F811
    assert phone.json("/api/start")[1]["session"] is None and count(phone, when="session") == 409       # no clip has a date
    clips = read_json(ROOT / "clips.json")
    clips["c1"]["recorded_at"], clips["c2"]["recorded_at"] = "2026-12-10T19:59:00", "2026-12-15T20:59:00"
    clips["later"] = {"name": "later.mp4", "path": "/x/later.mp4", "recorded_at": "2026-12-20T20:00:00"}       # without a kill
    atomic_write_json(ROOT / "clips.json", clips)
    assert phone.json("/api/start")[1]["session"] == {"from": "2026-12-15T21:00:00", "to": "2026-12-15T21:00:01"}
    assert count(phone, when="session") == 1
    phone.json("/api/make", {**NEW, "when": "session"})
    assert [m["id"] for m in R.select(R.load_short("mine")["recipe"])] == ["c2_1000"]


# ---------------------------------------------------------------- a new short
def test_a_new_short_holds_what_was_chosen(access, phone, mine):  # noqa: F811
    before, on_pc = presets(), call(access + "api/home")[1]["phone_changes"]
    st, got = phone.json("/api/make", {**NEW, "recipe": "my-recipe", "kills": 2, "weapons": "M4A1;P90", "when": "30d", "name": "  my first  ",
                                       "style": "my-style", "changes": {"output": {"crf": 24}, "punch_in": {"enabled": True}},
                                       "files": {"audio.music": False}})
    assert (st, got) == (200, {"name": "my first"})
    r = R.load_short("my first")["recipe"]
    assert (r["kills_min"], r["weapons"], r["style"], list(r["recorded"])) == (2, ["M4A1", "P90"], "my-style", ["from"])
    assert R.style_changes("my first") == {"output": {"crf": 24}, "punch_in": {"enabled": True}, "audio": {"music": None}}
    built = R.short_style("my first", r)
    assert built["title_cards"]["font"] == "Anton" and built["intro"] and built["overlays"]["watermark"]["picture"]      # the style's own
    assert presets() == before
    assert call(access + "api/home")[1]["phone_changes"] > on_pc                         # an open home page lists it
    assert phone.json("/api/short?name=my%20first")[0] == 200


def test_a_short_that_changes_nothing_follows_its_recipe_and_style(phone, mine):  # noqa: F811
    assert phone.json("/api/make", {"recipe": "my-recipe", "name": "same", "style": "my-style"})[0] == 200
    r = R.load_short("same")["recipe"]
    assert (r["kills_min"], r["weapons"], r["recorded"]) == (3, ["P90"], {"since": "2w"}) and not R.style_file("same").exists()


@pytest.mark.parametrize("name", ["a", "", None, 5, "..", "../x", "x/../../styles/x", "C:\\x", "con", "x" * 81, "a."])
def test_a_name_that_cannot_be(phone, name):  # noqa: F811
    before = files()
    assert phone.json("/api/make", {**NEW, "name": name})[0] == 409
    assert files() == before


# ---------------------------------------------------------------- no files of the PC
def test_a_phone_cannot_name_a_file(phone, mine):  # noqa: F811
    """Refused by the server, however it's written, for a new short and one that's there; also a file that exists."""
    song, before = str(mine / "song.mp3"), None
    save(phone, look(phone), changes={"output": {"crf": 20}})
    before, stamp = files(), look(phone)["stamp"]
    tries = []
    for path in PR.FILES:
        nest = lambda v, p=path: PR.nested({p: v})  # noqa: E731
        for v in (song, "work/private stuff/song.mp3", "nope.mp3", "\\\\server\\share\\x.png", "", None, True, [song], {"x": song}, {}):
            tries += [{"changes": nest(v)}, {"changes": {path: v}}]
        for v in (song, "", None, 1, [True], {"on": True}):
            tries.append({"files": {path: v}})
    tries += [{"changes": {"overlays": {"watermark": song}}}, {"changes": {"overlays": song}}, {"changes": {"audio": [song]}}, {"changes": song},
              {"changes": [song]}, {"changes": {"Intro": song}}, {"changes": {"music": song}}, {"files": song}, {"files": {"music": True}},
              {"changes": {"title_cards": {"margin": {"x": 1, "y": 2, "picture": song}}}}, {"changes": {"title_cards": {"font": {"file": song}}}}]
    for t in tries:
        st, got = phone.json("/api/look", {"name": "a", "stamp": stamp, **LOOK, **t})
        assert st == 400 and str(mine) not in got["error"], t
        assert phone.json("/api/make", {**NEW, **t})[0] == 400, t
    assert files() == before
    assert phone.json("/api/look", {"name": "a", "stamp": stamp, **LOOK, "files": {"audio.music": True}})[0] == 409       # none to switch on
    assert files() == before


def test_recipes_and_styles_only_by_their_names(phone, mine):  # noqa: F811
    """The tool's own finders take a path too."""
    before, stamp = files(), look(phone)["stamp"]
    for kind, folder, name in (("recipe", RECIPES, "all"), ("style", STYLES, "my-style")):
        f = folder / f"{name}.yaml"
        for bad in (str(f), f"{name}.yaml", f"../{folder.name}/{name}", f"../{folder.name}/{name}.yaml", name.upper(), "", None, 3, [name], "config"):
            assert phone.json("/api/make", {**NEW, kind: bad})[0] == 404, bad
            if kind == "style":
                assert phone.json("/api/look", {"name": "a", "stamp": stamp, **LOOK, "style": bad})[0] == 404, bad
            elif isinstance(bad, str) and bad:
                assert phone.json(f"/api/count?recipe={bad.replace(' ', '%20')}")[0] == 404, bad
    for p in ("..%2fmy-style", "logo", str(mine / "logo").replace("/", "%2f").replace(" ", "%20")):
        assert phone.ask(f"/picture/{p}.png").status == 404, p
    assert files() == before


def test_the_phone_sees_a_files_name_not_where_it_is(phone, mine):  # noqa: F811
    st, got = phone.json("/api/look?style=my-style")
    assert {k: (f["name"], f["on"], f["works"]) for k, f in got["files"].items()} == {
        "intro": ("intro.mp4", True, True), "audio.music": ("song.mp3", True, True), PR.PICTURE: ("logo.png", True, True)}
    assert "private stuff" not in json.dumps(got) and "picture" not in got["base"]["overlays"]["watermark"]
    r = phone.ask("/picture/my-style.png")
    assert r.headers["Content-Type"] == "image/png" and cv2.imdecode(np.frombuffer(r.body, np.uint8), -1).shape == (20, 40, 4)
    assert phone.ask("/picture/vertical-1080p.png").status == 404
    (STYLES / "my-style.yaml").write_text((STYLES / "my-style.yaml").read_text(encoding="utf-8") + 'later: "C:\\\\private stuff\\\\x"\n', encoding="utf-8")
    assert "private stuff" not in json.dumps(phone.json("/api/look?style=my-style")[1])       # a setting of another version


def test_a_file_that_is_gone_can_only_be_switched_off(phone, mine):  # noqa: F811
    (mine / "song.mp3").unlink()
    assert phone.json("/api/look?style=my-style")[1]["files"]["audio.music"]["works"] is False
    st, got = phone.json("/api/make", {**NEW, "style": "my-style"})
    assert st == 409 and "Music" in got["error"] and "private stuff" not in got["error"] and not (SHORTS / "mine").exists()
    assert phone.json("/api/make", {**NEW, "style": "my-style", "files": {"audio.music": False}})[0] == 200


# ---------------------------------------------------------------- saved recipes and styles stay as they are
def test_nothing_a_phone_sends_changes_a_recipe_or_a_style(phone, mine):  # noqa: F811
    """Every action it has, with names and settings of the recipes and styles, good and bad."""
    R.save_cutlist("a", [cut("c1_1000")])
    before = files()
    here = {k: v for k, v in before.items() if not k.startswith(str(SHORTS))}
    names = ["a", "all", "my-style", "my-recipe", "../styles/my-style", "../recipes/all", "../styles", str(STYLES / "my-style.yaml"), "fresh"]
    extra = [{}, {"kind": "style", "data": {"output": {"crf": 1}}, "about": "x", "new": True, "base": "my-style"},
             {"delete": True, "to": "styles/x.yaml", "save_as": "my-style"}, {"changes": {"output": {"crf": 1}, "title_cards": {"enabled": False}}}]
    done = 0
    for p in PH.Handler.POST:
        for n in names:
            for style in ("my-style", "vertical-1080p", "../styles/my-style"):
                for more in extra:
                    body = {**NEW, "id": "c1_1000", "cut": 0, "order": [0], "style": style, "recipe": "my-recipe", **more, "name": n}
                    if n == "a":
                        body["stamp"], body["rev"] = look(phone)["stamp"], phone.json("/api/short?name=a")[1]["rev"]
                    if p != "/api/build":
                        done += phone.json(p, body)[0] == 200
    assert done > 20 and R.style_changes("a") and (SHORTS / "fresh").is_dir()              # shorts did change
    assert {k: v for k, v in files().items() if not k.startswith(str(SHORTS))} == here
    assert {k: v[1] for k, v in presets().items()} == {k: v[1] for k, v in before.items() if k in presets()}


def test_there_is_no_other_way_to_the_recipes_and_styles(phone, mine):  # noqa: F811
    before = files()
    for p in ("/presets/api/save", "/presets/api/delete", "/api/style_save_as", "/api/style", "/api/picks", "/recipes/all.yaml", "/styles/my-style.yaml"):
        for kind in ("recipe", "style"):
            assert phone.json(p, {"kind": kind, "name": "my-style", "data": {}})[0] == 404, p
        assert phone.ask(p).status == 404
    assert files() == before


# ---------------------------------------------------------------- the look of a short that's there
def test_changing_a_shorts_look(access, phone, mine):  # noqa: F811
    before, got = presets(), look(phone)
    assert (got["style"], got["changes"], got["files"]) == ("vertical-1080p", {}, {}) and "my-style" in [s["name"] for s in got["styles"]]
    st, s = save(phone, got, changes={"output": {"framing": "blur"}, "overlays": {"kill_counter": {"enabled": True, "margin": {"x": 10, "y": 20}}}})
    assert st == 200 and s["name"] == "a"
    want = {"output": {"framing": "blur"}, "overlays": {"kill_counter": {"enabled": True, "margin": {"x": 10, "y": 20}}}}
    assert R.style_changes("a") == want == look(phone)["changes"]
    other = look(phone, style="my-style")                                    # another style: its settings, with this short's changes
    assert other["changes"] == want and other["base"]["title_cards"]["font"] == "Anton" and other["files"]["audio.music"]["on"]
    assert save(phone, other)[0] == 200
    assert R.load_short("a")["recipe"]["style"] == "my-style" and R.style_changes("a") == want
    assert save(phone, look(phone), changes={})[0] == 200 and R.style_changes("a") == {}      # back to the style
    assert presets() == before


def test_the_limits_are_those_of_the_pcs_form(access, phone):  # noqa: F811
    stamp = look(phone)["stamp"]
    for path, v in (("output.crf", 52), ("output.crf", -1), ("output.crf", ""), ("output.width", 1081), ("output.fps", 0), ("output.framing", "zoom"),
                    ("output.preset", "best"), ("transition.type", "../x"), ("transition.duration", 6), ("punch_in.zoom", 101), ("title_cards.font", "Comic Sans"),
                    ("title_cards.color", "red"), ("title_cards.position", "left"), ("title_cards.margin", {"x": -1, "y": 0}), ("title_cards.text", "{nope}"),
                    ("overlays.kill_counter.size", 401), ("audio.music_volume", 5), ("audio.duck", 2), ("audio.target_lufs", 0)):
        changes = PR.nested({path: v})
        pc, got = call(access + "short/a/api/style_changes", {"changes": changes}), phone.json("/api/look", {"name": "a", "stamp": stamp, **LOOK, "changes": changes})
        assert pc[0] == got[0] == 400, (path, v)
        if path != "title_cards.text":
            assert got[1] == pc[1], (path, v)
    for path, v in (("output.nope", 1), ("nope", 1), ("title_cards.text", "{label.__class__}"), ("title_cards.text", "{kills:>999999999}"), ("title_cards.text", "x" * 201)):
        assert phone.json("/api/look", {"name": "a", "stamp": stamp, **LOOK, "changes": PR.nested({path: v})})[0] == 400, (path, v)
    assert not R.style_file("a").exists()


def test_every_setting_of_the_form_can_be_set_except_files():
    """style.js' fields are the settings the phone may send: a new one there needs nothing here."""
    js = (H.WEB / "style.js").read_text(encoding="utf-8")
    form = set(re.findall(r'data-k="([\w.]+)"', js)) | {"overlays.watermark." + k for k in re.findall(r'data-w="([\w.]+)"', js)}
    form = {re.sub(r"\.margin\.[xy]$", ".margin", p) for p in form}
    assert form == PR.STYLE_PATHS - {PR.WATERMARK} and set(PR.FILES) < form


def test_switching_off_what_is_the_shorts_own_and_on_again(access, phone, mine):  # noqa: F811
    """Its music, intro and watermark were set on the PC for this short: once off, only the short remembers them."""
    own = {"audio": {"music": str(mine / "song.mp3")}, "intro": "work/private stuff/intro.mp4", "future": {"glow": 2},
           "overlays": {"watermark": {**PR.WATERMARK_DEFAULTS, "picture": str(mine / "logo.png"), "picture_size": 222, "position": "top"}}}
    assert call(access + "short/a/api/style_changes", {"changes": own})[0] == 200
    was, got = R.style_changes("a"), look(phone)
    assert all(f["on"] for f in got["files"].values()) and len(got["files"]) == 3 and "private stuff" not in json.dumps(got)
    off = {"files": {"audio.music": False, "intro": False}, "changes": {"overlays": {"watermark": None}}}
    assert save(phone, got, **off)[0] == 200
    assert R.style_changes("a") == {"future": {"glow": 2}}
    got = look(phone)
    assert [f["on"] for k, f in got["files"].items() if k != PR.PICTURE] == [False, False]
    assert got["watermark"]["picture_size"] == 222 and "private stuff" not in json.dumps(got)
    assert save(phone, got)[0] == 200 and len(look(phone)["files"]) == 3                 # saved again as it is: still remembered
    got = look(phone)
    on = {"files": {k: True for k in got["files"]}, "changes": {"overlays": {"watermark": got["watermark"]}}}
    assert save(phone, got, **on)[0] == 200
    assert R.style_changes("a") == was and not R.switched_off_file("a").exists()
    # The picture alone, with the watermark's text in its place.
    got = look(phone)
    got["changes"]["overlays"]["watermark"]["text"] = "rats"
    assert save(phone, got, files={PR.PICTURE: False, "audio.music": True, "intro": True})[0] == 200
    assert R.style_changes("a")["overlays"]["watermark"]["picture"] is None
    assert phone.ask("/picture/vertical-1080p.png?short=a").status == 200 and look(phone)["files"][PR.PICTURE]["on"] is False
    assert save(phone, look(phone), files={PR.PICTURE: True})[0] == 200
    assert R.style_changes("a")["overlays"]["watermark"]["picture"] == str(mine / "logo.png")


def test_switching_off_what_the_style_has(phone, mine):  # noqa: F811
    save(phone, look(phone, style="my-style"), files={"audio.music": False, "intro": True, PR.PICTURE: True})
    assert R.style_changes("a") == {"audio": {"music": None}} and not R.switched_off_file("a").exists()      # it's in the style
    assert look(phone)["files"]["audio.music"] == {"name": "song.mp3", "on": False, "works": True}
    got = look(phone, style="vertical-1080p")
    assert "audio.music" not in got["files"]                                                       # another style has none
    assert save(phone, look(phone), files={"audio.music": True})[0] == 200 and R.style_changes("a") == {}


def test_a_look_changed_on_the_pc_meanwhile_stays(access, phone):  # noqa: F811
    got = look(phone)
    assert call(access + "short/a/api/style_changes", {"changes": {"output": {"crf": 20}}})[0] == 200
    st, said = save(phone, got, changes={"output": {"crf": 30}})
    assert st == 409 and "on the PC" in said["error"] and R.style_changes("a") == {"output": {"crf": 20}}
    # And the other way round: a review page that was open before.
    page = call(access + "short/a/api/state")[1]
    save(phone, look(phone), changes={"output": {"crf": 30}})
    old = {"changes": {}, "phone_changes": page["phone_changes"]}
    st, said = call(access + "short/a/api/style_changes", old)
    assert st == 409 and said["phone"] and R.style_changes("a") == {"output": {"crf": 30}}


def test_not_while_it_builds(phone, slow_builds):  # noqa: F811
    R.save_cutlist("a", [cut("c1_1000")])
    got = look(phone)
    phone.json("/api/build", {"name": "a"})
    assert save(phone, got, changes={"output": {"crf": 30}})[0] == 409 and not R.style_file("a").exists()
    slow_builds.finish("a")


def test_a_shorts_style_that_cannot_be_read_says_so_without_a_path(phone):  # noqa: F811
    R.style_file("a").write_text("output: [", encoding="utf-8")
    st, got = phone.json("/api/look?name=a")
    assert st == 409 and "on the PC" in got["error"] and str(ROOT) not in got["error"]


def test_what_was_switched_off_is_in_a_backup():
    from bf6 import backup as BK
    assert R.switched_off_file("a").name in BK.SHORT_HAND


def test_settings_one_by_one():
    s = PR.defaults("style")
    assert PR.nested(PR.flat(s)) == s and yaml.safe_dump(s) and PR.flat({"a": {"margin": {"x": 1}}, "b": {}}) == {"a.margin": {"x": 1}, "b": {}}


# ---------------------------------------------------------------- a sequel
def test_a_sequel_keeps_the_look(phone, mine):  # noqa: F811
    got = look(phone)
    assert save(phone, got, style="my-style", changes={"title_cards": {"size": 70}})[0] == 200
    R.save_cutlist("a", [cut("c1_1000")])
    phone.json("/api/skip", {"name": "a", "id": "c1_4000"})
    before = files()
    assert phone.json("/api/make-sequel", {"name": "a"}) == (409, {"error": "Build this short first, then start its sequel"})
    assert files() == before
    assert phone.json("/api/short?name=a")[1]["sequels"] == []

    R.video("a").write_bytes(b"mp4")
    # The short's own music, switched off there: it can be switched on again in the sequel too.
    R.switched_off_file("a").write_text('{"audio.music": "own.mp3"}', encoding="utf-8")
    kept = {k: v for k, v in files().items()}
    assert phone.json("/api/make-sequel", {"name": "a"}) == (200, {"name": "a 2"})
    assert {k: v for k, v in files().items() if k in kept} == kept                    # the first one stays as it was
    for f in (R.style_file, R.switched_off_file):
        assert f("a 2").read_text(encoding="utf-8") == f("a").read_text(encoding="utf-8")
    now = look(phone, "a%202")
    assert (now["style"], now["changes"]["title_cards"]["size"]) == ("my-style", 70)
    s = phone.json("/api/short?name=a%202")[1]
    assert ([m["id"] for m in s["moments"]], s["cuts"], s["skipped"], s["built"]) == (["c2_1000"], [], 1, None)
    assert phone.json("/api/short?name=a")[1]["sequels"] == ["a 2"]
    assert {x["name"]: x["sequels"] for x in phone.json("/api/shorts")[1]["shorts"]} == {"a": ["a 2"], "a 2": []}


def test_no_sequel_without_moments_left(phone):  # noqa: F811
    R.save_cutlist("a", [cut(i) for i in ("c1_1000", "c1_4000", "c2_1000")])
    R.video("a").write_bytes(b"mp4")
    st, got = phone.json("/api/make-sequel", {"name": "a"})
    assert st == 409 and "No moments left" in got["error"] and not R.short_dir("a 2").exists()


def test_a_renamed_short_still_leads_to_its_sequel(phone):  # noqa: F811
    R.save_cutlist("a", [cut("c1_1000")])
    R.video("a").write_bytes(b"mp4")
    assert phone.json("/api/make-sequel", {"name": "a"})[1] == {"name": "a 2"}
    assert phone.json("/api/rename", {"name": "a", "to": "friday"})[1]["sequels"] == ["a 2"]
    assert phone.json("/api/rename", {"name": "a 2", "to": "saturday"})[0] == 200
    assert phone.json("/api/short?name=friday")[1]["sequels"] == ["saturday"]
