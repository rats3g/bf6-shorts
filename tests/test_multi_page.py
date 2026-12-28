"""A multi-kill that goes on in the next recording, in a browser: its cards, accepting all of it, undo, and the live preview,
which says the same as the build (build.plan_short). The clips: dev/synthetic.py saved_twice. The rule: tests/test_multi.py."""
from __future__ import annotations

import json

import pytest
from playwright.sync_api import Page, expect

from bf6.util import read_csv
from conftest import wait_until
from test_review_page import open_cut

pytestmark = pytest.mark.browser


def rows(review) -> list[tuple]:
    return [(r["in"], r["out"], r["transition"]) for r in read_csv(review.short / "cutlist.csv")]


def test_its_cards_and_accepting_all_of_it(page: Page, twice_review):
    page.goto(twice_review.url)
    cards = page.locator("#grid .card")
    expect(cards).to_have_count(3)
    expect(cards.locator(".badge")).to_have_text(["penta · 1/2", "penta · 2/2", "single"])
    expect(cards.nth(0).locator(".sub.line")).to_contain_text("part 1 of 2: 3 kills")
    page.locator("#sizes button", has_text="Penta").click()                # both are of a penta
    expect(cards).to_have_count(2)
    page.locator("#sizes button", has_text="Penta").click()
    cards.nth(1).locator(".media").click()
    expect(page.locator("#mbadge")).to_have_text("penta")
    expect(page.locator("#msub")).to_contain_text("part 2 of 2: 2 kills")
    page.keyboard.press("Escape")
    cards.nth(0).get_by_role("button", name="Accept all 5").click()
    expect(cards).to_have_count(1)
    expect(page.locator("#toastt")).to_contain_text("Accepted penta")
    assert rows(twice_review) == [("47.00", "60.00", ""), ("0.00", "7.00", "cut")]
    page.keyboard.press("u")
    expect(cards).to_have_count(3)
    wait_until(lambda: rows(twice_review) == [], what="none accepted")


def test_the_button_says_what_is_left_of_it(page: Page, twice_review):
    page.goto(twice_review.url)
    cards = page.locator("#grid .card")
    cards.nth(1).get_by_role("button", name="Skip").click()
    expect(page.locator("#toastt")).to_contain_text("Skipped part 2 of penta")
    expect(cards).to_have_count(2)
    cards.nth(0).get_by_role("button", name="Accept", exact=True).click()
    expect(page.locator("#toastt")).to_contain_text("Accepted 1 of 2 parts of penta")
    assert rows(twice_review) == [("47.00", "59.00", "")]


def test_the_live_preview_counts_on(page: Page, twice_review):
    (twice_review.short / "style.yaml").write_text(
        "title_cards: {enabled: true}\noverlays: {kill_counter: {enabled: true}}\n", encoding="utf-8")
    page.add_init_script("""addEventListener('DOMContentLoaded', () => {
      const real = drawStyled; window.drawn = null;
      drawStyled = (cv, vid, style, cut, t) => { window.drawn = cut; return real(cv, vid, style, cut, t); }; });""")
    page.goto(twice_review.url)
    page.locator("#grid .card").nth(0).get_by_role("button", name="Accept all 5").click()
    expect(page.locator("#grid .card")).to_have_count(1)
    want = [{"label": "penta", "kills": 5, "weapons": "M4A1; M67; SCW-10", "offset": 0, "continues": False},
            {"label": "double", "kills": 2, "weapons": "M4A1; SCW-10", "offset": 3, "continues": True}]
    for i, cut in enumerate(want):
        open_cut(page, twice_review, i)
        page.wait_for_function(f"""window.drawn && drawn.in === {[47, 0][i]}""")
        got = page.evaluate("JSON.stringify(Object.fromEntries(['label', 'kills', 'weapons', 'offset', 'continues'].map(k => [k, drawn[k]])))")
        assert json.loads(got) == cut
    expect(page.locator(".item").nth(1)).to_contain_text("(part 2 of penta)")
