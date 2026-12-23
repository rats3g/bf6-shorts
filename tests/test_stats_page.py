"""The stats page in a real browser (Microsoft Edge via Playwright) on the synthetic library."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import urllib.request

import pytest
from playwright.sync_api import Page, expect

from conftest import REPO, free_port, wait_until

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
