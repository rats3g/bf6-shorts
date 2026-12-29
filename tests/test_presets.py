"""Recipes and styles made and edited on the page (bf6/presets.py): read with every setting,
checked, written back with comments, without changing what a short gets or how it is built."""
from __future__ import annotations

import json
import re
import shutil

import cv2
import numpy as np
import pytest
import yaml

from bf6 import build as B
from bf6 import presets as P
from bf6 import shorts as R
from bf6.util import RECIPES, ROOT, STYLES
from conftest import REPO


@pytest.fixture
def lib():
    """The shipped recipes and styles in the tests' data folder, removed again afterwards."""
    for d in ("recipes", "styles", "shorts"):
        shutil.rmtree(ROOT / d, ignore_errors=True)
    shutil.copytree(REPO / "recipes", RECIPES)
    shutil.copytree(REPO / "styles", STYLES)
    yield ROOT
    for d in ("recipes", "styles", "shorts"):
        shutil.rmtree(ROOT / d, ignore_errors=True)


def leaves(d: dict, pre: str = ""):
    for k, v in d.items():
        if isinstance(v, dict) and v:
            yield from leaves(v, f"{pre}{k}.")
        else:
            yield f"{pre}{k}", v


def get(d: dict, path: str):
    for k in path.split("."):
        d = d[k]
    return d


@pytest.mark.parametrize("kind, folder", [("recipe", "recipes"), ("style", "styles")])
def test_saving_a_shipped_file_unchanged_keeps_every_setting(lib, kind, folder):
    for f in sorted((ROOT / folder).glob("*.yaml")):
        before, about = R.load_yaml(f), R.about(f)
        item = P.read(kind, f.stem)
        assert item["problem"] == "" and item["about"] == about
        P.save(kind, f.stem, item["data"], item["about"])
        after = R.load_yaml(f)
        assert R.about(f) == about
        for path, v in leaves(before):
            assert get(after, path) == v, f"{f.name}: {path}"
        assert after == item["data"]                          # and nothing else but the defaults


def test_a_recipe_with_plain_dates_can_be_edited(lib):
    want = {"from": "2026-12-01", "to": "2026-12-02"}
    (RECIPES / "dated.yaml").write_text("recorded: {from: 2026-12-01, to: 2026-12-02}\nkills_min: 2\n", encoding="utf-8")
    item = json.loads(json.dumps(P.read("recipe", "dated")))              # as the page gets it
    assert (item["problem"], item["data"]["recorded"]) == ("", want)
    P.save("recipe", "dated", {**item["data"], "kills_min": 3})
    assert P.read("recipe", "dated")["data"]["recorded"] == want


def test_a_saved_file_says_what_each_setting_does(lib):
    item = P.read("style", "vertical-1080p")
    P.save("style", "vertical-1080p", item["data"], "Mine.")
    text = (STYLES / "vertical-1080p.yaml").read_text(encoding="utf-8")
    assert text.startswith("# Mine.\noutput:\n  width: 1080\n  height: 1920\n")
    assert "  crf: 18               # lower = better quality, bigger file\n" in text
    assert "  #   fit        whole frame with black bars\n  framing: crop\n" in text
    assert "    margin: {x: 48, y: 48}\n" in text
    item = P.read("recipe", "marauders")
    P.save("recipe", "marauders", item["data"], item["about"])
    text = (RECIPES / "marauders.yaml").read_text(encoding="utf-8")
    assert "order: kills_desc       # chronological | newest | kills_desc | kills_asc | confidence | weapon | streak_desc\n" in text
    assert "streak_min: 0           # kills in the same life (the kill streak); 0 = any\n" in text
    assert "recorded: {}            # {} for any time" in text


def test_missing_settings_are_the_builds_defaults(lib):
    """Writing out a setting a file left out must not change the short."""
    seg = {"in": 10.0, "out": 16.0, "label": "triple", "kills": 3, "weapons": "M4A1", "kill_times": [12.0, 13.0, 14.0]}
    for given in ({}, {"title_cards": {"enabled": True}}, {"overlays": {"kill_counter": {"enabled": True}}},
                  {"output": {"width": 1080, "height": 1920}}, {"output": {"width": 1080, "height": 1920, "framing": "crop-feed"}},
                  {"output": {"width": 1080, "height": 1920, "framing": "crop-medals"}}):
        full = P.normalized("style", P.merged(P.defaults("style"), given))
        out = full["output"]
        W, H = out["width"], out["height"]
        assert B.cut_filters(full, seg, 60, W, H, True) == B.cut_filters(given, seg, 60, W, H, True), given
    assert B.parse_transition("", {}) == B.parse_transition("", P.defaults("style"))
    recipe = P.defaults("recipe")
    m = {"kill_times": "12.00;14.00", "clip": "c", "recorded_at": "2026-12-01T20:00:00", "kills": 2, "min_confidence": "0.5",
         "weapons": "M4A1"}
    assert R.default_in_out(recipe, m, {}) == R.default_in_out({}, m, {})
    assert R.matches(recipe, m) == R.matches({}, m) and R.order_of(recipe) == R.order_of({})


def test_a_new_recipe(lib):
    data = {**P.defaults("recipe"), "kills_min": 3, "streak_min": 8, "weapons": ["P90", " scw-10 ", "P90"], "order": "newest",
            "recorded": {"since": "2w"}, "padding": {"before": 2.5, "after": "1"}, "style": "VERTICAL-4K"}
    assert P.save("recipe", "smg-triples", data, "  SMG   triples. ", new=True)["name"] == "smg-triples"
    r = R.load_yaml(RECIPES / "smg-triples.yaml")
    assert r == {"recorded": {"since": "2w"}, "kills_min": 3, "streak_min": 8, "weapons": ["P90", "scw-10"], "confidence_min": 0,
                 "order": "newest", "padding": {"before": 2.5, "after": 1}, "end_before_death": False, "leave_out_quiet": False,
                 "style": "vertical-4k"}
    assert R.about(RECIPES / "smg-triples.yaml") == "SMG triples."
    assert any(x["name"] == "smg-triples" for x in R.recipes())
    R.new_short("week", "smg-triples", hint=False)                     # New short can use it
    with pytest.raises(P.Invalid, match="There is already a recipe called 'smg-triples'"):
        P.save("recipe", "SMG-Triples", data, new=True)
    with pytest.raises(P.Invalid, match="No recipe called 'nope'"):
        P.save("recipe", "nope", data)


def test_a_new_style_from_another_keeps_its_settings(lib):
    (STYLES / "vertical-1080p.yaml").write_text((STYLES / "vertical-1080p.yaml").read_text(encoding="utf-8")
                                                + "future: {glow: 2}\n", encoding="utf-8")
    item = P.read("style", "vertical-1080p")
    data = item["data"]
    del data["future"]                                                # the page doesn't show it
    data["overlays"]["watermark"] = {"text": " rats3g ", "position": "top-left", "margin": {"x": 48, "y": 200}, "size": 36,
                                     "opacity": 0.6}
    data["transition"] = {"type": "fade", "duration": 0.25}
    P.save("style", "shorts-mark", data, "With my name.", new=True, base="vertical-1080p")
    s = R.find_style("shorts-mark")
    assert s["future"] == {"glow": 2} and s["output"]["framing"] == "crop" and s["transition"]["type"] == "fade"
    assert s["overlays"]["watermark"] == {**P.WATERMARK_DEFAULTS, "text": "rats3g", "position": "top-left",
                                          "margin": {"x": 48, "y": 200}, "size": 36, "opacity": 0.6}
    assert R.find_style("vertical-1080p")["transition"]["type"] == "cut"  # the original as it was
    data["overlays"]["watermark"] = None
    P.save("style", "shorts-mark", data)
    assert R.find_style("shorts-mark")["overlays"]["watermark"] is None


def test_hand_written_shorthands_read_as_the_page_shows_them(lib):
    (STYLES / "old.yaml").write_text("# Old.\noutput: null\ntitle_cards: {enabled: true, margin: 20}\n"
                                     "overlays: {kill_counter: {enabled: true, mode: reel}, watermark: {text: me, margin: 10}}\n",
                                     encoding="utf-8")
    d = P.read("style", "old")["data"]
    assert d["output"] == P.STYLE_DEFAULTS["output"]
    assert d["title_cards"]["margin"] == {"x": 20, "y": 20}
    assert d["overlays"]["kill_counter"]["mode"] == "short"
    assert d["overlays"]["watermark"] == {**P.WATERMARK_DEFAULTS, "text": "me", "margin": {"x": 10, "y": 10}}


def test_a_font_a_color_and_a_picture_are_saved(lib):
    cv2.imwrite(str(ROOT / "logo.png"), np.zeros((4, 4, 3), np.uint8))
    data = P.read("style", "vertical-1080p")["data"]
    data["title_cards"].update(font="Bebas Neue", color="#FFD54A")
    data["overlays"]["kill_counter"]["color"] = None           # as '#fff' without quotes is read
    data["overlays"]["watermark"] = {"text": "", "picture": ' "logo.png" ', "picture_size": 90}
    P.save("style", "mine", data, new=True)
    s = R.find_style("mine")
    assert (s["title_cards"]["font"], s["title_cards"]["color"]) == ("Bebas Neue", "#ffd54a")
    assert s["overlays"]["kill_counter"]["color"] == "#ffffff"
    assert s["overlays"]["watermark"] == {**P.WATERMARK_DEFAULTS, "picture": "logo.png", "picture_size": 90}
    assert P.read("style", "mine")["data"] == s
    (ROOT / "logo.png").unlink()


def test_an_unreadable_file_opens_with_defaults_and_saving_replaces_it(lib):
    (RECIPES / "broken.yaml").write_text("kills_min: [3\n", encoding="utf-8")
    item = P.read("recipe", "broken")
    assert item["problem"].startswith("broken.yaml can't be read") and item["data"] == P.defaults("recipe")
    P.save("recipe", "broken", {**item["data"], "kills_min": 4})
    assert R.load_yaml(RECIPES / "broken.yaml")["kills_min"] == 4


@pytest.mark.parametrize("kind, path, value, error", [
    ("recipe", "kills_min", 0, "Kills at least must be between 1 and 99"),
    ("recipe", "kills_min", 2.5, "Kills at least must be a whole number"),
    ("recipe", "kills_min", "", "Kills at least must be a number"),
    ("recipe", "streak_min", -1, "Kill streak at least must be between 0 and 999"),
    ("recipe", "confidence_min", 2, "Confidence at least must be between 0 and 1"),
    ("recipe", "order", "random", "Order must be one of: chronological"),
    ("recipe", "weapons", [], "Pick at least one weapon"),
    ("recipe", "recorded", {"since": "yesterday"}, "Recorded within: a number and h, d or w"),
    ("recipe", "recorded", {"since": "2d", "from": "2026-12-01"}, "not both"),
    ("recipe", "recorded", {"from": "soon"}, "Recorded from: 'soon' isn't a date"),
    ("recipe", "recorded", {"from": "2026-12-03", "to": "2026-12-02"}, "no moment can match"),
    ("recipe", "recorded", {"since": "99999999d"}, "Recorded within: 99999999d is too long"),
    ("recipe", "padding.after", -1, "Seconds after the last kill must be between 0 and 60"),
    ("recipe", "style", "nope", "No style called 'nope'"),
    ("style", "output.width", 1081, "Width and height must be even numbers"),
    ("style", "output.crf", 60, "Quality (crf) must be between 0 and 51"),
    ("style", "output.medals_width", 0, "Medals width must be between 0.1 and 1"),
    ("style", "output.framing", "stretch", "Framing must be one of: crop, blur, crop-feed, crop-medals, fit"),
    ("style", "output.preset", "turbo", "Encoder preset must be one of"),
    ("style", "transition.type", "fade; rm", "Transition: an ffmpeg xfade name, or cut"),
    ("style", "punch_in.zoom", 0, "Punch-in zoom must be between 1 and 100"),
    ("style", "punch_in.duration", "", "Punch-in length must be a number"),
    ("style", "title_cards.text", "{label} {streak}", "Title card text: unknown {streak}"),
    ("style", "title_cards.text", "{", "Title card text: write { and } only around"),
    ("style", "title_cards.position", "left", "Title card position must be one of: top-left"),
    ("style", "overlays.kill_counter.mode", "always", "Kill counter counts must be one of: cut, short"),
    ("style", "overlays.kill_counter.margin", {"x": -1, "y": 0}, "Kill counter margin (x) must be between 0 and 2000"),
    ("style", "audio.target_lufs", 0, "Loudness must be between -40 and -5"),
    ("style", "audio.music", "music/none.mp3", "Music: no file music/none.mp3"),
    ("style", "intro", "C:/nope/intro.mp4", "Intro: no file C:/nope/intro.mp4"),
    ("style", "title_cards.font", "Comic Sans", "Title card font must be one of: Standard, Roboto"),
    ("style", "title_cards.color", "red", "Title card color must be written like #ffd54a"),
    ("style", "overlays.kill_counter.color", "#fff", "Kill counter color must be written like #ffd54a"),
    ("style", "overlays.watermark", {"picture": "C:/nope/logo.png"}, "Watermark picture: no file C:/nope/logo.png"),
    ("style", "overlays.watermark", {"picture": "logo.svg"}, "Watermark picture: logo.svg isn't a PNG, JPG, WebP or BMP picture"),
    ("style", "overlays.watermark", {"text": "me", "color": "blue"}, "Watermark color must be written like #ffd54a"),
])
def test_settings_that_cant_be_saved_say_why(lib, kind, path, value, error):
    name = "all" if kind == "recipe" else "vertical-1080p"
    f = (RECIPES if kind == "recipe" else STYLES) / f"{name}.yaml"
    before = f.read_text(encoding="utf-8")
    data = P.read(kind, name)["data"]
    d = data
    *parents, last = path.split(".")
    for k in parents:
        d = d[k]
    d[last] = value
    with pytest.raises(P.Invalid, match=re.escape(error)):
        P.save(kind, name, data)
    assert f.read_text(encoding="utf-8") == before                    # nothing written


def test_clips_inside_the_data_folder(lib):
    (ROOT / "music").mkdir(exist_ok=True)
    (ROOT / "music" / "track.mp3").write_bytes(b"x")
    data = P.read("style", "vertical-1080p")["data"]
    data["audio"]["music"] = " music/track.mp3 "
    data["intro"] = ""
    P.save("style", "vertical-1080p", data)
    s = R.find_style("vertical-1080p")
    assert s["audio"]["music"] == "music/track.mp3" and s["intro"] is None
    shutil.rmtree(ROOT / "music")


@pytest.mark.parametrize("name, ok", [("smg-triples", True), ("v1.2", True), ("A_b", True), ("x.yaml", True),
                                      ("two words", False), ("../up", False), ("-x", False), ("", False), ("é", False),
                                      ("con", False), ("AUX.yaml", False), ("nul.x", False), ("console", True)])
def test_names(name, ok):
    if ok:
        assert P.check_name(name) == name.removesuffix(".yaml")
    else:
        with pytest.raises(P.Invalid):
            P.check_name(name)


def test_delete_only_what_nothing_uses(lib):
    with pytest.raises(P.Invalid, match="Style 'vertical-1080p' is used by recipes all, kill-streaks, kill-streaks-10, "
                                        "marauders, multi-kills: pick another style there first"):
        P.delete("style", "vertical-1080p")
    R.new_short("mine", "all", style="vertical-4k", hint=False)
    with pytest.raises(P.Invalid, match="Style 'vertical-4k' is used by short mine"):
        P.delete("style", "vertical-4k")
    assert P.users("vertical-2k") == {"recipes": [], "shorts": [], "automations": []}
    data = P.read("style", "vertical-2k")["data"]
    P.save("style", "spare", data, new=True)
    P.delete("style", "spare")
    assert not (STYLES / "spare.yaml").exists()
    P.delete("recipe", "marauders")                                   # shorts keep their own copy
    assert not (RECIPES / "marauders.yaml").exists()
    with pytest.raises(P.Invalid, match="No recipe called 'marauders'"):
        P.delete("recipe", "marauders")


def test_listing(lib):
    got = P.listing()
    assert [r["name"] for r in got["recipes"]] == ["all", "kill-streaks", "kill-streaks-10", "marauders", "multi-kills"]
    assert [s["name"] for s in got["styles"]] == ["vertical-1080p", "vertical-2k", "vertical-4k"]
    v = next(s for s in got["styles"] if s["name"] == "vertical-1080p")
    assert v["users"] == {"recipes": ["all", "kill-streaks", "kill-streaks-10", "marauders", "multi-kills"], "shorts": [], "automations": []}
    assert got["orders"]["kills_desc"] == "Most kills" and "crop-feed" in got["framings"]
    assert yaml.safe_load(P.dump("style", got["defaults"]["style"])) == P.STYLE_DEFAULTS


def test_the_shipped_recipes_and_styles(lib):
    """Shorts are vertical: every shipped style is portrait and adds nothing on top of the game."""
    want = {"all": (1, 0, "chronological"), "multi-kills": (2, 0, "chronological"),
            "kill-streaks": (1, 2, "chronological"), "marauders": (5, 0, "kills_desc"),
            "kill-streaks-10": (1, 10, "streak_desc")}
    got = {r: P.read("recipe", r)["data"] for r in want}
    assert {r: (d["kills_min"], d["streak_min"], d["order"]) for r, d in got.items()} == want
    assert {d["style"] for d in got.values()} == {R.DEFAULT_STYLE} == {P.RECIPE_DEFAULTS["style"]}
    sizes = {}
    for s in R.styles():
        d = P.read("style", s["name"])["data"]
        sizes[s["name"]] = (d["output"]["width"], d["output"]["height"])
        assert d["transition"]["type"] == "cut" and d["intro"] is None and d["outro"] is None
        assert not d["punch_in"]["enabled"] and not d["title_cards"]["enabled"] and not d["overlays"]["kill_counter"]["enabled"]
        assert d["overlays"]["watermark"] is None and d["audio"]["music"] is None
    assert sizes == {"vertical-1080p": (1080, 1920), "vertical-2k": (1440, 2560), "vertical-4k": (2160, 3840)}
    out = P.STYLE_DEFAULTS["output"]
    assert out["height"] > out["width"]


def test_a_retired_style_stands_for_its_replacement(lib):
    """An update removes the old styles you didn't edit; shorts made with them still build."""
    R.new_short("old", "all", hint=False)
    f = R.short_dir("old") / "recipe.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("style: vertical-1080p", "style: shorts-plain"), encoding="utf-8")
    assert R.find_style("shorts-plain") == R.find_style("vertical-1080p")
    assert "old" in P.users("vertical-1080p")["shorts"]
    (STYLES / "shorts-plain.yaml").write_text("# Mine, edited.\noutput: {width: 720, height: 1280}\n", encoding="utf-8")
    assert R.find_style("shorts-plain")["output"]["width"] == 720          # one you kept is used
    assert "old" not in P.users("vertical-1080p")["shorts"]
    with pytest.raises(SystemExit, match="No style 'nope'"):
        R.find_style("nope")


# ---------------------------------------------------------------- one short's own changes
@pytest.fixture
def short(lib):
    d = R.short_dir("s")
    d.mkdir(parents=True)
    (d / "recipe.yaml").write_text("style: vertical-1080p\n", encoding="utf-8")
    return "s"


def recipe(name):
    return R.load_short(name)["recipe"]


def test_a_shorts_changes_go_on_top_of_its_style(short):
    before = (STYLES / "vertical-1080p.yaml").read_text(encoding="utf-8")
    assert R.short_style(short, recipe(short)) == R.find_style("vertical-1080p")    # same cuts as other shorts
    own = P.save_for_short(short, recipe(short), {
        "output": {"framing": "blur", "crf": 18}, "title_cards": {"enabled": True, "margin": {"x": 48, "y": 300}},
        "overlays": {"watermark": {"text": "me"}}})
    # Only what differs is written (crf is the style's), and a watermark is complete.
    assert own == {"output": {"framing": "blur"}, "title_cards": {"enabled": True, "margin": {"x": 48, "y": 300}},
                   "overlays": {"watermark": {**P.WATERMARK_DEFAULTS, "text": "me"}}}
    assert yaml.safe_load(R.style_file(short).read_text(encoding="utf-8")) == own
    assert (STYLES / "vertical-1080p.yaml").read_text(encoding="utf-8") == before

    # Another style keeps the changes, and what the short doesn't change follows it.
    R.set_style(short, "vertical-4k")
    st = R.short_style(short, recipe(short))
    assert (st["output"]["width"], st["output"]["framing"], st["title_cards"]["size"]) == (2160, "blur", 48)

    assert P.save_for_short(short, recipe(short), {}) == {}
    assert R.short_style(short, recipe(short)) == R.find_style("vertical-4k")


def test_an_empty_style_in_a_recipe_is_the_usual_one(short, monkeypatch):
    """`style:` with nothing after it: the page showed the usual style, but the build said "No style None"."""
    (R.short_dir(short) / "recipe.yaml").write_text("style:\n", encoding="utf-8")
    (RECIPES / "plain.yaml").write_text("style:   # none\n", encoding="utf-8")
    monkeypatch.setattr(B, "load_moments", lambda: [])
    assert B.plan_short(short)["style"] == R.find_style(R.DEFAULT_STYLE)
    assert P.for_short(short, recipe(short))["problem"] == ""
    assert next(r["style"] for r in R.recipes() if r["name"] == "plain") == R.DEFAULT_STYLE
    used = P.users(R.DEFAULT_STYLE)
    assert short in used["shorts"] and "plain" in used["recipes"]


def test_the_build_plans_with_the_shorts_changes(short, monkeypatch):
    monkeypatch.setattr(B, "load_moments", lambda: [])
    P.save_for_short(short, recipe(short), {"audio": {"game_volume": 0.5}})
    assert B.plan_short(short)["style"]["audio"]["game_volume"] == 0.5


def test_a_shorts_invalid_change_is_refused_and_the_last_ones_stay(short):
    P.save_for_short(short, recipe(short), {"output": {"fps": 30}})
    with pytest.raises(P.Invalid, match="Frames per second must be a number"):
        P.save_for_short(short, recipe(short), {"output": {"fps": ""}})
    assert R.style_changes(short) == {"output": {"fps": 30}}


def test_saving_no_changes_writes_nothing(short):
    P.save_for_short(short, recipe(short), {"output": {"crf": 18}})
    assert not R.style_file(short).exists()


def test_a_shorts_change_can_remove_the_styles_watermark(short):
    P.save("style", "marked", {"overlays": {"watermark": {"text": "me"}}}, new=True, base="vertical-1080p")
    R.set_style(short, "marked")
    assert P.save_for_short(short, recipe(short), {"overlays": {"watermark": None}}) == {"overlays": {"watermark": None}}
    assert R.short_style(short, recipe(short))["overlays"]["watermark"] is None


def test_an_unreadable_style_yaml_stops_the_build_but_not_the_page(short):
    R.style_file(short).write_text("output: [", encoding="utf-8")
    with pytest.raises(SystemExit, match="can't be read"):
        R.short_style(short, recipe(short))
    got = P.for_short(short, recipe(short))
    assert "can't be read" in got["problem"] and got["data"] == got["base"]
    P.save_for_short(short, recipe(short), {"output": {"crf": 20}})
    assert R.style_changes(short) == {"output": {"crf": 20}}


def test_save_a_shorts_style_as_a_new_one(short):
    P.save_for_short(short, recipe(short), {"output": {"framing": "fit"}})
    with pytest.raises(P.Invalid, match="already a style"):
        P.save_short_as(short, recipe(short), "vertical-2k")
    built = R.short_style(short, recipe(short))
    assert P.save_short_as(short, recipe(short), "mine") == "mine"
    assert recipe(short)["style"] == "mine" and R.style_changes(short) == {}
    assert R.short_style(short, recipe(short)) == P.normalized("style", P.merged(P.defaults("style"), built))


# ---------------------------------------------------------------- what one short picks (Change…)
def make_short(text: str):
    d = R.short_dir("s")
    d.mkdir(parents=True, exist_ok=True)
    (d / "recipe.yaml").write_text(text, encoding="utf-8")
    (d / "cutlist.csv").write_text("order,moment_id,in,out,transition,audio,text\n1,m1,1.00,2.00,,,\n", encoding="utf-8")
    (d / "skipped.txt").write_text("m2\n", encoding="utf-8")
    return d


def test_changing_what_a_short_picks_rewrites_only_those_lines(lib):
    before = (RECIPES / "marauders.yaml").read_text(encoding="utf-8")
    d = make_short(before)
    files = {n: (d / n).read_bytes() for n in ("cutlist.csv", "skipped.txt")}
    P.save_picks("s", {"kills_min": 2, "weapons": ["M4A1", "B36A4"], "padding": {"before": 3, "after": 1.5}})
    was, now = before.splitlines(), (d / "recipe.yaml").read_text(encoding="utf-8").splitlines()
    assert [b for a, b in zip(was, now, strict=True) if a != b] == [
        "kills_min: 2            # kills in the moment (the multi-kill)",
        "weapons: [M4A1, B36A4]  # or a list, e.g. [USG-90, M250]",
        "  after: 1.5            # seconds after the last kill"]
    assert {n: (d / n).read_bytes() for n in files} == files

    stamp = (d / "recipe.yaml").stat().st_mtime_ns
    P.save_picks("s", {"kills_min": "2"})                                 # what it is already
    assert (d / "recipe.yaml").stat().st_mtime_ns == stamp


@pytest.mark.parametrize("text", [
    "",
    "# Nothing but a comment",
    "kills_min:\nstyle: vertical-1080p\n",
    "{kills_min: 1, style: vertical-1080p}\n",
    "weapons: &w [X]\nmine: *w\nstyle: vertical-1080p\n",
    "weapons:   # mine\n- X  # why\n- Y\n# more\nrecorded:\n  from: 2026-12-01\npadding: {before: 1}\nstyle: clean\norder: none\n",
])
def test_what_a_short_picks_can_change_however_its_file_is_written(lib, text):
    d = make_short(text)
    was = R.parse_yaml(text)
    want = {"recorded": {"from": "2026-12-02T10:00", "to": "2026-12-03"}, "kills_min": 3, "streak_min": 4, "weapons": ["M4A1", "#5: x"],
            "confidence_min": 0.5, "padding": {"before": 2, "after": 0.5}, "end_before_death": True, "leave_out_quiet": True}
    P.save_picks("s", want)
    now = R.load_yaml(d / "recipe.yaml")
    assert {k: now[k] for k in want} == want
    assert {k: v for k, v in now.items() if k not in want} == {k: v for k, v in was.items() if k not in want}
    if "# more" in text:
        assert "# mine" in (kept := (d / "recipe.yaml").read_text(encoding="utf-8")) and "\n# more\n" in kept


@pytest.mark.parametrize("data, why", [
    ({"kills_min": 0}, "Kills at least must be between 1 and 99"),
    ({"weapons": []}, "Pick at least one weapon"),
    ({"recorded": {"from": "2026-12-03", "to": "2026-12-02"}}, "no moment can match"),
    ({"padding": {"before": "x"}}, "Seconds before the first kill must be a number"),
    (None, "send the settings"),
])
def test_what_makes_no_sense_isnt_saved(lib, data, why):
    d = make_short("kills_min: 2\nstyle: vertical-1080p\n")
    with pytest.raises(P.Invalid, match=why):
        P.save_picks("s", data)
    assert (d / "recipe.yaml").read_text(encoding="utf-8") == "kills_min: 2\nstyle: vertical-1080p\n"
