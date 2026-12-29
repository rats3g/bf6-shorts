"""The Recipes and styles page in a real browser (Microsoft Edge via Playwright), on the synthetic
library: saving, undoing, starting from another one, and not losing changes by leaving. What New short
opens here is in test_home_page.py."""
from __future__ import annotations

import pytest
import yaml
from playwright.sync_api import Page, expect

from conftest import answer, double_click, late

pytestmark = pytest.mark.browser


@pytest.fixture
def presets(page: Page, review):
    """Opens the page at a recipe or style; .root is the library. A page error fails the test."""
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    class Presets:
        root = review.root
        url = review.url.split("short/")[0] + "presets/"

        def open(self, hash_=""):
            page.goto(self.url + hash_)
            expect(page.locator("#form")).to_be_visible()

        def file(self, kind: str, name: str) -> dict:
            return yaml.safe_load((self.root / f"{kind}s" / f"{name}.yaml").read_text(encoding="utf-8"))

    yield Presets()
    assert errors == []


def test_a_double_click_takes_out_one_weapon(page: Page, presets):
    presets.open("#recipe=multi-kills")
    page.select_option("#r-wmode", "pick")
    for w in ("AA", "BB", "CC"):
        page.fill("#r-wpn", w)
        page.press("#r-wpn", "Enter")
    left = page.locator("#r-chips .wchip")
    double_click(left.first.locator("button"), lambda: expect(left).to_have_count(2))
    expect(left).to_have_count(2)


def test_the_last_one_picked_is_shown_when_the_one_before_answers_later(page: Page, presets):
    presets.open("#recipe=all")
    page.evaluate("""() => { const ask = window.fetch; window.fetch = async (u, o) => {
        const r = await ask(u, o);
        if (String(u).endsWith('name=multi-kills')) await new Promise(go => setTimeout(go, 500));
        return r; } }""")
    page.locator("#lrecipes a[data-name=multi-kills]").click()
    page.locator("#lrecipes a[data-name=marauders]").click()
    expect(page.locator("#ename")).to_have_value("marauders")
    page.fill("#edesc", "typed")
    page.wait_for_timeout(700)
    assert (page.locator("#ename").input_value(), page.locator("#edesc").input_value()) == ("marauders", "typed")


@pytest.mark.parametrize("slow", ["**/api/save", "**/api/list", "**/api/item*"])
def test_what_is_typed_while_it_saves_stays(page: Page, presets, slow):
    presets.open("#recipe=multi-kills")
    page.select_option("#r-order", index=2)
    order = page.locator("#r-order").input_value()
    page.fill("#edesc", "One")
    saved = late(page, slow)
    page.keyboard.press("Control+s")
    page.keyboard.type(" two three", delay=60)
    saved()
    expect(page.locator("#edesc")).to_have_value("One two three")
    expect(page.locator("#r-order")).to_have_value(order)
    expect(page.locator("#estat")).to_have_text("Not saved yet")
    page.keyboard.press("Control+s")
    expect(page.locator("#estat")).to_have_text("Saved")
    text = (presets.root / "recipes" / "multi-kills.yaml").read_text(encoding="utf-8")
    assert "One two three" in text and presets.file("recipe", "multi-kills")["order"] == order


def test_save_with_the_button_or_ctrl_s_and_undo(page: Page, presets):
    presets.open("#recipe=multi-kills")
    save, undo = page.locator("#bsave"), page.locator("#brevert")
    expect(save).to_be_disabled()
    expect(undo).to_be_disabled()
    expect(page.locator("#enote")).to_contain_text("Shorts already made from this recipe keep their own copy")

    was = page.locator("#r-kills").input_value()
    page.fill("#r-kills", "4")
    expect(page.locator("#estat")).to_have_text("Not saved yet")
    page.fill("#r-kills", was)                              # as it was: nothing to save
    expect(page.locator("#estat")).to_have_text("")
    expect(save).to_be_disabled()

    page.fill("#r-kills", "4")
    undo.click()
    expect(page.locator("#r-kills")).to_have_value(was)
    expect(undo).to_be_disabled()

    page.fill("#r-kills", "3")
    page.fill("#edesc", "Triples and up.")
    page.keyboard.press("Control+s")
    expect(page.locator("#estat")).to_have_text("Saved")
    expect(page.locator("#lrecipes a.on")).to_contain_text("Triples and up.")
    assert presets.file("recipe", "multi-kills")["kills_min"] == 3

    page.fill("#r-conf", "7")                               # refused: says why, and nothing is saved
    save.click()
    expect(page.locator("#estat")).to_contain_text("Confidence at least")
    expect(page.locator("#r-conf")).to_have_value("7")
    assert presets.file("recipe", "multi-kills")["confidence_min"] == 0


def test_a_double_click_on_save_saves_once(page: Page, presets):
    saves = []
    page.on("request", lambda r: saves.append(r.url) if r.url.endswith("api/save") else None)
    presets.open("#new=recipe")
    page.fill("#ename", "twice")
    page.locator("#bsave").dblclick()
    expect(page.locator("#estat")).to_have_text("Saved as twice")
    page.fill("#edesc", "changed")
    page.locator("#bsave").dblclick()
    expect(page.locator("#estat")).to_have_text("Saved")
    page.wait_for_timeout(300)
    assert len(saves) == 2 and page.locator("#estat").inner_text() == "Saved"
    assert "changed" in (presets.root / "recipes" / "twice.yaml").read_text(encoding="utf-8")


def test_new_pressed_while_the_page_loads(page: Page, presets):
    late(page, "**/api/list")
    page.goto(presets.url)
    page.get_by_role("button", name="New").nth(1).click()
    expect(page.locator("#etitle")).to_have_text("New style")


def test_save_as_new_leaves_the_one_it_started_from(page: Page, presets):
    presets.open("#recipe=multi-kills")
    before = presets.file("recipe", "multi-kills")
    page.fill("#r-before", "5")
    page.locator("#bcopy").click()
    expect(page.locator("dialog.ask input")).to_have_value("multi-kills-2")
    assert "Save as a new recipe" in answer(page, typed="doubles")
    expect(page.locator("#estat")).to_have_text("Saved as doubles; multi-kills is unchanged")
    expect(page.locator("#etitle")).to_have_text("Recipe: doubles")
    expect(page).to_have_url(presets.url + "#recipe=doubles")
    assert presets.file("recipe", "multi-kills") == before
    assert presets.file("recipe", "doubles") == {**before, "padding": {**before["padding"], "before": 5}}

    page.locator("#bcopy").click()
    answer(page, typed="all")                               # taken
    expect(page.locator("#estat")).to_have_text("There is already a recipe called 'all'")
    page.locator("#bcopy").click()
    answer(page, yes=False)
    expect(page.locator("#etitle")).to_have_text("Recipe: doubles")


def test_a_new_recipe_starts_from_another_and_keeps_the_name_typed(page: Page, presets):
    presets.open("#new=recipe")
    expect(page.locator("#etitle")).to_have_text("New recipe")
    expect(page.locator("#bdel")).to_be_hidden()
    page.locator("#bsave").click()
    expect(page.locator("#estat")).to_have_text("Give it a name first")
    expect(page.locator("#ename")).to_be_focused()

    page.fill("#ename", "long-lives")
    page.select_option("#ebase", "kill-streaks-10")
    expect(page.locator("#r-streak")).to_have_value("10")
    expect(page.locator("#ename")).to_have_value("long-lives")
    page.select_option("#ebase", "")
    expect(page.locator("#r-streak")).not_to_have_value("10")
    page.select_option("#ebase", "kill-streaks-10")
    expect(page.locator("#r-streak")).to_have_value("10")
    page.locator("#bsave").click()
    expect(page.locator("#estat")).to_have_text("Saved as long-lives")
    assert presets.file("recipe", "long-lives")["streak_min"] == 10


def test_leaving_with_unsaved_changes_asks_first(page: Page, presets):
    presets.open("#recipe=all")
    page.fill("#r-after", "4")
    page.locator('#lrecipes a[data-name="multi-kills"]').click()
    assert answer(page, yes=False).startswith("Leave without saving?")
    expect(page).to_have_url(presets.url + "#recipe=all")                # stayed, with the change
    expect(page.locator("#r-after")).to_have_value("4")

    page.locator('#lrecipes a[data-name="multi-kills"]').click()
    answer(page)
    expect(page.locator("#etitle")).to_have_text("Recipe: multi-kills")
    page.locator("#lrecipes a").first.click()                            # nothing changed: no question
    expect(page.locator("#etitle")).to_have_text("Recipe: all")
    expect(page.locator("#r-after")).to_have_value("2")


def test_deleting_a_recipe_opens_the_first(page: Page, presets):
    presets.open("#recipe=marauders")
    page.locator("#bdel").click()
    answer(page, yes=False)
    assert (presets.root / "recipes" / "marauders.yaml").exists()
    page.locator("#bdel").click()
    assert "Delete the recipe “marauders”?" in answer(page)
    expect(page.locator("#etitle")).to_have_text("Recipe: all")
    expect(page.locator('#lrecipes a[data-name="marauders"]')).to_have_count(0)
    assert not (presets.root / "recipes" / "marauders.yaml").exists()

    page.goto(presets.url + "#recipe=marauders")            # an old link
    expect(page.locator("#loading")).to_contain_text("marauders")
    expect(page.locator("#form")).to_be_hidden()


def test_the_sketch_follows_the_frame_and_the_places(page: Page, presets):
    presets.open("#style=vertical-1080p")
    sketch = page.locator("#pv")
    box = lambda sel: page.locator(sel).bounding_box()      # noqa: E731
    expect(sketch).to_have_css("width", "200px")
    page.select_option("#s-framing", "crop")
    expect(sketch.locator(".scene")).to_have_count(1)
    assert box("#pv .scene")["width"] > box("#pv")["width"]              # the sides are cut off
    page.select_option("#s-framing", "blur")
    expect(sketch.locator(".scene")).to_have_count(2)
    expect(sketch.locator(".scene.blurred")).to_have_count(1)
    page.select_option("#s-framing", "crop-feed")
    page.fill("#s-ft", "0.5")
    feed, frame = box("#pv .feed.pasted"), box("#pv")
    assert feed["y"] - frame["y"] == pytest.approx(frame["height"] / 2, abs=2)

    expect(page.locator("#s-mt")).to_be_hidden()
    page.select_option("#s-framing", "crop-medals")
    expect(page.locator("#s-ft")).to_be_hidden()
    expect(sketch.locator(".feed.pasted")).to_have_count(0)
    page.fill("#s-mt", "0.25")
    page.fill("#s-mw", "0.5")
    medals, frame = box("#pv .medals.pasted"), box("#pv")
    assert medals["y"] - frame["y"] == pytest.approx(frame["height"] / 4, abs=2)
    assert medals["width"] == pytest.approx(frame["width"] / 2, abs=2)

    page.check("#s-kc")
    at = {}
    for place in ("top-left", "center", "bottom-right"):
        page.select_option("#s-kcp", place)
        kc, frame = box("#pv .kc"), box("#pv")               # (the page may have scrolled)
        at[place] = (kc["x"] + kc["width"] / 2 - frame["x"], kc["y"] + kc["height"] / 2 - frame["y"])
    middle = (frame["width"] / 2, frame["height"] / 2)
    assert at["center"] == pytest.approx(middle, abs=2)
    assert at["top-left"] < middle < at["bottom-right"] and at["top-left"][1] < middle[1] < at["bottom-right"][1]

    page.select_option("#s-size", "1920x1080")
    expect(sketch).to_have_css("width", "300px")
    expect(sketch.locator(".scene")).to_have_count(1)       # as wide as the recording: nothing to frame


@pytest.mark.parametrize("hash_", ["#recipe=all", "#style=vertical-1080p"])
def test_nothing_sticks_out_sideways_in_a_narrow_window(page: Page, presets, hash_):
    presets.open(hash_)
    for width in (640, 827, 960):                 # 827: 1240 wide at 150 %
        page.set_viewport_size({"width": width, "height": 800})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
