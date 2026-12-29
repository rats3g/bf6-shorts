"""The home page in a real browser (Microsoft Edge via Playwright), served by `run.py home` on a
copy of the synthetic library (two clips; a triple, a single and a quad; short 'demo'): it
analyses on start, suggests naming kills it couldn't name, starts shorts from a recipe, and
builds a short from its review page and plays it."""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import date
from types import SimpleNamespace

import pytest
import yaml
from playwright.sync_api import Page, expect

from bf6.util import find_tool, write_csv
from conftest import REPO, answer, double_click, free_port, from_menu, late, wait_until
from dev.synthetic import feed_clip, make_clip

pytestmark = pytest.mark.browser


def start_home(root, *extra):
    port = free_port()
    proc = subprocess.Popen([sys.executable, str(REPO / "run.py"), "home", "--no-browser", "--port", str(port), *extra],
                            env={**os.environ, "BF6_ROOT": str(root), "PYTHONIOENCODING": "utf-8"},
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    url = f"http://127.0.0.1:{port}/"

    def up():
        if proc.poll() is not None:
            raise AssertionError(f"home server exited: {proc.stderr.read().decode(errors='replace')}")
        try:
            return urllib.request.urlopen(url + "api/home", timeout=1).status == 200
        except OSError:
            return False

    wait_until(up, 30, "the home server")
    return proc, url


def status(home) -> dict:
    return json.load(urllib.request.urlopen(home.url + "api/home"))


def wait_analysed(home):
    wait_until(lambda: (j := status(home)["jobs"]["analyse"]) and j["state"] != "running", 60, "the analysis")


@pytest.fixture
def make_home(library, tmp_path):
    """make_home(unnamed=0): a home server on a fresh copy of the synthetic library, with the
    weapon names of the first `unnamed` kills cleared."""
    procs = []

    def make(unnamed: int = 0):
        root = tmp_path / "lib"
        shutil.copytree(library, root)
        if unnamed:
            with open(root / "kills.csv", newline="", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            for r in rows[:unnamed]:
                r.update(weapon="", method="")
            with open(root / "kills.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
                w.writeheader()
                w.writerows(rows)
        proc, url = start_home(root)
        procs.append(proc)
        return SimpleNamespace(url=url, root=root)

    yield make
    for p in procs:
        p.terminate()
        p.wait(10)


def test_analysis_runs_on_start_and_its_log_is_on_the_page(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    page.goto(home.url)
    expect(page.locator("#astate")).to_have_text("Up to date")
    expect(page.locator("#asub")).to_contain_text("2 clips · 8 kills · 3 moments · last analyzed")
    expect(page.locator("#suggest")).to_be_hidden()
    expect(page.locator("#ksum")).to_have_text("Every kill has a weapon name. 8 kills in all.")
    page.get_by_text("Log").click()
    expect(page.locator("#log")).to_contain_text("Stage 4: moments")
    expect(page.locator("#log")).to_contain_text("3 moments: 1 single, 1 triple, 1 quad")
    expect(page.locator("#ubtn")).to_be_hidden()           # running from source: no update button
    expect(page.locator("#version")).to_have_text("from source")


def test_a_running_analysis_shows_its_stage_and_time_left(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    running = {"id": 99, "lane": "analyse", "title": "Analyzing new clips", "short": None, "state": "running",
               "error": "", "result": None, "phase": "Stage 2 of 6: kill detection", "progress": 0.4,
               "left": "about 3 min left", "last": "  [2/5] Replay.mp4: 4 kill(s) in 31.2s, about 3 min left",
               "lines": [], "started": 0, "ended": None, "seconds": 60}

    def fake(route):
        s = json.loads(route.fetch().text())
        s["jobs"]["analyse"] = running
        route.fulfill(json=s)

    page.route("**/api/home*", fake)
    page.goto(home.url)
    expect(page.locator("#astate")).to_have_text("Analyzing new clips: Stage 2 of 6: kill detection")
    expect(page.locator("#asub")).to_contain_text("about 3 min left · [2/5] Replay.mp4: 4 kill(s)")
    expect(page.locator("#abar i")).to_have_attribute("style", "width: 40%;")
    expect(page.locator("#achip")).to_have_text("Analyzing new clips 40%")     # the header: the panel is below the shorts
    for b in ("#a-new", "#a-weapons", "#a-redetect"):
        expect(page.locator(b)).to_be_disabled()

    running.update(state="failed", error="Could not find 'Tester' in the kill feed")
    expect(page.locator("#astate")).to_have_text("Analysis stopped: Could not find 'Tester' in the kill feed", timeout=10000)
    expect(page.locator("#a-new")).to_be_enabled()
    expect(page.locator("#achip")).to_have_text("Analysis stopped")


def test_a_paused_analysis_and_what_the_last_one_found(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    job = {"id": 99, "lane": "analyse", "title": "Analyzing new clips", "short": None, "state": "running", "paused": True,
           "error": "", "result": None, "phase": "Stage 2 of 6: kill detection", "progress": 0.4, "left": "about 3 min left",
           "last": "", "lines": [], "started": 0, "ended": None, "seconds": 60}
    watch, asked = {"on": True, "game": "Battlefield 6"}, []
    found = {"at": "2026-12-23T21:40:00", "clips": 8, "kills": 28, "title": "28 kills in 8 new clips",
             "text": "1 quad, 3 triples", "naming": ""}

    def fake(route):
        s = json.loads(route.fetch().text())
        s["jobs"]["analyse"], s["watch"] = job, watch
        s["last_analysis"]["found"] = found
        route.fulfill(json=s)

    def anyway(route):
        asked.append(route.request.method)
        job["paused"] = False
        route.fulfill(json={})

    page.route("**/api/home*", fake)
    page.route("**/api/analyse-anyway", anyway)
    page.goto(home.url)
    expect(page.locator("#astate")).to_have_text("Paused while Battlefield 6 is running")
    expect(page.locator("#asub")).to_have_text("Analyzing new clips · Stage 2 of 6: kill detection · 40% · continues a minute after you close the game")
    expect(page.locator("#achip")).to_have_text("Analysis paused 40%")
    expect(page).to_have_title("bf6-shorts")
    page.get_by_role("button", name="Continue now").click()
    expect(page.locator("#astate")).to_have_text("Analyzing new clips: Stage 2 of 6: kill detection")
    expect(page.get_by_role("button", name="Continue now")).to_be_hidden()
    assert asked == ["POST"]

    job["state"] = "done"
    expect(page.locator("#afound")).to_contain_text("28 kills in 8 new clips: 1 quad, 3 triples")
    expect(page.locator("#anote")).to_have_text("Battlefield 6 is running: new recordings are analyzed after you close it.")
    watch["game"] = ""
    expect(page.locator("#anote")).to_contain_text("New recordings are analyzed by themselves", timeout=10000)
    watch["on"] = False
    expect(page.locator("#anote")).to_have_text("New clips are also checked for each time the tool starts.", timeout=10000)


def test_kills_without_a_weapon_name_suggest_the_kill_page(page: Page, make_home):
    home = make_home(unnamed=2)
    page.goto(home.url)
    dialog = page.locator("#dlg")
    expect(dialog).to_have_class("modal on", timeout=30000)        # once the analysis on start is done
    expect(page.locator("#dlg-t")).to_have_text("2 kills need a weapon name")
    page.get_by_role("button", name="Later").click()
    expect(dialog).not_to_have_class("modal on")
    expect(page.locator("#sg-t")).to_have_text("2 kills need a weapon name")

    page.reload()                                                   # "Later" holds until there are more
    expect(page.locator("#sg-t")).to_have_text("2 kills need a weapon name")
    page.wait_for_timeout(500)
    expect(dialog).not_to_have_class("modal on")

    page.locator("#sg-go").click()
    expect(page).to_have_url(home.url + "kills/")
    expect(page.locator("#progress")).to_have_text("0 of 2 checked")
    for n in (1, 2):
        page.fill("#wpn", "M4A1")
        page.keyboard.press("Enter")
        expect(page.locator("#progress")).to_have_text(f"{n} of 2 checked")

    page.get_by_role("link", name="Shorts", exact=True).click()
    expect(page).to_have_url(home.url)
    expect(page.locator("#suggest")).to_be_hidden()
    expect(page.locator("#ksum")).to_have_text("Every kill has a weapon name. 8 kills in all.")


def test_kills_found_after_the_others_were_named_are_suggested_again(page: Page, make_home):
    """"Later" at five kills kept the page from asking about any fewer, for good."""
    home = make_home(unnamed=5)
    wait_analysed(home)
    page.goto(home.url)
    dialog = page.locator("#dlg")
    expect(page.locator("#dlg-t")).to_have_text("5 kills need a weapon name")
    page.get_by_role("button", name="Later").click()

    def name(kills: int):          # names the first ones, leaves the rest of the five
        rows = list(csv.DictReader(io.StringIO((home.root / "kills.csv").read_text(encoding="utf-8"))))
        for i, r in enumerate(rows):
            r["weapon"] = "M4A1" if i < kills or i >= 5 else ""
        write_csv(home.root / "kills.csv", rows, list(rows[0]))

    name(5)
    page.reload()
    expect(page.locator("#ksum")).to_contain_text("Every kill has a weapon name")
    name(3)                        # as two kills of a clip analyzed since
    page.reload()
    expect(page.locator("#dlg-t")).to_have_text("2 kills need a weapon name")
    expect(dialog).to_be_visible()


def test_the_tick_to_build_with_the_graphics_card(page: Page, make_home):
    home = make_home()
    answers, asked, saved = [(409, {"error": "No graphics card here makes video faster than the processor."}), (200, {"on": True, "name": "NVIDIA"})], [], {}

    def status(route):
        got = json.loads(route.fetch().text())
        got["config"]["card"].update(saved)
        route.fulfill(json=got)

    def answer(route):
        asked.append(route.request.post_data_json)
        code, got = answers.pop(0)
        saved.update(got if code == 200 else {})
        route.fulfill(status=code, json=got)
    page.route("**/api/home*", status)
    page.route("**/api/build-on-card", answer)
    page.goto(home.url)
    box, says = page.get_by_label("Build shorts with the graphics card"), page.locator("#card-s")
    expect(says).to_contain_text("While the game runs, the processor builds.")
    expect(box).not_to_be_checked()
    box.click()
    expect(says).to_have_text("No graphics card here makes video faster than the processor.")
    expect(box).not_to_be_checked()
    box.click()
    expect(says).to_contain_text("Uses the NVIDIA card.")
    expect(box).to_be_checked()
    assert asked == [{"on": True}] * 2


def test_the_tick_to_start_with_windows(page: Page, make_home):
    home, now, asked = make_home(), {"on": False, "other": "", "blocked": False}, []
    shown = {"autostart": now}

    def status(route):
        route.fulfill(json={**json.loads(route.fetch().text()), **shown})

    def answer(route):
        asked.append(route.request.post_data_json)
        if len(asked) == 1:
            return route.fulfill(status=409, json={"error": "Could not change the Startup folder: Access is denied"})
        now.update(on=route.request.post_data_json["on"], other="")
        route.fulfill(json=now)
    page.route("**/api/home*", status)
    page.route("**/api/autostart", answer)
    page.goto(home.url)
    box, says = page.get_by_label("Start with Windows"), page.locator("#start-s")
    expect(says).to_contain_text("In a minimized window, without opening this page")
    expect(box).not_to_be_checked()
    box.click()
    expect(says).to_have_text("Could not change the Startup folder: Access is denied")
    expect(box).not_to_be_checked()
    box.click()
    expect(says).to_contain_text("In a minimized window")
    expect(box).to_be_checked()
    now["blocked"] = True                        # and then what the page hears when it asks again
    expect(says).to_contain_text("Windows' own settings have it switched off")
    expect(box).to_be_checked()
    now.update(on=False, blocked=False, other="D:\\old\\bf6-shorts")
    expect(says).to_have_text("Windows starts the copy in D:\\old\\bf6-shorts now. Tick this to start this one instead.")
    expect(box).not_to_be_checked()
    assert asked == [{"on": True}] * 2
    shown["autostart"] = None                    # not on Windows, or a test copy
    expect(box).to_be_hidden()


def test_every_kill_of_a_weapon(page: Page, make_home):
    home = make_home()
    page.goto(home.url)
    page.fill("#kweapon", "B36A4")
    page.get_by_role("button", name="Open", exact=True).click()
    expect(page).to_have_url(home.url + "kills/?weapon=B36A4")
    expect(page.locator("#title")).to_have_text("All B36A4 kills")
    expect(page.locator("#progress")).to_have_text("0 of 3 checked")


def test_new_short_from_a_recipe(page: Page, make_home):
    home = make_home()
    page.goto(home.url)
    expect(page.locator(".short")).to_have_count(1)
    page.get_by_role("button", name="New short").click()
    page.select_option("#nrecipe", "multi-kills")
    expect(page.locator("#nrecipe-about")).to_have_text("Multi-kills: moments with 2 or more kills close together, oldest first.")
    expect(page.locator("#nmatch")).to_have_text("2 moments match")       # the triple and the quad
    name = f"multi-kills-{date.today():%Y-%m-%d}"
    expect(page.locator("#nname")).to_have_value(name)
    page.select_option("#nrange", "1d")                                   # the clips are older than that
    expect(page.locator("#nmatch")).to_have_text("No moments match (yet)")
    page.select_option("#nrange", "custom")
    page.fill("#nfrom", "2026-12-15")
    page.fill("#nto", "2026-12-14")
    expect(page.locator("#nmatch")).to_have_text('No moment can match: "from" (2026-12-15) is after "to" (2026-12-14)')
    page.fill("#nto", "2026-12-15")
    expect(page.locator("#nmatch")).to_have_text("2 moments match")
    expect(page.locator("#nstyle option").first).to_have_text("the recipe's style (vertical-1080p)")
    page.select_option("#nstyle", "vertical-4k")
    page.get_by_role("button", name="Create and review").click()

    expect(page).to_have_url(home.url + f"short/{name}/")
    expect(page.locator("#title")).to_have_text(f"Short: {name}")
    expect(page.locator("#nc")).to_have_text("(2)")
    recipe = (home.root / "shorts" / name / "recipe.yaml").read_text(encoding="utf-8")
    assert "style: vertical-4k" in recipe and "from: '2026-12-15T00:00:00'" in recipe and "to: '2026-12-15T23:59:59'" in recipe

    page.get_by_role("link", name="Home").click()
    expect(page.locator(".short")).to_have_count(2)
    page.get_by_role("button", name="New short").click()
    page.fill("#nname", "demo")
    page.get_by_role("button", name="Create and review").click()
    expect(page.locator("#nerr")).to_have_text("There is already a short called 'demo'")
    page.fill("#nname", "aux")
    page.get_by_role("button", name="Create and review").click()
    expect(page.locator("#nerr")).to_contain_text("Windows keeps it for itself")


def test_buttons_wait_until_the_page_knows_what_there_is(page: Page, make_home):
    """Pressed before that, they did nothing but fail."""
    home = make_home()
    wait_analysed(home)
    let = [late(page, "**/api/home*"), late(page, "**/api/library*"), late(page, "**/api/state*")]
    page.goto(home.url)
    ids = ["#newbtn", "#a-new", "#a-weapons", "#a-redetect", "#card"]
    assert [i for i in ids if page.locator(i).is_enabled()] == []
    for i in ids:
        expect(page.locator(i)).to_be_enabled()
    page.goto(home.url + "short/demo/")
    assert not page.locator("#renbtn").is_enabled()
    expect(page.locator("#renbtn")).to_be_enabled()
    assert let


def test_new_short_with_other_weapons_than_the_recipe(page: Page, make_home):
    home = make_home()
    page.goto(home.url)
    page.get_by_role("button", name="New short").click()
    page.select_option("#nrecipe", "multi-kills")
    expect(page.locator("#nweapons option").first).to_have_text("the recipe's weapons (any)")
    expect(page.locator("#nmatch")).to_have_text("2 moments match")       # the triple and the quad
    expect(page.locator("#npick")).to_be_hidden()
    page.select_option("#nweapons", "pick")
    expect(page.locator("#nmatch")).to_have_text("Pick at least one weapon")
    page.fill("#nwpn", "b36a4")                                           # the quad; spelled as the kills spell it
    page.keyboard.press("Enter")
    expect(page.locator(".wchip")).to_have_text(["B36A4"])
    expect(page.locator("#nmatch")).to_have_text("1 moment matches")
    page.fill("#nwpn", "M67")                                             # and the triple
    page.keyboard.press("Enter")
    expect(page.locator("#nmatch")).to_have_text("2 moments match")
    page.get_by_role("button", name="Remove B36A4").click()
    expect(page.locator(".wchip")).to_have_text(["M67"])
    expect(page.locator("#nmatch")).to_have_text("1 moment matches")
    page.fill("#nname", "m67")
    page.get_by_role("button", name="Create and review").click()

    expect(page).to_have_url(home.url + "short/m67/")
    expect(page.locator("#nc")).to_have_text("(1)")
    recipe = (home.root / "shorts" / "m67" / "recipe.yaml").read_text(encoding="utf-8")
    assert "weapons:\n- M67\n" in recipe

    page.get_by_role("link", name="Home").click()
    expect(page.locator(".short", has_text="m67")).to_contain_text("M67")  # the card's recipe summary
    page.get_by_role("button", name="New short").click()
    page.select_option("#nweapons", "pick")                               # and none picked
    expect(page.locator(".wchip")).to_have_count(0)
    page.fill("#nname", "none")
    page.get_by_role("button", name="Create and review").click()
    expect(page.locator("#nerr")).to_have_text("Pick at least one weapon")


def test_new_short_with_a_recipe_that_has_weapons(page: Page, make_home):
    """Its weapons are there to start from. Removing the last of them brought them all back."""
    home = make_home()
    post(home, "presets/api/save", {"kind": "recipe", "name": "rifles", "new": True, "data": {"weapons": ["M4A1", "SCW-10"]}})
    page.goto(home.url)
    page.get_by_role("button", name="New short").click()
    page.select_option("#nrecipe", "rifles")
    expect(page.locator("#nweapons option").first).to_have_text("the recipe's weapons (M4A1, SCW-10)")
    page.select_option("#nweapons", "pick")
    expect(page.locator(".wchip")).to_have_text(["M4A1", "SCW-10"])
    page.get_by_role("button", name="Remove M4A1").click()
    page.get_by_role("button", name="Remove SCW-10").click()
    expect(page.locator("#nmatch")).to_have_text("Pick at least one weapon")
    expect(page.locator(".wchip")).to_have_count(0)
    page.fill("#nwpn", "m4a1")
    page.keyboard.press("Enter")
    page.fill("#nwpn", "M4A1")                                            # twice is once
    page.keyboard.press("Enter")
    expect(page.locator(".wchip")).to_have_text(["M4A1"])


def test_edit_a_recipe_from_new_short(page: Page, make_home):
    home = make_home()
    page.goto(home.url)
    page.get_by_role("button", name="New short").click()
    page.select_option("#nrecipe", "multi-kills")
    expect(page.locator("#nmatch")).to_have_text("2 moments match")       # the triple and the quad
    page.locator("#nrecipe-edit").click()

    expect(page).to_have_title("Recipes and styles · bf6-shorts")
    expect(page.locator("#etitle")).to_have_text("Recipe: multi-kills")
    expect(page.locator("#bsave")).to_be_disabled()
    page.fill("#r-kills", "4")
    expect(page.locator("#estat")).to_have_text("Not saved yet")
    page.locator("aside a", has_text="marauders").click()
    answer(page, yes=False)                                               # "Leave without saving?" No
    expect(page.locator("#etitle")).to_have_text("Recipe: multi-kills")
    expect(page.locator("#r-kills")).to_have_value("4")
    page.fill("#r-kills", "0")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#estat")).to_have_text("Kills at least must be between 1 and 99")
    page.fill("#r-kills", "4")
    page.select_option("#r-wmode", "pick")
    page.fill("#r-wpn", "b36a4")                                          # the quad's, as the kills spell it
    page.keyboard.press("Enter")
    expect(page.locator(".wchip")).to_have_text(["B36A4"])
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#estat")).to_have_text("Saved")
    recipe = (home.root / "recipes" / "multi-kills.yaml").read_text(encoding="utf-8")
    assert recipe.startswith("# Multi-kills: moments with 2 or more kills close together, oldest first.\n")
    assert "\nkills_min: 4 " in recipe and "\nweapons: [B36A4] " in recipe

    page.get_by_role("link", name="Back to New short").click()
    expect(page.locator("#newform")).to_be_visible()
    expect(page.locator("#nrecipe")).to_have_value("multi-kills")
    expect(page.locator("#nweapons option").first).to_have_text("the recipe's weapons (B36A4)")
    expect(page.locator("#nmatch")).to_have_text("1 moment matches")


def test_a_new_style_from_new_short(page: Page, make_home):
    home = make_home()
    page.goto(home.url)
    page.get_by_role("button", name="New short").click()
    page.select_option("#nstyle", "vertical-1080p")
    page.locator("#nstyle-new").click()

    expect(page.locator("#etitle")).to_have_text("New style")
    expect(page.locator("#ebase")).to_have_value("vertical-1080p")
    expect(page.locator("#s-size")).to_have_value("1080x1920")
    expect(page.locator("#pv .tc")).to_have_count(0)                     # the sketch: no extras
    page.check("#s-tc")
    page.fill("#s-tct", "{kills} with {weapons}")
    expect(page.locator("#pv .tc")).to_have_text("3 with M4A1")
    page.check("#s-wm")
    page.fill("#s-wmt", "rats3g")
    expect(page.locator("#pv .ov", has_text="rats3g")).to_be_visible()
    page.fill("#ename", "two words")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#estat")).to_contain_text("A name: letters, digits")
    page.fill("#ename", "shorts-mine")
    page.fill("#edesc", "Shorts with my name.")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#estat")).to_have_text("Saved as shorts-mine")
    expect(page.locator("#etitle")).to_have_text("Style: shorts-mine")
    expect(page.locator("aside a.on")).to_contain_text("shorts-mine")
    expect(page.locator("#enote")).to_have_text("Nothing uses this style yet.")

    page.get_by_role("link", name="Back to New short").click()
    expect(page.locator("#nstyle")).to_have_value("shorts-mine")
    expect(page.locator("#nstyle-about")).to_have_text("Shorts with my name.")
    page.fill("#nname", "mine")
    page.get_by_role("button", name="Create and review").click()
    expect(page).to_have_url(home.url + "short/mine/")
    assert "style: shorts-mine" in (home.root / "shorts" / "mine" / "recipe.yaml").read_text(encoding="utf-8")

    page.goto(home.url + "presets/#style=shorts-mine")
    expect(page.locator("#enote")).to_have_text("Used by short mine. Those shorts change the next time they are built.")
    page.get_by_role("button", name="Delete").click()
    answer(page)
    expect(page.locator("#estat")).to_have_text("Style 'shorts-mine' is used by short mine: pick another style there first")


def test_recipes_and_styles_open_without_a_hash(page: Page, make_home):
    home = make_home()
    page.goto(home.url)
    page.get_by_role("link", name="Edit recipes and styles").click()     # href="/presets/": no #hash
    expect(page).to_have_title("Recipes and styles · bf6-shorts")
    expect(page.locator("#etitle")).to_have_text("Recipe: all")           # the first recipe
    expect(page).to_have_url(home.url + "presets/#recipe=all")
    expect(page.locator("#loading")).to_be_hidden()
    expect(page.locator("aside a.on")).to_contain_text("all")

    page.goto("about:blank")
    page.goto(home.url + "presets/")                                       # opened directly
    expect(page.locator("#etitle")).to_have_text("Recipe: all")
    expect(page).to_have_url(home.url + "presets/#recipe=all")

    death = page.get_by_role("checkbox", name="End the cut")
    expect(death).not_to_be_checked()
    death.check()
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#estat")).to_have_text("Saved")
    expect(death).to_be_checked()
    assert "end_before_death: true " in (home.root / "recipes" / "all.yaml").read_text(encoding="utf-8")

    page.locator("aside a", has_text="marauders").click()                 # deleting one opens the first again
    expect(page.locator("#etitle")).to_have_text("Recipe: marauders")
    page.get_by_role("button", name="Delete").click()
    answer(page)
    expect(page.locator("#etitle")).to_have_text("Recipe: all")
    expect(page).to_have_url(home.url + "presets/#recipe=all")
    expect(page.locator("aside a", has_text="marauders")).to_have_count(0)


@pytest.mark.media
def test_build_from_the_review_page_and_play_it(page: Page, make_home):
    home = make_home()
    page.goto(home.url + "short/demo/")
    expect(page.locator("#buildbtn")).to_be_disabled()                   # nothing accepted yet
    single = page.locator(".card", has=page.locator(".badge", has_text="single"))
    single.get_by_role("button", name="Accept", exact=True).click()
    expect(page.locator("#nl")).to_have_text("(1)")

    expect(page).to_have_title("demo · bf6-shorts")
    home_page = page.context.new_page()
    home_page.goto(home.url)
    expect(home_page).to_have_title("bf6-shorts")
    home_page.evaluate("Object.defineProperty(document, 'hidden', {value: true, configurable: true})")    # another tab is in front
    page.locator("#buildbtn").click()
    expect(page.locator("#buildbtn")).to_have_text("Building…")
    home_page.evaluate("poll()")                                         # it asks every 4 s
    for p in (page, home_page):                                          # both tabs say how far it is
        expect(p).to_have_title(re.compile(r"^(\d+%|Building|Working) · demo · bf6-shorts$"))
    expect(page.locator("#tab-v")).to_have_class("on", timeout=120000)  # the finished video opens
    expect(page).to_have_title("✓ demo built · bf6-shorts")
    expect(home_page).to_have_title("✓ demo built · bf6-shorts")
    home_page.evaluate("delete document.hidden; document.dispatchEvent(new Event('visibilitychange'))")   # until you look
    expect(home_page).to_have_title("bf6-shorts")
    home_page.close()
    page.wait_for_function("() => { const v = document.getElementById('bv'); return v.readyState >= 1; }", timeout=15000)
    assert 4.5 < page.evaluate("document.getElementById('bv').duration") < 5.5
    expect(page.locator("#vname")).to_have_text("demo.mp4")
    expect(page.locator("#bstat")).to_have_text("Built")
    expect(page.locator("#buildbtn")).to_have_text("Build again")
    assert (home.root / "shorts" / "demo" / "demo.mp4").stat().st_size > 10000

    # Trimming afterwards: the page says the video is out of date.
    page.get_by_role("button", name="Cut list").click()
    page.locator(".item").first.click(position={"x": 60, "y": 8})      # no button there
    page.locator(".controls .grp").nth(0).get_by_role("button", name="+0.5").click()
    expect(page.locator("#bstat")).to_have_text("Changed")
    expect(page).to_have_title("demo · bf6-shorts")

    page.get_by_role("link", name="Home").click()
    card = page.locator(".short", has_text="demo")
    expect(card.locator(".tag")).to_have_text("changed")
    expect(card.locator(".st")).to_contain_text("Changed since the last build")
    card.get_by_role("button", name="Play").click()
    page.wait_for_function("() => document.getElementById('mvideo').currentTime > 0.2", timeout=15000)


def test_a_failed_build_says_which_cut_and_why(page: Page, make_home):
    """A recording cut short after it was analyzed: ffmpeg makes an empty cut of it without an
    error, and the build used to fail while joining, with a command line for a reason."""
    home = make_home()
    wait_analysed(home)
    style = home.root / "styles" / "vertical-1080p.yaml"              # small, so it builds quickly
    small = {"width": 270, "height": 480, "fps": 30, "preset": "ultrafast"}
    style.write_text(re.sub(r"^( *)(width|height|fps|preset):.*", lambda m: f"{m[1]}{m[2]}: {small[m[2]]}",
                            style.read_text(encoding="utf-8"), flags=re.M), encoding="utf-8")
    state = json.load(urllib.request.urlopen(home.url + "short/demo/api/state"))
    for m in state["candidates"]:
        if m["label"] != "triple":
            post(home, "short/demo/api/accept", {"id": m["id"]})
    clip = next((home.root / "clips").glob("*22-07-53.mp4"))          # the quad's, from 0:17
    whole = home.root / "whole.mp4"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-i", str(clip), "-c", "copy", "-movflags", "+faststart", str(whole)], check=True)
    clip.write_bytes(whole.read_bytes()[:whole.stat().st_size // 4])

    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(home.url + "short/demo/")
    expect(page.locator("#bfail")).to_be_hidden()
    page.locator("#buildbtn").click()
    expect(page.locator("#bfail")).to_be_visible(timeout=60000)
    expect(page.locator("#bftext")).to_have_text(re.compile(
        r"^Cut 2 \(quad · B36A4.*\) couldn't be made: its recording is cut off at 0:1\d\.\d\. Remove that cut to build the rest\.$"))
    expect(page).to_have_title("✗ demo not built · bf6-shorts")
    expect(page.locator("#bfwhy")).to_be_hidden()
    page.get_by_role("button", name="Details").click()
    expect(page.locator("#bfwhy")).to_contain_text("ffmpeg")
    assert not list((home.root / "work" / "cuts").glob("*.part.*"))
    page.get_by_role("button", name="Go to cut 2").click()
    expect(page.locator(".item").nth(1)).to_have_class("item sel ")

    other = page.context.new_page()                                   # the home page says it too
    other.goto(home.url)
    st = other.locator(".short[data-name=demo] .st")
    expect(st).to_contain_text("Not built. Cut 2 (quad")
    st.get_by_role("link", name="Details").click()
    expect(other.locator("#bfail")).to_be_visible()
    other.get_by_role("button", name="Hide this").click()
    expect(other.locator("#bfail")).to_be_hidden()
    other.close()

    page.locator(".item").nth(1).get_by_role("button", name="Remove").click()
    expect(page.locator("#bfcut")).to_be_hidden()                     # that cut is gone
    page.locator("#buildbtn").click()
    expect(page.locator("#bfail")).to_be_hidden()
    expect(page.locator("#tab-v")).to_have_class("on", timeout=60000)
    assert errors == []


def test_builds_wait_in_line(page: Page, make_home):
    home = make_home()
    names = ("one", "two", "three")
    for n in names:
        post(home, "api/new", {"name": n, "recipe": "all"})
        state = json.load(urllib.request.urlopen(home.url + f"short/{n}/api/state"))
        # Every moment for the first, so it runs long enough to look at the others.
        for m in state["candidates"] if n == "one" else state["candidates"][:1]:
            post(home, f"short/{n}/api/accept", {"id": m["id"]})
    wait_analysed(home)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(home.url)
    card = {n: page.locator(f".short[data-name={n}]") for n in names}
    build = {n: card[n].locator("[data-act=build]") for n in names}
    build["one"].click()
    expect(card["one"].locator(".st")).to_contain_text("Building")
    build["two"].dblclick()                                   # the second click doesn't take it out again
    expect(card["two"].locator(".st")).to_have_text("Next in line")
    build["three"].click()
    expect(card["three"].locator(".st")).to_have_text("Waiting (2nd in line)")
    expect(build["one"]).to_be_disabled()
    expect(card["two"].locator("[data-act=delete]")).to_be_disabled()
    expect(card["two"].locator("[data-act=rename]")).to_be_disabled()

    review = page.context.new_page()                         # the same on a review page
    review.on("pageerror", lambda e: errors.append(str(e)))
    review.goto(home.url + "short/three/")
    expect(review.locator("#bstat")).to_have_text("Waiting (2nd in line)")
    expect(review.locator("#buildbtn")).to_have_text("Don't build")
    expect(review).to_have_title("Waiting · three · bf6-shorts")
    build["two"].click()                                     # Don't build
    expect(build["two"]).to_have_text("Build")
    expect(card["two"].locator(".st")).to_have_text("Not built yet")
    expect(review.locator("#bstat")).to_have_text("Next in line")
    review.locator("#buildbtn").click()
    expect(review.locator("#buildbtn")).to_have_text("Build")
    expect(review.locator("#bstat")).to_have_text("")
    review.locator("#buildbtn").click()
    expect(review.locator("#bstat")).to_have_text("Next in line")
    assert status(home)["builds"]["one"]["state"] == "running", "the first build was too quick for this test"

    expect(card["one"].locator(".tag")).to_have_text("built", timeout=120000)   # both cards follow
    expect(card["three"].locator(".tag")).to_have_text("built", timeout=120000)
    expect(review.locator("#tab-v")).to_have_class("on")                        # the finished video opens
    expect(card["two"].locator(".st")).to_have_text("Not built yet")
    assert errors == []


def small_style(home, **settings):
    """vertical-1080p, made small so that it builds quickly (or with other settings)."""
    f = home.root / "styles" / "vertical-1080p.yaml"
    small = {"width": 270, "height": 480, "fps": 30, "preset": "ultrafast", **settings}
    f.write_text(re.sub(r"^( *)(width|height|fps|preset):.*", lambda m: f"{m[1]}{m[2]}: {small[m[2]]}",
                        f.read_text(encoding="utf-8"), flags=re.M), encoding="utf-8")


def accept_all(home, short: str, most: int = 99):
    state = json.load(urllib.request.urlopen(home.url + f"short/{short}/api/state"))
    for m in state["candidates"][:most]:
        post(home, f"short/{short}/api/accept", {"id": m["id"]})


def ended(home, short: str) -> dict:
    """The short's build, once it isn't running or waiting any more."""
    def job():
        j = status(home)["builds"].get(short)
        return j and j["state"] not in ("running", "waiting") and j
    return wait_until(job, 120, f"the build of {short}")


@pytest.mark.media
def test_cancel_a_build_on_the_home_and_review_page(page: Page, make_home):
    """What was built before stays as it was, and the next in line starts."""
    home = make_home()
    post(home, "api/new", {"name": "two", "recipe": "all"})
    wait_analysed(home)
    accept_all(home, "demo")
    accept_all(home, "two", 1)
    small_style(home)
    post(home, "short/demo/api/build", {})
    assert ended(home, "demo")["state"] == "done"
    folder = home.root / "shorts" / "demo"
    before = {f.name: (f.read_bytes(), f.stat().st_mtime_ns) for f in folder.iterdir()}
    small_style(home, width=1080, height=1920, fps=60, preset="veryslow")         # long enough to cancel

    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(home.url)
    card, two = page.locator(".short[data-name=demo]"), page.locator(".short[data-name=two]")
    cancel = card.get_by_role("button", name="Cancel")
    expect(card.locator(".st")).to_contain_text("Changed since the last build")
    expect(cancel).to_be_hidden()
    card.locator("[data-act=build]").click()
    expect(cancel).to_be_visible()
    two.locator("[data-act=build]").click()
    expect(two.locator(".st")).to_have_text("Next in line")
    expect(two.get_by_role("button", name="Cancel")).to_be_hidden()               # (it has Don't build)
    page.evaluate("Object.defineProperty(document, 'hidden', {value: true, configurable: true})")
    cancel.click()
    expect(cancel).to_be_hidden()
    expect(card.locator(".st")).to_contain_text("Changed since the last build")
    expect(two.locator(".st")).to_contain_text("Building")                        # the next one starts
    two.get_by_role("button", name="Cancel").click()
    expect(two.locator(".st")).to_have_text("Not built yet")
    expect(page).to_have_title("bf6-shorts")                                      # not "demo built": it was, before

    page.goto(home.url + "short/demo/")
    cancel = page.locator("#bcancel")
    expect(page.locator("#buildbtn")).to_have_text("Build again")
    expect(cancel).to_be_hidden()
    page.locator("#buildbtn").click()
    expect(page.locator("#buildbtn")).to_have_text("Building…")
    late = "demo is as good as built: too late to cancel"
    page.route("**/api/build-cancel", lambda r: r.fulfill(status=409, json={"error": late}))
    cancel.click()
    expect(page.locator("#said")).to_have_text(late)
    expect(cancel).to_be_enabled()
    page.unroute("**/api/build-cancel")
    cancel.click()
    expect(page.locator("#said")).to_have_text("Build cancelled")
    expect(cancel).to_be_hidden()
    expect(page.locator("#buildbtn")).to_have_text("Build again")
    expect(page.locator("#bstat")).to_have_text("Changed")
    assert {f.name: (f.read_bytes(), f.stat().st_mtime_ns) for f in folder.iterdir()} == before
    assert not status(home)["jobs"]["build"] or status(home)["jobs"]["build"]["state"] != "running"
    left = [f for d in ("cuts", "build") for f in (home.root / "work" / d).rglob("*.part.*")]        # (a thumbnail may be on its way)
    assert not left and errors == []


@pytest.mark.media
def test_a_quick_draft(page: Page, make_home):
    """It plays in the Video tab, marked as a draft, and nothing says that the short is built."""
    home = make_home()
    wait_analysed(home)
    accept_all(home, "demo", 2)
    small_style(home, width=1080, height=1920)
    folder = home.root / "shorts" / "demo"
    before = {f.name: f.read_bytes() for f in folder.iterdir()}
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(home.url + "short/demo/#cut/0")
    button, line, tag, stale = (page.locator(s) for s in ("#draftbtn", "#drline", "#vtag", "#vstale"))
    expect(line).to_be_hidden()
    button.click()
    expect(line).to_contain_text("Making a quick draft")
    expect(button).to_be_disabled()
    expect(page.locator("#buildbtn")).to_be_enabled()
    expect(page.locator("#renbtn")).to_be_disabled()
    line.get_by_role("button", name="Cancel").click()
    expect(page.locator("#said")).to_have_text("Draft cancelled")
    expect(line).to_be_hidden()
    expect(page.locator("#tab-v")).to_be_hidden()

    button.click()
    expect(page.locator("#tab-v")).to_have_class("on", timeout=60000)              # it opens by itself
    expect(line).to_be_hidden()
    expect(tag).to_have_text("Draft")
    expect(tag).to_be_visible()
    above, picture = tag.bounding_box(), page.locator("#bv").bounding_box()
    assert above["y"] + above["height"] <= picture["y"]          # it hides no text of the video
    expect(page).to_have_url(home.url + "short/demo/#video/draft")
    page.wait_for_function("() => document.getElementById('bv').readyState >= 1")
    assert page.evaluate("[$('bv').videoWidth, $('bv').videoHeight]") == [540, 960]
    expect(page.locator("#vmeta")).to_contain_text("540 × 960")
    expect(stale).to_have_text("")
    for hidden in ("#upload", "#vfolder", "#vpick", "#sequelbtn"):                   # those are about the built video
        expect(page.locator(hidden)).to_be_hidden()
    expect(page.locator("#buildbtn")).to_have_text("Build")
    expect(page.locator("#bstat")).to_have_text("")
    expect(page).to_have_title("demo · bf6-shorts")
    assert {f.name: f.read_bytes() for f in folder.iterdir()} == before
    other = page.context.new_page()
    other.goto(home.url)
    card = other.locator(".short[data-name=demo]")
    expect(card.locator(".st")).to_have_text("Not built yet")
    expect(card.locator(".tag")).to_have_count(0)
    expect(card.get_by_role("button", name="Play")).to_have_count(0)
    other.close()

    page.get_by_role("button", name="Cut list").click()                            # a change: the draft says so
    page.locator(".item").first.click(position={"x": 60, "y": 8})
    page.locator(".controls .grp").nth(0).get_by_role("button", name="+0.5").click()
    page.locator("#tab-v").click()
    expect(stale).to_contain_text("changed since this draft")
    page.reload()
    expect(tag).to_be_visible()
    expect(stale).to_contain_text("changed since this draft")

    page.locator("#rebuild").click()                                               # the real one, beside the draft
    expect(page.locator("#vname")).to_have_text("demo.mp4", timeout=60000)
    expect(tag).to_be_hidden()
    expect(page.locator("#upload")).to_be_visible()
    expect(page.locator("#up-title")).not_to_have_value("")
    page.wait_for_function("() => document.getElementById('bv').videoWidth === 1080")
    page.locator("#vpick").get_by_role("button", name="Draft").click()
    expect(tag).to_be_visible()
    expect(page.locator("#upload")).to_be_hidden()
    page.locator("#redraft").click()
    expect(stale).to_have_text("", timeout=60000)
    page.locator("#vpick").get_by_role("button", name="Built video").click()
    expect(page.locator("#vname")).to_have_text("demo.mp4")
    expect(page).to_have_url(home.url + "short/demo/#video")
    expect(page.locator("#bstat")).to_have_text("Built")

    post(home, "disk/api/clean", {})                                               # Clean up took the draft
    page.locator("#vpick").get_by_role("button", name="Draft").click()
    page.evaluate("refreshBuild()")
    expect(page.locator("#vpick")).to_be_hidden()
    expect(page.locator("#vname")).to_have_text("demo.mp4")
    assert errors == []


@pytest.mark.media
def test_a_draft_in_line_and_one_that_fails(page: Page, make_home):
    home = make_home()
    post(home, "api/new", {"name": "two", "recipe": "all"})
    wait_analysed(home)
    accept_all(home, "demo")
    accept_all(home, "two", 1)
    small_style(home, width=1080, height=1920, fps=60, preset="veryslow")
    page.goto(home.url)
    demo, two = page.locator(".short[data-name=demo]"), page.locator(".short[data-name=two]")
    demo.locator("[data-act=build]").click()
    expect(demo.locator(".st")).to_contain_text("Building")
    review = page.context.new_page()
    review.goto(home.url + "short/two/")
    line = review.locator("#drline")
    review.locator("#draftbtn").click()
    expect(line).to_contain_text("Next in line: a quick draft")
    page.evaluate("poll()")
    expect(two.locator(".st")).to_have_text("Next in line for a draft")
    expect(two.locator("[data-act=delete]")).to_be_disabled()
    two.get_by_role("button", name="Cancel").click()
    expect(two.locator(".st")).to_have_text("Not built yet")
    expect(line).to_be_hidden()

    clip = json.loads((home.root / "clips.json").read_text(encoding="utf-8"))
    for c in clip.values():
        c["path"] = str(home.root / "config.yaml")                               # no video
    (home.root / "clips.json").write_text(json.dumps(clip), encoding="utf-8")
    review.locator("#draftbtn").click()
    demo.get_by_role("button", name="Cancel").click()
    expect(line).to_contain_text("Draft not made. Cut 1 (", timeout=30000)
    expect(review.locator("#bfail")).to_be_hidden()                              # that bar is about builds
    line.get_by_role("button", name="Details").click()
    expect(review.locator("#drwhy")).to_contain_text("ffmpeg")
    line.get_by_role("button", name="Go to cut 1").click()
    expect(review.locator(".item").first).to_have_class("item sel ")
    line.get_by_role("button", name="Hide this").click()
    expect(line).to_be_hidden()
    page.evaluate("poll()")
    expect(two.locator(".st")).to_have_text("Not built yet")


def post(home, path: str, body: dict) -> dict:
    req = urllib.request.Request(home.url + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=10))


def test_delete_a_short(page: Page, make_home):
    home = make_home()
    post(home, "api/new", {"name": "old test", "recipe": "all"})
    review = page.context.new_page()            # its review page, open in another tab
    errors = []
    review.on("pageerror", lambda e: errors.append(str(e)))
    review.goto(home.url + "short/old%20test/")
    expect(review.locator("#nc")).to_have_text("(3)")

    page.goto(home.url)
    expect(page.locator(".short")).to_have_count(2)
    card = page.locator(".short", has_text="old test")
    from_menu(card, "Delete…")
    dlg = page.locator("#deldlg")
    expect(dlg).to_be_visible()
    expect(dlg.locator("h3")).to_have_text("Delete “old test”?")
    expect(dlg).to_contain_text("shorts/.deleted")          # the tests: BF6_RECYCLE=0, no Recycle Bin
    expect(dlg).to_contain_text("Your clips, kills and moments stay")
    dlg.get_by_role("button", name="Cancel").click()        # changed my mind
    expect(dlg).to_be_hidden()
    assert (home.root / "shorts" / "old test").is_dir()

    from_menu(card, "Delete…")
    dlg.get_by_role("button", name="Delete").click()
    expect(page.locator("#sstat")).to_contain_text("Deleted old test (in shorts/.deleted/old test-")
    expect(page.locator(".short")).to_have_count(1)
    expect(page.locator(".short .n")).to_have_text("demo")
    assert not (home.root / "shorts" / "old test").exists()
    assert [p.name[:9] for p in (home.root / "shorts" / ".deleted").iterdir()] == ["old test-"]

    # The review page still open says so the next time it asks the server, and after a reload.
    review.locator(".card").first.get_by_role("button", name="Accept", exact=True).click()
    expect(review.locator("#gone")).to_be_visible()
    expect(review.locator("#gone")).to_contain_text("This short was deleted or renamed.")
    expect(review.locator("#toast")).to_be_hidden()         # no undo for a short that is gone
    for key in ("j", "a", "s", "u", "Control+z", "Space"):   # the keyboard does nothing now
        review.keyboard.press(key)
    review.evaluate("location.hash = '#cut/0'")              # nor does a tab in the URL
    review.wait_for_timeout(300)
    expect(review.locator("#gone")).to_be_visible()
    expect(review.locator("#view-l")).to_be_hidden()
    expect(review.locator("#view-c")).to_be_hidden()
    assert errors == []
    review.reload()
    expect(review.locator("#gone")).to_contain_text("This short was deleted or renamed.")
    review.locator("#gone").get_by_role("link", name="Back to Home").click()
    expect(review).to_have_url(home.url)


def test_a_card_under_the_mouse_or_the_keyboard_when_the_list_is_made_again(page: Page, make_home):
    """As it is when a build ends. A click was lost, and the open menu went back to its first line."""
    home = make_home()
    page.goto(home.url)
    wait_analysed(home)
    card = page.locator('.short[data-name="demo"]')
    more = card.locator(".more > button")
    box = more.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.evaluate("() => { document.querySelector('.short').dataset.old = 1; window.made = loadLibrary(); }")
    page.wait_for_timeout(500)
    page.mouse.up()
    expect(card.get_by_role("menuitem", name="Rename…")).to_be_visible()
    page.evaluate("window.made")
    expect(card).not_to_have_attribute("data-old", "1")                   # made again, once the mouse was up
    card.get_by_role("menuitem", name="Rename…").focus()
    page.evaluate("loadLibrary()")
    expect(card.get_by_role("menuitem", name="Rename…")).to_be_focused()
    page.keyboard.press("Escape")
    card.get_by_role("link", name="Review").focus()
    page.evaluate("loadLibrary()")
    expect(card.get_by_role("link", name="Review")).to_be_focused()


def test_disk_use_and_clean_up(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    old = home.root / "work" / "cuts" / "0123456789abcdef.mp4"     # a cut no short uses
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_bytes(b"x" * 3 * 1024 * 1024)
    video = home.root / "shorts" / "demo" / "demo.mp4"
    video.write_bytes(b"x" * 2048)
    errors = []
    page.goto(home.url + "disk/")
    expect(page.locator("tr[data-short=demo]")).to_contain_text("its cut list is empty")   # nothing to build it from
    expect(page.locator("tr[data-short=demo]").get_by_role("button", name="Delete video")).to_be_disabled()
    state = json.load(urllib.request.urlopen(home.url + "short/demo/api/state"))
    post(home, "short/demo/api/accept", {"id": state["candidates"][0]["id"]})
    page.on("pageerror", lambda e: errors.append(str(e)))

    page.goto(home.url)
    expect(page.locator("#disk")).to_contain_text("to clean up")
    page.locator("#disk").click()
    expect(page).to_have_url(home.url + "disk/")
    expect(page.locator("tr[data-group=cuts]")).to_contain_text("3.0 MB")
    expect(page.locator("tr[data-group=previews]")).to_be_visible()
    expect(page.locator("#clean")).to_have_text("Clean up 3.0 MB")

    page.locator("#clean").click()
    expect(page.locator("#mt")).to_have_text("Clean up 3.0 MB?")
    page.get_by_role("button", name="Cancel").click()
    assert old.exists()
    page.locator("#clean").click()
    page.locator("#mgo").click()
    expect(page.locator("#cleansub")).to_have_text("Nothing to clean up.")
    assert not old.exists()
    assert any((home.root / "work" / "previews").glob("*.mp4"))    # previews of current moments stay

    row = page.locator("tr[data-short=demo]")
    expect(row).to_contain_text("2 KB")
    row.get_by_role("button", name="Delete video").click()
    expect(page.locator("#mp")).to_contain_text("build it again from its page")
    page.locator("#mgo").click()
    expect(page.locator("#shorts")).to_contain_text("No built videos.")
    assert not video.exists() and (home.root / "shorts" / "demo" / "cutlist.csv").is_file()
    assert errors == []


def test_clean_up_says_what_it_keeps_for_a_short_that_cant_be_read(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    cut = home.root / "work" / "cuts" / "0123456789abcdef.mp4"
    cut.parent.mkdir(parents=True, exist_ok=True)
    cut.write_bytes(b"x" * 3 * 1024 * 1024)
    recipe = home.root / "shorts" / "demo" / "recipe.yaml"
    was = recipe.read_text(encoding="utf-8")
    recipe.write_text(was + "weapons: [M4A1\n", encoding="utf-8")
    page.goto(home.url + "disk/")
    expect(page.locator("#unsure")).to_contain_text("3.0 MB kept to be safe.")
    expect(page.locator("#unsure")).to_contain_text("demo: recipe.yaml: line")
    expect(page.locator("#cleansub")).to_have_text("Nothing to clean up.")

    recipe.write_text(was, encoding="utf-8")
    page.reload()
    expect(page.locator("#clean")).to_have_text("Clean up 3.0 MB")
    expect(page.locator("#unsure")).to_be_hidden()


def test_recordings_you_are_done_with(page: Page, make_home):
    home = make_home()
    empty = home.root / "clips" / "Replay 2026-12-14 20-00-00.mp4"        # nothing was found in it
    make_clip(empty, 3, [None])
    wait_analysed(home)
    clips = json.loads((home.root / "clips.json").read_text(encoding="utf-8"))
    if empty.name not in {c["name"] for c in clips.values()}:
        post(home, "api/analyse", {})
        wait_analysed(home)
        clips = json.loads((home.root / "clips.json").read_text(encoding="utf-8"))
    cid = next(i for i, c in clips.items() if c["name"] == empty.name)
    clips[cid]["stages"] = {"detect": {"done": "x", "kills": 0, "deaths": 0, "spawns": []}, "weapons": {"done": "x"}}   # (a test pattern has no name to find)
    (home.root / "clips.json").write_text(json.dumps(clips), encoding="utf-8")
    state = json.load(urllib.request.urlopen(home.url + "short/demo/api/state"))
    done = next(c for c in state["candidates"] if c["kills"] == 4)
    post(home, "short/demo/api/skip", {"id": done["id"]})

    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(home.url + "disk/")
    none, used = page.locator("[data-recs=none]"), page.locator("[data-recs=done]")
    expect(page.locator("#rtotal")).to_contain_text("3 recordings, ")
    expect(none.locator("tbody tr")).to_have_count(1)
    expect(none).to_contain_text("No kills found")
    expect(used.locator("tbody tr")).to_have_count(1)
    expect(used).to_contain_text("1 moment: 1 skipped")
    expect(page.locator("#rkept")).to_have_text("Not listed: 1 (moments still to pick or skip).")
    expect(page.locator("#recordings input:checked")).to_have_count(0)                # nothing beforehand
    expect(page.locator("#rgo")).to_be_disabled()

    used.get_by_role("button", name="Watch").click()
    page.wait_for_function("() => pv.videoWidth > 0 && pv.currentTime > 0")
    page.keyboard.press("Escape")
    expect(page.locator("#player")).to_be_hidden()

    none.get_by_role("checkbox").check()
    expect(page.locator("#rpicked")).to_contain_text("1 recording ticked")
    page.locator("#rgo").click()
    expect(page.locator("#mp")).to_contain_text("1 file, ")
    expect(page.locator("#mp")).not_to_contain_text("posted short")                   # nothing of it can be in one
    page.get_by_role("button", name="Cancel").click()
    used.get_by_role("checkbox").check()
    page.locator("#rgo").click()
    expect(page.locator("#mt")).to_have_text("Move 2 recordings to the Recycle Bin?")
    expect(page.locator("#mp")).to_contain_text("2 files, ")
    expect(page.locator("#mp")).to_contain_text("A posted short may not build again without its recordings")
    assert empty.is_file()
    post(home, "short/demo/api/unskip", {"id": done["id"]})                          # meanwhile, in another tab
    page.locator("#mgo").click()
    expect(page.locator("#done")).to_contain_text("Moved 1 recording, ")
    expect(page.locator("#err")).to_contain_text("moments still to pick or skip")
    expect(page.locator("#rtotal")).to_contain_text("2 recordings, ")
    expect(page.locator("#rbar")).to_be_hidden()
    assert not empty.exists() and (home.root / "recycled" / empty.name).is_file()    # the tests: BF6_RECYCLE=0
    assert (home.root / "clips" / done["clip_name"]).is_file()
    assert errors == []


def test_more_recordings_than_the_recycle_bin_has_room_for_cant_go(page: Page, make_home):
    home = make_home()
    row = lambda i, **more: {"id": f"c{i}", "name": f"Replay {i}.mp4", "recorded_at": f"2026-12-0{i}T20:00:00", "size": 3 * 1024 ** 3,
                             "kills": 0, "why": "No kills found", "refused": "", "drive": "C:", **more}
    page.route("**/api/recordings", lambda r: r.fulfill(json={
        "recordings": 4, "size": 9e9, "busy": False, "trouble": [], "kept": [], "drives": {"C:": {"holds": 50 * 1024 ** 3, "room": 5 * 1024 ** 3}},
        "groups": [{"key": "none", "label": "No kills in them", "about": "", "rows": [row(1), row(2), row(3, refused="N: is a network drive", drive="")]}]}))
    page.goto(home.url + "disk/")
    rows = page.locator("[data-recs=none] tbody tr")
    expect(rows.nth(2)).to_contain_text("Can't go: N: is a network drive")
    expect(rows.nth(2).get_by_role("checkbox")).to_be_disabled()
    page.get_by_role("button", name="Tick all", exact=True).click()
    expect(page.locator("#rpicked")).to_contain_text("2 recordings ticked, 6.0 GB. The Recycle Bin of C: has room for 5.0 GB")
    expect(page.locator("#rgo")).to_be_disabled()
    rows.nth(0).get_by_role("checkbox").uncheck()
    expect(page.locator("#rgo")).to_be_enabled()


def test_a_damaged_data_file_is_said_and_a_backup_can_be_gone_back_to(page: Page, make_home):
    """The home page stayed on "Loading…", and the disk page didn't show the backups."""
    home = make_home()
    wait_analysed(home)
    f = home.root / "clips.json"
    f.write_bytes(f.read_bytes()[:300])
    page.goto(home.url)
    expect(page.locator("#config")).to_contain_text("clips.json can't be read: ")
    expect(page.locator("#config")).to_contain_text("go back to a backup on the Disk use page.")
    page.goto(home.url + "disk/")
    expect(page.locator("#err")).to_contain_text("clips.json can't be read: ")
    page.locator("#blist tr").last.get_by_role("button", name="Go back to this…").click()
    page.locator("#mgo").click()
    expect(page.locator("#done")).to_contain_text("Went back to today")
    expect(page.locator("#err")).to_be_hidden()
    expect(page.locator("#total")).not_to_have_text("Not measured")
    page.goto(home.url)
    expect(page.locator("#config")).to_be_hidden()
    expect(page.locator(".short")).to_have_count(1)


def test_go_back_to_a_backup(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(home.url + "disk/")
    rows = page.locator("#blist tr")
    expect(rows).to_have_count(1)                                   # the day's first analysis (making the library)
    expect(rows).to_contain_text("Today")
    expect(rows).to_contain_text("8 kills, 0 named by you")

    key = json.load(urllib.request.urlopen(home.url + "kills/api/kills?weapon=M67"))["kills"][0]["key"]
    post(home, "kills/api/decide", {"key": key, "weapon": "WRONG"})
    rows.get_by_role("button", name="Go back to this…").click()
    expect(page.locator("#mt")).to_contain_text("Go back to today")
    expect(page.locator("#mp")).to_contain_text("8 kills, 0 named by you")
    page.get_by_role("button", name="Cancel").click()
    assert "WRONG" in (home.root / "kills.csv").read_text(encoding="utf-8")

    rows.get_by_role("button", name="Go back to this…").click()
    page.locator("#mgo").click()
    expect(page.locator("#done")).to_contain_text("Went back to today")
    expect(rows).to_have_count(2)                                   # how it was before can be gone back to
    expect(rows.first).to_contain_text("before going back to an older backup")
    expect(rows.first).to_contain_text("8 kills, 1 named by you, 1 short")
    kills = (home.root / "kills.csv").read_text(encoding="utf-8")
    assert "WRONG" not in kills and "M67" in kills
    assert errors == []


def test_clips_that_cant_be_read(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    page.goto(home.url)
    expect(page.locator("#asub")).to_contain_text("2 clips")
    expect(page.locator("#unread")).to_be_hidden()
    f = home.root / "clips" / "Replay (new).mp4"
    f.write_bytes(b"")
    page.locator("#a-new").click()                                  # perhaps it's only just being recorded
    expect(page.locator("#writing")).to_contain_text("1 recording is still being written")
    expect(page.locator("#writing")).to_contain_text("Replay (new).mp4")
    bad = page.locator("#unread")
    expect(bad).to_be_hidden()
    os.utime(f, (time.time() - 600,) * 2)
    page.locator("#a-new").click()
    expect(page.locator("#writing")).to_be_hidden()
    expect(bad).to_contain_text("1 clip can't be read")
    expect(bad).to_contain_text("Replay (new).mp4 · empty file")
    expect(bad.get_by_role("button", name="Show in folder")).to_have_count(1)
    expect(page.locator("#astate")).to_have_text("Up to date")
    expect(page.locator("#asub")).to_contain_text("2 clips · 8 kills")      # not counted as one
    (home.root / "clips" / "Replay (new).mp4").unlink()
    page.locator("#a-new").click()
    expect(bad).to_be_hidden()


def test_recipes_styles_and_shorts_that_cant_be_read(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    page.goto(home.url)
    expect(page.locator(".short")).to_have_count(1)
    expect(page.locator("#sunread")).to_be_hidden()
    expect(page.locator("#punread")).to_be_hidden()

    (home.root / "recipes" / "typo.yaml").write_text("kills_min: three\norder: newest\n", encoding="utf-8")
    (home.root / "styles" / "mine.yaml").write_text("output: {width: 1080\n", encoding="utf-8")
    (home.root / "shorts" / "demo" / "recipe.yaml").write_text("weapons: [P90\norder: newest\n", encoding="utf-8")
    page.reload()
    short, presets = page.locator("#sunread"), page.locator("#punread")
    expect(short).to_contain_text("1 short can't be read")
    expect(short.locator(".brk")).to_contain_text("demo · recipe.yaml, lines 1-2: ")
    expect(short.get_by_role("button", name="Show in folder")).to_be_visible()
    expect(page.locator("#grid")).to_have_text("")                       # not "No shorts yet"
    expect(presets).to_contain_text("1 recipe and 1 style can't be read")
    expect(presets.locator(".brk").first).to_contain_text("typo · typo.yaml, kills_min must be a whole number, not 'three'")
    page.get_by_role("button", name="New short").click()
    expect(page.locator("#nrecipe option[disabled]")).to_have_text(["typo (can't be read)"])
    expect(page.locator("#nstyle option[disabled]")).to_have_text(["mine (can't be read)"])

    presets.get_by_role("link", name="Open").first.click()               # corrected with the form
    expect(page.locator("#eproblem")).to_contain_text("kills_min must be a whole number, not 'three'")
    expect(page.locator('#lrecipes [data-name="typo"] .bad')).to_contain_text("can't be read")
    expect(page.locator("#r-order")).to_have_value("newest")             # the rest of it is kept
    page.locator("#r-kills").fill("3")
    page.locator("#bsave").click()
    expect(page.locator("#estat")).to_have_text("Saved")
    expect(page.locator("#eproblem")).to_be_hidden()
    expect(page.locator("#lrecipes .bad")).to_have_count(0)
    page.goto(home.url)
    expect(presets).to_contain_text("1 style can't be read")


def test_redetecting_asks_first(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    first = status(home)["jobs"]["analyse"]["id"]
    page.goto(home.url)
    expect(page.locator("#a-redetect")).to_be_enabled()
    page.locator("#a-redetect").click()
    assert "Find the kills in all 2 clips again?" in answer(page, yes=False)
    page.wait_for_timeout(500)
    assert status(home)["jobs"]["analyse"]["id"] == first

    page.locator("#a-weapons").click()
    assert "Weapon names you corrected are kept" in answer(page)
    wait_until(lambda: status(home)["jobs"]["analyse"]["id"] != first, what="the new analysis")
    expect(page.locator("#astate")).to_have_text("Up to date", timeout=30000)
    assert status(home)["jobs"]["analyse"]["title"] == "Re-identifying weapons"


def test_the_update_button(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    posted = []

    def fake_home(route):
        s = json.loads(route.fetch().text())
        s["version"] = "v0.5.0"
        s["update"] = {"current": "v0.5.0", "available": "v0.6.0", "page": "https://example.invalid/notes", "note": ""}
        if posted:
            s["jobs"]["update"] = {"id": 7, "lane": "update", "title": "Updating to v0.6.0", "state": "running",
                                   "last": "Downloading v0.6.0 (245 MB) ...", "lines": [], "progress": None}
        route.fulfill(json=s)

    page.route("**/api/home*", fake_home)
    page.route("**/api/update", lambda route: posted.append(route.request.method) or route.fulfill(json={"state": "running"}))
    page.goto(home.url)
    expect(page.locator("#ubtn")).to_have_text("Update to v0.6.0")
    expect(page.locator("#unotes")).to_have_attribute("href", "https://example.invalid/notes")
    page.locator("#ubtn").click()
    assert "Install bf6-shorts v0.6.0 now?" in answer(page)
    expect(page.locator("#ustat")).to_have_text("Updating to v0.6.0: Downloading v0.6.0 (245 MB) ...")
    expect(page.locator("#ubtn")).to_be_hidden()
    expect(page.locator("#a-new")).to_be_disabled()
    assert posted == ["POST"]


def test_check_for_updates(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    update = {"current": "v0.5.0", "available": None, "can_check": True, "page": "", "note": ""}
    answers = [(409, {"error": "Could not reach GitHub to check for updates: offline"}), (200, dict(update)),
               (200, {**update, "available": "v0.6.0"})]

    def fake_home(route):
        s = json.loads(route.fetch().text())
        s.update(version="v0.5.0", update=dict(update))
        route.fulfill(json=s)

    def fake_check(route):
        code, res = answers.pop(0)
        if code == 200:
            update.update(res)
        route.fulfill(status=code, json=res)

    page.goto(home.url)
    expect(page.locator("#version")).to_have_text("from source")
    expect(page.locator("#ucheck")).to_be_hidden()
    page.route("**/api/home*", fake_home)
    page.route("**/api/check-update", fake_check)
    page.goto(home.url)
    page.locator("#ucheck").click()
    expect(page.locator("#ustat")).to_have_text("Could not reach GitHub to check for updates: offline")
    page.locator("#ucheck").click()
    expect(page.locator("#ustat")).to_have_text("You have the latest version (v0.5.0)")
    page.locator("#ucheck").click()
    expect(page.locator("#ubtn")).to_have_text("Update to v0.6.0")
    expect(page.locator("#ucheck")).to_be_hidden()
    expect(page.locator("#ustat")).to_have_text("")


def test_release_notes_from_the_version_number(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    notes = ("## What's new\r\n\r\n- **Bold `x*y` one**: *Update* it\r\n  on two lines, see [the notes](https://example.invalid/a_b).\r\n"
             "- <img src=x onerror=alert(1)> [bad](javascript:alert(1))\r\n\r\nNothing to do.\r\n\r\n## Commits\r\n\r\n- fix: a (123)")
    releases = [{"tag": "v0.6.0", "date": "2026-12-18", "notes": notes, "page": "https://example.invalid/6"},
                {"tag": "v0.5.0", "date": "2026-12-17", "notes": "**Full Changelog**: https://example.invalid/c", "page": ""},
                {"tag": "v0.4.0", "date": "2026-12-16", "notes": "Old", "page": ""}]
    answers = [(409, {"error": "Could not get the release notes from GitHub: offline"}),
               (200, {"current": "v0.5.0", "releases": releases})]
    page.route("**/api/release-notes", lambda r: (lambda a: r.fulfill(status=a[0], json=a[1]))(answers.pop(0)))
    page.goto(home.url)
    page.locator("#version").click()
    expect(page.locator("#nt-msg")).to_have_text("Could not get the release notes from GitHub: offline")
    page.keyboard.press("Escape")
    expect(page.locator("#notesdlg")).to_be_hidden()
    page.locator("#version").click()
    expect(page.locator("#nt-list h4")).to_have_text(["v0.6.02026-12-18newOn GitHub", "v0.5.02026-12-17your version",
                                                      "v0.4.02026-12-16"])
    first = page.locator("#nt-list section").first
    expect(first.locator("li").first).to_have_text("Bold x*y one: Update it on two lines, see the notes.")
    expect(first.locator("li b code")).to_have_text("x*y")
    expect(first.locator("li a")).to_have_attribute("href", "https://example.invalid/a_b")
    expect(first.locator("li").nth(1)).to_have_text("<img src=x onerror=alert(1)> [bad](javascript:alert(1))")
    expect(first.get_by_text("fix: a (123)")).to_be_hidden()               # commits are folded away
    expect(page.locator("#nt-list section").nth(1)).to_contain_text("No notes were written for this release.")
    page.get_by_role("button", name="Close").click()
    expect(page.locator("#notesdlg")).to_be_hidden()


def test_the_shorts_come_before_checking_for_clips(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    page.goto(home.url)
    expect(page.locator("#a-new")).to_have_text("Check for new clips")
    expect(page.locator("#a-new")).not_to_have_class("b accept")       # green is for working on a short
    assert page.locator("main > section:not([hidden])").evaluate_all("s => s.map(x => x.id)") == ["shorts", "analysis", "kills", "presets"]
    expect(page.locator("#achip")).to_be_hidden()


def test_a_cards_length_and_the_shorts_limit(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    ids = [m["id"] for m in json.load(urllib.request.urlopen(home.url + "short/demo/api/state"))["candidates"]]
    cuts = lambda secs, tr="": post(home, "short/demo/api/cutlist", {"items": [  # noqa: E731
        {"moment_id": i, "in": 0, "out": secs, "transition": tr, "audio": ""} for i in ids]})
    line = page.locator('.short[data-name="demo"] .meta .sub').nth(1)
    for secs, tr, text in ((10, "", "3 cuts · 30 s · "), (10, "fade:1.00", "3 cuts · 28 s · "), (25, "", "3 cuts · 1:15 · "),
                           (60, "", "3 cuts · 3:00 · "), (60.1, "", "3 cuts · 3:01, over the 3:00 Shorts limit · "),
                           (60.5, "fade:1.00", "3 cuts · 3:00 · ")):
        cuts(secs, tr)
        page.goto(home.url)
        expect(line).to_contain_text(text)
        page.goto(home.url + "short/demo/#cut")                         # the review page agrees
        total = page.locator("#cuttotal")
        expect(total).to_contain_text("3 cuts · ")
        assert ("over the 3:00 Shorts limit" in total.text_content()) == ("over" in text)


def test_mark_a_short_as_posted(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    post(home, "api/new", {"name": "friday", "recipe": "all"})
    (home.root / "shorts" / "friday" / "friday.mp4").write_bytes(b"mp4")
    f = home.root / "shorts" / "friday" / "posted.json"
    page.goto(home.url)
    names, tabs, dialog = page.locator(".short .n"), page.locator("#stabs button"), page.locator("#postdlg")
    card = page.locator('.short[data-name="friday"]')
    expect(names).to_have_count(2)
    expect(page.locator("#stabs")).to_be_hidden()                      # nothing to split yet
    expect(page.locator('.short[data-name="demo"] [data-act=posted]')).to_have_count(0)     # never built
    from_menu(card, "Mark as posted…")
    expect(page.locator("#post-date")).to_have_value(date.today().isoformat())
    expect(page.locator("#post-no")).to_be_hidden()
    page.locator("#post-link").fill("my video")
    page.locator("#post-go").click()
    expect(page.locator("#post-err")).to_contain_text("isn't a web address")
    page.locator("#post-link").fill("")                                # optional
    page.locator("#post-go").click()
    expect(dialog).not_to_have_class("modal on")
    expect(tabs).to_have_text(["To do 1", "Posted 1", "All 2"])
    expect(names).to_have_text(["demo"])
    assert json.loads(f.read_text(encoding="utf-8")) == {"date": date.today().isoformat(), "link": ""}

    page.locator("#sstat").get_by_role("button", name="Undo").click()
    expect(page.locator("#sstat")).to_have_text("friday is back in To do")
    expect(names).to_have_count(2)
    assert not f.exists()

    from_menu(card, "Mark as posted…")
    page.locator("#post-date").fill("2026-12-20")
    page.locator("#post-link").fill("youtube.com/shorts/abc")
    page.keyboard.press("Enter")
    tabs.nth(1).click()
    expect(names).to_have_text(["friday"])
    expect(card.locator(".tag")).to_have_text("posted")
    expect(card.locator(".pst")).to_contain_text("2026")
    expect(card.locator(".pst a")).to_have_attribute("href", "https://youtube.com/shorts/abc")
    page.reload()                                                      # the tab is remembered
    expect(names).to_have_text(["friday"])

    from_menu(card, "Posted…")
    expect(page.locator("#post-date")).to_have_value("2026-12-20")
    expect(page.locator("#post-link")).to_have_value("https://youtube.com/shorts/abc")
    page.locator("#post-no").click()
    expect(page.locator("#stabs")).to_be_hidden()
    expect(names).to_have_count(2)
    assert not f.exists()


def test_rename_a_short_on_the_home_page(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    (home.root / "shorts" / "demo" / "demo.mp4").write_bytes(b"x" * 2048)
    page.goto(home.url)
    page.evaluate("localStorage.setItem('bf6-sort:/short/demo/', 'newest')")
    card = page.locator(".short")
    from_menu(card, "Rename…")
    expect(page.locator("#ren-name")).to_have_value("demo")
    page.fill("#ren-name", "a/b")
    page.keyboard.press("Enter")
    expect(page.locator("#ren-err")).to_contain_text("can't be a short's name")
    page.fill("#ren-name", "Friday night")
    page.keyboard.press("Enter")
    expect(page.locator("#rendlg")).not_to_have_class("modal on")
    expect(card.locator(".n")).to_have_text("Friday night")
    expect(page.locator("#sstat")).to_have_text("Renamed demo to Friday night")
    assert (home.root / "shorts" / "Friday night" / "Friday night.mp4").is_file()
    assert not (home.root / "shorts" / "demo").exists()
    card.get_by_role("link", name="Review").click()
    expect(page.locator("#title")).to_have_text("Short: Friday night")
    expect(page.locator("#sort")).to_have_value("newest")


def test_rename_a_short_on_its_review_page(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    page.goto(home.url + "short/demo/")
    page.select_option("#sort", "newest")
    page.locator("#tab-l").click()
    page.get_by_role("button", name="Rename").click()
    page.fill("#renname", "nope")
    page.keyboard.press("Escape")
    expect(page.locator("#title")).to_have_text("Short: demo")
    page.get_by_role("button", name="Rename").click()
    page.fill("#renname", "-")
    page.keyboard.press("Enter")
    expect(page.locator("#renerr")).to_contain_text("can't be a short's name")
    page.fill("#renname", "Friday night")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page).to_have_url(home.url + "short/Friday%20night/#cut")
    expect(page.locator("#title")).to_have_text("Short: Friday night")
    expect(page.locator("#sort")).to_have_value("newest")
    page.goto(home.url + "short/demo/")
    expect(page.locator("#gone")).to_contain_text("This short was deleted or renamed.")


def test_sequel_from_the_card_and_the_review_page(page: Page, make_home):
    """Build a short, start a sequel from its card, build that, and go on from its review page
    until nothing is left."""
    home = make_home()
    wait_analysed(home)
    page.goto(home.url + "short/demo/")
    expect(page.locator("#nc")).to_have_text("(3)")
    expect(page.locator("#sequelbtn")).to_be_hidden()               # not built yet
    page.locator(".card").first.get_by_role("button", name="Accept", exact=True).click()
    expect(page.locator("#nc")).to_have_text("(2)")
    page.click("#buildbtn")
    expect(page.locator("#sequelbtn")).to_be_visible(timeout=60000)      # once it's built
    expect(page.locator("#sequelbtn")).to_be_enabled()

    page.goto(home.url)
    from_menu(page.locator('.short[data-name="demo"]'), "Make a sequel")
    expect(page.locator("#title")).to_have_text("Short: demo 2")
    expect(page.locator(".card .badge")).to_have_text(["single", "quad"])
    expect(page.locator("#used")).to_have_text("1 used before")
    page.locator(".card").first.get_by_role("button", name="Accept", exact=True).click()
    expect(page.locator("#nc")).to_have_text("(1)")
    page.click("#buildbtn")
    expect(page.locator("#sequelbtn")).to_be_visible(timeout=60000)      # once it's built
    expect(page.locator("#sequelbtn")).to_be_enabled()

    page.click("#sequelbtn")
    expect(page.locator("#title")).to_have_text("Short: demo 3")
    expect(page.locator(".card .badge")).to_have_text(["quad"])

    page.goto(home.url + "short/demo%202/")
    page.locator(".card").first.get_by_role("button", name="Accept", exact=True).click()
    expect(page.locator("#nc")).to_have_text("(0)")
    expect(page.locator("#sequelbtn")).to_be_disabled()
    page.goto(home.url)
    expect(page.locator('.short[data-name="demo 2"] [data-act=sequel]')).to_be_disabled()
    expect(page.locator('.short[data-name="demo 3"] [data-act=sequel]')).to_have_count(0)


def test_the_shorts_are_not_drawn_again_at_every_poll(page: Page, make_home):
    """Nothing changed, and no automation ever ran: a card stays the same one, so its buttons can be clicked."""
    home = make_home()
    wait_analysed(home)
    page.goto(home.url)
    expect(page.locator(".short")).to_have_count(1)
    page.evaluate("poll()")                                # the analysis may have ended since the first one
    page.wait_for_load_state("networkidle")
    asked = []
    page.on("request", lambda r: asked.append(r.url) if r.url.endswith("/api/library") else None)
    page.evaluate("document.querySelector('.short').same = true")
    for _ in range(3):
        page.evaluate("poll()")
    page.wait_for_load_state("networkidle")
    assert asked == []
    assert page.evaluate("document.querySelector('.short').same") is True


def test_escape_closes_the_naming_dialog(page: Page, make_home):
    home = make_home(unnamed=2)
    wait_analysed(home)
    page.goto(home.url)
    dialog = page.locator("#dlg")
    expect(dialog).to_be_visible()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    page.reload()                                          # as "Later" does: not asked again for these
    expect(page.locator("#suggest")).to_be_visible()
    expect(dialog).to_be_hidden()


@pytest.fixture
def first_start(tmp_path, monkeypatch):
    """A home server in an empty folder, on a PC with clips of NightOwl77 in Videos/Battlefield 6, and
    a folder of other videos."""
    root, videos = tmp_path / "tool", tmp_path / "Videos"
    root.mkdir()
    shutil.copy(REPO / "config.example.yaml", root / "config.example.yaml")
    for d in ("assets", "icons"):
        shutil.copytree(REPO / d, root / d)
    (videos / "Battlefield 6").mkdir(parents=True)
    (videos / "Holiday").mkdir()
    lines = [(1 + 2 * i, "kill", "M4A1" if i % 2 else "M60", who) for i, who in enumerate(("Waspinator", "Colinw", "Hopper", "Jorgen", "MAleman77"))]
    for n in (1, 2):             # one shows the name too seldom to learn how it looks
        feed_clip(videos / "Battlefield 6" / f"Night {n}.mp4", 14 + n, lines, "NightOwl77")
    make_clip(videos / "Holiday" / "beach.mp4", 2, [None])
    monkeypatch.setenv("BF6_VIDEOS", str(videos))
    proc, url = start_home(root)
    yield SimpleNamespace(url=url, root=root, videos=videos)
    proc.terminate()
    proc.wait(10)


def saved(home) -> dict:
    return yaml.safe_load((home.root / "config.yaml").read_text(encoding="utf-8"))


def test_the_first_start_suggests_the_folder_and_the_name(page: Page, first_start):
    page.goto(first_start.url)
    expect(page.locator("#st-t")).to_have_text("Before the first analysis")
    expect(page.locator(".fold")).to_have_count(1)
    expect(page.locator(".fold")).to_contain_text("Videos/Battlefield 6")
    expect(page.locator("#st-suggest button")).to_contain_text("Videos/Holiday")
    expect(page.locator("#a-new")).to_be_disabled()
    expect(page.locator("#config")).to_be_hidden()
    name = page.locator("#st-name")
    expect(name).to_have_value("NightOwl77", timeout=30000)
    expect(page.locator(".nm")).to_have_attribute("aria-pressed", "true")
    assert page.locator(".nm img").evaluate("async i => { await i.decode(); return i.naturalWidth; }") > 100
    name.fill("SomebodyElse")                                       # typed over it: the page says what the clips show
    expect(page.locator("#st-hint")).to_contain_text("Your clips show NightOwl77")
    page.click(".nm")
    expect(name).to_have_value("NightOwl77")
    page.click("#st-save")
    expect(page.locator("#setup")).to_be_hidden()
    expect(page.locator("#cfgtext")).to_contain_text("Your name: NightOwl77 · Clip folder: ")
    expect(page.locator("#asub")).to_contain_text("2 clips · 10 kills", timeout=150000)      # a whole analysis: 10 to 60 s on CI
    got = saved(first_start)
    assert got["player_name"] == "NightOwl77" and got["clip_sources"] == [(first_start.videos / "Battlefield 6").as_posix()]


def test_a_folder_picked_and_a_name_typed(page: Page, first_start):
    page.goto(first_start.url)
    page.click("[data-drop='0']")
    expect(page.locator("#st-save")).to_be_disabled()
    page.click("#st-add")
    page.click("#pk-list button:has-text('Holiday')")
    expect(page.locator("#pk-n")).to_have_text("1 clip in this folder")
    page.click("#pk-up")
    expect(page.locator("#pk-list button")).to_have_count(2)
    page.fill("#pk-path", str(first_start.videos / "nope"))
    page.press("#pk-path", "Enter")
    expect(page.locator("#pk-err")).to_contain_text("There is no folder")
    page.keyboard.press("Escape")
    expect(page.locator("#pickdlg")).to_be_hidden()
    page.click("#st-add")
    page.fill("#pk-path", str(first_start.videos / "Holiday"))
    page.press("#pk-path", "Enter")
    expect(page.locator("#pk-n")).to_have_text("1 clip in this folder")
    page.click("#pk-use")
    expect(page.locator(".fold")).to_contain_text("Videos/Holiday")
    expect(page.locator("#st-hint")).to_contain_text("No name found in your clip", timeout=30000)
    page.fill("#st-name", "MyOwnName")
    page.press("#st-name", "Enter")
    expect(page.locator("#setup")).to_be_hidden()
    assert saved(first_start)["player_name"] == "MyOwnName"
    expect(page.locator("#astate")).to_contain_text("Could not find 'MyOwnName' often enough", timeout=30000)
    page.click("#cfgedit")                                             # and it can be put right there
    expect(page.locator("#st-name")).to_have_value("MyOwnName")


def test_a_path_pasted_into_the_picker_takes_the_place_of_the_one_there(page: Page, first_start):
    page.goto(first_start.url)
    page.click("#st-add")
    expect(page.locator("#pk-list button")).to_have_count(2)            # loaded, with the Videos folder's path in the field
    page.keyboard.insert_text(str(first_start.videos / "Holiday"))
    page.keyboard.press("Enter")
    expect(page.locator("#pk-n")).to_have_text("1 clip in this folder")
    page.fill("#pk-path", str(first_start.videos / "nope"))
    page.press("#pk-path", "Enter")
    expect(page.locator("#pk-err")).to_contain_text("There is no folder")
    expect(page.locator("#pk-n")).to_have_text("")                      # that was of the folder before


def test_a_double_click_opens_one_folder(page: Page, first_start):
    for d in ("2026/December", "2026/November", "2025"):
        (first_start.videos / "Clips" / d).mkdir(parents=True)
    page.goto(first_start.url)
    page.click("#st-add")
    page.fill("#pk-path", str(first_start.videos))
    page.press("#pk-path", "Enter")
    expect(page.locator("#pk-list button")).to_have_text(["Battlefield 6", "Clips", "Holiday"])
    double_click(page.locator("#pk-list button").nth(1), lambda: expect(page.locator("#pk-list button")).to_have_text(["2025", "2026"]))
    page.wait_for_timeout(300)
    expect(page.locator("#pk-path")).to_have_value((first_start.videos / "Clips").as_posix())


def test_the_form_goes_when_config_yaml_is_filled_in_by_hand(page: Page, first_start):
    page.goto(first_start.url)
    expect(page.locator("#setup")).to_be_visible()
    config = first_start.root / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace('player_name: ""', "player_name: Tester"), encoding="utf-8")
    expect(page.locator("#setup")).to_be_hidden(timeout=10000)        # noticed without a reload
    expect(page.locator("#a-new")).to_be_enabled()
    page.goto(first_start.url + "stats/")
    expect(page.locator(".empty")).to_contain_text("No kills yet")


def test_changing_the_name_later(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    page.goto(home.url)
    expect(page.locator("#setup")).to_be_hidden()
    expect(page.locator("#cfgtext")).to_have_text("Your name: Tester · Clip folder: clips/")
    page.click("#cfgedit")
    expect(page.locator("#st-name")).to_have_value("Tester")
    expect(page.locator(".fold")).to_contain_text("2 clips")
    page.fill("#st-name", "Nobody")
    page.click("#st-cancel")
    expect(page.locator("#setup")).to_be_hidden()
    assert saved(home)["player_name"] == "Tester"
    page.click("#cfgedit")
    expect(page.locator("#st-name")).to_have_value("Tester")
    page.fill("#st-name", "Tester2")
    page.click("#st-save")
    expect(page.locator("#st-note")).to_contain_text("Clips analyzed before keep the kills found for Tester")
    expect(page.locator("#cfgtext")).to_contain_text("Your name: Tester2")
    got = saved(home)
    assert got == {"clip_sources": ["clips/"], "player_name": "Tester2", "game_process": "bf6-test-game.exe", "audio_tracks": ["Battlefield"]}
    assert status(home)["counts"]["kills"] == 8


def test_the_default_sound(page: Page, make_home):
    home = make_home()
    wait_analysed(home)
    page.goto(home.url)
    page.click("#cfgedit")
    boxes = page.locator("#st-tracks input")
    expect(page.locator("#st-tracks label")).to_have_text(["Full Mix", "Battlefield", "Discord", "Mic"])
    assert [boxes.nth(i).is_checked() for i in range(4)] == [False, True, False, False]
    boxes.nth(1).uncheck()
    expect(page.locator("#st-sound-s")).to_contain_text("first track is used")
    boxes.nth(1).check()
    boxes.nth(3).check()
    page.click("#st-save")
    expect(page.locator("#st-note")).to_contain_text("The default sound is changed")
    assert saved(home)["audio_tracks"] == ["Battlefield", "Mic"]

    def remade():
        return any('"audio": [2, 4]' in f.read_text(encoding="utf-8") for f in (home.root / "work/previews").glob("*.json"))
    wait_until(remade, 60, "the previews with the new sound")


@pytest.mark.parametrize("sees_done", [True, False])
def test_the_page_loads_again_after_an_update(page: Page, make_home, sees_done):
    """Also when the tool stopped before the page saw the update finish, which is usual: it stops at once."""
    home = make_home()
    state = {"phase": "before"}

    def fake(route):
        if state["phase"] == "stopped":
            return route.abort()
        s = route.fetch().json()
        new = state["phase"] == "new"
        s.update(version="v0.6.0" if new else "v0.5.0")
        s["update"] = {"current": s["version"], "available": None if new else "v0.6.0", "page": "", "note": ""}
        if state["phase"] in ("running", "done"):
            s["jobs"]["update"] = {"id": 7, "lane": "update", "title": "Updating to v0.6.0", "state": state["phase"],
                                   "last": "Installing ...", "error": "", "progress": None, "result": None}
        route.fulfill(json=s)

    def start(route):
        state["phase"] = "running"
        route.fulfill(json={"state": "running"})

    page.route("**/api/home*", fake)
    page.route("**/api/update", start)
    page.goto(home.url)
    page.evaluate("window.oldPage = true")
    page.click("#ubtn")
    answer(page)
    expect(page.locator("#ustat")).to_contain_text("Installing ...")
    if sees_done:
        state["phase"] = "done"
        expect(page.locator("#ustat")).to_have_text("Restarting with the new version…")
    state["phase"] = "stopped"
    expect(page.locator("#offline")).to_have_text("Restarting with the new version…")
    state["phase"] = "new"
    page.wait_for_function("!window.oldPage")
    expect(page.locator("#version")).to_have_text("v0.6.0")


def test_the_page_goes_on_after_the_tool_could_not_read_its_files(page: Page, make_home):
    """One failed answer (a file that is just being replaced, say) stopped the page for good: no progress, nothing said."""
    home = make_home()
    wait_analysed(home)
    page.goto(home.url)
    expect(page.locator(".short")).to_have_count(1)
    clips = home.root / "clips.json"
    was = clips.read_bytes()
    clips.unlink()
    clips.mkdir()                 # something there that can't be opened
    expect(page.locator("#offline")).to_be_visible(timeout=15000)
    expect(page.locator("#offline")).to_contain_text("The tool can't show how things are: ")
    clips.rmdir()
    clips.write_bytes(was)
    expect(page.locator("#offline")).to_be_hidden(timeout=10000)
    with page.expect_request("**/api/home*", timeout=10000):
        pass


def test_the_count_of_moments_is_of_what_is_picked_now(page: Page, make_home):
    """A slower answer about the recipe picked before came in last, and stayed."""
    home = make_home()
    page.add_init_script("""const ask = window.fetch; window.fetch = async (u, o) => {
        const r = await ask(u, o);
        if (String(u).includes('recipe=all')) await new Promise(go => setTimeout(go, 700));
        return r; }""")
    page.goto(home.url + "#new")
    page.select_option("#nrecipe", "multi-kills")
    expect(page.locator("#nmatch")).to_have_text("2 moments match")
    page.select_option("#nrecipe", "all")
    page.wait_for_timeout(300)                              # asked, not answered yet
    page.select_option("#nrecipe", "multi-kills")
    page.wait_for_timeout(1000)
    expect(page.locator("#nmatch")).to_have_text("2 moments match")
    page.select_option("#nrecipe", "all")
    expect(page.locator("#nmatch")).to_have_text("3 moments match")


SLOW_ANSWERS = """([part, ms]) => { const ask = window.fetch; window.fetch = async (u, o) => {
    const r = await ask(u, o);
    if (String(u).includes(part)) await new Promise(go => setTimeout(go, ms));
    return r; } }"""


def test_a_slow_answer_leaves_the_dialog_of_another_short_open(page: Page, make_home):
    """Esc while one is being deleted, then Delete on another: the end of the first closed the second's question,
    and what went wrong with the first was said about the second."""
    home = make_home()
    for name in ("one", "two"):
        post(home, "api/new", {"name": name, "recipe": "all"})
    page.goto(home.url)
    expect(page.locator(".short")).to_have_count(3)
    page.evaluate(SLOW_ANSWERS, ["-short", 700])
    card = lambda name: page.locator(".short").filter(has=page.locator(".n", has_text=re.compile(f"^{name}$")))  # noqa: E731
    from_menu(card("one"), "Delete…")
    page.click("#del-go")
    page.keyboard.press("Escape")
    from_menu(card("two"), "Delete…")
    expect(page.locator("#sstat")).to_contain_text("Deleted one")
    expect(page.locator("#del-t")).to_have_text("Delete “two”?")
    expect(page.locator("#deldlg")).to_be_visible()
    page.keyboard.press("Escape")

    from_menu(card("two"), "Rename…")
    page.fill("#ren-name", "demo")
    page.click("#ren-go")
    page.keyboard.press("Escape")
    from_menu(card("demo"), "Rename…")
    expect(page.locator("#sstat")).to_contain_text("two: ")
    expect(page.locator("#sstat")).to_contain_text("already")
    expect(page.locator("#ren-t")).to_have_text("Rename “demo”")
    expect(page.locator("#ren-err")).to_be_hidden()


def test_disk_use_opened_during_the_analysis_goes_on_after_it(page: Page, make_home):
    """Its buttons stayed grey until the page was loaded again."""
    home, left = make_home(), [1, 1, 1]
    wait_until(lambda: not json.load(urllib.request.urlopen(home.url + "disk/api/usage"))["busy"], 60, "the analysis on start")

    def still_busy(route):
        got = route.fetch().json()
        route.fulfill(json={**got, "busy": bool(left and left.pop())})
    for what in ("usage", "recordings", "busy"):
        page.route(f"**/disk/api/{what}", still_busy)
    page.goto(home.url + "disk/")
    go_back = page.get_by_role("button", name="Go back to this…")
    expect(go_back).to_be_disabled()
    expect(page.locator("#cleansub")).to_have_text("Wait until analysis and builds have finished.")
    expect(go_back).to_be_enabled(timeout=15000)
    expect(page.locator("#cleansub")).not_to_contain_text("Wait")
    expect(page.locator("#rpicked")).not_to_contain_text("Wait")


def test_going_back_to_a_backup_leaves_another_question_open(page: Page, make_home):
    home = make_home()
    page.goto(home.url + "disk/")
    page.evaluate(SLOW_ANSWERS, ["api/restore", 700])
    page.get_by_role("button", name="Go back to this…").click()
    page.click("#mgo")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Go back to this…").click()
    expect(page.locator("#done")).to_contain_text("Went back to today")
    expect(page.locator("#modal")).to_be_visible()


def test_buttons_say_when_the_tool_is_closed(page: Page, make_home):
    """Delete and Rename stayed grey, with no word about why."""
    home = make_home()
    page.goto(home.url)
    expect(page.locator(".short")).to_have_count(1)
    page.route("**/api/**", lambda r: r.abort())
    card = page.locator(".short").first
    from_menu(card, "Delete…")
    page.click("#del-go")
    expect(page.locator("#del-err")).to_have_text("The tool isn't answering. Is its window still open?")
    expect(page.locator("#del-go")).to_be_enabled()
    page.unroute("**/api/**")                               # started again
    page.click("#del-go")
    expect(page.locator(".short")).to_have_count(0)
