"""What the pages have in common (bf6/web/base.css, icons.css, common.js): one look, the same links everywhere, the
tool's own questions, one way to write a date. Without a browser: that no page goes its own way again."""
from __future__ import annotations

import json
import re

import pytest
from playwright.sync_api import Page, expect

from bf6.home import WEB
from conftest import answer, from_menu

PC = ["home.html", "review.html", "kills.html", "presets.html", "weapons.html", "auto.html", "disk.html", "stats.html"]
PATHS = {"": "Shorts", "kills/": "Kills", "weapons/": "Weapons", "presets/": "Recipes and styles", "auto/": "Automatic", "stats/": "Stats", "disk/": "Disk use"}
SOURCES = {p.name: p.read_text(encoding="utf-8") for p in WEB.iterdir() if p.suffix in (".html", ".js", ".css")}
browser = pytest.mark.browser


def style(page: str) -> str:
    return "".join(re.findall(r"<style>(.*?)</style>", SOURCES[page], re.S))


# ---------------------------------------------------------------- without a browser
def test_no_page_uses_the_browsers_own_question_box():
    for name, text in SOURCES.items():
        assert not re.findall(r"(?<![\w.$])(?:window\.)?(?:confirm|alert|prompt)\(", text), f"{name}: Ask, in common.js"


@pytest.mark.parametrize("page", PC)
def test_a_page_takes_its_look_from_the_shared_file(page):
    html, css = SOURCES[page], style(page)
    for f in ('href="/base.css"', 'href="/icons.css"', 'src="/common.js"'):
        assert f in html, f
    assert html.index("/base.css") < html.index("<style>")                 # what is the page's own wins
    base = dict(re.findall(r"(--[\w-]+): (#[0-9a-f]{6})", SOURCES["base.css"]))
    assert len(base) > 15 and not re.search(r"--(bg|panel|text|accent)\s*:", css), "the colors are in base.css"
    named = {v: k for k, v in base.items()}
    assert not [(c, named[c.lower()]) for c in re.findall(r"#[0-9a-fA-F]{6}\b", css) if c.lower() in named], "these have a name"


def test_every_icon_is_there():
    drawn = set(re.findall(r"^\.i-([\w-]+) \{", SOURCES["icons.css"], re.M))
    used = {n for name, text in SOURCES.items() if name != "icons.css" for n in re.findall(r"\bi i-([\w-]+)", text)}
    assert {"play", "close", "star", "back"} <= used and used - {"x"} <= drawn | {"star-on"}
    assert "star-on" in drawn


def test_every_tab_says_which_program_it_is():
    for page in PC + ["phone.html", "phone-sign-in.html"]:
        assert re.search(r"<title>([^<]+ · )?bf6-shorts</title>", SOURCES[page]), page


def test_the_badges_can_be_read():
    def light(c):
        x = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        return sum(w * (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4) for w, v in zip((.2126, .7152, .0722), x))
    colors = re.findall(r"\.badge\.k\w+ \{ background: (#[0-9a-f]{6})", style("review.html"))
    assert len(colors) == 3
    for c in colors:
        assert 1.05 / (light(c) + .05) >= 4.5, c                             # white on it: WCAG's AA for small text


# ---------------------------------------------------------------- in a browser
def base(review) -> str:
    return review.url.removesuffix("short/demo/")


@browser
def test_the_same_links_on_every_page(page: Page, review):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    for path, name in PATHS.items():
        page.goto(base(review) + path)
        links = page.locator("#nav a:not(.brand)")
        expect(links).to_have_text(list(PATHS.values()))
        expect(page.locator("#nav [aria-current=page]")).to_have_text([name])
        assert page.evaluate("getComputedStyle(document.documentElement).colorScheme") == "dark", path
        assert page.locator("header").bounding_box()["height"] < 60, path
    page.locator("#nav").get_by_role("link", name="Recipes and styles").click()
    expect(page.locator("#etitle")).to_have_text("Recipe: all")
    page.locator("#nav").get_by_role("link", name="Kills").click()
    expect(page).to_have_url(base(review) + "kills/")
    assert errors == []


@browser
def test_a_question(page: Page, review):
    page.goto(base(review) + "disk/")
    ask = "(...a) => { window.got = null; Ask.yes(...a).then(x => window.got = x); }"
    asks, got = page.locator("dialog.ask"), lambda: page.wait_for_function("got !== null") and page.evaluate("got")
    page.evaluate(f"({ask})('Delete it?', 'It is gone then.', {{yes: 'Delete', danger: true}})")
    expect(asks.get_by_role("button", name="Cancel")).to_be_focused()        # Enter must not delete
    assert answer(page) == "Delete it?\n\nIt is gone then.\n\nCancel\nDelete" and got() is True
    page.evaluate(f"({ask})('Go on?')")
    expect(asks.get_by_role("button", name="OK")).to_be_focused()
    page.keyboard.press("?")                                                 # the page's own keys wait
    expect(page.locator(".keysdlg")).to_be_hidden()
    page.keyboard.press("Escape")
    expect(asks).to_have_count(0)
    assert got() is False
    page.evaluate("location.hash = '#a'")
    page.evaluate(f"({ask})('Go on?')")
    page.go_back()                                                           # it was about what the page showed before
    expect(asks).to_have_count(0)
    assert got() is False

    page.evaluate("() => { window.got = null; Ask.text('Its name', 'Letters', 'one-2').then(x => window.got = x); }")
    expect(asks.get_by_role("textbox")).to_be_focused()
    page.keyboard.type(" two ")                                              # what was there is selected
    page.keyboard.press("Enter")
    assert got() == "two"
    page.evaluate("() => { window.got = null; Ask.say('It did <b>not</b> work').then(x => window.got = x); }")
    expect(asks.get_by_role("button")).to_have_text(["OK"])
    assert "It did <b>not</b> work" in answer(page)


@browser
def test_the_review_pages_keys_wait_for_the_answer(page: Page, review):
    """Its editor takes Space and the arrows before anything else on the page does."""
    page.goto(review.url)
    page.locator(".card").first.get_by_role("button", name="Accept", exact=True).click()
    expect(page.locator("#nl")).to_have_text("(1)")
    page.evaluate("location.hash = '#cut/0'")
    page.wait_for_function("() => vid && vid.readyState >= 1")
    page.evaluate("() => { window.got = null; Ask.yes('Go on?').then(x => window.got = x); }")
    expect(page.locator("dialog.ask button").last).to_be_focused()
    page.keyboard.press("Space")
    assert page.wait_for_function("got !== null") and page.evaluate("got") is True and page.evaluate("vid.paused")


@browser
def test_leaving_a_page_by_its_links_asks_about_what_is_not_saved(page: Page, review):
    page.goto(base(review) + "presets/#recipe=multi-kills")
    page.fill("#r-before", "7")
    stats = page.locator("#nav").get_by_role("link", name="Stats")
    stats.click()
    assert answer(page, yes=False).startswith("Leave without saving?")
    expect(page.locator("#r-before")).to_have_value("7")
    stats.click()
    answer(page)                                                             # and the browser doesn't ask once more
    expect(page).to_have_url(re.compile("/stats/"))


@browser
def test_the_menu_of_a_short(page: Page, review):
    page.goto(base(review))
    card, more = page.locator(".short").first, page.get_by_role("button", name="More for demo")
    lines = card.get_by_role("menuitem")
    more.focus()
    page.keyboard.press("Enter")
    expect(more).to_have_attribute("aria-expanded", "true")
    expect(lines).to_have_text(["Open folder", "Rename…", "Delete…"])        # not built: no sequel, nothing to post
    expect(lines.nth(0)).to_be_focused()
    page.keyboard.press("ArrowDown")
    page.evaluate("renderShorts()")                                          # the list is made again when a build ends
    expect(lines.nth(1)).to_be_focused()                                     # still on that line
    page.keyboard.press("ArrowUp")
    page.keyboard.press("ArrowUp")
    expect(lines.nth(2)).to_be_focused()
    page.keyboard.press("Escape")
    expect(lines).to_have_count(0)
    expect(page.get_by_role("button", name="More for demo")).to_be_focused()
    page.get_by_role("button", name="More for demo").click()
    page.locator("#analysis h2").click()                                     # anywhere else
    expect(lines).to_have_count(0)
    from_menu(card, "Rename…")
    expect(page.locator("#ren-name")).to_have_value("demo")
    expect(lines).to_have_count(0)


@browser
def test_the_keyboard_stays_in_an_open_dialog(page: Page, review):
    """Tab went on to the page behind it, whose buttons it then pressed."""
    inside = "() => !!document.activeElement.closest('.modal')"
    page.goto(base(review))
    from_menu(page.locator(".short").first, "Rename…")
    field = page.locator("#rendlg input").first
    expect(field).to_be_focused()
    page.keyboard.press("Shift+Tab")
    expect(page.locator("#rendlg button").last).to_be_focused()             # around, to the last
    for _ in range(12):
        page.keyboard.press("Tab")
        assert page.evaluate(inside) or page.evaluate("document.activeElement === document.body"), page.evaluate("document.activeElement.outerHTML")
    page.keyboard.press("Escape")
    expect(page.locator("#rendlg")).to_be_hidden()
    page.keyboard.press("Tab")
    assert not page.evaluate(inside)


@browser
def test_dates_are_written_one_way(browser, review):
    """In a time zone west of Greenwich, where new Date('2026-12-24') is the 23rd."""
    context = browser.new_context(timezone_id="America/New_York")
    page = context.new_page()
    page.goto(base(review) + "disk/")
    say = lambda js: page.evaluate(js)  # noqa: E731
    page.evaluate("""() => { const p = n => String(n).padStart(2, '0'), d = n => { const x = new Date(); x.setDate(x.getDate() - n); return x; };
        window.iso = (n, t) => { const x = d(n); return `${x.getFullYear()}-${p(x.getMonth() + 1)}-${p(x.getDate())}` + (t ? 'T' + t : ''); }; }""")
    assert say("When.at(iso(0, '21:04:30'))") == "Today, 9:04 PM" and say("When.at(iso(0, '21:04:30'), true)") == "today, 9:04 PM"
    assert say("When.at(iso(1, '00:10:00'))") == "Yesterday, 12:10 AM" and say("When.said(iso(1))") == "yesterday"
    assert say("When.at('2019-12-24T09:05:00')") == "Dec 24, 2019, 9:05 AM" and say("When.day('2019-12-24')") == "Dec 24, 2019"
    assert say("When.day(iso(0), true)") not in ("Today", "") and say("When.at('')") == say("When.day('nonsense')") == ""
    assert say("When.span('2019-12-24T21:46:00', '2019-12-24T22:07:00')") == "Dec 24, 2019, 9:46 PM–10:07 PM"
    assert say("When.said('7 days')") == "7 days" and say("When.said('2019-12-24T21:46')") == "Dec 24, 2019, 9:46 PM"
    context.close()


@browser
def test_a_moment_without_a_preview_says_so(page: Page, review):
    page.route("**/thumbs/**", lambda r: r.fulfill(status=404))
    page.route(re.compile(r"\.jpg"), lambda r: r.fulfill(status=404))
    page.goto(review.url)
    expect(page.locator(".card")).to_have_count(3)
    expect(page.locator(".card .media.nopic").first).to_be_visible()
    said = "e => getComputedStyle(e, '::after').content"
    assert json.loads(page.locator(".card .media").first.evaluate(said)) == "No preview yet"
    assert page.locator(".card .media img").first.evaluate("e => getComputedStyle(e).visibility") == "hidden"


@browser
def test_a_part_of_the_style_that_is_off_is_a_row(page: Page, review):
    page.goto(base(review) + "presets/#style=vertical-1080p")
    off = page.locator("#f-style fieldset", has=page.locator("#s-tc"))
    expect(off).to_be_visible()
    low = off.bounding_box()["height"]
    page.locator("#s-tc").check()
    assert low < 50 < off.bounding_box()["height"]


@browser
def test_the_review_header_keeps_its_height_when_a_built_short_changes(page: Page, review):
    """Else the page jumps under the mouse at the first trim after a build."""
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(review.url)
    page.wait_for_function("S")                                               # loaded
    high = []
    for stale, says in ((False, "Built"), (True, "Changed")):
        page.evaluate("""stale => applyBuild({job: null, video: null, draft: S.draft, exports: S.exports,
            built: {built: '2026-12-23T02:25:00', file: 'demo.mp4', size: 1, stale}})""", stale)
        page.evaluate("$('tab-v').hidden = false")
        expect(page.locator("#bstat")).to_have_text(says)
        assert "Dec 23" in page.locator("#bstat").get_attribute("title")
        high.append(page.locator("header").bounding_box()["height"])
    assert high[0] == high[1] < 70, high                                     # one line
