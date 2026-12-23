"""The stats page in a real browser (Microsoft Edge via Playwright) on the synthetic library."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.request

import pytest
from playwright.sync_api import Page, expect

from conftest import REPO, free_port, wait_until
from dev.synthetic import tool

pytestmark = pytest.mark.browser


@pytest.fixture
def home(library, tmp_path):
    root = tmp_path / "lib"
    shutil.copytree(library, root)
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
    yield url
    proc.terminate()
    proc.wait(10)


def test_three_views_dashboard_first(page: Page, home):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(home)
    page.get_by_role("link", name="Stats").click()
    expect(page).to_have_url(home + "stats/")
    expect(page.locator("#layout button.on")).to_have_text("Dashboard")
    expect(page.locator(".tile").first).to_contain_text("Kills")
    expect(page.locator(".hbars .n").first).to_be_visible()

    page.get_by_role("button", name="Tables").click()
    expect(page).to_have_url(home + "stats/#v=b&d=0")
    expect(page.locator("tbody tr")).not_to_have_count(0)
    page.locator("tbody tr").first.click()
    expect(page.locator("tr.detail")).to_have_count(1)
    page.get_by_role("button", name="Sessions").click()
    expect(page.locator("th").first).to_have_text("Date▼")

    page.get_by_role("button", name="Records").click()
    expect(page.locator(".rec").first).to_contain_text("Biggest moment")

    page.reload()   # the view is kept in the address
    expect(page.locator("#layout button.on")).to_have_text("Records")
    page.get_by_role("button", name="30 days").click()
    expect(page).to_have_url(home + "stats/#v=c&d=30")
    expect(page.locator(".rec").first).to_be_visible()
    assert errors == []


def test_the_tables_view_counts_one_of_something_right(page: Page, home):
    page.goto(home + "stats/#v=b")
    expect(page.locator(".summary div").filter(has_text="session")).to_have_text("1session")     # (a margin between)


def test_a_new_short_from_a_weapon_or_a_session(page: Page, home):
    page.goto(home + "stats/#v=b")
    row = page.locator("tbody tr").filter(has_text="SCW-10")
    row.click()
    new = page.locator("tr.detail a.b")
    expect(page.locator("tr.detail .new .sub")).to_have_text("opens New short with SCW-10 picked")       # all time
    new.click()
    expect(page.locator("#newform")).to_be_visible()
    expect(page.locator("#nrecipe")).to_have_value("all")
    expect(page.locator(".wchip")).to_have_text(["SCW-10×"])
    expect(page.locator("#nrange")).to_have_value("all")
    expect(page.locator("#nmatch")).to_have_text("1 moment matches")
    expect(page).to_have_url(home)                                       # a reload starts afresh

    page.goto(home + "stats/#v=b&d=30")                                  # the days the table counts
    row.click()
    expect(page.locator("tr.detail .new .sub")).to_have_text("opens New short with SCW-10 and 15 Dec 2026 picked")
    new.click()
    expect(page.locator("#nrange")).to_have_value("custom")
    expect(page.locator("#nfrom")).to_have_value("2026-12-15")
    expect(page.locator("#nto")).to_have_value("2026-12-15")
    expect(page.locator("#nmatch")).to_have_text("1 moment matches")

    page.goto(home + "stats/#v=b")
    page.get_by_role("button", name="Sessions").click()
    page.locator("tbody tr").first.click()
    expect(new).to_have_text("New short from this session…")
    new.click()
    expect(page.locator("#nweapons")).to_have_value("")
    expect(page.locator("#nfrom")).to_have_value("2026-12-15")
    expect(page.locator("#nmatch")).to_have_text("3 moments match")
    page.locator("#nname").fill("that evening")
    page.locator("#ncreate").click()
    expect(page).to_have_url(home + "short/that%20evening/")
    expect(page.locator(".card")).to_have_count(3)


def test_a_weapon_with_a_quote_in_its_name_opens(page: Page, home, tmp_path):
    name = "Kolibri '08"
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    tool(tmp_path / "lib", "rename", "SCW-10", name)
    page.goto(home + "stats/#v=b")
    page.locator("tbody tr").filter(has_text=name).click()
    expect(page.locator("tr.detail .new .sub")).to_have_text(f"opens New short with {name} picked")
    page.locator("tbody tr").filter(has_text=name).first.click()                  # and closes again
    expect(page.locator("tr.detail")).to_have_count(0)
    assert errors == []


def test_days_without_a_kill_say_so(page: Page, home, tmp_path):
    """The latest clip is one without a kill, months after the others: "No kills yet. Analyze some clips"."""
    f = tmp_path / "lib" / "clips.json"
    clips = json.loads(f.read_text(encoding="utf-8"))
    clips["late"] = {**next(iter(clips.values())), "name": "late.mp4", "recorded_at": "2027-06-01T20:00:00"}
    f.write_text(json.dumps(clips), encoding="utf-8")
    page.goto(home + "stats/#v=a&d=30")
    expect(page.locator(".empty")).to_have_text("No kills in these 30 days.")
    page.get_by_role("button", name="All time").click()
    expect(page.locator(".tile").first).to_contain_text("8")
