"""The weapons page in a real browser on the synthetic library, with B36A4 under two names
(dev/synthetic.two_spellings): it says what a merge changes, merges, and takes it back."""
from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest
from playwright.sync_api import Page, expect

from conftest import REPO, free_port, wait_until

pytestmark = pytest.mark.browser


@pytest.fixture
def home(library, tmp_path):
    from dev.synthetic import two_spellings
    root = tmp_path / "lib"
    shutil.copytree(library, root)
    two_spellings(root)
    port = free_port()
    proc = subprocess.Popen([sys.executable, str(REPO / "run.py"), "home", "--no-browser", "--no-analyze", "--port", str(port)],
                            env={**os.environ, "BF6_ROOT": str(root)}, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    url = f"http://127.0.0.1:{port}/"

    def up():
        if proc.poll() is not None:
            raise AssertionError(f"home server exited: {proc.stderr.read().decode(errors='replace')}")
        try:
            return urllib.request.urlopen(url + "api/ping", timeout=1).status == 200
        except OSError:
            return False

    wait_until(up, 30, "the home server")
    yield url, root
    proc.terminate()
    proc.wait(10)


def named(root) -> list[str]:
    with open(root / "kills.csv", newline="", encoding="utf-8") as f:
        return sorted(r["weapon"] for r in csv.DictReader(f) if r["weapon"].startswith("B36"))


def test_merge_and_undo(page: Page, home):
    url, root = home
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    backups = lambda: {d.name for d in (root / "work").glob("backup-*")}
    had = backups()                                                 # the library's own first analysis
    page.goto(url)
    page.get_by_role("link", name="Rename or merge weapons").click()
    expect(page).to_have_url(url + "weapons/")
    b36 = page.locator('.w[data-weapon="B36"]')
    expect(b36).to_contain_text("2 kills, 1 named by you")
    expect(b36.locator("img")).to_have_count(3)
    expect(page.locator("#last")).to_be_hidden()

    b36.get_by_role("button").click()
    go = page.locator("#go")
    expect(go).to_be_disabled()                                     # nothing to confirm yet
    page.fill("#to", "b36a4")
    expect(page.locator("#what")).to_contain_text("2 kills change")
    expect(page.locator("#what")).to_contain_text("1 of them named by you")
    expect(page.locator("#what")).to_contain_text("B36A4 then has 3 kills")
    expect(page.locator("#what")).to_contain_text("1 recipe (rifles) and 1 short (b36-only)")
    expect(page.locator("#from img")).to_have_count(3)              # both weapons' icons, side by side
    assert page.locator("#into img").count() > 0
    assert page.evaluate("[...document.querySelectorAll('.card img')].every(i => i.complete && i.naturalWidth)")
    assert named(root) == ["B36", "B36", "B36A4"] and backups() == had
    expect(go).to_have_text("Merge 2 kills")
    page.keyboard.press("Enter")

    expect(page.locator("#last")).to_contain_text("Merged B36 into B36A4: 2 kills, 3 icons")
    expect(b36).to_have_count(0)
    assert named(root) == ["B36A4"] * 3 and len(backups() - had) == 1

    net = []                                                        # what the page asks for, if it doesn't load
    page.on("request", lambda r: net.append(f"{time.monotonic():.2f} asks {r.url}"))
    page.on("requestfinished", lambda r: net.append(f"{time.monotonic():.2f} got {r.url}"))
    page.on("requestfailed", lambda r: net.append(f"{time.monotonic():.2f} FAILED {r.url} {r.failure}"))
    page.on("console", lambda m: net.append(f"console {m.type}: {m.text}"))
    page.reload()                                                   # it can still be undone
    try:
        expect(page.locator("#last")).to_contain_text("Merged B36 into B36A4", timeout=15000)
    except AssertionError as e:
        try:
            direct = urllib.request.urlopen(url + "weapons/api/list", timeout=5).read()[-300:]
        except OSError as x:
            direct = repr(x)
        raise AssertionError("\n".join(["the page didn't load", f"errors: {errors}", f"asked directly: {direct}", *net])) from e
    page.get_by_role("button", name="Undo").click()
    expect(b36).to_contain_text("2 kills, 1 named by you")
    expect(page.locator("#last")).to_be_hidden()
    assert named(root) == ["B36", "B36", "B36A4"]
    assert errors == []


def test_names_that_cant_be_and_cancel(page: Page, home):
    url, root = home
    page.goto(url + "weapons/#B36")                                 # opens on that weapon
    expect(page.locator("#mt")).to_have_text("Rename or merge B36")
    page.fill("#to", "a/b")
    expect(page.locator("#what")).to_contain_text("can't hold")
    expect(page.locator("#go")).to_be_disabled()
    page.fill("#to", "B36X")
    expect(page.locator("#go")).to_have_text("Rename 2 kills")
    expect(page.locator("#into")).to_contain_text("a new name")
    page.fill("#to", "")
    expect(page.locator("#go")).to_be_disabled()
    page.keyboard.press("Escape")
    expect(page.locator("#modal")).to_be_hidden()
    assert named(root) == ["B36", "B36", "B36A4"]


def test_kills_that_changed_since_they_were_shown(page: Page, home):
    url, root = home
    page.goto(url + "weapons/#B36")
    page.fill("#to", "B36A4")
    expect(page.locator("#go")).to_be_enabled()
    with open(root / "kills.csv", encoding="utf-8") as f:
        text = f.read()
    (root / "kills.csv").write_text(text.replace(",B36A4,", ",B36,"), encoding="utf-8")
    page.locator("#go").click()
    expect(page.locator("#err")).to_contain_text("B36 has 3 kills now, not 2: nothing was changed")
    assert named(root) == ["B36"] * 3


def test_a_rename_needs_the_number_that_was_confirmed(home):
    url, root = home
    req = urllib.request.Request(url + "weapons/api/rename", json.dumps({"old": "B36", "new": "B36A4"}).encode(),
                                 {"Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 400 and named(root) == ["B36", "B36", "B36A4"]


def test_it_fits_a_phone(page: Page, home):
    page.set_viewport_size({"width": 390, "height": 800})
    page.goto(home[0] + "weapons/#B36")
    page.fill("#to", "B36A4")
    expect(page.locator("#go")).to_be_enabled()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_enter_held_down_doesnt_undo_it_again(page: Page, home):
    url, root = home
    page.goto(url + "weapons/#B36")
    page.fill("#to", "B36A4")
    expect(page.locator("#go")).to_be_enabled()
    page.keyboard.down("Enter")
    expect(page.locator("#last")).to_be_visible()
    page.keyboard.down("Enter")                                     # the key repeats
    page.keyboard.up("Enter")
    page.wait_for_timeout(1000)
    assert named(root) == ["B36A4"] * 3
    expect(page.locator("#last")).to_be_visible()
