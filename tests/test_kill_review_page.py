"""The review-kills page in a real browser (Microsoft Edge via Playwright): confirming one
icon names its look-alikes, and the page moves on to the next kill that still needs a look."""
from __future__ import annotations

import os
import subprocess
import sys
import urllib.request

import pytest
from playwright.sync_api import Page, expect

from conftest import REPO, free_port, wait_until
from test_kill_review import make_lib

pytestmark = pytest.mark.browser


@pytest.fixture
def kills_page(tmp_path):
    make_lib(tmp_path)
    port = free_port()
    proc = subprocess.Popen([sys.executable, str(REPO / "run.py"), "review-kills", "--no-browser", "--port", str(port)],
                            env={**os.environ, "BF6_ROOT": str(tmp_path)},
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    url = f"http://127.0.0.1:{port}/kills/"

    def up():
        if proc.poll() is not None:
            raise AssertionError(f"review-kills exited: {proc.stderr.read().decode(errors='replace')}")
        try:
            return urllib.request.urlopen(url + "api/kills", timeout=1).status == 200
        except OSError:
            return False

    wait_until(up, 30, "the review-kills server")
    yield url
    proc.terminate()
    proc.wait(10)


def test_confirming_an_icon_names_its_look_alikes(page: Page, kills_page):
    page.goto(kills_page)
    expect(page.locator(".gh").first).to_have_text("Look-alike icons, group 01")
    expect(page.locator(".gh")).to_have_count(3)    # group 01, group 02, low confidence
    expect(page.locator("#progress")).to_have_text("0 of 6 checked")

    page.fill("#wpn", "SCW-10")
    page.keyboard.press("Enter")
    expect(page.locator("#status")).to_contain_text("named 2 look-alike kills too")
    expect(page.locator("#progress")).to_have_text("1 of 6 checked, 2 named from your icons")
    expect(page.locator(".dot.auto")).to_have_count(2)
    # The next kill shown is the first pistol (group 02), not a rifle that was just named.
    expect(page.locator(".q.sel .t")).to_contain_text("? · c1 @ 0:30.0")

    # Looking at a named look-alike shows where its name came from.
    page.locator(".q").nth(1).click()
    expect(page.locator(".current .w")).to_have_text("SCW-10")
    expect(page.locator(".current")).to_contain_text("Named from an icon you confirmed")


def saved_weapon(root, t: float) -> tuple[str, str]:
    """(weapon, manual) of the kill at `t` seconds in kills.csv under `root`."""
    import csv
    with open(root / "kills.csv", newline="", encoding="utf-8") as f:
        row = next(r for r in csv.DictReader(f) if float(r["timestamp"]) == t)
    return row["weapon"], row["manual"]


def test_enter_on_a_focused_button_presses_that_button(page: Page, kills_page, tmp_path):
    """A keyboard user who tabs to "Not a kill" and presses Enter marks it not a kill; Enter
    used to confirm the weapon in the text box whatever had focus."""
    page.goto(kills_page)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")
    page.fill("#wpn", "SCW-10")
    page.get_by_role("button", name="Not a kill").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#status")).to_have_text("Saved: not a kill")
    assert saved_weapon(tmp_path, 10.0) == ("not a kill", "true")

    # Enter on a focused Next button moves on and saves nothing.
    page.locator(".q").nth(1).click()
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:20.0")
    page.get_by_role("button", name="Next").focus()
    page.keyboard.press("Enter")
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:40.0")
    assert saved_weapon(tmp_path, 20.0) == ("", "false")

    # Letter shortcuts still work while a button has focus.
    page.keyboard.press("n")
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:30.0")
    assert saved_weapon(tmp_path, 40.0) == ("not a kill", "true")


def test_enter_in_the_weapon_box_or_on_the_page_confirms_the_weapon(page: Page, kills_page, tmp_path):
    page.goto(kills_page)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")
    page.fill("#wpn", "SCW-10")
    page.press("#wpn", "Enter")
    expect(page.locator("#status")).to_contain_text("Saved: SCW-10")
    assert saved_weapon(tmp_path, 10.0) == ("SCW-10", "true")

    # Nothing focused: Enter still confirms the weapon shown.
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:30.0")
    # Typing an N (the "Not a kill" shortcut) in the box types it.
    page.fill("#wpn", "")
    page.locator("#wpn").press_sequentially("NSW-4")
    expect(page.locator("#wpn")).to_have_value("NSW-4")
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("Enter")
    expect(page.locator("#status")).to_contain_text("Saved: NSW-4")
    assert saved_weapon(tmp_path, 30.0) == ("NSW-4", "true")
