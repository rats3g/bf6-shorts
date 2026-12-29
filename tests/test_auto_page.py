"""The Automatic shorts page in a real browser, on the synthetic library with eight play sessions; and an automation
that runs by itself, from the analysis at the start to the built short on the home page."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.request

import pytest
from playwright.sync_api import Page, expect

from conftest import REPO, answer, free_port, late, wait_until

pytestmark = pytest.mark.browser
LAST = "2026-12-15"         # the day of the last session


@pytest.fixture
def tool(page: Page, played, tmp_path):
    """tool(*arguments): the tool, open on a copy of the library; .root, .url. A page error fails the test."""
    errors, procs = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))

    class Tool:
        root = tmp_path / "lib"

        def __call__(self, *args):
            port = free_port()
            self.url = f"http://127.0.0.1:{port}/"
            procs.append(subprocess.Popen([sys.executable, str(REPO / "run.py"), "home", "--no-browser", "--port", str(port), *args],
                                          env={**os.environ, "BF6_ROOT": str(self.root)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

            def up():
                try:
                    return urllib.request.urlopen(self.url + "api/ping", timeout=1).status == 200
                except OSError:
                    return False
            wait_until(up, 30, "the server")
            return self

        def autos(self) -> list[dict]:
            return json.loads((self.root / "automations.json").read_text(encoding="utf-8"))

        def shorts(self) -> list[str]:
            return sorted(d.name for d in (self.root / "shorts").iterdir() if (d / "auto.json").is_file())

        def cuts(self, name: str) -> list[str]:
            return (self.root / "shorts" / name / "cutlist.csv").read_text(encoding="utf-8").splitlines()[1:]
    t = Tool()
    shutil.copytree(played, t.root)
    yield t
    for p in procs:
        p.terminate()
        p.wait(10)
    assert errors == []


def write(root, *autos):
    base = {"on": True, "style": "", "by": "clips", "length": [30, 180], "clips": [1, 1], "order": "best_last", "few": "nothing",
            "reuse": False, "since": "2026-12-01T00:00:00"}
    (root / "automations.json").write_text(json.dumps([{**base, "id": f"a{i}", **a} for i, a in enumerate(autos)]), encoding="utf-8")


def slide(page: Page, id_: str, to: int):
    page.locator(id_).evaluate("(el, v) => { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); }", to)


def test_making_naming_and_renaming_one(page: Page, tool):
    write(tool.root)
    page.goto(tool("--no-analyze").url)
    page.get_by_role("link", name="Automatic", exact=True).click()
    expect(page.locator("#name")).to_have_value("Marauders")                    # after its recipe, until you name it
    page.select_option("#recipe", "multi-kills")
    expect(page.locator("#name")).to_have_value("Multi kills")
    page.select_option("#recipe", "marauders")
    expect(page.locator("#noreuse")).to_be_checked()
    expect(page.locator("#few")).to_have_value("nothing")
    rows, title = page.locator(".s"), page.locator("#try-t")
    expect(title).to_have_text("Your last 8 sessions: 5 shorts")
    expect(rows.nth(0).locator("i")).to_have_text(["5", "7"])                   # the best last
    expect(rows.nth(3).locator(".t")).to_have_text("0:25 of the 0:30 it needs")
    expect(rows.nth(5).locator(".t")).to_have_text("No clip matches the recipe")
    slide(page, "#most", 35)                                                    # takes "at least" along only when it must
    expect(page.locator("#least-t")).to_have_text("0:30")
    slide(page, "#most", 20)
    expect(page.locator("#least-t")).to_have_text("0:20")
    slide(page, "#least", 180)                                                  # (whole clips never fill it to the last second)
    expect(page.locator("#least-t")).to_have_text("2:50")
    expect(page.locator("#most-t")).to_have_text("2:50")
    page.click("#by-clips")
    expect(page.locator("#most-t")).to_have_text("1 clip")
    expect(rows.nth(0).locator("i")).to_have_text(["7"])

    page.fill("#name", "Marauder of the night")
    expect(page.locator("#called")).to_contain_text(f"“Marauder of the night {LAST}”")
    page.click("#bsave")
    expect(page.locator("#stat")).to_have_text("Saved")
    made = tool.autos()[0]
    assert (made["name"], made["by"], made["clips"], made["reuse"], made["few"], made["on"]) == ("Marauder of the night", "clips", [1, 1], False, "nothing", True)

    page.fill("#name", "Best marauder")
    page.keyboard.press("Control+s")
    expect(page.locator("#list li a")).to_contain_text(["Best marauder"])
    assert [(a["id"], a["name"]) for a in tool.autos()] == [(made["id"], "Best marauder")]

    page.fill("#name", "a/b")
    page.click("#bsave")
    expect(page.locator("#stat")).to_contain_text("letters, digits")
    page.click("#brevert")
    expect(page.locator("#name")).to_have_value("Best marauder")
    page.click("#bdel")
    assert "Delete the automation “Best marauder”?" in answer(page)
    expect(page.locator("#list li")).to_have_count(0)
    assert tool.autos() == []


@pytest.mark.parametrize("new", [True, False])
def test_what_is_typed_while_it_saves_stays(page: Page, tool, new):
    write(tool.root, *([] if new else [{"name": "One", "recipe": "marauders"}]))
    page.goto(tool("--no-analyze").url + "auto/")
    page.fill("#name", "Night")
    saved = late(page, "**/api/save")
    page.keyboard.press("Control+s")
    page.keyboard.type(" shift", delay=30)
    slide(page, "#most", 3 if not new else 100)
    saved()
    expect(page.locator("#name")).to_have_value("Night shift")
    expect(page.locator("#stat")).to_have_text("Not saved yet")
    assert [a["name"] for a in tool.autos()] == ["Night"]
    page.keyboard.press("Control+s")
    expect(page.locator("#stat")).to_have_text("Saved")
    got = tool.autos()
    assert [a["name"] for a in got] == ["Night shift"] and got[0]["length" if new else "clips"][1] == (100 if new else 3)


def test_a_double_click_saves_and_runs_once(page: Page, tool):
    asked = []
    page.on("request", lambda r: asked.append(r.url.split("/api/")[1]) if r.url.endswith(("api/save", "api/run")) else None)
    write(tool.root)
    tool("--no-analyze")
    page.goto(tool.url + "auto/#new")
    page.fill("#name", "Friday")
    page.locator("#bsave").dblclick()
    expect(page.locator("#stat")).to_have_text("Saved")
    page.locator("#least").fill("5")
    page.locator("#brun").dblclick()
    expect(page.locator("#stat")).not_to_contain_text("Making it")
    page.wait_for_timeout(300)
    assert asked == ["save", "save", "run"] and [a["name"] for a in tool.autos()] == ["Friday"]


def test_the_examples_to_start_with(page: Page, tool):
    page.goto(tool("--no-analyze").url + "auto/")
    items, rows, title = page.locator("#list li a"), page.locator(".s"), page.locator("#try-t")
    expect(items).to_have_text(["Streak of the nightOff · kill-streaks-10, the best clip", "MaraudersOff · marauders, 0:45 to 3:00"])
    expect(page.locator("#about")).to_contain_text("These are switched off. To use one, tick “Run after each session”")
    expect(page.locator("#name")).to_have_value("Streak of the night")
    expect(page.locator("#on")).not_to_be_checked()
    expect(page.locator("#best")).to_contain_text("The quiet time in it is left out")
    expect(title).to_have_text("Your last 8 sessions: 1 short")
    expect(rows.nth(5).locator("i")).to_have_text(["11"])
    expect(rows.nth(5).locator(".t")).to_have_text("0:31, 1 clip")              # of the 44 s from its first kill to its last
    items.nth(1).click()
    expect(page.locator("#few")).to_have_value("save")
    expect(page.locator("#least-t")).to_have_text("0:45")
    expect(page.locator("#best")).to_contain_text("most kills")
    expect(rows.nth(3).locator(".t")).to_have_text("0:25 of the 0:45 it needs, saved up")
    expect(rows.nth(2).locator(".t")).to_have_text("0:55, 3 clips")             # with those of Dec 9
    rows.nth(2).get_by_role("button", name="Make").click()                      # those too
    expect(page.locator("#stat")).to_contain_text("Made “Marauders 2026-12-12” (0:55)")
    assert len(tool.cuts("Marauders 2026-12-12")) == 3
    page.check("#on")
    page.click("#bsave")
    expect(items.nth(1)).to_have_text("Maraudersmarauders, 0:45 to 3:00")
    expect(page.locator("#about")).to_contain_text("from top to bottom")
    assert [(a["name"], a["on"]) for a in tool.autos()] == [("Streak of the night", False), ("Marauders", True)]
    page.click("#bnew")
    expect(page.locator("#name")).to_have_value("Marauders 2")                  # there is one called that


def test_the_order_they_run_in(page: Page, tool):
    write(tool.root, {"name": "Best", "recipe": "marauders"}, {"name": "Rest", "recipe": "marauders", "clips": [1, 9]})
    page.goto(tool("--no-analyze").url + "auto/#a1")
    first = page.locator(".s").nth(0).locator("i")
    expect(first).to_have_text(["5"])                              # the one above it took the 7 kills
    expect(page.locator("#try-s")).to_contain_text("but those of the automations above it")
    page.get_by_role("button", name="Move Rest up").click()
    expect(page.locator("#list li a")).to_contain_text(["Rest", "Best"])
    expect(first).to_have_text(["5", "7"])
    expect(page.locator("#try-s")).not_to_contain_text("above")
    assert [a["name"] for a in tool.autos()] == ["Rest", "Best"]
    page.get_by_role("link", name="Best").click()
    expect(page.locator(".s").nth(0).locator(".t")).to_have_text("All 2 clips that match are in another short")
    page.uncheck("#noreuse")
    expect(first).to_have_text(["7"])

    page.get_by_role("link", name="Rest").click()                  # not saved yet: it asks, and stays
    assert answer(page, yes=False).startswith("Leave without saving?")
    expect(page.locator("#name")).to_have_value("Best")


def test_run_on_the_last_session(page: Page, tool):
    write(tool.root, {"name": "Best", "recipe": "marauders", "style": "vertical-2k"})
    page.goto(tool("--no-analyze").url + "auto/")
    name = f"Best {LAST}"
    page.click("#brun")
    stat = page.locator("#stat")
    expect(stat).to_contain_text(f"Made “{name}” (0:23). It is being built.")
    assert tool.shorts() == [name] and len(tool.cuts(name)) == 1
    page.click("#brun")
    expect(stat).to_contain_text("is there already")
    page.locator(".s").nth(1).get_by_role("button", name="Make").click()        # an earlier session
    expect(stat).to_contain_text("Made “Best 2026-12-13”")
    page.locator(".s").nth(0).get_by_role("link", name="Open").click()
    expect(page.locator("#title")).to_contain_text(name)


def test_more_shorts_from_one_session(page: Page, tool):
    write(tool.root, {"name": "Best", "recipe": "marauders"})
    page.goto(tool("--no-analyze").url + "auto/")
    rows, stat = page.locator(".s"), page.locator("#stat")
    expect(page.locator("#shorts-t")).to_have_text("1")
    expect(page.locator("#try-t")).to_have_text("Your last 8 sessions: 7 shorts")
    page.click("#brun")
    expect(stat).to_contain_text(f"Made “Best {LAST}”")
    slide(page, "#shorts", 3)
    expect(page.locator("#shorts-t")).to_have_text("up to 3")
    expect(page.locator("#called")).to_contain_text("then “… 2”")
    expect(rows.nth(0).locator("i")).to_have_text(["7"])
    expect(rows.nth(0).get_by_role("link", name="Open")).to_have_count(1)       # that one stays
    expect(rows.nth(1).locator(".d")).to_be_empty()                             # the same session's
    expect(rows.nth(1).locator("i")).to_have_text(["5"])
    rows.nth(1).get_by_role("button", name="Make").click()
    expect(stat).to_contain_text(f"Made “Best {LAST} 2”")
    expect(rows.nth(1).get_by_role("link", name="Open")).to_have_count(1)
    expect(page.locator("#list li a")).to_contain_text(["marauders, 1 clip, up to 3 shorts"])
    assert tool.autos()[0]["shorts"] == 3
    rows.nth(2).get_by_role("button", name="Make").click()                      # another session: both of its shorts
    expect(stat).to_contain_text("Made 2 shorts: Best 2026-12-13 (")
    assert tool.shorts() == ["Best 2026-12-13", "Best 2026-12-13 2", f"Best {LAST}", f"Best {LAST} 2"]
    page.click("#brun")
    expect(stat).to_contain_text("Its 2 shorts are there already")


def test_run_on_all_sessions(page: Page, tool):
    write(tool.root, {"name": "Best", "recipe": "marauders"}, {"name": "Rest", "recipe": "marauders"})
    page.goto(tool("--no-analyze").url + "auto/#a1")
    stat = page.locator("#stat")
    expect(page.locator(".s").first).to_be_visible()
    slide(page, "#shorts", 2)                                                   # not saved yet
    page.click("#brunall")
    asked = answer(page, yes=False)
    expect(stat).to_have_text("Not saved yet")
    assert "Make 12 shorts and build them?" in asked and " of video in all." in asked and "From 7 of the 8 sessions" in asked
    assert "Best comes first in the list" in asked and "Your changes are saved first." in asked
    assert tool.shorts() == [] and "shorts" not in tool.autos()[1]
    page.click("#brunall")
    answer(page)
    expect(stat).to_contain_text("Made 12 shorts. They are being built", timeout=20_000)
    assert len(tool.shorts()) == 12 and tool.autos()[1]["shorts"] == 2
    page.click("#brunall")
    expect(stat).to_contain_text("Nothing to make: the session it has made nothing from yet doesn’t have enough")
    stat_link = page.locator(".s").nth(0).get_by_role("link", name="Open")
    expect(stat_link).to_have_count(1)


def test_a_short_just_made_is_never_called_deleted(page: Page, tool):
    """The home page hears of the short before it has its list of shorts again, here a second later."""
    write(tool.root)
    page.goto(tool("--no-analyze").url)
    expect(page.locator(".short")).to_have_count(1)
    expect(page.locator("#auto")).to_be_hidden()
    page.evaluate("""() => {
        const f = window.fetch, el = document.getElementById('auto');
        window.fetch = async (u, o) => { const r = await f(u, o); if (String(u).includes('api/library')) await new Promise(k => setTimeout(k, 1000)); return r; };
        window.said = [];
        new MutationObserver(() => { if (!el.hidden) said.push(el.textContent); }).observe(el, {childList: true, subtree: true, attributes: true, characterData: true}); }""")
    shutil.copytree(tool.root / "shorts" / "demo", tool.root / "shorts" / "Best")
    (tool.root / "work" / "automations.json").write_text(json.dumps({"done": {}, "build": [], "last": {
        "at": "2026-12-16T01:00:00", "first": f"{LAST}T20:00:00", "clips": [], "results": [{"id": "a0", "name": "Best", "short": "Best", "why": ""}]}}), encoding="utf-8")
    expect(page.locator("#auto")).to_contain_text("Best: not built yet", timeout=15_000)
    assert not [t for t in page.evaluate("said") if "deleted" in t]
    expect(page.locator("#auto a").first).to_have_text("Best")


def test_it_runs_by_itself_after_the_analysis(page: Page, tool):
    write(tool.root, {"name": "Best", "recipe": "marauders"}, {"name": "Montage", "recipe": "marauders", "by": "length"})
    page.goto(tool().url)
    name, strip = f"Best {LAST}", page.locator("#auto")
    expect(strip).to_contain_text("1 short made from your session of", timeout=60_000)
    expect(strip).to_contain_text("Montage: nothing made. 0:15 of the 0:30 it needs (1 more is in another short)")
    expect(strip).to_contain_text(f"{name}: ready", timeout=240_000)           # a real build, on a busy PC
    assert (tool.root / "shorts" / name / f"{name}.mp4").is_file()
    card = page.locator(f'.short[data-name="{name}"]')
    expect(card).to_contain_text("Automatic: Best, session of")
    expect(card.locator(".tag")).to_have_text("built")
    page.get_by_role("button", name="Made for you 1").click()
    expect(page.locator(".short")).to_have_count(1)
    page.get_by_role("button", name="Hide").click()
    page.reload()
    expect(page.locator(".short")).to_have_count(1)
    expect(strip).to_be_hidden()
