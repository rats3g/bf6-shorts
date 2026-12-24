"""Leaving out the quiet parts of a cut, in a browser: the review page's button, trimming and splitting such a cut,
playing past them, the recipe's switch, and the phone page. The clip has kills at 10, 15, 20, 25 and 30 s and one at
45 in the same life; the other one four, 2 s apart (dev/synthetic.py slow_kills). The rule itself: tests/test_quiet.py."""
from __future__ import annotations

import json
import random
import re

import pytest
from playwright.sync_api import Page, expect

from bf6 import build as B
from bf6 import shorts as R
from bf6.util import read_csv
from conftest import wait_until
from dev.synthetic import tool as run_tool
from test_phone_page import ANDROID, IPHONE, open_short, phones, serve  # noqa: F401  (phones: a fixture)
from test_review_page import BLANK, accept_all, api, cutlist, drag, open_cut, playhead, seek

pytestmark = pytest.mark.browser
PARTS = [("7.00", "11.00"), ("13.50", "16.00"), ("18.50", "21.00"), ("23.50", "26.00"), ("28.50", "32.00")]
TAKE, BACK = "Leave out quiet parts (10.0 s)", "Put the quiet parts back (10.0 s)"


def spans(review) -> list[tuple]:
    return [(r["in"], r["out"]) for r in cutlist(review)]


def file(review) -> str:
    return (review.short / "cutlist.csv").read_text(encoding="utf-8")


def test_take_them_out_and_put_them_back(page: Page, slow_review):
    review = slow_review
    accept_all(review)
    was = file(review)
    open_cut(page, review, 0)
    items, button, total, length = page.locator(".item"), page.locator("#qbtn"), page.locator("#cuttotal"), page.locator("#tlen")
    expect(button).to_have_text(TAKE)
    expect(total).to_have_text("3 cuts · 41.0 s")
    button.click()
    expect(button).to_have_text(BACK)
    expect(items).to_have_count(3)                                        # one card, with its real length
    expect(items.nth(0).locator(".sub").first).to_have_text("0:07.0 → 0:32.0 (15.0 s)4 quiet parts left out")
    expect(items.nth(0)).not_to_contain_text("of 5")
    expect(length).to_have_text("15.0 s")
    expect(total).to_have_text("3 cuts · 31.0 s")
    expect(page.locator("#tl .quiet .gap")).to_have_count(4)
    expect(page.locator("#ewarn")).to_have_text("")
    expect(page.locator("#toastt")).to_have_text("Left 4 quiet parts out of penta · M4A1")
    wait_until(lambda: spans(review)[:5] == PARTS and len(spans(review)) == 7, what="the parts")
    page.keyboard.press("u")
    expect(button).to_have_text(TAKE)
    wait_until(lambda: file(review) == was, what="the cut as it was")

    button.click()
    wait_until(lambda: len(spans(review)) == 7, what="the parts")
    page.reload()                                                         # as saved
    expect(button).to_have_text(BACK)
    expect(page.locator("#nl")).to_have_text("(3)")
    button.click()
    expect(items.nth(0).locator(".sub").first).to_have_text("0:07.0 → 0:32.0 (25.0 s)")
    wait_until(lambda: file(review) == was, what="the cut as it was")
    expect(page.locator("#toastt")).to_have_text("Put 4 quiet parts of penta · M4A1 back")       # offered once the tool has answered
    page.keyboard.press("u")                                              # and that is undone too
    expect(button).to_have_text(BACK)
    wait_until(lambda: spans(review)[:5] == PARTS, what="the parts again")


def test_nothing_quiet_to_leave_out(page: Page, slow_review):
    """One kill, and kills close together."""
    accept_all(slow_review)
    for i in (1, 2):
        open_cut(page, slow_review, i)
        expect(page.locator("#qbtn")).to_be_disabled()
        expect(page.locator("#qbtn")).to_have_text("Leave out quiet parts")


def test_a_trimmed_cut_stays_trimmed(page: Page, slow_review):
    review = slow_review
    accept_all(review)
    open_cut(page, review, 0)
    seek(page, 12)                                                        # past the first kill, before the fourth
    page.keyboard.press("i")
    seek(page, 24)
    page.keyboard.press("o")
    page.locator("#qbtn").click()
    wait_until(lambda: spans(review)[:2] == [("12.00", "16.00"), ("18.50", "24.00")], what="what is left of it")
    page.locator(".controls .grp").nth(1).get_by_role("button", name="+0.5").click()
    page.locator(".controls .grp").nth(1).get_by_role("button", name="+0.5").click()
    wait_until(lambda: spans(review)[1:3] == [("18.50", "21.00"), ("23.50", "25.00")], what="Out on the fourth kill: it's in, and quiet before it")
    page.locator(".controls .grp").nth(1).get_by_role("button", name="+0.5").click()
    wait_until(lambda: spans(review)[:3] == [("12.00", "16.00"), ("18.50", "21.00"), ("23.50", "25.50")], what="the fourth kill")
    expect(page.locator(".item").first).to_contain_text("(8.5 s)2 quiet parts left out")
    page.get_by_role("button", name="Reset").click()
    wait_until(lambda: spans(review)[:5] == PARTS, what="the default padding, without the quiet parts")


def test_the_handles_leave_out_what_is_quiet_as_they_go(page: Page, slow_review):
    review = slow_review
    accept_all(review)
    open_cut(page, review, 0)
    page.locator("#qbtn").click()
    expect(page.locator("#tl .quiet .gap")).to_have_count(4)
    px = page.locator("#tl").bounding_box()["width"] / page.evaluate("S.cutlist[0].preview_end - S.cutlist[0].preview_start")
    out, gaps = page.locator("#tl .hout"), page.locator("#tl .quiet .gap")
    box = out.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 20 * px, y, steps=5)                              # to 12 s: one kill, nothing quiet
    expect(gaps).to_have_count(0)
    expect(page.locator("#qbtn")).to_be_disabled()
    page.mouse.move(x - 10 * px, y, steps=5)                              # and back to 22 s
    expect(gaps).to_have_count(2)
    page.mouse.up()
    wait_until(lambda: spans(review)[:2] == PARTS[:2] and abs(float(spans(review)[2][1]) - 22) < 0.2, what="the new Out")
    drag(page, page.locator("#tl .hin"), 5 * px)                          # into what was quiet: from there on
    wait_until(lambda: abs(float(spans(review)[0][0]) - 12) < 0.2 and spans(review)[0][1] == "16.00", what="the new In")


def test_split_by_hand_too(page: Page, slow_review):
    """The parts are cards of their own, before or after: each with its own quiet parts, and nothing quiet comes back."""
    review = slow_review
    accept_all(review)
    was = file(review)
    open_cut(page, review, 0)
    items, button = page.locator(".item"), page.locator("#qbtn")
    seek(page, 22)
    page.keyboard.press("x")
    expect(items).to_have_count(4)
    items.nth(0).click(position=BLANK)
    expect(button).to_have_text("Leave out quiet parts (5.0 s)")
    button.click()
    wait_until(lambda: spans(review)[:4] == [*PARTS[:2], ("18.50", "22.00"), ("22.00", "32.00")], what="the first half's")
    expect(items.nth(0)).to_contain_text("penta · M4A1 (1 of 2)")
    expect(items.nth(0)).to_contain_text("2 quiet parts left out")
    expect(items.nth(1)).to_contain_text("penta · M4A1 (2 of 2)")
    expect(items.nth(1)).not_to_contain_text("quiet")
    expect(page.locator("#toastt")).to_have_text("Left 2 quiet parts out of penta · M4A1 (1 of 2)")
    page.reload()
    expect(items).to_have_count(4)

    page.evaluate("t => fetch('api/cutlist', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: t})",
                  json.dumps({"items": [{"moment_id": "x", "in": 1, "out": 2}]}))
    (review.short / "cutlist.csv").write_text(was, encoding="utf-8")
    page.reload()
    page.wait_for_function("() => vid && vid.readyState >= 1")
    button.click()
    expect(items.first).to_contain_text("4 quiet parts")
    wait_until(lambda: len(spans(review)) == 7, what="the parts")
    seek(page, 17)                                                        # in a quiet part: around it
    page.keyboard.press("x")
    expect(items).to_have_count(4)
    expect(items.nth(0)).to_contain_text("0:07.0 → 0:16.0 (6.5 s)1 quiet part left out")
    expect(items.nth(1)).to_contain_text("0:18.5 → 0:32.0 (8.5 s)2 quiet parts left out")
    wait_until(lambda: spans(review)[:5] == PARTS and [r["quiet"] for r in cutlist(review)[:5]] == ["", "left out", "", "left out", "left out"], what="the two cuts")
    expect(page.locator("#toast")).to_be_visible()
    page.keyboard.press("u")
    expect(items).to_have_count(3)
    expect(items.nth(0)).to_contain_text("0:07.0 → 0:32.0 (15.0 s)4 quiet parts left out")
    page.wait_for_function("() => vid && vid.readyState >= 1")

    seek(page, 20.3)                                                      # just after a kill: the rest has no kill before its quiet part
    page.keyboard.press("x")
    expect(items).to_have_count(4)
    wait_until(lambda: spans(review)[2:4] == [("18.50", "20.30"), ("20.30", "21.00")], what="the split")
    page.locator(".controls .grp").nth(1).get_by_role("button", name="−0.5").click()       # it stays left out
    wait_until(lambda: spans(review)[3:6] == [("20.30", "21.00"), ("23.50", "26.00"), ("28.50", "31.50")], what="the trim")


def test_it_moves_and_goes_as_one(page: Page, slow_review):
    review = slow_review
    accept_all(review)
    open_cut(page, review, 0)
    page.locator("#qbtn").click()
    items = page.locator(".item")
    items.nth(0).locator(".ctext").fill("clutch")
    items.nth(0).get_by_title("Move down").click()
    wait_until(lambda: spans(review)[1:6] == PARTS and [r["text"] for r in cutlist(review)][1:3] == ["clutch", ""], what="the new order")
    was = file(review)
    expect(items.nth(1)).to_contain_text("4 quiet parts left out")
    items.nth(1).get_by_role("button", name="Remove").click()
    expect(items).to_have_count(2)
    wait_until(lambda: len(spans(review)) == 2, what="the removal")
    expect(page.locator("#toast")).to_be_visible()
    page.keyboard.press("u")
    expect(items).to_have_count(3)
    wait_until(lambda: file(review) == was, what="the whole cut back")
    items.nth(1).locator("select").select_option("fade")                  # into the cut, not between its parts
    wait_until(lambda: [r["transition"] for r in cutlist(review)] == ["", "fade", "cut", "cut", "cut", "cut", ""], what="the transition")
    expect(page.locator("#cuttotal")).to_have_text("3 cuts · 30.5 s")


def test_playing_goes_past_them(page: Page, slow_review):
    review = slow_review
    accept_all(review)
    open_cut(page, review, 0)
    page.locator("#qbtn").click()
    page.evaluate("""() => { S.cutlist.splice(1); S.cutlist[0].in = 10; S.cutlist[0].out = 16; clampSave(S.cutlist[0]);
      window.seen = []; vid.playbackRate = 2; (function f() { if (!vid.paused && !vid.seeking) seen.push(abs()); requestAnimationFrame(f); })(); }""")
    for start in ("page.keyboard.press('p')", "page.locator('#playall').click()"):
        page.evaluate("seen.length = 0")
        eval(start)
        page.wait_for_function("() => seen.length > 5 && vid.paused", timeout=20000)
        seen = page.evaluate("seen")
        assert min(seen) < 10.3 and max(seen) > 15.7, start
        assert not [t for t in seen if 11.25 < t < 13.4], start           # (a frame or two over)


def test_the_preview_counts_on_after_them(page: Page, slow_review):
    review = slow_review
    accept_all(review)
    api(review, "api/style_changes", {"changes": {"overlays": {"kill_counter": {"enabled": True}}, "title_cards": {"enabled": True, "duration": 9}}})
    open_cut(page, review, 0)
    page.locator("#qbtn").click()
    page.evaluate("""() => { const g = CanvasRenderingContext2D.prototype, f = g.fillText; window.said = [];
      g.fillText = function (s, ...a) { said.push(s); return f.call(this, s, ...a); }; }""")
    for t, want in ((7.5, ["Penta"]), (10.5, ["Penta", "x1"]), (14, ["x1"]), (15.5, ["x2"]), (31, ["x5"])):       # as the build's parts
        seek(page, t)
        assert page.evaluate("() => { said.length = 0; drawStage(); return said; }") == want, t


def test_the_recipes_switch_and_a_whole_streak(page: Page, slow_review):
    review = slow_review
    page.goto(review.url)
    card = page.locator(".card").first
    card.get_by_role("button", name="Accept", exact=True).click()         # before it's on
    expect(page.locator("#nl")).to_have_text("(1)")
    page.locator("#pickbtn").click()
    page.get_by_role("checkbox", name="Leave out quiet parts").check()
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("#picks")).to_be_hidden()
    assert "leave_out_quiet: true " in (review.short / "recipe.yaml").read_text(encoding="utf-8")
    assert spans(review) == [("7.00", "32.00")]
    expect(page.locator(".card .menu")).to_contain_text("First kill to last, without the quiet parts")      # drawn again, as saved
    page.locator(".card .caret").click()
    page.get_by_role("button", name="As one cut").click()
    wait_until(lambda: spans(review) == [*PARTS[:4], ("28.50", "31.00"), ("43.50", "47.00")], what="the streak")
    expect(page.locator("#nl")).to_have_text("(1)")                       # in the place of its first moment
    open_cut(page, review, 0)
    expect(page.locator(".item").first).to_contain_text("6-kill streak")
    expect(page.locator(".item").first).to_contain_text("0:07.0 → 0:47.0 (17.5 s)5 quiet parts left out")
    page.locator("#qbtn").click()
    wait_until(lambda: spans(review) == [("7.00", "47.00")], what="the whole streak")


def test_the_page_has_the_rule_of_the_tool(page: Page, slow_review):
    page.goto(slow_review.url)
    rnd, cases = random.Random(34), []
    for _ in range(400):
        kills = sorted(round(rnd.uniform(0, 60), 2) for _ in range(rnd.randint(1, 9)))
        a = round(rnd.uniform(0, 40), 2)
        cases.append([a, round(a + rnd.uniform(0.5, 40), 2), kills])
    cases += [[7, 15, [10, 10 + gap / 100]] for gap in range(290, 310)]
    assert page.evaluate("cases => cases.map(c => Quiet.parts(...c))", cases) == [[list(p) for p in R.without_quiet(*c)] for c in cases]


def test_a_failed_part_leads_to_its_cut(page: Page, slow_review):
    review = slow_review
    accept_all(review)
    open_cut(page, review, 0)
    page.locator("#qbtn").click()
    f = {"moment_id": page.evaluate("S.cutlist[0].moment_id"), "in": 18.5, "out": 21}
    assert page.evaluate("f => { S.job = {cut: f}; S.cutlist.push({...S.cutlist[0], in: 40, out: 41, parts: null}); return failedCut(); }", f) == 0


# ---------------------------------------------------------------- the build
@pytest.mark.media
def test_the_built_video_is_as_long_as_it_says(slow, tmp_path):
    import shutil
    root = tmp_path / "lib"
    shutil.copytree(slow, root)
    d = root / "shorts" / "demo"
    mid = read_csv(root / "moments.csv")[0]["id"]
    head = "order,moment_id,in,out,transition,audio,text,quiet\n"
    (d / "cutlist.csv").write_text(head + "".join(f"{i},{mid},{a},{b},{'cut' if i > 1 else ''},,,{'left out' if i > 1 else ''}\n"
                                                  for i, (a, b) in enumerate(PARTS, 1)), encoding="utf-8")
    (d / "style.yaml").write_text("output: {width: 180, height: 320, fps: 30, preset: ultrafast}\ntransition: {type: fade, duration: 0.5}\n", encoding="utf-8")
    run_tool(root, "build", "demo")
    assert B.probe_duration(d / "demo.mp4") == pytest.approx(15, abs=0.15)
    assert [c["start"] for c in json.loads((d / "timeline.json").read_text(encoding="utf-8"))["cuts"]] == [0, 4, 6.5, 9, 11.5]       # no fade between them


# ---------------------------------------------------------------- the phone
@pytest.fixture
def tool(slow, tmp_path):
    """test_phone_page's, on the clips with quiet time."""
    yield from serve(slow, tmp_path)


@pytest.mark.parametrize("which", [IPHONE, ANDROID])
def test_on_the_phone(tool, phones, which):  # noqa: F811
    f = tool.short / "recipe.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("leave_out_quiet: false", "leave_out_quiet: true "), encoding="utf-8")
    m = phones(which)
    open_short(m)
    expect(m.locator("#p-s")).to_contain_text("15 s")                     # what it will be
    expect(m.locator("#track u")).to_have_count(5)
    assert m.locator("#track u").nth(1).get_attribute("style") == "left:36.7%"       # 5.5 s of the 15: 4, and 1.5 of the next part
    for n in (2, 1, 0):
        m.locator("#accept").tap()
        expect(m.locator("#n-pick")).to_have_text(str(n))
        m.wait_for_timeout(250)
    m.locator("[data-tab=cuts]").tap()
    names = m.locator(".cut .n")
    expect(names).to_have_text(["1. Penta", "2. Single", "3. Quad"])
    expect(m.locator("#c-sum")).to_contain_text("3 cuts · 31 s")
    expect(m.locator(".cut").first).to_contain_text(re.compile(r"M4A1 · 15 s\s*4 quiet parts left out"))
    expect(m.locator(".cut").nth(1)).not_to_contain_text("quiet")
    m.locator(".cut .open").first.tap()
    wait_until(lambda: m.evaluate("!cv.paused && cv.readyState >= 2"), what="the cut to play")
    m.evaluate("() => { window.seen = []; (function f() { if (!cv.seeking) seen.push(cv.currentTime); requestAnimationFrame(f); })(); cv.currentTime = 10.5; }")
    wait_until(lambda: m.evaluate("cv.currentTime") > 13.6, what="the next part")
    seen = m.evaluate("seen.filter(t => t > 10.4)")
    assert not [t for t in seen if 11.25 < t < 13.4]
    m.get_by_role("button", name="Move down").tap()
    expect(names).to_have_text(["1. Single", "2. Penta", "3. Quad"])
    wait_until(lambda: [(r["in"], r["out"]) for r in read_csv(tool.short / "cutlist.csv")][1:6] == PARTS, what="the new order")
    m.get_by_role("button", name="Remove cut 2").tap()
    expect(names).to_have_text(["1. Single", "2. Quad"])
    m.locator("#u-go").tap()
    expect(names).to_have_text(["1. Single", "2. Penta", "3. Quad"])
    expect(m.locator(".cut").nth(1)).to_contain_text("4 quiet parts left out")
