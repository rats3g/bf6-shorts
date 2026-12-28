"""The stats page in a real browser (Microsoft Edge via Playwright) on the synthetic library."""
from __future__ import annotations

import json
import os
import re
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
    expect(page.locator("th").first).to_have_text("Date")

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


def test_one_kill_is_not_one_kills(page: Page, home, tmp_path):
    f = tmp_path / "lib" / "kills.csv"
    lines = f.read_text(encoding="utf-8").splitlines(keepends=True)
    f.write_text("".join(lines[:2]), encoding="utf-8")                   # one kill in all
    subprocess.run([sys.executable, "-c", "from bf6 import moments, util; moments.run_moments(util.load_config())"], cwd=REPO, check=True,
                   env={**os.environ, "BF6_ROOT": str(tmp_path / "lib")}, capture_output=True)
    page.goto(home + "stats/#v=a")
    expect(page.locator(".tile").filter(has_text="Biggest moment")).to_contain_text("1 kill")
    for view in "abc":
        page.goto(home + f"stats/#v={view}")
        page.reload()
        expect(page.locator(".note").first).to_be_visible()
        said = page.evaluate("document.querySelector('#main').textContent + [...document.querySelectorAll('[data-tip]')].map(e => e.dataset.tip).join(' ')")
        assert not re.search(r"\b1 ?(kills|others|moments|multi-kills)\b", said), said


def test_the_days_shown_are_those_picked_last(page: Page, home):
    """A slower answer about the days picked before came in last, and stayed."""
    page.add_init_script("""const ask = window.fetch; window.fetch = async (u, o) => {
        const r = await ask(u, o);
        if (!String(u).includes('days=30')) return r;
        await new Promise(go => setTimeout(go, 600));
        const got = await r.json(); got.totals.kills = 3;
        return new Response(JSON.stringify(got)); }""")
    page.goto(home + "stats/#v=a")
    expect(page.locator(".tile").first).to_contain_text("8")
    page.get_by_role("button", name="30 days").click()
    page.get_by_role("button", name="All time").click()
    page.wait_for_timeout(900)
    expect(page.locator(".tile").first).to_contain_text("8")


def test_a_new_short_from_a_weapon_or_a_session(page: Page, home):
    page.goto(home + "stats/#v=b")
    row = page.locator("tbody tr").filter(has_text="SCW-10")
    row.click()
    new = page.locator("tr.detail a.b")
    expect(page.locator("tr.detail .new .sub")).to_have_text("opens New short with SCW-10 picked")       # all time
    new.click()
    expect(page.locator("#newform")).to_be_visible()
    expect(page.locator("#nrecipe")).to_have_value("all")
    expect(page.locator(".wchip")).to_have_text(["SCW-10"])
    expect(page.locator("#nrange")).to_have_value("all")
    expect(page.locator("#nmatch")).to_have_text("1 moment matches")
    expect(page).to_have_url(home)                                       # a reload starts afresh

    page.goto(home + "stats/#v=b&d=30")                                  # the days the table counts
    row.click()
    expect(page.locator("tr.detail .new .sub")).to_have_text("opens New short with SCW-10 and Dec 15, 2026 picked")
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


def test_sort_the_tables_and_the_other_tabs(page: Page, home):
    page.goto(home + "stats/#v=b")
    names, head = page.locator("tbody tr td:first-child"), page.locator("th")
    expect(names).to_have_text(["M4A1", "B36A4", "M67", "SCW-10"])          # most kills first; 3, 3, 1, 1
    expect(head.filter(has_text="Kills").first).to_have_text("Kills")
    head.filter(has_text="Weapon").click()
    expect(names).to_have_text(["B36A4", "M4A1", "M67", "SCW-10"])
    head.filter(has_text="Weapon").click()                                 # again: the other way round
    expect(names).to_have_text(["SCW-10", "M67", "M4A1", "B36A4"])
    head.filter(has_text="Best moment").click()
    expect(names.first).to_have_text(re.compile("B36A4|M4A1"))             # the quad
    head.filter(has_text="Kills per session").click()                      # a drawing: nothing to sort by
    expect(head.filter(has_text="Best moment")).to_have_text("Best moment")

    page.get_by_role("button", name="Streaks").click()
    expect(page.locator("tbody tr td:first-child")).to_have_text(["4", "4"])
    page.get_by_role("button", name="Moments").click()
    expect(page.locator("tbody tr td:first-child")).to_have_text(["Single", "Double", "Triple", "Quad", "Penta", "Hexa"])
    expect(page.locator("tbody tr td:last-child")).to_have_text(["1", "0", "3", "4", "0", "0"])


def test_the_dashboard_says_more_under_the_mouse(page: Page, home):
    page.goto(home + "stats/")
    tip = page.locator("#tip")
    page.locator(".hbars .hit", has_text="M67").hover()
    expect(tip).to_be_visible()
    expect(tip).to_contain_text("1 kill · 13% of all")
    page.locator(".nav .brand").hover()
    expect(tip).to_be_hidden()
    page.locator(".colchart .c").first.hover()                             # the one session
    expect(tip).to_contain_text("8 kills · 0 deaths")
    expect(tip).to_contain_text("2 clips")

    page.get_by_role("button", name="Records").click()                     # a picture plays its preview
    thumb = page.locator(".rec .thumb").first
    thumb.hover()
    expect(thumb.locator("video")).to_have_js_property("muted", True)
    page.wait_for_function("() => document.querySelector('.rec .thumb video')?.currentTime > 0", timeout=15000)
    page.locator(".nav .brand").hover()
    expect(thumb.locator("video")).to_have_count(0)
