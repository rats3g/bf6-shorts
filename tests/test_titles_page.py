"""The dice beside a short's title on the review page (bf6/titles.py, web/titles.js), in a real browser on the synthetic library, with
dev/synthetic.py fake_titles for the language model."""
from __future__ import annotations

import json
import re

import pytest
from playwright.sync_api import Page, expect

from bf6 import titles as T
from conftest import serve_review, wait_until
from dev.synthetic import fake_titles
from test_review_page import accept_all, api

pytestmark = pytest.mark.browser
IDEA = re.compile(r"Idea [ABC] of Batch \w+")


@pytest.fixture
def writer(library, tmp_path, monkeypatch):
    """The review server with the stand-in for the language model."""
    monkeypatch.setenv("BF6_TITLES", str(fake_titles(tmp_path / "titles")))
    for r in serve_review(library, tmp_path):
        r.engine = next((tmp_path / "titles").glob("engine-*"))
        yield r


def built(review):
    """As if it had been built: its video is there."""
    accept_all(review)
    (review.short / "demo.mp4").write_bytes(b"video")


def open_video(page: Page, review):
    page.goto(review.url + "#video")
    page.wait_for_function("() => UP && Ideas.data")


def texts(review) -> dict:
    f = review.short / "upload.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def test_a_title_by_itself_then_the_dice_and_back(page: Page, writer):
    built(writer)
    title, dice, back = page.locator("#up-title"), page.locator("#tt-dice"), page.locator("#tt-back")
    page.goto(writer.url)                                                 # not before the Video tab is looked at
    page.wait_for_function("() => UP && Ideas.data")
    assert not (writer.short / "titles.json").exists()
    page.click("#tab-v")
    expect(title).to_have_value(IDEA)
    first = title.input_value()
    assert api(writer, "api/upload")["title"] == first and texts(writer) == {}
    expect(back).to_be_disabled()
    dice.click()
    expect(title).not_to_have_value(first)
    second = title.input_value()
    back.click()
    expect(title).to_have_value(first)
    dice.click()
    expect(title).to_have_value(second)

    # One of your own: the dice takes its place, and back brings it back.
    reset = page.locator("#up-reset")
    expect(reset).to_be_hidden()                                          # a written title is the suggested one
    title.fill("99 of my own")
    expect(reset).to_be_visible()
    dice.click()
    expect(title).to_have_value(IDEA)
    expect(reset).to_be_hidden()
    third = title.input_value()
    assert third not in (first, second) and texts(writer) == {}
    back.click()
    expect(title).to_have_value("99 of my own")
    # The last of this batch was the third: the model writes more.
    dice.click()
    expect(title).to_have_value(third)
    dice.click()
    expect(title).to_have_value(IDEA)
    page.wait_for_function("t => $('up-title').value !== t && !Ideas.running()", arg=third)
    assert title.input_value()[-6:] != third[-6:]
    now = title.input_value()
    page.reload()
    expect(title).to_have_value(now)


def test_a_title_of_your_own_isnt_replaced_by_itself(page: Page, writer):
    built(writer)
    api(writer, "api/upload-text", {"title": "Mine"})
    open_video(page, writer)
    page.wait_for_timeout(600)
    expect(page.locator("#up-title")).to_have_value("Mine")
    assert not (writer.short / "titles.json").exists()
    expect(page.locator("#up-reset")).to_be_visible()


def test_cancelling_and_failing(page: Page, writer):
    built(writer)
    api(writer, "api/upload-text", {"title": "Mine"})
    (writer.engine / "slow").write_text("30")
    open_video(page, writer)
    page.click("#tt-dice")
    expect(page.locator("#tt")).to_contain_text("Writing titles")
    expect(page.locator("#up-title")).not_to_be_editable()
    expect(page.locator("#tt-dice")).to_be_disabled()
    page.locator("#tt").get_by_role("button", name="Cancel").click()
    expect(page.locator("#tt-dice")).to_be_enabled()
    expect(page.locator("#up-title")).to_be_editable()
    (writer.engine / "fails").touch()
    page.click("#tt-dice")
    expect(page.locator("#tt [role=alert]")).to_contain_text("The language model's program failed")
    expect(page.locator("#up-title")).to_have_value("Mine")
    assert texts(writer) == {"title": "Mine"}


def test_titles_you_posted_before(page: Page, writer):
    built(writer)
    open_video(page, writer)
    expect(page.locator("#up-title")).to_have_value(IDEA)
    page.get_by_role("button", name="Titles you posted before").click()
    page.locator("#tt textarea").fill("Chat Gassing\n\n  Zap  \n")
    page.locator("#tt").get_by_role("button", name="Save").click()
    expect(page.locator("#tt textarea")).to_have_count(0)
    assert (writer.root / "titles.txt").read_text(encoding="utf-8") == "Chat Gassing\nZap\n"
    page.get_by_role("button", name="Titles you posted before").click()
    expect(page.locator("#tt textarea")).to_have_value("Chat Gassing\nZap\n")
    for _ in range(3):
        page.click("#tt-dice")
        page.wait_for_function("() => !Ideas.asking && !Ideas.running()")
    wait_until(lambda: "- Chat Gassing\n- Zap\n" in (writer.engine / "asked.txt").read_text(encoding="utf-8"), what="the next question")


@pytest.mark.skipif(not T.PARTS, reason="no program for this system")
def test_switching_it_on_says_what_it_downloads(page: Page, library, tmp_path, monkeypatch):
    monkeypatch.setenv("BF6_TITLES", str(tmp_path / "titles"))
    server = serve_review(library, tmp_path)
    review = next(server)
    try:
        built(review)
        open_video(page, review)
        assert "Battlefield 6" in page.locator("#up-title").input_value()
        expect(page.locator("#tt")).to_be_empty()                         # nothing asks for it until the dice is pressed
        expect(page.locator("#tt-back")).to_be_hidden()
        page.click("#tt-dice")
        gb = f"{sum(p['size'] for p in T.PARTS) / 2**30:.1f} GB"
        expect(page.locator("#tt")).to_contain_text("Gemma 4 12B (Apache 2.0)")
        expect(page.get_by_role("button", name=f"Download ({gb})")).to_be_visible()
        page.evaluate("() => Ideas.take({...Ideas.data, job: {id: 1, state: 'running', progress: 0.5, short: null}})")
        expect(page.locator("#tt")).to_contain_text(f"Downloading: 50% of {gb}")
        page.evaluate("() => { clearTimeout(Ideas.timer); Ideas.take({...Ideas.data, job: {id: 1, state: 'failed', error: 'The download stopped', short: null}}); }")
        expect(page.locator("#tt [role=alert]")).to_have_text("The download stopped")
        page.get_by_role("button", name="Not now").click()
        expect(page.get_by_role("button", name="Download (")).to_have_count(0)
    finally:
        next(server, None)
