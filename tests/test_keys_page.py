"""`?` on every page lists its keys (bf6/web/keys.js), in a real browser on the synthetic library."""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, expect

from bf6.home import WEB

pytestmark = pytest.mark.browser
PAGES = {"": "home.html", "short/demo/": "review.html", "kills/": "kills.html", "presets/": "presets.html",
         "disk/": "disk.html", "stats/": "stats.html", "weapons/": "weapons.html", "auto/": "auto.html"}
SHOWN = {"ArrowLeft": "←", "ArrowRight": "→", "ArrowUp": "↑", "ArrowDown": "↓", " ": "Space", "Escape": "Esc"}


def handled(html: str) -> set[str]:
    """The keys a page's own code looks for: e.key === 'x', ['1', '2'].includes(e.key), and k === 'x'
    where it has made k of e.key."""
    keys = set(re.findall(r"\be(?:vent)?\.key(?:\.toLowerCase\(\))? [!=]== '([^']+)'", html))
    if re.search(r"\bk = e\.key\b", html):
        keys |= set(re.findall(r"\bk === '([^']+)'", html))
    for some in re.findall(r"\[([^\]]+)\]\.includes\(e\.key\)", html):
        keys |= set(re.findall(r"'([^']+)'", some))
    return {SHOWN.get(k, k if len(k) > 1 else k.upper()) for k in keys}


def source(page: str) -> str:
    """A page's html, with the form it shares (recipe.js)."""
    html = (WEB / page).read_text(encoding="utf-8")
    return html + ((WEB / "recipe.js").read_text(encoding="utf-8") if '"/recipe.js"' in html else "")


def base(review) -> str:
    return review.url.removesuffix("short/demo/")


@pytest.mark.parametrize("path", PAGES)
def test_a_page_lists_every_key_it_has(page: Page, review, path):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base(review) + path)
    keys = page.locator(".keysdlg")
    expect(keys).to_be_hidden()
    page.get_by_role("button", name="Keys on this page").click()
    expect(keys).to_be_visible()
    text = keys.inner_text()
    listed = set(keys.locator("kbd").all_inner_texts())
    if {"1", "3"} <= listed:
        listed.add("2")                            # "1 to 3"
    if "went to with Tab" in text:
        listed.add("Tab")
    missing = handled(source(PAGES[path])) - listed
    assert not missing, f"in {PAGES[path]}, not in its Keys.list"
    keys.get_by_role("button", name="Close").click()
    expect(keys).to_be_hidden()
    assert errors == []


def test_the_reader_of_the_pages_finds_their_keys():
    """Else the test above would pass whatever the lists say."""
    found = {f: handled(source(f)) for f in PAGES.values()}
    assert {"A", "S", "J", "K", "N", "P", "I", "O", "X", "U", "Z", "Space", "Enter", "Esc", "←", "→", "↑", "↓"} <= found["review.html"]
    assert found["kills.html"] == {"1", "2", "3", "Enter", "/", "←", "→", "N", "U", "P", "Esc"}
    assert found["presets.html"] == {"S", "Enter"} and found["home.html"] == {"Esc", "Enter"} and found["stats.html"] == set()


def test_the_page_gets_no_keys_while_the_list_is_open(page: Page, review):
    page.goto(review.url)
    expect(page.locator(".card")).to_have_count(3)
    page.keyboard.press("j")                                 # a card has the ring
    page.keyboard.press("?")
    expect(page.locator(".keysdlg")).to_be_visible()
    for title in ("Candidates", "Player", "Cut list", "Every tab"):
        expect(page.locator(".keysdlg h3", has_text=title)).to_be_visible()
    for key in ("a", "s", "Enter", "ArrowRight"):
        page.keyboard.press(key)
    page.keyboard.press("Escape")
    expect(page.locator(".keysdlg")).to_be_hidden()
    expect(page.locator("#modal")).not_to_have_class("modal on")
    expect(page.locator(".card")).to_have_count(3)
    page.keyboard.press("?")
    page.keyboard.press("?")                                 # it closes it too
    expect(page.locator(".keysdlg")).to_be_hidden()

    page.locator("#wf").focus()                              # typed in a field it's a question mark
    page.keyboard.press("?")
    expect(page.locator("#wf")).to_have_value("?")
    expect(page.locator(".keysdlg")).to_be_hidden()


def test_esc_closes_the_question_on_the_disk_page(page: Page, review):
    page.goto(base(review) + "disk/")
    page.evaluate("modal('Sure?', 'Really', async () => {}, 'Yes')")
    expect(page.locator("#modal")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#modal")).to_be_hidden()
