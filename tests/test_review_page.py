"""The review page in a real browser (Microsoft Edge via Playwright) against a review server
on the synthetic library: clip A has tracks Full Mix, Battlefield, Discord, Mic (config
default: Battlefield) and moments triple + single; clip B has one track and a quad."""
from __future__ import annotations

import base64
import csv
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

import cv2
import numpy as np
import pytest
import yaml
from playwright.sync_api import Page, expect

from bf6 import audio as A
from bf6 import build as B
from conftest import REPO, answer, double_click, wait_until
from dev.synthetic import CLIPS, ffmpeg, make_clip

pytestmark = pytest.mark.browser
BLANK = {"x": 60, "y": 8}         # on a cut in the list: above its picture, where no button is


def cutlist(review) -> list[dict]:
    with open(review.short / "cutlist.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def api(review, path: str, body=None):
    req = urllib.request.Request(review.url + path.lstrip("/"), data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req))


def save_thumbnail(page: Page, review):
    """Saves the thumbnail as the page shows it: the file, in the short's folder."""
    with page.expect_response("**/api/thumbnail-file") as r:
        page.get_by_role("link", name="Save thumbnail").click()
    assert r.value.json() == {"ok": True, "file": "demo-thumbnail.jpg"}
    return review.short / "demo-thumbnail.jpg"


def accept_all(review) -> list[dict]:
    """Accepts every candidate (oldest first): the triple, the single, then the quad."""
    for m in api(review, "api/state")["candidates"]:
        api(review, "api/accept", {"id": m["id"]})
    return api(review, "api/state")["cutlist"]


def open_cut(page: Page, review, i: int):
    page.goto(review.url + f"#cut/{i}")
    page.wait_for_function("() => { const v = document.getElementById('ev'); return v && v.readyState >= 1; }",
                           timeout=15000)


def test_an_address_opened_while_the_page_draws_itself_again(page: Page, review):
    """Back, or a link to a cut, just as the page has new data: it went on showing what it did."""
    accept_all(review)
    page.goto(review.url)
    expect(page.locator("#nl")).to_have_text("(3)")
    page.evaluate("() => { location.hash = '#cut/1'; renderCut(); }")      # the browser tells the page of the address a moment later
    expect(page.locator("#ev")).to_be_visible()
    expect(page).to_have_url(re.compile("#cut/1$"))
    page.evaluate("() => { location.hash = '#cut/2'; renderCut(); }")
    expect(page.locator(".item").nth(2)).to_have_class(re.compile(r"\bsel\b"))
    expect(page).to_have_url(re.compile("#cut/2$"))


def test_candidates_accept_and_skip(page: Page, review):
    page.goto(review.url)
    expect(page.locator("#title")).to_have_text("Short: demo")
    expect(page.locator("#nc")).to_have_text("(3)")
    cards = page.locator(".card")
    expect(cards.first.locator(".badge")).to_have_text("triple")
    expect(cards.first.locator("img")).to_have_js_property("naturalWidth", 480)   # the thumbnail loads
    # Clip A's triple and single are one life (a streak of 4); clip B's quad is a life by itself.
    expect(cards.first.locator(".sub").last).to_have_text(re.compile(r"^Dec 15(, 2026)?, 9:46 PM · 3 kills · streak of 4$"))
    expect(cards.last.locator(".sub").last).not_to_contain_text("streak")

    cards.first.get_by_role("button", name="Accept", exact=True).click()
    expect(page.locator("#nl")).to_have_text("(1)")
    expect(page.locator("#nc")).to_have_text("(2)")
    assert [r["audio"] for r in cutlist(review)] == [""]

    skipped = page.locator(".card").first.get_attribute("id")[2:]
    page.locator(".card").first.get_by_role("button", name="Skip").click()
    expect(page.locator("#nc")).to_have_text("(1)")
    assert (review.short / "skipped.txt").read_text().split() == [skipped]


def test_sort_candidates_and_remember_the_choice(page: Page, review):
    badges = page.locator(".card .badge")
    recipe = (review.short / "recipe.yaml").read_text()
    page.goto(review.url)
    expect(page.locator("#sort")).to_have_value("chronological")          # the recipe's (all.yaml)
    expect(page.locator("#sort option:checked")).to_have_text("Oldest first (recipe)")
    expect(badges).to_have_text(["triple", "single", "quad"])

    page.select_option("#sort", "kills_desc")
    expect(badges).to_have_text(["quad", "triple", "single"])
    page.reload()                                                          # kept in this browser
    expect(page.locator("#sort")).to_have_value("kills_desc")
    expect(badges).to_have_text(["quad", "triple", "single"])

    badges.first.locator("xpath=../..").get_by_role("button", name="Skip").click()   # the order survives a change
    expect(badges).to_have_text(["triple", "single"])

    page.select_option("#sort", "newest")
    expect(badges).to_have_text(["single", "triple"])
    assert (review.short / "recipe.yaml").read_text() == recipe           # a view choice: the recipe is untouched


def test_preview_plays_in_the_modal(page: Page, review):
    page.goto(review.url)
    page.locator(".card .media").first.click()
    page.wait_for_function("() => { const v = document.getElementById('mvideo'); return v.currentTime > 0.2; }",
                           timeout=15000)
    page.keyboard.press("Escape")
    expect(page.locator("#modal")).not_to_have_class("modal on")


def test_trim_reorder_and_transition_are_saved(page: Page, review):
    first = accept_all(review)[0]
    open_cut(page, review, 0)
    expect(page.locator("#tin")).to_have_text("0:07.0")

    page.locator(".controls .grp").nth(0).get_by_role("button", name="+0.5").click()
    wait_until(lambda: cutlist(review)[0]["in"] == f"{first['in'] + 0.5:.2f}", what="the new In point")
    page.keyboard.press("o")                          # Set Out at the playhead (the In point)
    wait_until(lambda: float(cutlist(review)[0]["out"]) > float(cutlist(review)[0]["in"]), what="the Out point")

    page.locator(".item").nth(0).get_by_title("Move down").click()
    wait_until(lambda: cutlist(review)[1]["moment_id"] == first["moment_id"], what="the new order")

    page.locator(".item").nth(0).locator("select").select_option("fade")
    wait_until(lambda: cutlist(review)[0]["transition"] == "fade", what="the transition")

    page.locator(".item").nth(2).get_by_role("button", name="Remove").click()
    wait_until(lambda: len(cutlist(review)) == 2, what="the removal")


def test_quick_changes_are_saved_in_order(page: Page, review):
    first = accept_all(review)[0]
    open_cut(page, review, 0)
    # The first save is slow to reach the server: the next one mustn't overtake it.
    page.evaluate("""() => { const f = window.fetch; let n = 0; window.done = 0;
      window.fetch = async (u, o) => {
        if (!String(u).endsWith('api/cutlist')) return f(u, o);
        if (!n++) await new Promise(r => setTimeout(r, 700));
        const res = await f(u, o); window.done++; return res; }; }""")
    page.locator(".controls .grp").nth(0).get_by_role("button", name="+0.5").click()
    page.locator(".item").nth(0).get_by_title("Move down").click()
    page.wait_for_function("window.done === 2")
    assert cutlist(review)[1]["moment_id"] == first["moment_id"]
    assert cutlist(review)[1]["in"] == f"{first['in'] + 0.5:.2f}"


def test_tab_and_selected_cut_survive_a_reload(page: Page, review):
    accept_all(review)
    page.goto(review.url)
    page.locator("#tab-l").click()
    expect(page).to_have_url(review.url + "#cut")
    page.locator("#cutlist .item").nth(1).click(position=BLANK)
    expect(page).to_have_url(review.url + "#cut/1")
    page.reload()                                                          # F5 while trimming cut 2
    expect(page.locator("#view-l")).to_be_visible()
    expect(page.locator("#cutlist .item").nth(1)).to_have_class(re.compile(r"\bsel\b"))
    page.locator("#tab-c").click()
    expect(page).to_have_url(review.url)                                  # Candidates: no hash
    page.evaluate("() => { location.hash = '#cut/2'; }")                   # a link or a typed hash, no reload
    expect(page.locator("#view-l")).to_be_visible()
    expect(page.locator("#cutlist .item").nth(2)).to_have_class(re.compile(r"\bsel\b"))


@pytest.mark.parametrize("button, hash_", [("#tab-l", "#cut"), ("#bchg", "#cut/0/style")])
def test_a_click_before_the_page_has_loaded_counts(page: Page, review, button, hash_):
    """Cut list or Customize, clicked while the short's data is still on its way: the page went
    back to Candidates."""
    accept_all(review)
    held = []
    page.route("**/api/state*", held.append)
    page.goto(review.url)
    wait_until(lambda: page.evaluate("1") and held, what="the page asking for its data")
    page.locator(button).click()
    held[0].continue_()
    expect(page).to_have_url(review.url + hash_)
    expect(page.locator("#view-l")).to_be_visible()
    expect(page.locator("#cutlist .item")).to_have_count(3)


def test_build_clicked_before_the_page_has_loaded_builds(page: Page, review):
    accept_all(review)
    held, asked = [], []
    page.route("**/api/state*", held.append)
    page.route("**/api/build", lambda route: (asked.append(route.request.method), route.fulfill(json={"job": None, "built": None, "video": None})))
    page.goto(review.url)
    wait_until(lambda: page.evaluate("1") and held, what="the page asking for its data")
    page.locator("#buildbtn").click()
    assert asked == []
    held[0].continue_()
    wait_until(lambda: page.evaluate("1") and asked == ["POST"], what="the build")


def test_transition_length_only_for_a_transition_with_a_length(page: Page, review):
    accept_all(review)
    page.goto(review.url + "#cut")
    item = page.locator(".item").nth(1)
    kind, length = item.locator("select"), item.locator("input[type=number]")
    expect(length).to_be_disabled()                   # default (cut): a length typed there was thrown away
    expect(length).to_have_attribute("title", re.compile("Pick a transition"))
    kind.select_option("cut")
    expect(length).to_be_disabled()
    kind.select_option("fade")
    expect(length).to_be_enabled()
    length.fill("0.8")
    length.press("Tab")
    wait_until(lambda: cutlist(review)[1]["transition"] == "fade:0.80", what="the transition's length")
    page.reload()
    expect(page.locator(".item").nth(1).locator("input[type=number]")).to_have_value("0.80")
    page.locator(".item").nth(1).locator("select").select_option("")
    wait_until(lambda: cutlist(review)[1]["transition"] == "", what="the default transition")
    expect(page.locator(".item").nth(1).locator("input[type=number]")).to_be_disabled()
    expect(page.locator(".item").nth(1).locator("input[type=number]")).to_have_value("")

def test_cut_list_shows_the_shorts_total_length(page: Page, review):
    cuts = accept_all(review)
    assert [c["out"] - c["in"] for c in cuts] == [10, 5, 11]
    open_cut(page, review, 0)
    total = page.locator("#cuttotal")
    expect(total).to_have_text("3 cuts · 26.0 s")
    page.locator(".item").nth(0).locator("select").select_option("fade")   # into the first cut: nothing to overlap
    expect(total).to_have_text("3 cuts · 26.0 s")
    page.locator(".item").nth(1).locator("select").select_option("fade")   # the style's length (0.5 s) overlaps
    expect(total).to_have_text("3 cuts · 25.5 s")
    page.locator(".item").nth(1).locator("input[type=number]").fill("1")
    page.locator(".item").nth(1).locator("input[type=number]").press("Tab")
    expect(total).to_have_text("3 cuts · 25.0 s")
    page.locator(".controls .grp").nth(0).get_by_role("button", name="+0.5").click()   # trim the first cut
    expect(total).to_have_text("3 cuts · 24.5 s")
    page.locator(".item").nth(2).get_by_title("Move up").click()           # the fade now goes into cut 3
    expect(total).to_have_text("3 cuts · 24.5 s")
    page.locator(".item").nth(2).get_by_role("button", name="Remove").click()   # the 5 s cut, and its fade
    expect(total).to_have_text("2 cuts · 20.5 s")
    expect(total).not_to_have_class(re.compile("warn"))
    wait_until(lambda: len(cutlist(review)) == 2, what="the removal")

    items = [{**c, "out": c["in"] + 95} for c in api(review, "api/state")["cutlist"]]
    api(review, "api/cutlist", {"items": items})
    page.reload()
    expect(total).to_have_text(re.compile(r"^2 cuts · 3:10\.0 · over the 3:00 Shorts limit"))
    expect(total).to_have_class(re.compile("warn"))


def drag(page: Page, handle, dx: float):
    """Drags a timeline handle dx pixels sideways with the mouse, in a few steps."""
    b = handle.bounding_box()
    x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    for i in range(1, 6):
        page.mouse.move(x + dx * i / 5, y)
    page.mouse.up()


def test_drag_the_in_and_out_points_on_the_timeline(page: Page, review):
    accept_all(review)
    open_cut(page, review, 0)
    c = page.evaluate("() => S.cutlist[0]")
    ps, pe = c["preview_start"], c["preview_end"]
    px = page.locator("#tl").bounding_box()["width"] / (pe - ps)            # pixels per second
    hin, hout = page.locator("#tl .hin"), page.locator("#tl .hout")
    expect(hin).to_have_css("cursor", "ew-resize")
    expect(hout).to_have_css("cursor", "ew-resize")
    page.evaluate("""() => { window.saves = 0; const f = window.fetch;
      window.fetch = (u, o) => { if (String(u).endsWith('api/cutlist')) window.saves++; return f(u, o); }; }""")

    target = max(ps, c["in"] - 1)                                          # 1 s earlier
    drag(page, hin, (target - c["in"]) * px)
    wait_until(lambda: abs(float(cutlist(review)[0]["in"]) - target) < 0.15, what="the dragged In point")
    assert page.evaluate("window.saves") == 1                              # saved once, on release
    new_in = float(cutlist(review)[0]["in"])
    expect(page.locator("#tin")).to_have_text(page.evaluate(f"fmt({new_in})"))
    expect(page.locator(".item").nth(0).locator(".sub").first).to_contain_text(page.evaluate(f"fmt({new_in})"))
    assert abs(page.evaluate("() => document.getElementById('ev').currentTime") - (new_in - ps)) < 0.15   # shows that frame

    drag(page, hout, 2000)                                                 # far past the end: the preview's end
    wait_until(lambda: cutlist(review)[0]["out"] == f"{pe:.2f}", what="the Out point at the preview's end")
    drag(page, hin, 2000)                                                  # past the Out point: 0.5 s before it
    wait_until(lambda: cutlist(review)[0]["in"] == f"{pe - 0.5:.2f}", what="the In point 0.5 s before the Out")
    assert page.evaluate("() => [S.cutlist[0].in, S.cutlist[0].out]") == [round(pe - 0.5, 2), round(pe, 2)]

    page.get_by_role("button", name="Reset").click()
    wait_until(lambda: cutlist(review)[0]["in"] == f"{c['in']:.2f}", what="the In point after Reset")
    saves = page.evaluate("window.saves")
    page.locator("#tl .kill").first.click()                                # a kill marker: 1 s before the kill
    page.wait_for_function(f"() => Math.abs(document.getElementById('ev').currentTime - {c['kill_times'][0] - 1 - ps}) < 0.1")
    box = page.locator("#tl").bounding_box()                               # elsewhere: seeks there
    page.mouse.click(box["x"] + box["width"] * 0.9, box["y"] + 4)
    page.wait_for_function(f"() => Math.abs(document.getElementById('ev').currentTime - {0.9 * (pe - ps)}) < 0.2")
    assert page.evaluate("() => [S.cutlist[0].in, S.cutlist[0].out]") == [c["in"], c["out"]]     # clicks don't move In or Out
    assert page.evaluate("window.saves") == saves


def playhead(page: Page) -> float:
    page.wait_for_function("() => !vid.seeking")
    return page.evaluate("() => +abs().toFixed(2)")


def seek(page: Page, t: float):
    page.evaluate("t => { vid.currentTime = t - S.cutlist[sel].preview_start; }", t)
    assert abs(playhead(page) - t) < 0.05


def test_split_a_cut_and_leave_the_middle_out(page: Page, review):
    accept_all(review)                                                    # the triple: 7-17, kills at 10, 12.5, 15
    open_cut(page, review, 0)
    items, total, toast = page.locator(".item"), page.locator("#cuttotal"), page.locator("#toast")
    seek(page, 13)
    page.get_by_role("button", name="Split here").click()
    expect(items).to_have_count(4)
    expect(items.nth(0)).to_contain_text("triple · M4A1; M67 (1 of 2)")
    expect(items.nth(1)).to_contain_text("triple · M4A1; M67 (2 of 2)")
    expect(items.nth(2)).not_to_contain_text("of 2")
    expect(total).to_have_text("4 cuts · 26.0 s")                         # nothing left out yet
    expect(items.nth(1)).to_have_class(re.compile(r"\bsel\b"))
    assert playhead(page) == 13                                           # the playhead stays: on to the In point
    expect(toast).to_contain_text("Split triple · M4A1; M67 at 0:13.0")
    rows = lambda: [(r["in"], r["out"], r["transition"], r["audio"]) for r in cutlist(review)[:2]]  # noqa: E731
    wait_until(lambda: rows() == [("7.00", "13.00", "", ""), ("13.00", "17.00", "cut", "")], what="the split")

    seek(page, 14.2)
    page.keyboard.press("i")
    wait_until(lambda: rows()[1][0] == "14.20", what="the middle left out")
    expect(total).to_have_text("4 cuts · 24.8 s")
    expect(page.locator("#tl .part")).to_have_count(1)                    # the other part, and what is left out
    expect(page.locator("#tl .gap")).to_have_count(1)
    expect(page.locator("#ewarn")).to_have_text("")                       # the kills before are in the first part

    items.nth(0).click(position=BLANK)                                                  # each part opens at its own In
    assert playhead(page) == 7
    expect(page.locator("#tout")).to_have_text("0:13.0")
    expect(page.locator("#ewarn")).to_have_text("")
    items.nth(1).click(position=BLANK)
    assert playhead(page) == 14.2
    page.locator("#aud input[type=checkbox]").nth(3).check()              # and has its own audio pick
    wait_until(lambda: [r[3] for r in rows()] == ["", "Battlefield+Mic"], what="one part's audio pick")

    page.reload()                                                         # as saved
    expect(items.nth(1)).to_contain_text("(2 of 2)")
    page.wait_for_function("() => window.ev && ev.readyState >= 1")
    assert playhead(page) == 14.2
    page.get_by_role("button", name="Reset").click()                      # back, but not into the other part
    wait_until(lambda: [r[:2] for r in rows()] == [("7.00", "13.00"), ("13.00", "17.00")], what="the reset part")
    page.locator(".controls .grp").nth(0).get_by_role("button", name="−0.5").click()
    expect(page.locator("#ewarn")).to_contain_text("play twice")

    items.nth(1).get_by_role("button", name="Remove").click()             # one part left: a cut like any other
    expect(toast).to_contain_text("Removed triple · M4A1; M67 (2 of 2)")
    expect(items).to_have_count(3)
    expect(items.nth(0)).not_to_contain_text("of 2")
    expect(page.locator("#nc")).to_have_text("(0)")                       # still used


def test_undo_a_split_and_where_a_split_can_go(page: Page, review):
    accept_all(review)
    before = cutlist(review)
    open_cut(page, review, 0)
    items = page.locator(".item")
    page.keyboard.press("x")                                              # at the In point: nothing to split off
    expect(page.locator("#status")).to_contain_text("Split inside the cut")
    expect(items).to_have_count(3)
    seek(page, 12.5)                                                      # on a kill: it's in the second part only
    page.keyboard.press("x")
    expect(items).to_have_count(4)
    wait_until(lambda: [r["out"] for r in cutlist(review)][0] == "12.49", what="the split before the kill")
    expect(page.locator("#toast")).to_be_visible()
    page.keyboard.press("u")
    expect(items).to_have_count(3)
    expect(items.nth(0)).to_have_class(re.compile(r"\bsel\b"))
    wait_until(lambda: cutlist(review) == before, what="the cut in one piece")
    assert abs(playhead(page) - 12.5) < 0.05                              # still where it was


def test_play_all_runs_through_a_split_cut(page: Page, review):
    quad = accept_all(review)[2]
    part = {"moment_id": quad["moment_id"], "transition": "", "audio": ""}
    api(review, "api/cutlist", {"items": [{**part, "in": 19, "out": 20}, {**part, "in": 20, "out": 21},
                                          {**part, "in": 24, "out": 25}]})
    page.goto(review.url + "#cut")
    page.evaluate("""() => { window.seen = []; window.seeks = [];
      setInterval(() => { const p = document.querySelector('.item.playing'); if (!p) return;
        if (window.seen[window.seen.length - 1] !== +p.dataset.i) window.seen.push(+p.dataset.i); }, 20);
      document.addEventListener('seeking', e => { if (e.target.id === 'ev') window.seeks.push(+abs().toFixed(1)); }, true); }""")
    page.locator("#playall").click()
    page.wait_for_function("() => window.seen.length === 3 && !document.querySelector('.item.playing')", timeout=20000)
    assert page.evaluate("window.seen") == [0, 1, 2]
    seeks = page.evaluate("window.seeks")
    assert 24 in seeks and 20 not in seeks                                # past the gap, not where the two parts meet
    assert abs(playhead(page) - 25) < 0.3


def test_the_preview_goes_on_in_the_next_part_of_a_split_cut(page: Page, review):
    cuts = accept_all(review)
    api(review, "api/cutlist", {"items": [{**cuts[0], "out": 13}, {**cuts[0], "in": 14}, cuts[1]]})
    api(review, "api/style_changes", {"changes": {"overlays": {"kill_counter": {"enabled": True}}, "title_cards": {"enabled": True}}})
    open_cut(page, review, 0)
    page.evaluate("() => { const f = drawStyled; window.drawStyled = (cv, v, d, cut, t) => { window.drawn = [cut.offset, cut.continues]; return f(cv, v, d, cut, t); }; }")
    want = [[0, False], [2, True], [0, False]]                            # kills counted before it, and no title again
    for i, w in enumerate(want):
        page.locator(".item").nth(i).click(position=BLANK)
        page.wait_for_function("() => vid.readyState >= 2 && !vid.seeking")
        page.evaluate("drawStage()")
        assert page.evaluate("window.drawn") == w, i


def drawn_title(page: Page) -> str:
    """The text the live preview draws in the title card's place right now ('' for none)."""
    page.wait_for_function("() => window.vid !== null && vid.readyState >= 2 && !vid.seeking")
    return page.evaluate("""() => { const g = CanvasRenderingContext2D.prototype, f = g.fillText, out = [];
        g.fillText = function (s, ...a) { out.push(s); return f.call(this, s, ...a); };
        const shown = drawStage(); g.fillText = f; return shown.title ? out[0] : ''; }""")


def test_a_cuts_own_text(page: Page, review):
    accept_all(review)
    open_cut(page, review, 1)
    field, items = page.locator(".ctext"), page.locator(".item")
    texts = lambda: [r["text"] for r in cutlist(review)]  # noqa: E731
    seek(page, 41)
    field.nth(0).click()                                                  # selects its cut, and keeps the cursor
    expect(items.nth(0)).to_have_class(re.compile(r"\bsel\b"))
    page.keyboard.type("wait for  the grenade, i o p x", delay=20)        # no shortcuts
    expect(field.nth(0)).to_be_focused()
    assert drawn_title(page) == "wait for the grenade, i o p x"           # with title cards off
    wait_until(lambda: texts() == ["wait for the grenade, i o p x", "", ""], what="the text, without leaving the field")
    page.keyboard.press("Enter")
    expect(field.nth(0)).not_to_be_focused()

    seek(page, 14)                                                        # paused past it: goes to where it shows
    assert drawn_title(page) == ""
    field.nth(0).fill("clutch")
    page.wait_for_function("() => !vid.seeking && drawStage().title")
    field.nth(1).fill("x" * 60)                                           # another cut's, straight after
    expect(page.locator("#twarn")).to_contain_text("wider than the picture")
    field.nth(1).fill("ok \U0001F480")
    expect(page.locator("#twarn")).to_have_text("The built video can't show \U0001F480: its font doesn't have it.")
    field.nth(1).fill("ok \u2022 \u041c\u0438\u0440")                                 # those it has
    expect(page.locator("#twarn")).to_have_text("")
    field.nth(1).fill("\u4f60\u597d")
    expect(page.locator("#twarn")).to_have_text("The built video can't show \u4f60 \u597d: its font doesn't have them.")
    field.nth(1).fill("")
    expect(page.locator("#twarn")).to_have_text("")
    wait_until(lambda: texts() == ["clutch", "", ""], what="both cuts' texts")

    items.nth(0).get_by_title("Move down").click()                        # it moves with its cut
    wait_until(lambda: texts() == ["", "clutch", ""], what="the text with its cut")
    items.nth(1).get_by_role("button", name="Remove").click()
    wait_until(lambda: texts() == ["", ""], what="the removal")
    page.locator("#toast button").click()
    wait_until(lambda: texts() == ["", "clutch", ""], what="the removed cut with its text")
    field.nth(2).fill("last")                                             # leaving at once saves it too
    page.reload()
    expect(field.nth(2)).to_have_value("last")
    wait_until(lambda: texts() == ["", "clutch", "last"], what="the text typed before the reload")


def test_an_edit_right_before_a_reload_is_there_after_it(page: Page, review):
    """The save sent as the page closes arrived after the reloaded page had read its data: the edit
    was missing, and the next change undid it."""
    accept_all(review)
    page.add_init_script("""const send = window.fetch;     // what a closing page sends never arrives here
        window.fetch = (url, o) => o && o.keepalive ? new Promise(() => {}) : send(url, o);""")
    open_cut(page, review, 1)
    page.locator(".ctext").nth(2).fill("last")
    page.reload()
    expect(page.locator(".ctext").nth(2)).to_have_value("last")
    assert [r["text"] for r in cutlist(review)] == ["", "", "last"]

    # An old one is left alone: it would undo what was changed since.
    page.evaluate("""() => sessionStorage.setItem(LEFT_KEY, JSON.stringify(
        [{at: Date.now() - 60000, url: 'api/cutlist', body: {items: []}}]))""")
    page.reload()
    expect(page.locator(".ctext")).to_have_count(3)
    assert len(cutlist(review)) == 3

    page.locator("#bchg").click()
    page.locator("#s-tc").check()
    page.reload()
    expect(page.locator("#s-tc")).to_be_checked()
    assert "title_cards" in (review.short / "style.yaml").read_text(encoding="utf-8")


def test_a_text_typed_while_the_page_gets_its_data_stays(page: Page, review):
    """Typing right after an undo: the answer to a question asked before it took the text away."""
    accept_all(review)
    open_cut(page, review, 1)
    page.locator(".item").nth(1).get_by_role("button", name="Remove").click()
    wait_until(lambda: len(cutlist(review)) == 2, what="the removal")
    held, hold = [], True
    page.route("**/api/state*", lambda r: held.append((r, r.fetch())) if hold else r.continue_())
    page.locator("#toast button").click()
    wait_until(lambda: page.evaluate("1") and held, what="the page asking for its data")
    hold = False
    page.locator(".ctext").nth(2).fill("last")
    held[0][0].fulfill(response=held[0][1])                               # as it was before the text
    wait_until(lambda: [r["text"] for r in cutlist(review)] == ["", "", "last"], what="the text")
    page.wait_for_timeout(300)
    expect(page.locator(".ctext").nth(2)).to_have_value("last")


def test_the_mouse_selects_in_a_cuts_text_instead_of_dragging_the_cut(page: Page, review):
    cuts = accept_all(review)
    api(review, "api/cutlist", {"items": [{**c, "text": "one two three" if i == 0 else ""} for i, c in enumerate(cuts)]})
    page.goto(review.url + "#cut")
    b = page.locator(".ctext").first.bounding_box()
    page.mouse.move(b["x"] + 4, b["y"] + b["height"] / 2)
    page.mouse.down()
    page.mouse.move(b["x"] + 250, b["y"] + b["height"] / 2, steps=8)
    page.mouse.up()
    assert page.evaluate("() => { const t = document.querySelector('.ctext'); return t.value.slice(t.selectionStart, t.selectionEnd); }") == "one two three"


def test_a_split_cuts_text_shows_once_and_each_part_can_have_its_own(page: Page, review):
    first = accept_all(review)[0]
    open_cut(page, review, 0)
    field, items = page.locator(".ctext"), page.locator(".item")
    texts = lambda: [r["text"] for r in cutlist(review)]  # noqa: E731
    field.nth(0).fill("wait for it")
    seek(page, 13)
    page.locator("#editor").get_by_role("button", name="Split here").click()
    expect(items).to_have_count(4)
    wait_until(lambda: texts() == ["wait for it", "", "", ""], what="the text on the first part only")
    assert drawn_title(page) == ""                                        # at the start of the second part
    page.locator("#toast button").click()                                 # one cut again, with its text
    wait_until(lambda: texts() == ["wait for it", "", ""], what="the undo")

    seek(page, 13)
    page.locator("#editor").get_by_role("button", name="Split here").click()
    expect(items).to_have_count(4)
    api(review, "api/style_changes", {"changes": {"title_cards": {"enabled": True}}})
    page.reload()
    expect(field.nth(1)).to_have_attribute("placeholder", "Your own text")              # no title card to replace
    expect(field.nth(2)).to_have_attribute("placeholder", "Your own text, not the title card")
    items.nth(1).click(position=BLANK)
    assert drawn_title(page) == ""
    field.nth(1).fill("there it is")
    assert drawn_title(page) == "there it is"
    wait_until(lambda: texts() == ["wait for it", "there it is", "", ""], what="the second part's text")
    items.nth(0).click(position=BLANK)
    assert drawn_title(page) == "wait for it"
    field.nth(0).fill("")
    assert drawn_title(page) == first["label"].capitalize()               # the title card again


def test_title_card_settings_show_for_a_cuts_text_with_title_cards_off(page: Page, review):
    accept_all(review)
    page.goto(review.url + "#cut/0/style")
    size, template = page.locator("#s-tcs"), page.locator("#s-tct")
    expect(page.locator("#s-tc")).to_be_visible()
    expect(size).to_be_hidden()
    page.locator("#side-c").click()
    page.locator(".ctext").first.fill("clutch")
    page.locator("#side-s").click()
    expect(size).to_be_visible()
    expect(template).to_be_hidden()                                       # nothing uses it
    size.fill("90")
    wait_until(lambda: own_style(review) == {"title_cards": {"size": 90}}, what="the text's size")


def test_play_all_plays_the_cuts_in_order_then_stops(page: Page, review):
    cuts = accept_all(review)
    items = [{"moment_id": c["moment_id"], "in": c["in"], "out": round(c["in"] + 1.5, 2), "transition": "",
              "audio": "Mic" if i == 1 else ""} for i, c in enumerate(cuts)]
    items.insert(1, {"moment_id": "gone_000100", "in": 1, "out": 3, "transition": "", "audio": ""})   # a missing moment
    api(review, "api/cutlist", {"items": items})
    page.goto(review.url + "#cut")
    # Which cut plays, and the audio tracks the editor mixes for it, as they come.
    page.evaluate("""() => { window.seen = []; window.mix = {};
      setInterval(() => { const p = document.querySelector('.item.playing'), ea = document.getElementById('ea');
        if (!p) return; const i = +p.dataset.i;
        if (window.seen[window.seen.length - 1] !== i) window.seen.push(i);
        if (ea && ea.dataset.tracks) window.mix[i] = ea.dataset.tracks; }, 40); }""")
    btn = page.locator("#playall")
    expect(btn).to_have_attribute("title", re.compile("transitions, music, intro and outro are only in the build"))
    btn.click()
    expect(btn).to_contain_text("Stop")
    expect(page.locator(".item").nth(0)).to_have_class(re.compile(r"\bplaying\b"))
    expect(page.locator(".item").nth(0)).to_have_class(re.compile(r"\bsel\b"))
    page.wait_for_function("() => window.seen.length === 3 && !document.querySelector('.item.playing')", timeout=30000)
    assert page.evaluate("window.seen") == [0, 2, 3]                     # in order, the missing moment skipped
    mix = page.evaluate("window.mix")
    assert mix["0"].endswith(":2") and mix["2"].endswith(":4")           # each cut's own audio pick
    expect(btn).to_contain_text("Play all")
    expect(page.locator(".item").nth(3)).to_have_class(re.compile(r"\bsel\b"))
    end = page.evaluate("() => { const c = S.cutlist[3], v = document.getElementById('ev'); return [v.paused, c.preview_start + v.currentTime]; }")
    assert end[0] and abs(end[1] - items[3]["out"]) < 0.3                # stopped at the last cut's Out
    assert [r["out"] for r in cutlist(review)] == [f"{i['out']:.2f}" for i in items]   # nothing saved

    btn.click()                                                            # Esc stops it
    expect(page.locator(".item").nth(0)).to_have_class(re.compile(r"\bplaying\b"))
    page.keyboard.press("Escape")
    expect(btn).to_contain_text("Play all")
    expect(page.locator(".item.playing")).to_have_count(0)
    assert page.evaluate("() => document.getElementById('ev').paused")

def test_audio_tracks_pick_save_and_reset(page: Page, review):
    accept_all(review)
    open_cut(page, review, 0)                         # the triple, from the 4-track clip
    boxes = page.locator("#aud input[type=checkbox]")
    expect(boxes).to_have_count(4)
    expect(page.locator("#aud label")).to_have_text(["1 Full Mix", "2 Battlefield", "3 Discord", "4 Mic"])
    assert [boxes.nth(i).is_checked() for i in range(4)] == [False, True, False, False]
    expect(page.locator("#aud .note")).to_have_text("default (config: Battlefield)")
    page.wait_for_function("() => document.getElementById('ea').src.includes('/media/work/mix/')")

    boxes.nth(3).check()
    wait_until(lambda: cutlist(review)[0]["audio"] == "Battlefield+Mic", what="the audio pick")
    expect(page.locator(".item").nth(0)).to_contain_text("Audio: Battlefield + Mic")
    page.wait_for_function("() => document.getElementById('ea').dataset.tracks.endsWith(':2,4')")

    boxes.nth(1).uncheck()
    boxes.nth(3).click()                              # the last track can't be unticked
    expect(boxes.nth(3)).to_be_checked()
    expect(page.locator("#status")).to_have_text("Keep at least one track")
    wait_until(lambda: cutlist(review)[0]["audio"] == "Mic", what="Mic only")

    page.get_by_role("button", name="Default").click()
    wait_until(lambda: cutlist(review)[0]["audio"] == "", what="the default again")
    expect(page.locator(".item").nth(0)).to_contain_text("Audio: default · Battlefield")


@pytest.mark.parametrize("width", [640, 827])            # half a small screen; 1240 wide at 150 %
def test_nothing_sticks_out_sideways_in_a_narrow_window(page: Page, review, width):
    accept_all(review)
    page.set_viewport_size({"width": width, "height": 800})
    open_cut(page, review, 0)
    expect(page.locator("#aud .trk")).to_have_count(4)
    out = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    assert page.evaluate(out) == 0
    for tab in ("#tab-c", "#tab-l"):
        page.click(tab)
        assert page.evaluate(out) == 0, tab
    page.get_by_role("button", name="Style", exact=True).click()
    assert page.evaluate(out) == 0


def test_another_audio_track_of_a_recording_that_went_away_says_why_its_silent(page: Page, review):
    """Moved or deleted while the page is open: the cut played without sound, and nothing said so."""
    accept_all(review)
    open_cut(page, review, 0)
    page.wait_for_function("() => (document.getElementById('ea').getAttribute('src') || '').includes('/media/work/mix/')")
    known = json.loads((review.root / "clips.json").read_text(encoding="utf-8"))
    clip = next(c for c in known.values() if c["name"] == CLIPS[0][0])
    there, clip["path"] = clip["path"], str(review.root / "moved" / "away.mp4")
    (review.root / "clips.json").write_text(json.dumps(known), encoding="utf-8")
    box = page.locator("#aud input[type=checkbox]").nth(3)
    box.check()
    expect(page.locator("#aud")).to_contain_text("No sound: the recording is missing, so its audio tracks can't be played.")
    assert page.locator("#ea").get_attribute("src") is None
    clip["path"] = there                              # it's back
    (review.root / "clips.json").write_text(json.dumps(known), encoding="utf-8")
    box.uncheck()
    expect(page.locator("#aud")).not_to_contain_text("No sound")
    page.wait_for_function("() => (document.getElementById('ea').getAttribute('src') || '').includes('/media/work/mix/')")


def test_audio_tracks_whose_labels_dont_tell_them_apart(page: Page, review):
    """The cut list joins labels with "+": a track called "Game + Mic" was read back as the tracks Game and
    Mic, a second Mic as the first, one called 1 as track 1, and the config's "Game + Mic" the same way."""
    path = str(review.root / "clips" / "odd.mp4")
    make_clip(path, 60, ["Mic", "Game + Mic", "Mic", "1"])
    known = json.loads((review.root / "clips.json").read_text(encoding="utf-8"))
    next(c for c in known.values() if c["name"] == CLIPS[0][0])["path"] = path
    (review.root / "clips.json").write_text(json.dumps(known), encoding="utf-8")
    config = review.root / "config.yaml"
    config.write_text(config.read_text().replace("audio_tracks: [Battlefield]", 'audio_tracks: ["Game + Mic"]'))
    accept_all(review)
    open_cut(page, review, 0)
    boxes = page.locator("#aud input[type=checkbox]")
    ticked = lambda: [i + 1 for i in range(4) if boxes.nth(i).is_checked()]      # noqa: E731
    expect(boxes).to_have_count(4)
    assert ticked() == [2]
    expect(page.locator("#aud .note")).to_have_text("default (config: Game + Mic)")
    for n, on, want in ((3, True, [2, 3]), (2, False, [3]), (4, True, [3, 4]), (3, False, [4])):
        boxes.nth(n - 1).set_checked(on)
        wait_until(lambda: A.resolve(path, cutlist(review)[0]["audio"]) == (want, []), what=f"tracks {want}")
        assert ticked() == want
        page.wait_for_function("t => document.getElementById('ea').dataset.tracks.endsWith(':' + t)", arg=",".join(map(str, want)))


def test_solo_plays_one_track_and_saves_nothing(page: Page, review):
    accept_all(review)
    open_cut(page, review, 0)
    tracks = lambda t: page.wait_for_function(f"() => document.getElementById('ea').dataset.tracks.endsWith(':{t}')")   # noqa: E731
    solo = page.locator("#aud").get_by_role("button", name="Solo")
    tracks(2)
    solo.nth(2).click()                               # Discord, which this cut doesn't use
    tracks(3)
    expect(page.locator("#aud .trk").nth(2)).to_have_class("trk solo")
    page.wait_for_function("() => !document.getElementById('ev').paused")
    solo.nth(2).click()                               # again: back to the cut's own mix
    tracks(2)
    solo.nth(3).click()
    tracks(4)
    page.get_by_role("button", name="Play cut").click()
    tracks(2)
    assert cutlist(review)[0]["audio"] == ""


def test_a_cut_removed_or_left_before_its_audio_mix_is_there(page: Page, review):
    errors, held = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    accept_all(review)
    page.route("**/api/mix?*", held.append)
    open_cut(page, review, 0)
    wait_until(lambda: page.evaluate("1") and len(held) == 1, what="the mix that is asked for")
    page.evaluate("select(1)")                         # another cut, and then the first can't be made after all
    held[0].fulfill(status=400, json={"error": "too late"})
    page.wait_for_timeout(200)
    expect(page.locator("#editor")).not_to_contain_text("No sound")
    before = len(held)
    page.evaluate("select(0)")
    wait_until(lambda: page.evaluate("1") and len(held) > before, what="its mix again")
    page.locator(".item").first.get_by_role("button", name="Remove").click()
    expect(page.locator(".item")).to_have_count(2)
    for r in held[1:]:
        r.continue_()
    page.wait_for_timeout(400)
    assert errors == []


def test_play_before_the_audio_mix_is_there(page: Page, review):
    """Right after the page opens on a cut: the video stood still at its In until Play was pressed again."""
    accept_all(review)
    held = []
    page.route("**/api/mix?*", held.append)
    open_cut(page, review, 0)
    assert page.evaluate("document.getElementById('ea').src") == ""
    page.keyboard.press("p")
    page.wait_for_function("() => abs() > 7.5", timeout=5000)
    held[0].continue_()
    page.wait_for_function("() => document.getElementById('ea').src !== ''")


def test_an_in_after_the_out_moves_the_out_along(page: Page, review):
    first = accept_all(review)[0]                     # 7.00 to 17.00, the preview from 0.00 to 27.00
    open_cut(page, review, 0)
    to = lambda t: page.evaluate("t => { vid.pause(); vid.currentTime = t - S.cutlist[0].preview_start; }", t)          # noqa: E731
    saved = lambda: tuple(float(cutlist(review)[0][k]) for k in ("in", "out"))   # noqa: E731
    to(20)
    page.keyboard.press("i")
    wait_until(lambda: saved() == (20, 22), what="In at 20, Out along")
    to(5)
    page.keyboard.press("o")
    wait_until(lambda: saved() == (3, 5), what="Out at 5, In along")
    to(first["preview_end"])                          # no room after it: half a second at least
    page.keyboard.press("i")
    wait_until(lambda: saved() == (first["preview_end"] - 0.5, first["preview_end"]), what="the last half second")
    page.get_by_role("button", name="Reset").click()
    wait_until(lambda: saved() == (first["in"], first["out"]), what="the cut as it was accepted")


def test_the_volume_stays_for_every_video(page: Page, review):
    """On another cut, in the preview player, after a reload and on another page: as you last set it."""
    accept_all(review)
    open_cut(page, review, 0)
    loud = lambda v: page.wait_for_function(f"() => {{ const v = document.getElementById('{v}'); return v && Math.abs(v.volume - 0.3) < 0.01 && !v.muted; }}")  # noqa: E731
    page.evaluate("() => { $('ev').volume = 0.3; }")
    page.wait_for_function("() => localStorage.getItem('bf6-volume')")
    page.evaluate("() => select(2)")                                      # another recording, with one track
    page.wait_for_function("() => vid.readyState >= 1 && edCut === S.cutlist[2]")
    loud("ev")
    page.evaluate("() => select(0)")
    loud("ev")
    loud("ea")                                                            # and the mix that plays in its place
    page.reload()
    loud("ev")
    page.evaluate("() => { const m = $('mvideo'); m.src = S.cutlist[2].preview; }")
    loud("mvideo")
    page.evaluate("() => { $('ev').muted = true; }")
    page.goto(review.url.split("/short/")[0] + "/disk/")
    page.evaluate("src => { document.getElementById('pv').src = src; }", api(review, "api/state")["cutlist"][0]["preview"])
    page.wait_for_function("() => { const v = document.getElementById('pv'); return Math.abs(v.volume - 0.3) < 0.01 && v.muted; }")


def test_volume_and_mute_follow_the_video_controls(page: Page, review):
    accept_all(review)
    open_cut(page, review, 0)
    page.wait_for_function("() => document.getElementById('ea').src !== ''")
    page.evaluate("() => { document.getElementById('ev').volume = 0.3; }")
    page.wait_for_function("() => Math.abs(document.getElementById('ea').volume - 0.3) < 0.01")
    page.evaluate("() => { document.getElementById('ev').muted = true; }")
    page.wait_for_function("() => document.getElementById('ea').muted")
    page.evaluate("() => { document.getElementById('ev').muted = false; }")
    page.wait_for_function("() => !document.getElementById('ea').muted")


def test_multi_track_preview_plays_with_its_mix(page: Page, review):
    """The video of a multi-track clip, silenced through Web Audio, kept still while its mix played."""
    accept_all(review)
    open_cut(page, review, 0)                         # the triple, from the 4-track clip
    page.wait_for_function("() => document.getElementById('ea').src !== ''")
    page.get_by_role("button", name="Play cut").click()
    page.wait_for_function("() => document.getElementById('ev').currentTime > S.cutlist[0].in - S.cutlist[0].preview_start + 1",
                           timeout=10000)
    assert page.evaluate("() => document.getElementById('ev').dataset.silenced") == "1"   # still not heard twice


def test_single_track_clip_has_no_audio_choices(page: Page, review):
    accept_all(review)
    open_cut(page, review, 2)                         # the quad, from the one-track clip
    expect(page.locator("#aud")).to_be_hidden()
    expect(page.locator(".item").nth(2)).not_to_contain_text("Audio:")


def test_accept_streak_each_moment_or_as_one_cut(page: Page, review):
    page.goto(review.url)
    triple = page.locator(".card").first          # clip A: the triple and the single are one life
    expect(page.locator(".card").last.locator(".split")).to_have_count(0)   # the quad is a life by itself
    triple.get_by_role("button", name="More ways to accept the streak").click()
    expect(triple.locator(".menu")).to_be_visible()
    triple.locator(".menu").get_by_role("button", name="As one cut").click()
    expect(page.locator("#nl")).to_have_text("(1)", timeout=30000)   # makes the preview first
    expect(page.locator("#nc")).to_have_text("(1)")                       # only the quad is left
    (cut,) = cutlist(review)
    assert (cut["moment_id"], cut["in"], cut["out"]) == (api(review, "api/state")["cutlist"][0]["moment_id"], "7.00", "42.00")
    assert cut["moment_id"].startswith("streak_")
    page.goto(review.url + "#cut/0")
    page.reload()                                                          # a new hash alone doesn't reload
    page.wait_for_function("() => { const v = document.getElementById('ev'); return v && v.readyState >= 1; }",
                           timeout=15000)                                  # its preview was made on accepting
    expect(page.locator("#cutlist .item").first).to_contain_text("4-kill streak")
    expect(page.locator(".timeline .kill")).to_have_count(4)

    page.locator("#cutlist .item").first.get_by_role("button", name="Remove").click()
    expect(page.locator("#nc")).to_have_text("(3)")
    page.locator("#tab-c").click()
    page.locator(".card").first.get_by_role("button", name="Accept streak").click()
    expect(page.locator("#nl")).to_have_text("(2)")
    assert [r["in"] for r in cutlist(review)] == ["7.00", "37.00"]


def test_style_menu_changes_the_shorts_style(page: Page, review):
    page.goto(review.url)
    menu = page.locator("#bstyle")
    expect(menu).to_have_value("vertical-1080p")
    expect(menu.locator("option")).to_have_text(["vertical-1080p", "vertical-2k", "vertical-4k"])
    menu.select_option("vertical-4k")
    expect(page.locator("#status")).to_have_text("Style vertical-4k")
    wait_until(lambda: "style: vertical-4k" in (review.short / "recipe.yaml").read_text(encoding="utf-8"),
               5, "the recipe's style")
    page.reload()
    expect(page.locator("#bstyle")).to_have_value("vertical-4k")


def own_style(review) -> dict:
    f = review.short / "style.yaml"
    return yaml.safe_load(f.read_text(encoding="utf-8")) or {} if f.exists() else {}


def pixel(page: Page, x: float, y: float) -> list[int]:
    """The live preview's color at a fraction of its width and height."""
    return page.evaluate("""([x, y]) => { const c = document.getElementById('sv');
        return [...c.getContext('2d').getImageData(c.width * x, c.height * y, 1, 1).data].slice(0, 3); }""", [x, y])


def test_customize_the_style_for_this_short(page: Page, review):
    accept_all(review)
    shipped = (review.root / "styles" / "vertical-1080p.yaml").read_text(encoding="utf-8")
    page.goto(review.url)
    page.locator("#bchg").click()                                          # from any tab: the panel, on the first cut
    expect(page).to_have_url(review.url + "#cut/0/style")
    page.wait_for_function("() => vid && vid.readyState >= 2 && !vid.seeking")
    wait_until(lambda: sum(pixel(page, .5, .05)) > 100, what="the cropped picture")

    page.select_option("#s-framing", "fit")                                # black bars, at once
    wait_until(lambda: sum(pixel(page, .5, .05)) < 30, what="the black bar")
    assert sum(pixel(page, .25, .5)) > 100
    wait_until(lambda: own_style(review) == {"output": {"framing": "fit"}}, what="the change")
    expect(page.locator("#bchg")).to_have_text("1 change")

    page.check("#s-kc")                                                    # paused before the kills: goes to one
    page.wait_for_function("() => !vid.seeking && drawStage().counter")
    page.check("#s-tc")
    page.wait_for_function("() => !vid.seeking && drawStage().title")
    page.select_option("#s-tr", "fade")
    wait_until(lambda: own_style(review).get("transition") == {"type": "fade"}, what="the transition")
    page.locator("#side-c").click()                                        # the cuts follow the short's transition
    expect(page.locator(".item select option").first).to_have_text("default (fade:0.5)")
    expect(page.locator("#cuttotal")).to_have_text("3 cuts · 25.0 s")

    page.goto(review.url + "#cut/1/style")
    page.reload()
    expect(page.locator("#stcut")).to_have_text("Cut 2 of 3")
    expect(page.locator("#s-framing")).to_have_value("fit")
    page.get_by_role("button", name="Reset framing").click()
    wait_until(lambda: "output" not in own_style(review), what="the reset")
    expect(page.locator("#s-framing")).to_have_value("crop")

    page.locator("#streset").click()
    wait_until(lambda: own_style(review) == {}, what="no changes")
    expect(page.locator("#bchg")).to_have_text("Customize")
    page.locator("#toast button").click()
    wait_until(lambda: set(own_style(review)) == {"overlays", "title_cards", "transition"}, what="the undo")
    assert (review.root / "styles" / "vertical-1080p.yaml").read_text(encoding="utf-8") == shipped


def test_the_built_video_looks_like_the_live_preview(page: Page, review):
    """Fonts, colors and the watermark's picture, on the black bars of a "fit" framing: the same places
    and colors in a frame of the built video and in the preview drawn at its size."""
    accept_all(review)
    logo = np.zeros((60, 100, 4), np.uint8)
    cv2.circle(logo, (30, 30), 28, (255, 160, 0, 255), -1)
    cv2.imwrite(str(review.root / "logo.png"), logo)
    one = api(review, "api/state")["cutlist"][0]
    api(review, "api/cutlist", {"items": [{"moment_id": one["moment_id"], "in": one["in"], "out": one["out"], "transition": "", "audio": ""}]})
    api(review, "api/style_changes", {"changes": {
        "output": {"framing": "fit", "preset": "ultrafast"},
        "title_cards": {"enabled": True, "text": "AV {label}", "size": 90, "duration": 20, "font": "Bebas Neue", "color": "#ff8800"},
        "overlays": {"kill_counter": {"enabled": True, "size": 120, "margin": {"x": 48, "y": 300}, "font": "Montserrat", "color": "#ff2fd0"},
                     "watermark": {"picture": "logo.png", "picture_size": 200, "opacity": 0.8}}}})
    api(review, "api/build", {"start": True})
    job = wait_until(lambda: (j := api(review, "api/build")["job"]) and j["state"] != "running" and j, 60, "the build")
    assert job["state"] == "done", job
    frame = subprocess.run([ffmpeg(), "-v", "error", "-ss", "3.5", "-i", str(review.short / "demo.mp4"), "-frames:v", "1",
                            "-vf", "scale=in_color_matrix=bt709",         # as players show HD video
                            "-pix_fmt", "bgr24", "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
    built = np.frombuffer(frame, np.uint8).reshape(1920, 1080, 3)

    page.goto(review.url + "#cut/0/style")
    page.wait_for_function("() => vid && vid.readyState >= 2 && !vid.seeking")
    draw = """() => { const o = document.createElement('canvas'), c = S.cutlist[0];
        Object.defineProperty(o, 'clientWidth', {value: 1080 / devicePixelRatio});
        drawStyled(o, vid, own.data, {...c, offset: 0, continues: false}, c.in + 3.5);
        return o.toDataURL('image/png').split(',')[1]; }"""
    page.evaluate(draw)                                                   # asks for the fonts and the picture
    page.wait_for_function("""() => ['Bebas Neue', 'Montserrat'].every(f => document.fonts.check(`90px "T ${f}"`)) && picture('logo.png')""")
    shown = cv2.imdecode(np.frombuffer(base64.b64decode(page.evaluate(draw)), np.uint8), cv2.IMREAD_COLOR)

    def look(img, rows, bgr):       # where something is drawn, and its color (without its edges)
        part = img[rows].astype(int)
        ys, xs = np.where(part.max(2) > 110)
        inside = part[abs(part - bgr).max(2) < 40]
        assert len(inside) > 1000
        return [xs.min(), ys.min(), xs.max(), ys.max()], np.median(inside, 0).tolist()
    for what, rows, bgr in (("title", slice(0, 250), (0, 136, 255)), ("counter", slice(260, 600), (208, 47, 255)),
                            ("picture", slice(1400, 1920), (204, 128, 0))):
        (at, color), (want, shown_color) = look(built, rows, bgr), look(shown, rows, bgr)
        assert at == pytest.approx(want, abs=4), what
        assert color == pytest.approx(bgr, abs=5) and shown_color == pytest.approx(bgr, abs=5), what


def test_font_color_and_picture_on_the_page(page: Page, review):
    accept_all(review)
    cv2.imwrite(str(review.root / "logo.png"), np.full((20, 40, 3), (0, 255, 0), np.uint8))
    page.goto(review.url + "#cut/0/style")
    page.wait_for_function("() => vid && vid.readyState >= 2 && !vid.seeking")
    page.check("#s-kc")
    page.select_option("#s-kcfont", "Anton")
    page.locator("#s-kccolor").fill("#ffd54a")
    wait_until(lambda: own_style(review) == {"overlays": {"kill_counter": {"enabled": True, "font": "Anton", "color": "#ffd54a"}}},
               what="the counter's look")
    expect(page.locator("label[for=s-kcfont]")).to_have_class("chg")
    page.get_by_role("button", name="Reset font").click()
    wait_until(lambda: own_style(review) == {"overlays": {"kill_counter": {"enabled": True, "color": "#ffd54a"}}}, what="the reset")

    # A text the font can't draw says so.
    page.check("#s-wm")
    page.locator("#s-wmt").fill("Привет")
    note = page.locator("#s-wmfont ~ .nochar")
    expect(note).to_be_hidden()
    page.select_option("#s-wmfont", "Oswald")
    expect(note).to_contain_text("drawn in the standard font")
    page.locator("#s-wmt").fill("\u4f60\u597d")
    expect(note).to_have_text("The built video can't show \u4f60 \u597d: its font doesn't have them.")
    page.locator("#s-wmt").fill("Привет")
    # A picture takes the text's place, and its settings.
    page.locator("#s-wmi").fill("nope.png")
    expect(page.locator("#sterr")).to_have_text("Watermark picture: no file nope.png")
    page.locator("#s-wmi").fill("logo.png")
    for text in ("#s-wmt", "#s-wmfont", "#s-wmcolor", "#s-wms"):
        expect(page.locator(text)).to_be_hidden()
    page.locator("#s-wmh").fill("400")
    page.locator("#s-wmo").fill("1")
    wait_until(lambda: pixel(page, .85, .9) == [0, 255, 0], what="the picture in the preview")
    wait_until(lambda: (own_style(review)["overlays"].get("watermark") or {}).get("picture_size") == 400, what="the picture's height")
    expect(page.locator("#sterr")).to_be_hidden()
    page.locator("#s-wmi").fill("")
    expect(page.locator("#s-wmt")).to_have_value("Привет")
    expect(page.locator("#s-wmt")).to_be_visible()

    # The sketch on the presets page shows them too.
    page.goto(review.url.split("/short/")[0] + "/presets/#style=vertical-1080p")
    page.check("#s-kc")
    page.select_option("#s-kcfont", "Anton")
    page.check("#s-wm")
    page.locator("#s-wmi").fill("logo.png")
    expect(page.locator("#pv .kc")).to_have_css("font-family", '"T Anton"')
    expect(page.locator("#pv img.ov")).to_have_js_property("naturalWidth", 40)


def test_the_live_preview_punches_in_on_a_kill(page: Page, review):
    accept_all(review)                                                    # kills at 10, 12.5 and 15
    page.goto(review.url + "#cut/0/style")
    page.wait_for_function("() => vid && vid.readyState >= 2 && !vid.seeking")
    page.check("#s-pi")                                                   # paused before the kills: goes to one
    page.wait_for_function("() => !vid.seeking && drawStage().punch")
    wait_until(lambda: own_style(review) == {"punch_in": {"enabled": True}}, what="the change")
    page.locator("#s-piz").fill("50")
    page.locator("#s-pid").fill("1")
    zoom = """t => { const g = CanvasRenderingContext2D.prototype, f = g.setTransform, z = [];
        g.setTransform = function (...a) { z.push(a[0]); return f.apply(this, a); };
        const cv = document.getElementById('sv'), c = S.cutlist[0], shown = drawStyled(cv, vid, own.data, {...c, offset: 0}, t);
        g.setTransform = f; return [+(z[1] / z[0]).toFixed(3), shown.punch, z[2] === z[0]]; }"""
    assert page.evaluate(zoom, 9.9) == [1, False, True]
    assert page.evaluate(zoom, 10) == [1.5, True, True]                   # the texts after it aren't zoomed
    assert page.evaluate(zoom, 10.5) == [1.125, True, True]               # as build.punch_filters: 1 + .5 * (1 - .5)^2
    assert page.evaluate(zoom, 11) == [1, False, True]
    assert page.evaluate(zoom, 12.5) == [1.5, True, True]


def test_the_medals_in_the_live_preview_are_where_the_build_puts_them(page: Page, review):
    accept_all(review)                                                    # kills at 10, 12.5 and 15
    one = api(review, "api/state")["cutlist"][0]
    api(review, "api/cutlist", {"items": [{"moment_id": one["moment_id"], "in": one["in"], "out": 17, "transition": "", "audio": ""}]})
    page.goto(review.url + "#cut/0/style")
    page.wait_for_function("() => vid && vid.readyState >= 2 && !vid.seeking")
    page.select_option("#s-framing", "crop-medals")                       # paused before the kills: goes to where they show
    page.wait_for_function("() => !vid.seeking && drawStage().medals")
    page.fill("#s-mt", "0.3")
    page.fill("#s-mw", "0.6")
    wait_until(lambda: own_style(review) == {"output": {"framing": "crop-medals", "medals_top": 0.3, "medals_width": 0.6}}, what="the change")
    shows = """ts => { const cv = document.getElementById('sv'), c = S.cutlist[0];
        return ts.map(t => drawStyled(cv, vid, own.data, {...c, offset: 0}, t).medals); }"""
    assert page.evaluate(shows, [10.1, 10.3, 12.6, 16.9]) == [False, True, True, True]

    api(review, "api/build", {"start": True})
    job = wait_until(lambda: (j := api(review, "api/build")["job"]) and j["state"] != "running" and j, 60, "the build")
    assert job["state"] == "done", job
    at = page.evaluate("vid.currentTime + S.cutlist[0].preview_start") - one["in"]
    frame = subprocess.run([ffmpeg(), "-v", "error", "-ss", f"{at:.3f}", "-i", str(review.short / "demo.mp4"), "-frames:v", "1",
                            "-vf", "scale=in_color_matrix=bt709", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
    built = np.frombuffer(frame, np.uint8).reshape(1920, 1080, 3).astype(int)
    shown = cv2.imdecode(np.frombuffer(base64.b64decode(page.evaluate("""() => { const o = document.createElement('canvas'), c = S.cutlist[0];
        Object.defineProperty(o, 'clientWidth', {value: 1080 / devicePixelRatio});
        drawStyled(o, vid, own.data, {...c, offset: 0, continues: false}, vid.currentTime + c.preview_start);
        return o.toDataURL('image/png').split(',')[1]; }""")), np.uint8), cv2.IMREAD_COLOR).astype(int)
    x0, y0, x1, y1 = B.MEDAL_BOX
    wide, top = 648, 576
    box = slice(top + 8, top + round(wide * (y1 - y0) * 9 / ((x1 - x0) * 16)) - 8), slice((1080 - wide) // 2 + 8, (1080 + wide) // 2 - 8)
    assert np.median(abs(built[box] - shown[box])) < 12
    assert np.median(abs(built - shown)) < 12


def test_the_live_preview_keeps_its_picture_while_the_video_jumps(page: Page, review):
    accept_all(review)
    open_cut(page, review, 0)
    page.wait_for_function("() => own && vid.readyState >= 2 && !vid.seeking")
    page.evaluate("drawStage()")
    before = pixel(page, .25, .5)
    assert sum(before) > 100
    page.evaluate("() => { Object.defineProperty(vid, 'readyState', {value: 1}); drawStage(); }")   # no frame yet
    assert pixel(page, .25, .5) == before
    # Nor when another cut's video is still loading.
    assert page.evaluate("() => { const c = $('sv'); select(1); return $('sv') === c && vid.readyState < 2; }")
    assert sum(pixel(page, .25, .5)) > 100


def test_a_style_change_that_cant_be_saved_says_why(page: Page, review):
    accept_all(review)
    page.goto(review.url + "#cut/0/style")
    page.fill("#s-fps", "")
    expect(page.locator("#sterr")).to_have_text("Frames per second must be a number")
    page.locator("#buildbtn").click()                                      # not with something else than shown
    expect(page.locator("#buildbtn")).to_have_text("Build")
    page.fill("#s-fps", "30")
    expect(page.locator("#sterr")).to_be_hidden()
    wait_until(lambda: own_style(review) == {"output": {"fps": 30}}, what="the fixed value")


def test_save_the_shorts_style_as_a_new_one(page: Page, review):
    accept_all(review)
    page.goto(review.url + "#cut/0/style")
    page.select_option("#s-framing", "blur")
    page.locator("#stsave").click()
    answer(page, typed="mine")
    expect(page.locator("#bstyle")).to_have_value("mine")
    expect(page.locator("#bchg")).to_have_text("Customize")
    assert own_style(review) == {}
    assert "framing: blur" in (review.root / "styles" / "mine.yaml").read_text(encoding="utf-8")


def test_renaming_right_after_a_style_change_keeps_it(page: Page, review):
    accept_all(review)
    page.goto(review.url + "#cut/0/style")
    page.wait_for_function("() => own")
    page.evaluate("""() => { const f = document.getElementById('s-framing');
        f.value = 'fit'; f.dispatchEvent(new Event('change', {bubbles: true}));
        askRename(); document.getElementById('renname').value = 'renamed'; renameShort(); }""")
    page.wait_for_url("**/short/renamed/#cut/0/style")
    expect(page.locator("#s-framing")).to_have_value("fit")
    text = (review.short.parent / "renamed" / "style.yaml").read_text(encoding="utf-8")
    assert yaml.safe_load(text) == {"output": {"framing": "fit"}}


def test_upload_help_on_the_video_tab(page: Page, review):
    import re
    import shutil
    cut = accept_all(review)
    # The Video tab plays whatever demo.mp4 is there: a preview stands in for a build.
    shutil.copy(review.root / "work" / "previews" / f"{cut[0]['moment_id']}.mp4", review.short / "demo.mp4")
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.goto(review.url + "#video")
    expect(page.locator("#tab-v")).to_have_class("on")
    title = page.locator("#up-title")
    suggested = "8 kills with the M4A1, B36A4 and more: quad, triple, single | Battlefield 6"
    expect(title).to_have_value(suggested)
    expect(page.locator("#up-title-n")).to_have_text(f"{len(suggested)} / 100")
    expect(page.locator("#up-desc")).to_have_value(re.compile(r"^8 kills with the M4A1, B36A4, M67 and SCW-10\.\n\n"
                                                              r"1\. Triple kill \(M4A1, M67\)\n2\. Kill \(SCW-10\)\n"
                                                              r"3\. Quad kill \(B36A4, M4A1\)\n\nRecorded .*\n\n"
                                                              r"#Battlefield6 #BF6 #Shorts #M4A1 #B36A4 #M67 #SCW10$"))
    tags = api(review, "api/upload")["tags_text"]
    expect(page.locator("#up-tags")).to_have_value(tags)

    # Copy: the field as it is now, edits included.
    reset = page.locator("#up-reset")
    expect(reset).to_be_hidden()
    title.fill(suggested + " (edited)")
    expect(reset).to_be_visible()
    title.fill(suggested)                                  # typed back: nothing left to reset
    expect(reset).to_be_hidden()
    title.fill(suggested + " (edited)")
    page.locator("#up-title-copy").click()
    expect(page.locator("#up-title-copy")).to_have_text("Copied")
    assert page.evaluate("navigator.clipboard.readText()") == suggested + " (edited)"
    page.locator("#up-tags-copy").click()
    assert page.evaluate("navigator.clipboard.readText()") == tags

    # Over YouTube's limit: the counter says so.
    title.fill("x" * 101)
    expect(page.locator("#up-title-n")).to_have_text("101 / 100")
    expect(page.locator("#up-title-n")).to_have_class(re.compile(r"\bover\b"))
    page.get_by_role("button", name="Reset to default").click()
    expect(title).to_have_value(suggested)
    expect(reset).to_be_hidden()

    # Without the Clipboard API (some browsers on http): selected and copied the old way.
    page.evaluate("""() => { Object.defineProperty(navigator, 'clipboard', {value: undefined});
        document.addEventListener('copy', () => window.copied = document.getSelection().toString()
            || (document.activeElement.value || '').slice(document.activeElement.selectionStart, document.activeElement.selectionEnd)); }""")
    page.locator("#up-desc-copy").click()
    expect(page.locator("#up-desc-copy")).to_have_text("Copied")
    assert page.evaluate("window.copied").startswith("8 kills with the M4A1")

    # The thumbnail frame (from the clip: no timeline without a real build), to save; YouTube Studio.
    expect(page.locator("#upthumb")).to_have_js_property("width", 1080)
    f = save_thumbnail(page, review)
    assert f.read_bytes().startswith(b"\xff\xd8") and f.stat().st_size < 50 * 1024 * 1024
    expect(page.locator("#upsaid")).to_contain_text("Saved in the short's folder as demo-thumbnail.jpg")
    expect(page.get_by_role("button", name="Show it")).to_be_visible()
    page.locator("#th-size").fill("200")                     # another picture than the saved one
    expect(page.locator("#upsaid")).to_be_empty()
    page.route("**/api/thumbnail-file", lambda x: x.fulfill(status=400, json={"error": "It is open in another program."}))
    page.get_by_role("link", name="Save thumbnail").click()
    expect(page.locator("#upsaid")).to_have_text("Not saved: It is open in another program.")
    studio = page.get_by_role("link", name="Open YouTube Studio")
    expect(studio).to_have_attribute("href", "https://studio.youtube.com")
    expect(studio).to_have_attribute("target", "_blank")


def test_save_thumbnail_waits_for_the_frame(page: Page, review):
    """Reading it from a recording takes a moment: pressed meanwhile, the button did nothing."""
    with_video(review)

    def slowly(route):
        got = route.fetch()
        page.wait_for_timeout(700)
        route.fulfill(response=got)
    page.route("**/api/thumbnail.jpg*", slowly)
    page.goto(review.url + "#video")
    expect(page.locator("#upsave")).to_be_visible()
    f = save_thumbnail(page, review)
    assert f.read_bytes().startswith(b"\xff\xd8")
    expect(page.locator("#upsaid")).to_contain_text("Saved in the short's folder")


def test_upload_text_is_kept(page: Page, review):
    with_video(review)
    page.goto(review.url + "#video")
    title, desc, tags = (page.locator(f"#up-{k}") for k in ("title", "desc", "tags"))
    expect(title).to_have_value(re.compile("8 kills"))
    suggested = [x.input_value() for x in (title, desc, tags)]
    f = review.short / "upload.json"
    assert not f.exists()
    title.fill("My title")
    wait_until(lambda: f.exists(), 5, "the title")
    desc.fill("My words")
    page.reload()                                            # at once: sent as the page goes
    expect(title).to_have_value("My title")
    expect(desc).to_have_value("My words")
    expect(tags).to_have_value(suggested[2])

    # A new build: another video, of fewer cuts. What was typed stays, also what isn't saved yet.
    cut = api(review, "api/state")["cutlist"]
    api(review, "api/cutlist", {"items": cut[:1]})
    title.fill("Typed just now")
    with open(review.short / "demo.mp4", "ab") as v:
        v.write(b"\0" * 8)
    page.evaluate("async () => { await load(); $('bv').dataset.src = ''; renderBuild(); }")
    expect(tags).not_to_have_value(suggested[2])
    expect(title).to_have_value("Typed just now")
    expect(desc).to_have_value("My words")
    wait_until(lambda: json.loads(f.read_text(encoding="utf-8")) == {"title": "Typed just now", "description": "My words"},
               5, "the edits")

    page.reload()                                          # also for changes made earlier
    page.get_by_role("button", name="Reset to default").click()
    expect(title).to_have_value(re.compile("^TRIPLE kill"))
    expect(page.locator("#up-reset")).to_be_hidden()
    expect(desc).not_to_have_value("My words")
    assert not f.exists()
    page.reload()
    expect(title).to_have_value(re.compile("^TRIPLE kill"))


def test_thumbnail_text(page: Page, review):
    import shutil
    import cv2
    cut = accept_all(review)
    shutil.copy(review.root / "work" / "previews" / f"{cut[0]['moment_id']}.mp4", review.short / "demo.mp4")
    page.goto(review.url + "#video")
    expect(page.locator("#upthumb")).to_have_js_property("width", 1080)
    text = page.locator("#thopts").get_by_label("Text", exact=True)
    expect(text).to_have_value("demo")                       # the short's name

    def pixels(color: str) -> list[int]:
        """The rows of the saved thumbnail with a lot of a color (bgr)."""
        img = cv2.imread(str(save_thumbnail(page, review)))
        assert img.shape == (3840, 2160, 3)                  # what YouTube recommends, from the 404x720 frame
        img = cv2.resize(img, (1080, 1920), interpolation=cv2.INTER_AREA)
        want = [int(color[i:i + 2], 16) for i in (5, 3, 1)]
        return [y for y, n in enumerate((abs(img.astype(int) - want).max(axis=2) < 12).sum(axis=1)) if n > 250]

    # Each position, in a color the test pattern doesn't have.
    text.fill("WWWWW")
    page.locator("#th-background").fill("#7a3b12")
    for position, lo, hi in (("top", 240, 500), ("middle", 800, 1100), ("bottom", 1400, 1690)):
        page.locator("#thopts").get_by_label("Position").select_option(position)
        rows = pixels("#7a3b12")
        assert rows and lo < rows[0] and rows[-1] < hi, position
    short = len(rows)

    # Bigger; the text color; then no background; then no text.
    page.locator("#th-size").fill("200")
    assert len(pixels("#7a3b12")) > short * 1.3
    page.locator("#th-color").fill("#7a3b12")
    page.locator("#th-opacity").fill("0")
    assert pixels("#7a3b12")
    text.fill("")
    assert not pixels("#7a3b12")

    # Kept with the short.
    text.fill("M44 is\nINSANE")
    page.locator("#thopts").get_by_label("Font").select_option("Anton")
    f = review.short / "thumbnail.json"
    wait_until(lambda: f.exists() and json.loads(f.read_text(encoding="utf-8")) == {
        "text": "M44 is\nINSANE", "font": "Anton", "face": "", "size": 200, "color": "#7a3b12", "background": "#7a3b12",
        "opacity": 0, "position": "bottom"}, 5, "the thumbnail's text")
    page.reload()
    expect(text).to_have_value("M44 is\nINSANE")
    expect(page.locator("#thopts").get_by_label("Font")).to_have_value("Anton")
    page.wait_for_function("() => document.fonts.check('40px \"T Anton\"')")


@pytest.mark.parametrize("frame, size", [((404, 720), [2160, 3840]), ((606, 1080), [2160, 3840]), ((1080, 1920), [2160, 3840]),
                                         ((2160, 3840), [2160, 3840]), ((1920, 1080), [3840, 2160]), ((1280, 720), [3840, 2160]),
                                         ((1080, 1080), [2160, 2160]), ((1080, 1350), [2160, 2700])])
def test_thumbnail_size(page: Page, review, frame, size):
    """YouTube's recommended size, for a Short and for a video on its side; another shape isn't cropped."""
    page.goto(review.url)
    assert page.evaluate("([w, h]) => Thumb.size(w, h)", frame) == size


def test_a_saved_thumbnail_is_what_the_page_shows(page: Page, review):
    """The same picture at another size: the text no bigger, smaller or elsewhere."""
    page.goto(review.url)
    off = page.evaluate("""async () => {
        const src = Object.assign(document.createElement('canvas'), {width: 1080, height: 1920}), g = src.getContext('2d');
        g.fillStyle = '#356'; g.fillRect(0, 0, 1080, 1920); g.fillStyle = '#a42'; g.fillRect(100, 1300, 500, 300);
        const img = new Image(); img.src = src.toDataURL(); await img.decode();
        const look = {text: 'M44 is INSANE and it wraps', size: 170, color: '#000000', background: '#ffd92e', opacity: 80, position: 'middle'};
        const face = await Thumb.included('Anton'), small = document.createElement('canvas');
        Thumb.draw(small, img, look, face);
        const file = new Image(); file.src = URL.createObjectURL(await Thumb.file(img, look, face)); await file.decode();
        const again = Object.assign(document.createElement('canvas'), {width: 1080, height: 1920}), c = again.getContext('2d');
        c.imageSmoothingQuality = 'high'; c.drawImage(file, 0, 0, 1080, 1920);
        const a = small.getContext('2d').getImageData(0, 0, 1080, 1920).data, b = c.getImageData(0, 0, 1080, 1920).data;
        let n = 0; for (let i = 0; i < a.length; i += 4) if (Math.abs(a[i] - b[i]) > 60) n++;
        return [file.naturalWidth, file.naturalHeight, n / (1080 * 1920)]; }""")
    assert off[:2] == [2160, 3840] and off[2] < 0.002


def test_the_thumbnail_sends_only_what_changed(page: Page, review):
    """What the phone changed meanwhile stays."""
    with_video(review)
    page.goto(review.url + "#video")
    expect(page.locator("#th-text")).to_have_value("demo")
    api(review, "api/thumbnail-text", {"text": "From the phone", "position": "bottom"})
    page.locator("#th-size").fill("200")
    f = review.short / "thumbnail.json"
    wait_until(lambda: json.loads(f.read_text(encoding="utf-8")).get("size") == 200, 5, "the size")
    kept = json.loads(f.read_text(encoding="utf-8"))
    assert (kept["text"], kept["position"]) == ("From the phone", "bottom")


def test_picking_the_thumbnails_frame(page: Page, review):
    with_video(review)
    page.goto(review.url + "#video")
    at, f = page.get_by_role("slider", name="Frame"), review.short / "thumbnail.json"
    again, says = page.get_by_role("button", name="Suggested frame"), page.locator("#upthumbsub")
    expect(at).to_be_visible()
    expect(page.locator(".fstrip img")).to_have_js_property("naturalWidth", 1080, timeout=30000)      # ten pictures: seconds on a busy PC
    kept = lambda: json.loads(f.read_text(encoding="utf-8")).get("frame") if f.exists() else None  # noqa: E731
    F = api(review, "api/upload")["frames"]
    expect(page.locator(".fstrip i")).to_have_count(len(F["kills"]))
    expect(says).to_contain_text("the biggest moment's last kill")
    expect(again).to_be_hidden()
    drawn = lambda: page.evaluate("$('upthumb').toDataURL()")  # noqa: E731
    first, start = drawn(), float(at.input_value())
    assert start == pytest.approx(F["at"], abs=0.03)

    # Dragged to the middle of the second cut: that moment, at that time in its clip.
    at.scroll_into_view_if_needed()
    box, c = at.bounding_box(), F["cuts"][1]
    x = lambda s: box["x"] + 3 + (box["width"] - 6) * (s - F["start"]) / (F["end"] - 0.05 - F["start"])  # noqa: E731
    page.mouse.move(x(start), box["y"] + 20)
    page.mouse.down()
    page.mouse.move(x(1), box["y"] + 20, steps=8)
    page.mouse.move(x(c["start"] + 2), box["y"] + 20, steps=8)
    page.mouse.up()
    wait_until(lambda: (kept() or {}).get("moment") == c["moment"] and abs(kept()["t"] - c["in"] - 2) < 0.15, 10, "the frame")
    expect(says).to_contain_text("the frame you picked")
    wait_until(lambda: drawn() != first, 10, "the picture to follow")
    assert float(at.input_value()) == pytest.approx(c["start"] + kept()["t"] - c["in"], abs=0.03)

    # A little later, by button and key; saved at once: what is saved is the last one picked.
    was = kept()["t"]
    page.get_by_role("button", name="A little later").click()
    at.press("ArrowRight")
    save_thumbnail(page, review)
    assert kept()["t"] == pytest.approx(was + 0.1, abs=0.01)

    # Something else changed: the frame stays, also after a reload at once. Then the suggested one again.
    page.locator("#th-size").fill("200")
    at.press("ArrowRight")
    page.reload()
    wait_until(lambda: json.loads(f.read_text(encoding="utf-8"))["size"] == 200 and abs(kept()["t"] - was - 0.15) < 0.01, 10, "both")
    expect(says).to_contain_text("the frame you picked")
    again.click()
    expect(says).to_contain_text("the biggest moment's last kill")
    expect(again).to_be_hidden()
    assert kept() is None and float(at.input_value()) == start
    wait_until(lambda: api(review, "api/upload")["thumbnail_text"]["size"] == 200, 5, "the size to stay")


def with_video(review):
    """A preview as the built video, so the Video tab shows."""
    import shutil
    cut = accept_all(review)
    shutil.copy(review.root / "work" / "previews" / f"{cut[0]['moment_id']}.mp4", review.short / "demo.mp4")


def test_thumbnail_fonts_of_this_pc(page: Page, review):
    import sys
    family = "Arial" if sys.platform == "win32" else "DejaVu Sans"
    with_video(review)
    page.context.grant_permissions(["local-fonts"])
    # Not allowed yet when the page loads (granted, it lists them right away: below).
    page.add_init_script("""if (!sessionStorage.asked) {
        const q = navigator.permissions.query.bind(navigator.permissions);
        navigator.permissions.query = d => d.name === 'local-fonts' ? Promise.resolve({state: 'prompt'}) : q(d); }""")
    page.goto(review.url + "#video")
    font, note = page.locator("#thopts").get_by_label("Font"), page.locator("#th-note")
    expect(font).to_have_value("Roboto")
    expect(font.locator("optgroup")).to_have_count(1)
    font.select_option(label="More fonts from this PC…")
    expect(font.locator("optgroup")).to_have_count(2, timeout=30000)      # the browser's own time: seconds on a busy Windows PC
    expect(font).to_have_value("Roboto")                     # nothing picked yet
    # A long font name doesn't push the menu out of the panel.
    font.evaluate("s => s.add(new Option('A font with a very long name '.repeat(5)))")
    assert font.evaluate("s => s.getBoundingClientRect().right <= document.getElementById('thopts').getBoundingClientRect().right")
    expect(font.locator("option", has_text="More fonts")).to_have_count(0)
    look = lambda: "document.getElementById('upthumb').toDataURL()"  # noqa: E731
    before = page.evaluate(look())
    font.select_option(family)
    page.wait_for_function(f"b => {look()} !== b", arg=before)
    expect(note).to_be_hidden()
    f = review.short / "thumbnail.json"
    kept = wait_until(lambda: f.exists() and json.loads(f.read_text(encoding="utf-8")), 5, "the font")
    assert kept["font"] == family and "Bold" in kept["face"] and "Italic" not in kept["face"]

    # Allowed before: the list and the font are there after a reload.
    page.evaluate("sessionStorage.asked = 1")
    page.reload()
    expect(font).to_have_value(family)
    expect(font.locator("optgroup")).to_have_count(2, timeout=30000)
    expect(note).to_be_hidden()

    # A font this PC doesn't have: says so, and stays the short's.
    api(review, "api/thumbnail-text", {"font": "Nope Sans", "face": "NopeSans-Bold"})
    page.reload()
    expect(note).to_have_text("Nope Sans isn't on this PC: shown in Roboto.")
    expect(font).to_have_value("Nope Sans")


def test_a_browser_that_takes_long_to_list_the_fonts(page: Page, review):
    """Seconds, on a busy PC: the page says so, and doesn't wait for it with the thumbnail."""
    with_video(review)
    page.add_init_script("""
        window.queryLocalFonts = () => new Promise(go => window.listed = () => go([{family: 'My Own', postscriptName: 'MyOwn-Bold', style: 'Bold'}]));
        navigator.permissions.query = d => Promise.resolve({state: sessionStorage.asked ? 'granted' : 'prompt'});""")
    page.goto(review.url + "#video")
    font, note = page.locator("#thopts").get_by_label("Font"), page.locator("#th-note")
    expect(font).to_have_value("Roboto")
    font.select_option(label="More fonts from this PC…")
    expect(note).to_have_text("Listing this PC's fonts…")
    page.evaluate("listed()")
    expect(font.locator("optgroup")).to_have_count(2)
    expect(note).to_be_hidden()

    page.evaluate("sessionStorage.asked = 1")
    page.reload()
    page.wait_for_function("!!window.listed && !!thumbImg")      # the frame is there, the list isn't
    expect(font).to_have_value("Roboto")
    expect(font.locator("optgroup")).to_have_count(1)
    page.evaluate("listed()")
    expect(font.locator("optgroup")).to_have_count(2)
    expect(font).to_have_value("Roboto")


def test_thumbnail_fonts_refused_or_not_supported(page: Page, review):
    with_video(review)
    page.add_init_script("""window.queryLocalFonts = () => Promise.reject(new DOMException('no', 'NotAllowedError'));
        navigator.permissions.query = () => Promise.resolve({state: window.fontState || 'prompt'});""")
    page.goto(review.url + "#video")
    font, note = page.locator("#thopts").get_by_label("Font"), page.locator("#th-note")
    font.select_option(label="More fonts from this PC…")
    expect(note).to_contain_text("hasn't allowed")
    expect(font).to_have_value("Roboto")
    page.evaluate("drawThumb()")                                          # the frame came in only now
    expect(note).to_contain_text("hasn't allowed")
    page.evaluate("window.fontState = 'denied'")
    note.get_by_role("button", name="Ask again").click()
    expect(note).to_contain_text("site settings")
    page.add_init_script("delete window.queryLocalFonts; window.queryLocalFonts = undefined")   # Firefox
    page.reload()
    expect(font).to_have_value("Roboto")
    expect(font.locator("option")).to_have_count(7)


def test_skipped_moments_can_be_restored(page: Page, review):
    page.goto(review.url)
    page.locator(".card").first.get_by_role("button", name="Skip").click()
    expect(page.locator("#nc")).to_have_text("(2)")
    restore = page.get_by_role("button", name="Restore 1 skipped")
    expect(restore).to_be_visible()
    restore.click()
    answer(page, yes=False)                                               # asks first
    expect(page.locator("#nc")).to_have_text("(2)")
    restore.click()
    answer(page)
    expect(page.locator("#nc")).to_have_text("(3)")
    expect(restore).to_have_count(0)
    assert (review.short / "skipped.txt").read_text().split() == []


def test_undo_the_last_accept_or_skip(page: Page, review):
    page.goto(review.url)
    toast = page.locator("#toast")
    page.locator(".card").first.get_by_role("button", name="Skip").click()
    expect(toast).to_be_visible()
    expect(toast).to_contain_text("Skipped triple")
    toast.get_by_role("button", name="Undo").click()
    expect(page.locator("#nc")).to_have_text("(3)")
    expect(page.locator(".card .badge").first).to_have_text("triple")
    assert (review.short / "skipped.txt").read_text().split() == []

    page.locator(".card").first.get_by_role("button", name="Accept", exact=True).click()
    expect(toast).to_contain_text("Accepted triple")
    expect(page.locator("#nl")).to_have_text("(1)")
    page.keyboard.press("u")
    expect(page.locator("#nl")).to_have_text("(0)")
    expect(page.locator("#nc")).to_have_text("(3)")
    assert cutlist(review) == []

    triple = page.locator(".card").first                                  # a whole streak as one cut
    triple.get_by_role("button", name="More ways to accept the streak").click()
    triple.locator(".menu").get_by_role("button", name="As one cut").click()
    expect(page.locator("#nl")).to_have_text("(1)", timeout=30000)   # makes the preview first
    expect(toast).to_contain_text("Accepted 4-kill streak")
    page.keyboard.press("Control+z")
    expect(page.locator("#nl")).to_have_text("(0)")
    expect(page.locator("#nc")).to_have_text("(3)")
    assert cutlist(review) == []
    page.keyboard.press("u")                                              # nothing more to undo
    expect(page.locator("#nc")).to_have_text("(3)")


def test_undo_a_removed_cut_brings_back_its_trims(page: Page, review):
    accept_all(review)
    items = [{k: c[k] for k in ("moment_id", "in", "out", "transition", "audio")} for c in api(review, "api/state")["cutlist"]]
    items[1].update({"in": items[1]["in"] + 1, "transition": "fade:0.80", "audio": "Mic"})
    items.append({"moment_id": "gone_000100", "in": 1, "out": 3, "transition": "", "audio": ""})
    api(review, "api/cutlist", {"items": items})
    before = cutlist(review)
    open_cut(page, review, 1)
    toast, cuts = page.locator("#toast"), page.locator(".item")
    cuts.nth(1).get_by_role("button", name="Remove").click()
    expect(toast).to_contain_text("Removed single · SCW-10 from the cut list")
    expect(page.locator("#nc")).to_have_text("(1)")                       # a candidate again
    assert [r["moment_id"] for r in cutlist(review)] == [before[i]["moment_id"] for i in (0, 2, 3)]
    toast.get_by_role("button", name="Undo").click()
    expect(cuts).to_have_count(4)
    expect(page.locator("#nc")).to_have_text("(0)")
    assert cutlist(review) == before                                      # its place, trims, transition, audio
    expect(cuts.nth(1)).to_have_class(re.compile(r"\bsel\b"))
    expect(page.locator("#tin")).to_have_text("0:38.0")

    cuts.nth(3).get_by_role("button", name="Remove").click()              # a missing moment, with the key
    expect(toast).to_contain_text("Removed a missing moment")
    page.keyboard.press("u")
    expect(cuts).to_have_count(4)
    wait_until(lambda: cutlist(review) == before, what="the missing moment again")

    cuts.nth(0).get_by_role("button", name="Remove").click()              # another change ends the undo
    expect(toast).to_be_visible()
    cuts.nth(0).get_by_title("Move down").click()
    expect(toast).to_be_hidden()
    page.keyboard.press("u")
    expect(cuts).to_have_count(3)


def test_review_candidates_with_the_keyboard(page: Page, review):
    page.goto(review.url)
    cards, focused = page.locator(".card"), page.locator(".card.kf")
    expect(cards).to_have_count(3)
    page.keyboard.press("a")                                              # no card focused yet: nothing
    expect(page.locator("#nl")).to_have_text("(0)")

    page.keyboard.press("ArrowRight")
    expect(focused).to_have_count(1)
    expect(focused.locator(".badge")).to_have_text("triple")
    page.set_viewport_size({"width": 700, "height": 720})                # two cards a row
    page.keyboard.press("ArrowDown")
    expect(focused.locator(".badge")).to_have_text("quad")
    page.keyboard.press("ArrowUp")
    expect(focused.locator(".badge")).to_have_text("triple")
    page.keyboard.press("j")
    expect(focused.locator(".badge")).to_have_text("single")
    single = focused.get_attribute("id")[2:]
    page.keyboard.press("a")
    expect(page.locator("#nl")).to_have_text("(1)")
    assert [r["moment_id"] for r in cutlist(review)] == [single]
    expect(focused.locator(".badge")).to_have_text("quad")              # the next card, same place

    page.keyboard.press("ArrowLeft")
    expect(focused.locator(".badge")).to_have_text("triple")
    page.keyboard.press("Enter")                                          # its preview, in the modal
    expect(page.locator("#modal")).to_have_class("modal on")
    page.wait_for_function("() => document.getElementById('mvideo').currentTime > 0.2", timeout=15000)
    page.keyboard.press("Escape")
    expect(page.locator("#modal")).not_to_have_class("modal on")

    page.focus("#sort")                                                   # not while choosing in a menu
    page.keyboard.press("s")
    expect(page.locator("#nc")).to_have_text("(2)")
    page.locator("#sort").blur()
    page.keyboard.press("s")
    expect(page.locator("#nc")).to_have_text("(1)")
    expect(focused.locator(".badge")).to_have_text("quad")
    expect(page.locator("#view-c .toolbar .kbd").first).to_be_visible()  # the keys are shown


def test_filter_candidates_by_size_and_weapon(page: Page, review):
    page.goto(review.url)
    badges, chips, shown = page.locator(".card .badge"), page.locator("#sizes button"), page.locator("#shown")
    expect(chips).to_have_text(["Single 1", "Triple 1", "Quad 1"])        # the sizes there are, with counts
    expect(shown).to_be_hidden()
    chips.filter(has_text="Quad").click()
    expect(badges).to_have_text(["quad"])
    expect(shown).to_have_text("Showing 1 of 3")
    chips.filter(has_text="Triple").click()                               # several sizes at once
    expect(badges).to_have_text(["triple", "quad"])
    expect(chips.filter(has_text="Triple")).to_have_attribute("aria-pressed", "true")
    assert page.locator("#wlist option").evaluate_all("os => os.map(o => o.value)") == ["M4A1", "B36A4", "M67"]
    page.fill("#wf", "m67")                                               # any weapon of the moment
    expect(badges).to_have_text(["triple"])
    expect(shown).to_have_text("Showing 1 of 3")
    page.reload()                                                         # kept in this browser
    expect(page.locator("#wf")).to_have_value("m67")
    expect(badges).to_have_text(["triple"])

    page.fill("#wf", "M4A1")                                              # the triple and the quad
    page.keyboard.press("Enter")                                          # leaves the field
    expect(badges).to_have_text(["triple", "quad"])
    focused = page.locator(".card.kf")
    page.keyboard.press("ArrowRight")
    expect(focused.locator(".badge")).to_have_text("triple")
    page.keyboard.press("j")
    page.keyboard.press("j")                                              # only the shown cards
    expect(focused.locator(".badge")).to_have_text("quad")
    quad = focused.get_attribute("id")[2:]
    page.keyboard.press("a")
    expect(page.locator("#nl")).to_have_text("(1)")
    assert [r["moment_id"] for r in cutlist(review)] == [quad]
    expect(shown).to_have_text("Showing 1 of 2")
    expect(focused.locator(".badge")).to_have_text("triple")

    page.locator("#view-c .toolbar").get_by_role("button", name="Clear").click()
    expect(badges).to_have_text(["triple", "single"])
    expect(shown).to_be_hidden()
    page.reload()
    expect(badges).to_have_text(["triple", "single"])


def test_the_header_fits_in_half_a_screen(page: Page, review):
    """Two lines, with Build again, the filter text and Restore skipped all in view."""
    accept_all(review)
    items = api(review, "api/state")["cutlist"]
    api(review, "api/cutlist", {"items": [items[0], items[2]]})
    api(review, "api/skip", {"id": items[1]["moment_id"]})
    f = review.short / "recipe.yaml"
    f.write_text("kills_min: 1\nstreak_min: 2\nweapons: [M4A1, B36A4, SCW-10]\nstyle: vertical-1080p\n", encoding="utf-8")
    page.set_viewport_size({"width": 900, "height": 500})
    open_cut(page, review, 0)
    # As once it's built: the word for it and Build again make the header its widest.
    page.evaluate("applyBuild({job: null, video: null, built: {built: '2026-12-23T02:25:00', file: 'demo.mp4', size: 1, stale: false}, draft: S.draft, exports: S.exports})")
    page.evaluate("$('tab-v').hidden = false")
    box = lambda s: page.locator(s).bounding_box()  # noqa: E731
    restore = page.locator("#filter").get_by_role("button", name="Restore 1 skipped")
    expect(page.locator("#filter")).to_contain_text("streaks of 2+ · M4A1, B36A4, SCW-10")
    expect(page.locator("#bstat")).to_have_text("Built")
    for b in (box("#buildbtn"), box("#expbtn"), box("#filter"), box("#bstyle"), restore.bounding_box()):
        assert b["x"] >= 0 and b["x"] + b["width"] <= 900 and b["y"] + b["height"] <= box("header")["height"], b
    assert box("#tab-c")["y"] == box("#tab-l")["y"] == box("#tab-v")["y"]          # side by side
    assert box("header")["height"] < 110                                         # two lines
    page.locator("#side-s").click()                                              # what sticks stays right under it
    page.evaluate("scrollTo(0, 600)")
    page.wait_for_function("() => scrollY > 400")
    assert abs(box(".shead")["y"] - box("header")["height"]) < 1.5

    page.set_viewport_size({"width": 1600, "height": 700})                       # not quite room for one line: two, and the text not squeezed
    page.wait_for_function("() => document.querySelector('header').offsetHeight < 110 && $('picktext').offsetHeight < 40")
    page.set_viewport_size({"width": 1720, "height": 700})                       # room enough: one line
    page.wait_for_function("() => document.querySelector('header').offsetHeight < 70")
    page.evaluate("status('Undone: Removed triple · M4A1; M67 from the cut list')")
    assert box("header")["height"] < 70                                          # a passing text doesn't change that
    restore.click(trial=True)


def test_moments_used_in_another_short_are_marked_and_can_be_hidden(page: Page, review):
    quad = next(m for m in api(review, "api/state")["candidates"] if m["label"] == "quad")
    other = review.root / "shorts" / "friday night"
    other.mkdir()
    (other / "recipe.yaml").write_text("kills_min: 1\n", encoding="utf-8")
    (other / "cutlist.csv").write_text("order,moment_id,in,out,transition,audio\n"
                                       f"1,{quad['id']},17.00,28.00,,\n", encoding="utf-8")
    page.goto(review.url)
    cards, chip, shown = page.locator(".card"), page.locator("#hideused"), page.locator("#shown")
    expect(cards).to_have_count(3)
    expect(page.locator(".card .usedin")).to_have_count(1)
    line = cards.last.locator(".usedin")
    expect(line).to_contain_text("used in friday night")
    expect(line.get_by_role("link")).to_have_attribute("href", "/short/friday%20night/")
    cards.last.locator(".media").click()                                  # the player says it too
    expect(page.locator("#msub")).to_contain_text("used in friday night")
    page.keyboard.press("Escape")

    (other / "posted.json").write_text('{"date": "2026-12-20", "link": ""}', encoding="utf-8")
    page.reload()                                                         # marked as posted on the home page
    expect(line).to_contain_text("posted in friday night")
    expect(line).to_have_attribute("title", "Already in the cut list of friday night (posted 2026-12-20)")

    expect(chip).to_have_text("Hide used 1")
    chip.click()
    expect(page.locator(".card .badge")).to_have_text(["triple", "single"])
    expect(page.locator("#sizes button")).to_have_text(["Single 1", "Triple 1"])   # counted without them
    expect(shown).to_have_text("Showing 2 of 3")
    page.reload()                                                         # kept in this browser
    expect(cards).to_have_count(2)
    expect(chip).to_have_attribute("aria-pressed", "true")
    page.locator("#fclear").click()
    expect(cards).to_have_count(3)
    expect(shown).to_be_hidden()

    (other / "cutlist.csv").unlink()                                      # nothing used: no button
    page.reload()
    expect(cards).to_have_count(3)
    expect(chip).to_be_hidden()


def test_triage_candidates_in_the_preview_player(page: Page, review):
    page.goto(review.url)
    modal, pos, info = page.locator("#modal"), page.locator("#mpos"), page.locator("#minfo")
    plays = "id => { const v = document.getElementById('mvideo'); return v.src.includes(id) && v.currentTime > 0.2; }"
    expect(page.locator(".card")).to_have_count(3)                        # all() doesn't wait for them
    ids = [c.get_attribute("id")[2:] for c in page.locator(".card").all()]   # triple, single, quad
    page.locator(".card .media").first.click()
    expect(modal).to_have_class("modal on")
    expect(pos).to_have_text("1 / 3")
    for text in ("triple", "M4A1; M67", "Replay 2026-12-15 21-46-58.mp4", "3 kills · streak of 4"):
        expect(info).to_contain_text(text)
    expect(page.locator("#pstreak")).to_be_visible()                      # the triple's life is a streak
    expect(modal.locator(".kbd")).to_have_text(["←", "A", "S", "F", "→ / N", "Esc"])
    page.wait_for_function(plays, arg=ids[0], timeout=15000)

    page.keyboard.press("ArrowRight")
    expect(pos).to_have_text("2 / 3")
    expect(info).to_contain_text("single")
    page.wait_for_function(plays, arg=ids[1], timeout=15000)
    page.keyboard.press("ArrowLeft")
    expect(pos).to_have_text("1 / 3")

    page.locator("#pacc").click()                                         # accept, and on to the next
    expect(page.locator("#nl")).to_have_text("(1)")
    expect(modal).to_have_class("modal on")
    expect(pos).to_have_text("1 / 2")
    expect(info).to_contain_text("single")
    page.wait_for_function(plays, arg=ids[1], timeout=15000)
    toast = page.locator("#toast")
    expect(toast).to_contain_text("Accepted triple")                      # above the player
    assert page.evaluate("""() => { const r = document.getElementById('toast').getBoundingClientRect();
        return document.getElementById('toast').contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); }""")
    page.keyboard.press("u")                                              # back to the triple
    expect(page.locator("#nl")).to_have_text("(0)")
    expect(pos).to_have_text("1 / 3")
    expect(info).to_contain_text("triple")

    page.keyboard.press("s")
    expect(pos).to_have_text("1 / 2")
    assert (review.short / "skipped.txt").read_text().split() == [ids[0]]
    page.keyboard.press("n")
    expect(pos).to_have_text("2 / 2")
    expect(info).to_contain_text("quad")
    expect(page.locator("#pstreak")).to_be_hidden()                       # a life by itself
    page.keyboard.press("n")                                              # the last one: stays
    expect(pos).to_have_text("2 / 2")
    page.keyboard.press("a")
    expect(pos).to_have_text("1 / 1")
    assert [r["moment_id"] for r in cutlist(review)] == [ids[2]]
    page.keyboard.press("Escape")
    expect(modal).not_to_have_class("modal on")
    expect(page.locator(".card.kf .badge")).to_have_text("single")       # the ring is where the player was


def test_preview_player_follows_the_filter_and_accepts_streaks(page: Page, review):
    page.goto(review.url)
    page.locator("#sizes button").filter(has_text="Single").click()
    page.locator("#sizes button").filter(has_text="Triple").click()
    page.locator(".card .media").first.click()
    expect(page.locator("#mpos")).to_have_text("1 / 2")                   # the shown cards only
    page.locator("#pstreak").click()                                      # the triple and the single
    expect(page.locator("#nl")).to_have_text("(2)")
    expect(page.locator("#modal")).not_to_have_class("modal on")          # nothing shown is left
    expect(page.locator("#toast")).to_contain_text("Accepted 4-kill streak")


def set_confidence(review, kills: int, conf: float):
    """Gives the moment with `kills` kills (and its kills in kills.csv) weapon confidence
    `conf`, as stage 3 and stage 4 would have written it."""
    with open(review.root / "moments.csv", newline="", encoding="utf-8") as f:
        moments = list(csv.DictReader(f))
    m = next(m for m in moments if int(m["kills"]) == kills)
    m["min_confidence"] = f"{conf:.2f}"
    times = {f"{float(t):.2f}" for t in m["kill_times"].split(";")}
    with open(review.root / "kills.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        if r["clip"] == m["clip"] and f"{float(r['timestamp']):.2f}" in times:
            r["confidence"] = f"{conf:.2f}"
    for path, data in ((review.root / "moments.csv", moments), (review.root / "kills.csv", rows)):
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(data[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(data)
    return m


def test_confident_candidates_do_not_show_their_confidence(page: Page, review):
    page.goto(review.url)                                                 # every synthetic kill: 0.90
    cards = page.locator(".card")
    expect(cards).to_have_count(3)
    for card in cards.all():
        expect(card.locator(".meta")).not_to_contain_text("confidence")
        expect(card.locator(".meta")).not_to_contain_text("uncertain")
    expect(cards.first.locator(".w")).to_have_attribute("title", re.compile("confidence 0.90"))   # still there, on hover
    cards.first.locator(".media").click()
    expect(page.locator("#mpos")).to_have_text("1 / 3")
    expect(page.locator("#minfo")).not_to_contain_text("confidence")
    expect(page.locator("#minfo")).not_to_contain_text("uncertain")


def test_low_confidence_candidate_warns_and_links_to_its_kills(page: Page, review):
    quad = set_confidence(review, 4, 0.62)
    page.goto(review.url)
    card = page.locator(f"#c-{quad['id']}")
    warn = card.locator("a.lowconf")
    expect(warn).to_have_text("weapon uncertain (0.62)")
    expect(warn).to_have_attribute("href", f"/kills/?clip={quad['clip']}")
    expect(warn).to_have_css("color", "rgb(240, 180, 64)")               # var(--warn)
    for other in page.locator(".card").all()[:2]:                         # the confident ones: nothing
        expect(other.locator(".meta")).not_to_contain_text("uncertain")
    # One line per card either way: the cards line up.
    heights = page.evaluate("() => [...document.querySelectorAll('.card .meta')].map(e => e.offsetHeight)")
    assert len(set(heights)) == 1, heights

    card.locator(".media").click()
    expect(page.locator("#minfo")).to_contain_text("quad")
    pwarn = page.locator("#minfo a.lowconf")
    expect(pwarn).to_have_text("weapon uncertain (0.62)")
    expect(pwarn).to_have_attribute("href", f"/kills/?clip={quad['clip']}")
    page.keyboard.press("ArrowLeft")                                      # a confident one: gone again
    expect(page.locator("#minfo")).not_to_contain_text("uncertain")
    page.keyboard.press("Escape")

    # The kill page the link opens lists that clip's kills.
    kills = json.load(urllib.request.urlopen(review.url.split("/short/")[0] + f"/kills/api/kills?clip={quad['clip']}"))
    assert len(kills["kills"]) == 4 and {k["confidence"] for k in kills["kills"]} == {0.62}

    # The threshold is the config's low_confidence.
    with open(review.root / "config.yaml", "a", encoding="utf-8") as f:
        f.write("low_confidence: 0.5\n")
    page.reload()
    expect(page.locator(".card")).to_have_count(3)
    expect(page.locator(".card a.lowconf")).to_have_count(0)


def test_double_clicking_accept_adds_the_moment_once(page: Page, review):
    page.goto(review.url)
    first = page.locator(".card").first.get_attribute("id")[2:]
    page.evaluate("id => { accept(id); accept(id); }", first)             # as a double-click does
    expect(page.locator("#nl")).to_have_text("(1)")
    page.wait_for_timeout(300)
    assert [r["moment_id"] for r in cutlist(review)] == [first]
    api(review, "api/accept", {"id": first})                              # or another tab, still showing it
    assert [r["moment_id"] for r in cutlist(review)] == [first]


def test_a_double_click_does_not_count_for_the_cut_or_moment_that_takes_its_place(page: Page, review):
    first, second = [m["id"] for m in api(review, "api/state")["candidates"]][:2]
    page.goto(review.url)
    double_click(page.locator(".card .accept").first, lambda: expect(page.locator("#nl")).to_have_text("(1)"))
    page.wait_for_timeout(300)
    assert [r["moment_id"] for r in cutlist(review)] == [first]
    double_click(page.locator(".card .skip").first, lambda: expect(page.locator("#toastt")).to_contain_text("Skipped"))
    page.wait_for_timeout(300)
    assert api(review, "api/state")["skipped"] == 1

    api(review, "api/unskip", {"id": second})
    items = accept_all(review)
    page.goto(review.url + "#cut/0")
    page.reload()
    expect(page.locator(".item")).to_have_count(3)
    double_click(page.get_by_role("button", name="Remove", exact=True).first, lambda: expect(page.locator("#toastt")).to_contain_text("Removed"))
    page.wait_for_timeout(300)
    assert [r["moment_id"] for r in cutlist(review)] == [c["moment_id"] for c in items[1:]]
    page.keyboard.press("u")
    expect(page.locator(".item")).to_have_count(3)
    double_click(page.locator("[title='Move up']").nth(2), lambda: expect(page.locator("[title='Move up']").nth(2)).to_be_visible())
    moved = [items[i]["moment_id"] for i in (0, 2, 1)]
    wait_until(lambda: [r["moment_id"] for r in cutlist(review)] == moved, what="the move")
    page.wait_for_timeout(300)
    assert [r["moment_id"] for r in cutlist(review)] == moved


def test_a_click_while_the_page_gets_its_data_counts(page: Page, review):
    """Right after an undo: the list was made again between the press and the release, and the click was lost."""
    ids = [c["moment_id"] for c in accept_all(review)]
    open_cut(page, review, 1)
    page.locator(".item").nth(1).get_by_role("button", name="Remove").click()
    expect(page.locator("#toastt")).to_contain_text("Removed")
    held, hold = [], True
    page.route("**/api/state*", lambda r: held.append((r, r.fetch())) if hold else r.continue_())
    page.locator("#toast button").click()
    wait_until(lambda: page.evaluate("1") and held, what="the page asking for its data")
    page.locator("[title='Move up']").nth(2).hover()
    page.mouse.down()
    hold = False
    held[0][0].fulfill(response=held[0][1])
    page.wait_for_timeout(300)
    page.mouse.up()
    wait_until(lambda: [r["moment_id"] for r in cutlist(review)] == [ids[0], ids[2], ids[1]], what="the move")
    expect(page.locator("#status")).to_contain_text("Undone")              # and the page goes on with its data


def test_j_and_k_go_through_the_cut_list(page: Page, review):
    cuts = accept_all(review)
    items = [{"moment_id": c["moment_id"], "in": c["in"], "out": c["out"], "transition": "", "audio": ""} for c in cuts]
    items.insert(1, {"moment_id": "gone_000100", "in": 1, "out": 3, "transition": "", "audio": ""})   # a missing moment
    api(review, "api/cutlist", {"items": items})
    page.set_viewport_size({"width": 1280, "height": 420})                 # the list is longer than the window
    page.goto(review.url + "#cut")
    rows, picked = page.locator(".item"), re.compile(r"\bsel\b")
    expect(rows).to_have_count(4)
    expect(page.locator(".item.sel")).to_have_count(0)
    for key, i in (("k", 0), ("k", 0), ("j", 2), ("J", 3), ("j", 3), ("k", 2), ("K", 0), ("j", 2), ("j", 3)):
        page.keyboard.press(key)                                           # none picked: the first; past the missing one
        expect(rows.nth(i)).to_have_class(picked)
        expect(page.locator(".item.sel")).to_have_count(1)
        expect(rows.nth(i)).to_be_in_viewport()
        assert page.evaluate("edCut === S.cutlist[sel] && !!vid")          # the editor has it too

    page.locator("#playall").click()                                       # as a click on a cut: it ends Play all
    expect(rows.nth(0)).to_have_class(re.compile(r"\bplaying\b"))
    page.keyboard.press("j")
    expect(rows.nth(2)).to_have_class(picked)
    expect(page.locator(".item.playing")).to_have_count(0)

    text = rows.nth(2).locator(".ctext")                                   # typed in a field they are letters
    text.click()
    page.keyboard.type("jk")
    expect(text).to_have_value("jk")
    expect(rows.nth(2)).to_have_class(picked)


def test_browser_shortcuts_do_not_change_the_cut(page: Page, review):
    first = accept_all(review)[0]
    open_cut(page, review, 0)
    page.evaluate("vid.currentTime += 2")
    for keys in ("Control+i", "Control+Shift+I", "Control+o", "Alt+i", "Meta+o"):
        page.keyboard.press(keys)
    expect(page.locator("#tin")).to_have_text("0:07.0")
    page.keyboard.press("Control+p")                                      # print, not Play cut
    page.wait_for_timeout(200)
    assert page.evaluate("vid.paused")
    assert float(cutlist(review)[0]["in"]) == first["in"]


def test_the_arrow_keys_step_one_frame_with_the_video_focused(page: Page, review):
    accept_all(review)
    open_cut(page, review, 0)
    page.focus("#ev")
    for key, was in (("ArrowRight", 9.0), ("ArrowLeft", 9.0)):
        page.evaluate("t => new Promise(r => { vid.onseeked = () => { vid.onseeked = null; r(); }; vid.currentTime = t; })", was)
        page.keyboard.press(key)
        page.wait_for_timeout(300)                                        # the video's own keys seek too
        assert abs(page.evaluate("vid.currentTime") - was) == pytest.approx(1 / 30, abs=0.01)
    page.keyboard.press("Space")                                          # and Space plays, once
    page.wait_for_function("!vid.paused")


def test_the_arrow_keys_step_a_frame_of_a_60_fps_recording(page: Page, review):
    clips = json.loads((review.root / "clips.json").read_text(encoding="utf-8"))
    for c in clips.values():
        c["fps"] = 59.94
    (review.root / "clips.json").write_text(json.dumps(clips), encoding="utf-8")
    accept_all(review)
    open_cut(page, review, 0)
    page.evaluate("vid.currentTime = 9")
    for _ in range(6):
        page.keyboard.press("ArrowRight")
    assert page.evaluate("vid.currentTime") - 9 == pytest.approx(6 / 59.94, abs=0.017)
    for _ in range(6):
        page.keyboard.press("ArrowLeft")
    assert page.evaluate("vid.currentTime") == pytest.approx(9, abs=0.017)
    page.keyboard.press("Shift+ArrowRight")
    assert page.evaluate("vid.currentTime") == pytest.approx(10, abs=0.017)


def test_space_presses_a_button_reached_with_tab_else_plays_the_cut(page: Page, review):
    accept_all(review)
    open_cut(page, review, 0)
    page.locator(".controls").get_by_role("button", name="+0.5").first.click()       # it keeps the focus
    expect(page.locator("#tin")).to_have_text("0:07.5")
    page.keyboard.press("Space")
    page.wait_for_function("!vid.paused")
    expect(page.locator("#tin")).to_have_text("0:07.5")                    # not pressed again
    page.keyboard.press("Space")
    page.wait_for_function("vid.paused")

    page.locator(".item").nth(0).locator("select").focus()
    remove = page.locator(".item").nth(0).get_by_role("button", name="Remove")
    page.keyboard.press("Tab")                                             # (its length is off: a plain cut)
    expect(remove).to_be_focused()
    page.keyboard.press("Space")
    expect(page.locator("#toastt")).to_contain_text("Removed triple")
    assert len(cutlist(review)) == 2


def test_the_live_preview_counts_the_kills_the_cut_shows(page: Page, review):
    accept_all(review)                                                    # kills at 10, 12.5 and 15
    api(review, "api/cutlist", {"items": [{**c, "moment_id": c["moment_id"], "in": 11 if i == 0 else c["in"]}
                                          for i, c in enumerate(api(review, "api/state")["cutlist"])]})
    api(review, "api/style_changes", {"changes": {"overlays": {"kill_counter": {"enabled": True}}}})
    open_cut(page, review, 0)
    shown = """t => { const out = [], cv = document.createElement('canvas');
        document.body.append(cv); cv.style.width = '300px'; cv.style.height = '500px';
        const g = CanvasRenderingContext2D.prototype, f = g.fillText;
        g.fillText = function (s, ...a) { out.push(s); return f.call(this, s, ...a); };
        const c = S.cutlist[0]; drawStyled(cv, vid, own.data, {...c, offset: 0}, t);
        g.fillText = f; cv.remove(); return out; }"""
    page.wait_for_function("vid.readyState >= 2")
    assert page.evaluate(shown, 11.5) == []
    assert page.evaluate(shown, 13) == ["x1"]
    assert page.evaluate(shown, 15.5) == ["x2"]


def test_a_change_that_cant_reach_the_tool_says_so_and_is_saved_when_its_back(page: Page, review):
    first = accept_all(review)[0]
    open_cut(page, review, 0)
    expect(page.locator("#offline")).to_be_hidden()
    page.route("**/api/**", lambda r: r.abort())                          # its window was closed
    page.locator(".controls .grp").nth(0).get_by_role("button", name="+0.5").click()
    expect(page.locator("#offline")).to_be_visible()
    expect(page.locator("#offline")).to_contain_text("aren't saved")
    page.wait_for_timeout(1700)                                           # it stays, unlike "Saved"
    expect(page.locator("#offline")).to_be_visible()
    assert float(cutlist(review)[0]["in"]) == first["in"]
    page.unroute("**/api/**")                                             # started again
    expect(page.locator("#offline")).to_be_hidden(timeout=8000)
    wait_until(lambda: float(cutlist(review)[0]["in"]) == first["in"] + 0.5, what="the trim made meanwhile")


def test_the_look_and_the_texts_changed_meanwhile_are_saved_when_the_tool_is_back(page: Page, review):
    """Only the cut list was. The bar went away again, so the rest looked saved too, and was gone the next time."""
    with_video(review)
    page.goto(review.url + "#video")
    expect(page.locator("#up-title")).to_have_value(re.compile("8 kills"))
    expect(page.locator("#th-text")).to_have_value("demo")
    away = [True]
    page.route("**/api/**", lambda r: r.abort() if away else r.continue_())
    page.fill("#up-title", "Typed meanwhile")
    expect(page.locator("#offline")).to_be_visible()                      # a title says it too, not only a cut
    page.fill("#th-text", "NICE")
    page.evaluate("show('l'); openStyle()")
    page.check("#s-kc")
    expect(page.locator("#sterr")).to_contain_text("Could not save")
    page.wait_for_function("editThumb.unsent && Object.keys(upEdits).length")
    away.clear()
    expect(page.locator("#offline")).to_be_hidden()
    saved = lambda: api(review, "api/upload")  # noqa: E731
    wait_until(lambda: saved()["title"] == "Typed meanwhile", what="the title")
    wait_until(lambda: saved()["thumbnail_text"]["text"] == "NICE", what="the thumbnail's text")
    wait_until(lambda: api(review, "api/state")["own_style"]["data"]["overlays"]["kill_counter"]["enabled"], what="the style")
    expect(page.locator("#sterr")).to_be_hidden()


def test_a_moment_that_is_gone_is_not_called_accepted(page: Page, review):
    """Its kills were renamed or read again while the page was open. It said "Accepted" and offered to undo it."""
    page.goto(review.url)
    expect(page.locator(".card")).to_have_count(3)
    with open(review.root / "moments.csv", newline="", encoding="utf-8") as f:
        head, *rows = csv.reader(f)
    gone = page.evaluate("S.candidates[0].id")
    with open(review.root / "moments.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([head, *[r for r in rows if r[head.index("id")] != gone]])
    page.locator(".card").first.get_by_role("button", name="Accept", exact=True).click()
    expect(page.locator("#said")).to_have_text("Not saved: that moment isn't there any more: its kills were changed meanwhile")
    expect(page.locator(".card")).to_have_count(2)
    assert page.evaluate("undo") is None
    assert cutlist(review) == []


def test_a_cut_that_could_not_be_removed_is_not_offered_back(page: Page, review):
    """The short was changed in another tab meanwhile: the page takes that over, and its Undo would have added the cut twice."""
    ids = [c["moment_id"] for c in accept_all(review)]
    page.goto(review.url + "#cut")
    expect(page.locator(".item")).to_have_count(3)
    other = page.context.new_page()
    other.goto(review.url)
    other.wait_for_function("() => S && S.cutlist.length === 3")
    other.evaluate("move(0, 1)")
    wait_until(lambda: [r["moment_id"] for r in cutlist(review)] == [ids[1], ids[0], ids[2]], what="the other tab's order")
    page.evaluate("removeCut(0)")
    expect(page.locator("#status")).to_contain_text("you changed this short in another tab meanwhile")
    expect(page.locator(".item")).to_have_count(3)
    assert page.evaluate("undo") is None
    assert [r["moment_id"] for r in cutlist(review)] == [ids[1], ids[0], ids[2]]


def test_the_same_short_in_two_tabs_loses_nothing(page: Page, review):
    """Each tab saved its whole cut list as it knew it: what was accepted in the other one was gone."""
    other = page.context.new_page()
    for tab in (page, other):
        tab.goto(review.url)
        expect(tab.locator(".card")).to_have_count(3)
    ids = page.evaluate("S.candidates.map(m => m.id)")
    held = lambda: [r["moment_id"] for r in cutlist(review)]  # noqa: E731
    page.evaluate("id => accept(id)", ids[0])
    wait_until(lambda: held() == ids[:1], what="the first tab's moment")
    other.evaluate("id => accept(id)", ids[1])
    wait_until(lambda: held() == ids[:2], what="the other tab's moment")
    start = page.evaluate("show('l'); select(0); S.cutlist[0].in")
    page.evaluate("nudge('in', 0.5)")
    expect(page.locator("#status")).to_have_text("Not saved: you changed this short in another tab meanwhile. This is how it is now.")
    expect(page.locator("#nl")).to_have_text("(2)")
    assert held() == ids[:2] and float(cutlist(review)[0]["in"]) == start
    page.evaluate("select(0); nudge('in', 0.5)")                          # now it knows, and can
    wait_until(lambda: float(cutlist(review)[0]["in"]) == start + 0.5, what="the trim")
    assert held() == ids[:2]
    other.evaluate("window.dispatchEvent(new Event('focus'))")            # back in the other tab: it shows it
    expect(other.locator("#status")).to_have_text("Up to date: you changed this short in another tab")
    assert other.evaluate("S.cutlist[0].in") == start + 0.5
    # A style change of a page that doesn't know the other's.
    other.evaluate("own.changes = {punch_in: {enabled: true}}; saveStyle()")
    expect(other.locator("#status")).to_have_text("Saved")
    page.evaluate("own.changes = {output: {crf: 30}}; saveStyle()")
    expect(page.locator("#status")).to_contain_text("in another tab meanwhile")
    assert yaml.safe_load((review.short / "style.yaml").read_text(encoding="utf-8")) == {"punch_in": {"enabled": True}}


def test_an_open_page_does_not_undo_going_back_to_a_backup(page: Page, review):
    home = review.url.split("short/")[0]
    first = api(review, "api/state")["candidates"][0]["id"]
    api(review, "api/accept", {"id": first})
    subprocess.run([sys.executable, "-c", "from bf6 import backup; backup.make('test')"], cwd=REPO, check=True,
                   env={**os.environ, "BF6_ROOT": str(review.root)}, capture_output=True)
    page.goto(review.url)
    expect(page.locator(".card")).to_have_count(2)
    page.evaluate("Promise.all(S.candidates.map(m => post('api/accept', {id: m.id}))).then(load)")
    expect(page.locator("#nl")).to_have_text("(3)")
    name = json.load(urllib.request.urlopen(home + "disk/api/usage"))["backups"][0]["name"]
    urllib.request.urlopen(urllib.request.Request(home + "disk/api/restore", data=json.dumps({"backup": name}).encode(),
                                                  headers={"Content-Type": "application/json"}))
    assert [r["moment_id"] for r in cutlist(review)] == [first]
    page.evaluate("show('l'); select(0); nudge('in', 0.5)")
    expect(page.locator("#status")).to_have_text("Not saved: you went back to a backup meanwhile. This is how it is now.")
    expect(page.locator("#nl")).to_have_text("(1)")
    assert [r["moment_id"] for r in cutlist(review)] == [first]


def test_holding_a_key_takes_one_candidate(page: Page, review):
    page.goto(review.url)
    expect(page.locator(".card")).to_have_count(3)
    page.keyboard.press("j")
    for _ in range(6):
        page.keyboard.down("s")
        page.wait_for_timeout(80)
    page.keyboard.up("s")
    page.wait_for_timeout(300)
    expect(page.locator("#nc")).to_have_text("(2)")


def test_a_time_just_under_a_minute_rounds_up_to_it(page: Page, review):
    for path in ("", "../../kills/"):
        page.goto(review.url + path)
        assert page.evaluate("[59.97, 59.94, 75.25, 0].map(fmt)") == ["1:00.0", "0:59.9", "1:15.3", "0:00.0"]


def test_dropping_something_else_on_the_cut_list_changes_nothing(page: Page, review):
    ids = [c["moment_id"] for c in accept_all(review)]
    page.goto(review.url + "#cut")
    expect(page.locator(".item")).to_have_count(3)
    for data in ("some text", ""):                                        # a link, a file from Explorer
        page.evaluate("""data => { const dt = new DataTransfer(); if (data) dt.setData('text/plain', data);
            document.querySelectorAll('.item')[2].dispatchEvent(new DragEvent('drop', {dataTransfer: dt, bubbles: true, cancelable: true})); }""", data)
    page.wait_for_timeout(300)
    assert [r["moment_id"] for r in cutlist(review)] == ids
    page.locator(".item .n").nth(0).drag_to(page.locator(".item").nth(2))  # a cut still moves
    wait_until(lambda: [r["moment_id"] for r in cutlist(review)] == [ids[1], ids[2], ids[0]], what="the new order")


def die(review, *times: float):
    """Deaths in clip A, seconds into it."""
    cid = api(review, "api/state")["candidates"][0]["clip"]
    (review.root / "deaths.csv").write_text("clip,timestamp,recorded_at,respawn,detect_conf\n"
                                            + "".join(f"{cid},{t:.2f},,,1.00\n" for t in times), encoding="utf-8")


def test_accepted_cuts_end_before_i_die(page: Page, review):
    die(review, 16.0, 40.1)                                               # after the triple (15.0) and right after the single (40.0)
    f = review.short / "recipe.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("end_before_death: false", "end_before_death: true"), encoding="utf-8")
    page.goto(review.url)
    for n in (1, 2, 3):
        page.locator(".card").first.get_by_role("button", name="Accept", exact=True).click()
        expect(page.locator("#nl")).to_have_text(f"({n})")
    assert [r["out"] for r in cutlist(review)] == ["15.80", "40.50", "28.00"]     # the quad: 2 s after its last kill

    page.locator("#tab-l").click()
    page.locator(".item").first.click(position=BLANK)
    page.locator("#editor").get_by_role("button", name="+0.5").last.click()
    expect(page.locator("#tout")).to_have_text("0:16.3")
    page.locator("#editor").get_by_role("button", name="Reset").click()
    expect(page.locator("#tout")).to_have_text("0:15.8")


def test_change_what_the_short_picks(page: Page, review):
    triple, single, _ = accept_all(review)
    api(review, "api/cutlist", {"items": [triple]})
    api(review, "api/skip", {"id": single["moment_id"]})
    f = review.short / "recipe.yaml"
    files = {n: (review.short / n).read_bytes() for n in ("cutlist.csv", "skipped.txt")}
    page.goto(review.url + "#cut/0")
    text, change, panel, says = (page.locator(s) for s in ("#filter", "#pickbtn", "#picks", "#pickn"))
    expect(text).to_have_text("All moments Change… Restore 1 skipped")
    expect(change).to_have_class("b small")                               # a button like Rename
    change.click()                                                        # from the cut list too: over the candidates
    expect(page.locator("#view-c")).to_be_visible()
    expect(says).to_have_text("3 moments match, 1 still to pick")
    expect(page.locator("#r-conf")).to_be_hidden()

    page.fill("#r-kills", "4")
    expect(says).to_have_text("1 moment matches (3 now)")
    page.fill("#r-kills", "")
    expect(says).to_have_text("Kills at least must be a number")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(panel).to_be_visible()                                         # not saved
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()
    assert "kills_min: 1 " in f.read_text(encoding="utf-8")

    change.click()
    expect(page.locator("#r-kills")).to_have_value("1")                   # as it is, not as it was typed
    page.fill("#r-kills", "2")
    page.select_option("#r-wmode", "pick")
    page.fill("#r-wpn", "b36a4")
    page.keyboard.press("Enter")                                          # adds it, and doesn't save yet
    expect(page.locator("#r-chips")).to_contain_text("B36A4")
    page.select_option("#r-rmode", "between")
    page.fill("#r-from", "2026-12-15T22:00")
    page.fill("#r-after", "1.5")
    page.get_by_role("checkbox", name="End the cut just before it").check()
    expect(says).to_have_text("1 moment matches (3 now)")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(panel).to_be_hidden()
    expect(text).to_have_text(re.compile(r"^2\+ kills · B36A4 · from Dec 15(, 2026)?, 10:00 PM Change… Restore 1 skipped$"))
    expect(page.locator(".card .badge")).to_have_text(["quad"])
    r = yaml.safe_load(f.read_text(encoding="utf-8"))
    assert (r["kills_min"], r["weapons"], r["padding"], r["end_before_death"]) == (2, ["B36A4"], {"before": 3, "after": 1.5}, True)
    assert {n: (review.short / n).read_bytes() for n in files} == files   # the cut list and skips as they were

    change.click()                                                        # so narrow that nothing is left
    page.fill("#r-kills", "9")
    page.keyboard.press("Enter")
    expect(page.locator("#grid")).to_have_text("No moments match what this short picks. Change…")
    page.locator("#grid").get_by_role("button", name="Change…").click()
    expect(panel).to_be_visible()


def test_the_change_panel_keeps_settings_you_dont_touch(page: Page, review):
    f = review.short / "recipe.yaml"
    f.write_text("recorded: {from: '2026-12-15T21:46:58', to: '2026-12-15T23:59:59'}\nconfidence_min: 0.8\nweapons: M4A1\n", encoding="utf-8")
    page.set_viewport_size({"width": 900, "height": 700})
    page.goto(review.url)
    expect(page.locator("#filter")).to_have_text(re.compile(r"^M4A1 · confidence 0\.8\+ · from Dec 15(, 2026)?, 9:46 PM · to Dec 15(, 2026)?, 11:59 PM Change…$"))
    text, change = page.locator("#picktext").bounding_box(), page.locator("#pickbtn").bounding_box()
    assert text["height"] > 25 and change["x"] >= text["x"] + text["width"]       # it wraps, with the button still beside it
    assert text["y"] < change["y"] + change["height"] / 2 < text["y"] + text["height"]
    page.locator("#pickbtn").click()
    expect(page.locator("#r-conf")).to_have_value("0.8")
    page.fill("#r-streak", "2")
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#picks")).to_be_hidden()
    text = f.read_text(encoding="utf-8")
    assert text.startswith("recorded: {from: '2026-12-15T21:46:58', to: '2026-12-15T23:59:59'}\nconfidence_min: 0.8\nweapons: M4A1\nstreak_min: 2 ")


def test_filter_candidates_by_session(page: Page, review):
    page.goto(review.url)
    badges, menu = page.locator(".card .badge"), page.locator("#sessf")
    expect(badges).to_have_count(3)
    expect(menu).to_be_hidden()                                           # both clips are of one session
    f = review.root / "clips.json"
    clips = json.loads(f.read_text(encoding="utf-8"))
    next(c for c in clips.values() if c["name"].endswith("22-07-53.mp4"))["recorded_at"] = "2026-12-16T00:47:00"     # 3 h and 2 s later
    f.write_text(json.dumps(clips), encoding="utf-8")
    page.reload()
    options = menu.locator("option")
    expect(options).to_have_text(["All sessions", "Dec 16, 2026, 12:47 AM (1)", "Dec 15, 2026, 9:46 PM (2)"])
    menu.select_option(index=2)
    expect(badges).to_have_text(["triple", "single"])
    expect(page.locator("#shown")).to_have_text("Showing 2 of 3")
    expect(page.locator("#sizes button")).to_have_text(["Single 1", "Triple 1"])      # each filter counts within the others
    page.locator("#sizes button").filter(has_text="Single").click()
    expect(options).to_have_text(["All sessions", "Dec 15, 2026, 9:46 PM (1)"])
    page.reload()                                                         # kept in this browser
    expect(badges).to_have_text(["single"])
    page.locator(".card").get_by_role("button", name="Skip").click()      # its last one: still says what is picked
    expect(page.locator("#grid")).to_contain_text("No candidates match the filter")
    expect(menu.locator("option:checked")).to_have_text("Dec 15, 2026, 9:46 PM (0)")
    page.locator(".toolbar").get_by_role("button", name="Clear").click()
    expect(badges).to_have_text(["triple", "quad"])


def test_star_moments_and_show_only_those(page: Page, review):
    f = review.root / "stars.txt"
    stars = lambda: [s for s in f.read_text(encoding="utf-8").splitlines() if not s.startswith("#")]  # noqa: E731
    triple, single, quad = [m["id"] for m in api(review, "api/state")["candidates"]]
    page.goto(review.url)
    cards, chip = page.locator(".card"), page.locator("#starred")
    expect(cards).to_have_count(3)
    expect(chip).to_be_hidden()
    star = cards.first.get_by_role("button", name="Star", exact=True)
    star.click()
    expect(star).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#modal")).not_to_have_class("modal on")          # the card's own click plays it
    assert stars() == [triple]
    page.keyboard.press("j")                                              # with the key, on the third
    page.keyboard.press("j")
    page.keyboard.press("j")
    page.keyboard.press("f")
    expect(cards.last.locator(".star")).to_have_attribute("aria-pressed", "true")
    assert stars() == [triple, quad]

    cards.nth(1).get_by_role("button", name="Skip").click()               # a star doesn't end the undo
    expect(cards).to_have_count(2)
    expect(page.locator("#toast")).to_be_visible()
    star.click()
    expect(star).to_have_attribute("aria-pressed", "false")
    page.keyboard.press("u")
    expect(cards).to_have_count(3)
    star.click()
    expect(chip).to_have_text(re.compile(r"^\s*Starred 2$"))
    chip.click()
    expect(page.locator(".card .badge")).to_have_text(["triple", "quad"])
    page.reload()
    expect(chip).to_have_attribute("aria-pressed", "true")
    expect(cards).to_have_count(2)

    cards.first.locator(".media").click()                                 # in the player; taking it away goes on to the next
    expect(page.locator("#mbadge")).to_have_text("triple")
    expect(page.locator("#pstar")).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("f")
    expect(page.locator("#mbadge")).to_have_text("quad")
    expect(page.locator("#mpos")).to_have_text("1 / 1")
    page.keyboard.press("a")                                              # accepted: it keeps its star
    expect(page.locator("#modal")).not_to_have_class("modal on")
    expect(page.locator("#nl")).to_have_text("(1)")
    assert stars() == [quad]
    assert [m["starred"] for m in api(review, "api/state")["cutlist"]] == [True]


def test_only_a_moment_can_get_a_star(review):
    with pytest.raises(urllib.error.HTTPError, match="404"):
        api(review, "api/star", {"id": "nope", "on": True})
    assert not (review.root / "stars.txt").exists()


def test_export_for_an_editor(page: Page, review):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(review.url)
    menu, line = page.locator("#expbox .menu"), page.locator("#exports")
    button = page.get_by_role("button", name="Export")
    expect(button).to_be_disabled()                               # nothing in the cut list yet
    accept_all(review)
    page.reload()
    button.click()
    expect(menu).to_be_visible()
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()

    button.click()
    page.get_by_role("menuitem", name="For DaVinci Resolve").click()
    expect(menu).to_be_hidden()
    expect(line).to_contain_text("Exported demo.xml", timeout=15000)
    expect(line).to_contain_text("File > Import > Timeline")
    assert (review.short / "demo.xml").read_text(encoding="utf-8").count("<marker>") == 8

    button.click()
    expect(page.locator("#exp-resolve")).to_contain_text("Last exported")
    page.get_by_role("menuitem", name="One video per cut").click()
    expect(line).to_contain_text("Exporting one video per cut")
    expect(page.locator("#renbtn")).to_be_disabled()
    expect(line).to_contain_text("Exported 3 videos", timeout=60000)
    expect(page.locator("#renbtn")).to_be_enabled()
    assert sorted(p.name for p in (review.short / "cuts").iterdir()) == \
        ["01 triple M4A1, M67.mp4", "02 single SCW-10.mp4", "03 quad B36A4, M4A1.mp4"]
    for _ in range(2):
        line.get_by_role("button", name="Hide this").first.click()
    expect(line).to_be_hidden()

    # One that fails says why, and what to do.
    clips = json.loads((review.root / "clips.json").read_text(encoding="utf-8"))
    clip = next(c for c in clips.values() if "22-07-53" in c["name"])       # (its path is the library's all tests share)
    bad = review.root / "cut off.mp4"
    with open(clip["path"], "rb") as f:
        bad.write_bytes(f.read(50000))
    clip["path"] = str(bad)
    (review.root / "clips.json").write_text(json.dumps(clips), encoding="utf-8")
    button.click()
    page.get_by_role("menuitem", name="One video per cut").click()
    expect(line).to_contain_text("Not exported. Cut 3 (quad · B36A4, M4A1) couldn't be made", timeout=60000)
    line.get_by_role("button", name="Details").click()
    expect(line.locator("pre")).to_contain_text("moov atom not found")
    expect(page.locator("#bfail")).to_be_hidden()                  # that bar is about builds
    assert errors == []


def test_a_short_that_cant_be_read_says_why_and_shows_once_it_can(page: Page, review):
    """After a mistake in a file edited by hand the page was empty, with no word about it."""
    recipe, cuts = review.short / "recipe.yaml", review.short / "cutlist.csv"
    config = review.root / "config.yaml"
    for f, text, why in ((recipe, "kills_min: [\n", "recipe.yaml can't be read: line 2: "),
                         (recipe, "kills_min: two\n", "recipe.yaml can't be read: kills_min must be a whole number, not 'two'"),
                         (cuts, "order,moment_id,in,out\n1,m,abc,2\n", "cutlist.csv can't be read: cut 1: in must be a number, not 'abc'"),
                         (config, "player_name: [\n", "config.yaml can't be read: line 2: ")):
        was = f.read_bytes()
        f.write_text(text, encoding="utf-8")
        page.goto("about:blank")
        page.goto(review.url)
        expect(page.locator("#cant")).to_contain_text(f"This short can't be shown: {why}")
        expect(page.locator("#view-c")).to_be_hidden()
        f.write_bytes(was)
        expect(page.locator(".card")).to_have_count(3, timeout=10000)              # by itself
        expect(page.locator("#cant")).to_be_hidden()


def test_what_is_typed_while_the_upload_help_loads_stays(page: Page, review):
    """A build that ends loads it again. The page went back to the texts from before, and Save thumbnail saved those."""
    with_video(review)
    page.goto(review.url + "#video")
    text, title, size = (page.locator(f"#{k}") for k in ("th-text", "up-title", "th-size"))
    expect(text).to_have_value("demo")
    page.evaluate("""() => { const real = window.fetch; window.asked = 0; window.fetch = async (u, o) => {
        const r = await real(u, o); if (String(u) === 'api/upload' && !window.asked++) await new Promise(go => window.answer = go); return r; }; }""")
    page.evaluate("void loadUpload().then(() => window.loaded = true)")
    page.wait_for_function("!!window.answer")
    text.fill("Typed now")
    size.fill("150")
    title.fill("My title")
    page.evaluate("answer()")
    page.wait_for_function("window.loaded")
    assert [x.input_value() for x in (text, size, title)] == ["Typed now", "150", "My title"]
    assert page.evaluate("thumbLook().text") == "Typed now"
    got = api(review, "api/upload")
    assert (got["title"], got["thumbnail_text"]["text"], got["thumbnail_text"]["size"]) == ("My title", "Typed now", 150)
