"""The phone page (bf6/web/phone.html) in a browser made as small as a phone, with touch: signing in with the
code on the home page, picking by button and swipe, the cut list, building, saving and copying."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from types import SimpleNamespace

import pytest
from playwright.sync_api import Page, expect

from bf6.home import WEB
from bf6.util import read_csv
from conftest import REPO, answer, free_port, wait_until
from test_home import call
from test_phone import read_code

pytestmark = pytest.mark.browser
IPHONE, ANDROID = "iPhone 15", "Pixel 7"
# What plain http takes away; 127.0.0.1 would still have it.
PLAIN_HTTP = "for (const k of ['clipboard', 'share', 'canShare', 'serviceWorker', 'wakeLock']) delete Navigator.prototype[k];"


@pytest.fixture
def tool(library, tmp_path):
    """The home page with a phone access that stays on this PC (dev/phone_here.py), on a copy of the library."""
    yield from serve(library, tmp_path)


def serve(library, tmp_path):
    root, port = tmp_path / "lib", free_port()
    shutil.copytree(library, root)
    log = open(tmp_path / "log.txt", "w", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, str(REPO / "dev" / "phone_here.py"), str(port), str(free_port())],
                            env={**os.environ, "BF6_ROOT": str(root), "PYTHONIOENCODING": "utf-8"}, stdout=log, stderr=log)
    url = f"http://127.0.0.1:{port}/"

    def up():
        try:
            return urllib.request.urlopen(url + "api/ping", timeout=1).status == 200
        except OSError:
            return False
    wait_until(up, 30, "the home page")
    yield SimpleNamespace(url=url, root=root, short=root / "shorts" / "demo")
    proc.terminate()
    proc.wait(10)
    log.close()


def code_on(page: Page) -> str:
    """The link in the code the home page shows (another one when OpenCV can't read it)."""
    for _ in range(8):
        qr = page.locator("#ph-qr")
        expect(qr).to_be_visible()
        got = read_code(int(qr.get_attribute("viewBox").split()[2]) - 8, qr.locator("path").get_attribute("d"))
        if got:
            return got
        page.evaluate("newCode()")
        page.wait_for_timeout(200)
    raise AssertionError("no code could be read")


@pytest.fixture
def phones(tool, page: Page, browser, playwright):
    """phones(device) signs a phone in and gives its page; `page` is the PC's."""
    opened, errors = [], []

    def add(device: str = IPHONE) -> Page:
        page.goto(tool.url)
        page.locator("#phbtn").click()
        page.locator("#ph-scan, #ph-more").locator("visible=true").first.wait_for()
        if page.locator("#ph-more").is_visible():
            page.locator("#ph-more").click()
        link = code_on(page)
        c = browser.new_context(**playwright.devices[device])
        c.add_init_script(PLAIN_HTTP)
        opened.append(c)
        m = c.new_page()
        m.on("pageerror", lambda e: errors.append(str(e)))
        m.goto(link)
        expect(m.locator(".short")).to_have_count(1)
        m.link = link
        return m
    yield add
    for c in opened:
        c.close()
    assert errors == []


@pytest.fixture(params=[IPHONE, ANDROID])
def phone(request, phones) -> Page:
    return phones(request.param)


def cuts(tool) -> list[str]:
    return [f"{float(r['in']):.0f}" for r in sorted(read_csv(tool.short / "cutlist.csv"), key=lambda r: int(r["order"]))]


def swipe(m: Page, x0: int, x1: int, y: int = 200, y1: int | None = None, steps: int = 8, end: str = "touchEnd"):
    """A finger from x0 to x1, as the browser gets it from the screen."""
    s = m.context.new_cdp_session(m)
    y1 = y if y1 is None else y1
    s.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x0, "y": y}]})
    for i in range(1, steps + 1):
        s.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [
            {"x": x0 + (x1 - x0) * i / steps, "y": y + (y1 - y) * i / steps}]})
        m.wait_for_timeout(15)
    s.send("Input.dispatchTouchEvent", {"type": end, "touchPoints": []})


def open_short(m: Page, tab: str = ""):
    m.locator(".short").first.tap()
    expect(m.locator("#tabs")).to_be_visible()
    if tab:
        m.locator(f"[data-tab={tab}]").tap()


# ---------------------------------------------------------------- signing in
def test_signing_in_with_the_code_on_the_pc(tool, page: Page, phones, browser):
    page.goto(tool.url)
    expect(page.locator("#phbtn")).to_have_text("Use my phone")
    one = phones(IPHONE)
    expect(page.locator("#ph-scan")).to_be_hidden()                       # used: it's gone from the screen
    expect(page.locator("#ph-list")).to_contain_text("iPhone")
    assert "#" not in one.url or one.url.endswith("#/")                       # the code isn't left in the address
    thief = browser.new_context().new_page()
    thief.goto(one.link)
    expect(thief.locator("h1")).to_have_text("That code no longer works")
    thief.context.close()
    phones(ANDROID)
    expect(page.locator("#ph-list")).to_contain_text("Android phone")
    page.keyboard.press("Escape")
    expect(page.locator("#phbtn")).to_have_text("Phone access is on (2)")
    page.locator("#phbtn").click()
    page.locator("#ph-off").click()
    expect(page.locator("#phbtn")).to_have_text("Use my phone")
    one.locator(".short").first.tap()
    expect(one.locator("#offline")).to_be_visible()


def test_a_code_stops_working_when_the_dialog_closes(tool, page: Page, browser):
    page.goto(tool.url)
    page.locator("#phbtn").click()
    link = code_on(page)
    page.keyboard.press("Escape")
    expect(page.locator("#phdlg")).to_be_hidden()
    wait_until(lambda: page.evaluate("fetch('/api/phone').then(r => r.json())")["waiting"] is None, what="the code")
    late = browser.new_context().new_page()
    late.goto(link)
    expect(late.locator("h1")).to_have_text("That code no longer works")
    late.context.close()


def test_a_signed_out_phone_is_shown_how_to_sign_in(tool, page: Page, phones):
    m = phones()
    page.locator("#ph-list .lnk").focus()
    page.wait_for_timeout(2500)                                           # it is asked for every second
    expect(page.locator("#ph-list .lnk")).to_be_focused()                # so a click or Enter finds it
    page.locator("#ph-list .lnk").click()
    m.locator(".short").first.tap()
    expect(m.locator("h1")).to_have_text("Sign in")
    expect(m.locator("body")).not_to_contain_text("demo")


# ---------------------------------------------------------------- picking
def test_watch_accept_and_skip_with_the_buttons(tool, phone: Page):
    m = phone
    open_short(m)
    expect(m.locator("#p-n")).to_have_text("Triple · M4A1, M67")
    m.locator("#screen").tap()
    wait_until(lambda: m.evaluate("!pv.paused && pv.currentTime > 7.2"), what="the moment to play")
    assert m.evaluate("pv.playsInline && !document.fullscreenElement")         # in the page
    m.locator("#accept").tap()
    expect(m.locator("#p-n")).to_have_text("Single · SCW-10")
    wait_until(lambda: m.evaluate("!pv.paused && pv.currentTime > 7.1"), what="the next one to play by itself")
    m.locator("#skip").tap()
    expect(m.locator("#p-n")).to_have_text("Quad · B36A4, M4A1")
    expect(m.locator("#u-text")).to_have_text("Skipped Single · SCW-10")
    assert cuts(tool) == ["7"] and len((tool.short / "skipped.txt").read_text().split()) == 1
    m.locator("#u-go").tap()
    expect(m.locator("#p-n")).to_have_text("Single · SCW-10")
    m.locator("#u-go").tap()
    expect(m.locator("#p-n")).to_have_text("Triple · M4A1, M67")
    expect(m.locator("#undo")).to_be_hidden()
    assert cuts(tool) == [] and not (tool.short / "skipped.txt").read_text().split()


def test_star_streak_and_posted_on_the_card(tool, page: Page, phone: Page):
    m, f = phone, tool.root / "moments.csv"
    first = read_csv(f)[0]["id"]
    shutil.copytree(tool.short, tool.root / "shorts" / "friday")
    page.goto(tool.url + "short/demo/")
    expect(page.locator(".card")).to_have_count(3)
    page.evaluate("""async id => { for (const [url, body] of [['/short/friday/api/accept', {id}], ['/api/posted', {short: 'friday'}]])
        await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}); }""", first)
    m.locator(".short[data-name=demo]").tap()
    expect(m.locator("#p-n")).to_have_text("Triple · M4A1, M67")
    expect(m.locator("#p-s")).to_contain_text("· streak of 4")                 # with the single after it
    expect(m.locator("#p-w")).to_have_text("Posted in friday")
    star = m.locator("#star")
    expect(star).to_have_attribute("aria-pressed", "false")
    star.tap()
    expect(star.locator(".i-star-on")).to_be_visible()
    wait_until(lambda: first in (tool.root / "stars.txt").read_text(encoding="utf-8") if (tool.root / "stars.txt").exists() else False, what="the star")
    assert m.evaluate("pv.paused") and cuts(tool) == []                        # it neither plays nor picks
    page.evaluate("window.dispatchEvent(new Event('focus'))")                  # back at the PC
    expect(page.locator(".star[aria-pressed=true]")).to_have_count(1)
    m.reload()
    expect(star).to_have_attribute("aria-pressed", "true")
    star.tap()
    wait_until(lambda: first not in (tool.root / "stars.txt").read_text(encoding="utf-8"), what="the star to go")
    expect(star.locator(".i-star")).to_be_visible()
    m.locator("#skip").tap()
    expect(m.locator("#p-n")).to_contain_text("Single")
    m.locator("#skip").tap()
    expect(m.locator("#p-n")).to_contain_text("Quad")                          # a streak of its own four: nothing to add
    expect(m.locator("#p-s")).not_to_contain_text("streak")
    expect(m.locator("#p-w")).to_have_text("")


@pytest.mark.parametrize("size", ["iPhone SE (1st)", "iPhone 14"])
def test_a_card_with_every_note_keeps_the_buttons_in_view(phones, size):
    m = phones()
    m.set_viewport_size(dict(zip(("width", "height"), SIZES[size])))
    open_short(m)
    m.evaluate("Object.assign(S.moments[0], {streak: 12, posted_in: ['friday'], used_in: ['monday-multi-kills', 'b36a4-only'], unsure: true}); now = null; render()")
    expect(m.locator("#p-s")).to_contain_text("· streak of 12")
    expect(m.locator("#p-w")).to_have_text("Posted in friday, used in monday-multi-kills, b36a4-only · weapon uncertain")
    assert m.evaluate("document.documentElement.scrollWidth <= innerWidth && $('accept').getBoundingClientRect().bottom <= $('tabs').getBoundingClientRect().top")
    box = m.evaluate("(r => [r.width, r.height])($('star').getBoundingClientRect())")
    assert min(box) >= 44


def test_the_next_moment_waits_for_the_card_to_be_gone(tool, phone: Page):
    """Also when the PC answers at once: its text isn't on the card that flies off, which can't be swiped yet."""
    m = phone
    open_short(m)
    shown = m.locator("#p-n").text_content()
    assert m.evaluate("decide(true); render(); [card.className, $('p-n').textContent]") == ["away", shown]
    expect(m.locator("#p-n")).to_have_text("Single · SCW-10")
    assert m.evaluate("card.className") == ""


def test_swiping(tool, phone: Page):
    m = phone
    open_short(m)
    name, shown = m.locator("#p-n"), m.evaluate("history.length")
    expect(name).to_have_text("Triple · M4A1, M67")
    swipe(m, 200, 230, steps=20)                      # not far
    swipe(m, 200, 210, y=150, y1=400)                 # up and down
    swipe(m, 200, 340, end="touchCancel")             # the phone took it for a gesture of its own
    for a, b in ((5, 300), (m.viewport_size["width"] - 5, 60)):     # from the edge: the browser's back and forward
        swipe(m, a, b)
    m.wait_for_timeout(300)
    expect(name).to_have_text("Triple · M4A1, M67")
    assert m.evaluate("card.style.transform") == "" and cuts(tool) == []
    swipe(m, 120, 300)
    expect(name).to_have_text("Single · SCW-10")
    swipe(m, 300, 100)
    expect(name).to_have_text("Quad · B36A4, M4A1")
    expect(m.locator("#u-text")).to_have_text("Skipped Single · SCW-10")
    assert cuts(tool) == ["7"]
    assert m.evaluate("history.length") == shown and "/pick" in m.url      # still here
    m.locator("#accept").tap()
    expect(m.locator("#picked")).to_contain_text("All moments looked at")
    wait_until(lambda: len(cuts(tool)) == 2, what="the last one")


def test_the_browsers_back_gesture_is_kept_off(phones):
    """Chrome's: by CSS. Safari's, from the edge: the touch is refused, and there's nothing to go back to."""
    m = phones(IPHONE)
    before = m.evaluate("history.length")
    open_short(m)
    m.locator("[data-tab=cuts]").tap()
    m.locator("[data-tab=pick]").tap()
    assert m.evaluate("history.length") == before
    assert m.evaluate("getComputedStyle(document.documentElement).overscrollBehaviorX") == "none"
    assert m.evaluate("getComputedStyle(card).touchAction") == "pan-y"
    refused = """x => { const t = new Touch({identifier: 1, target: card, clientX: x, clientY: 200});
        return !card.dispatchEvent(new TouchEvent('touchstart', {touches: [t], cancelable: true, bubbles: true})); }"""
    assert m.evaluate(refused, 4) and m.evaluate(refused, 390) and not m.evaluate(refused, 200)


def test_androids_back_button_goes_to_the_list(phones):
    m = phones(ANDROID)
    open_short(m, "cuts")
    m.go_back()
    expect(m.locator(".short")).to_be_visible()
    open_short(m, "video")
    m.locator("#back").tap()
    expect(m.locator(".short")).to_be_visible()


# ---------------------------------------------------------------- the cut list
def accept_all(m: Page):
    for left in (3, 2, 1):
        expect(m.locator("#n-pick")).to_have_text(str(left))
        m.locator("#accept").tap()
        m.wait_for_timeout(250)


def test_order_and_remove(tool, phone: Page):
    m = phone
    open_short(m)
    accept_all(m)
    m.locator("[data-tab=cuts]").tap()
    names = m.locator(".cut .n")
    expect(names).to_have_text(["1. Triple", "2. Single", "3. Quad"])
    grips = [g.bounding_box() for g in m.locator(".grip").all()]
    x = int(grips[0]["x"] + 20)
    swipe(m, x, x, int(grips[0]["y"] + 30), int(grips[2]["y"] + 45))        # the first to the end
    expect(names).to_have_text(["1. Single", "2. Quad", "3. Triple"])
    wait_until(lambda: cuts(tool) == ["37", "17", "7"], what="the new order")
    m.wait_for_timeout(400)                       # Chrome takes no tap right after a drag
    m.locator(".cut .open").first.tap()
    wait_until(lambda: m.evaluate("!cv.paused && cv.currentTime > 7.1"), what="the cut to play")
    m.get_by_role("button", name="Move down").tap()
    expect(names).to_have_text(["1. Quad", "2. Single", "3. Triple"])
    m.get_by_role("button", name="Remove cut 1").tap()
    expect(names).to_have_text(["1. Single", "2. Triple"])
    assert cuts(tool) == ["37", "7"]
    m.locator("#u-go").tap()
    expect(names).to_have_text(["1. Quad", "2. Single", "3. Triple"])
    m.locator("#u-go").tap()
    m.locator("#u-go").tap()
    expect(names).to_have_text(["1. Triple", "2. Single", "3. Quad"])
    assert cuts(tool) == ["7", "37", "17"]


def test_a_review_page_open_on_the_pc_follows_the_phone(tool, page: Page, phones):
    m = phones()
    open_short(m)
    page.goto(tool.url + "short/demo/")
    expect(page.locator(".card")).to_have_count(3)
    m.locator("#accept").tap()
    wait_until(lambda: cuts(tool) == ["7"], what="the cut")
    # Not told yet, it saves its own, older cut list: refused, and it shows how things are.
    page.evaluate("S.cutlist = []; saveCut()")
    expect(page.locator("#status")).to_contain_text("on your phone")
    expect(page.locator("#nl")).to_have_text("(1)")
    assert cuts(tool) == ["7"]
    expect(m.locator("#p-left")).to_contain_text("2 left")                   # a tap before the next one shows isn't for it
    m.locator("#accept").tap()
    wait_until(lambda: len(cuts(tool)) == 2, what="the second cut")
    page.evaluate("window.dispatchEvent(new Event('focus'))")                # back at the PC
    expect(page.locator("#nl")).to_have_text("(2)")
    page.evaluate("saveCut()")                                               # and its own changes are saved again
    expect(page.locator("#status")).to_have_text("Saved")
    # A look saved on the phone isn't undone by a style change of a page that doesn't know it yet.
    m.locator("[data-tab=video]").tap()
    m.locator("#b-look").tap()
    switch(m, COUNTER)
    m.locator("#bar-go").tap()
    expect(m.locator("#b-go")).to_be_visible()
    page.evaluate("own.changes = {punch_in: {enabled: true}}; saveStyle()")
    expect(page.locator("#status")).to_contain_text("on your phone")
    text = (tool.short / "style.yaml").read_text(encoding="utf-8")
    assert "kill_counter" in text and "punch_in" not in text


def test_a_second_tap_while_the_card_leaves_decides_nothing(tool, phone: Page):
    """Skip, then Accept before the next moment showed, with the PC's answer in between: skipped and in the short."""
    m = phone
    open_short(m)
    expect(m.locator("#p-left")).to_contain_text("3 left")
    sent = m.evaluate("""async () => {
        const paths = [], real = window.fetch;
        window.fetch = (u, o) => { if (o && o.method === 'POST') paths.push(String(u)); return real(u, o); };
        const later = window.setTimeout;
        let leaves; window.setTimeout = (f, ms) => ms === 180 ? (leaves = f, 0) : later(f, ms);      // the card is on its way
        $('skip').click();
        window.setTimeout = later;
        while (onTheirWay.size) await new Promise(go => later(go, 10));                              // the PC has answered
        $('accept').click();
        leaves();
        await line;
        return paths;
    }""")
    assert [p.split("/")[-1] for p in sent] == ["skip"]
    expect(m.locator("#p-left")).to_contain_text("2 left")
    assert cuts(tool) == []
    m.locator("#accept").tap()                                        # and the next one is decided as ever
    wait_until(lambda: len(cuts(tool)) == 1, what="the cut")


def test_renaming_a_short(tool, phone: Page):
    m, new = phone, tool.short.with_name("Friday night")
    with_video(tool)
    (tool.root / "shorts" / "taken").mkdir()
    shutil.copy(tool.short / "recipe.yaml", tool.short.with_name("taken"))
    expect(m.locator("#ren")).to_be_hidden()                          # the list has no name to change
    open_short(m, "cuts")
    dlg, field = m.locator("#ren-dlg"), m.locator("#ren-name")
    m.locator("#ren").tap()
    expect(field).to_be_focused()
    expect(field).to_have_value("demo")
    field.fill(" ")
    expect(m.locator("#ren-go")).to_be_disabled()
    m.locator("#ren-no").tap()
    expect(dlg).to_be_hidden()
    m.locator("#ren").tap()
    for bad, says in (("taken", "already a short"), ("a/b", "can't be a short's name")):
        field.fill(bad)
        m.locator("#ren-go").tap()
        expect(m.locator("#ren-err")).to_contain_text(says)
    assert tool.short.is_dir()
    field.fill("Friday night")
    field.press("Enter")
    expect(dlg).to_be_hidden()
    expect(m.locator("h1")).to_have_text("Friday night")
    expect(m.locator(".cut")).to_have_count(1)                        # still at its cuts
    assert m.url.endswith("#/s/Friday%20night/cuts") and (new / "Friday night.mp4").is_file() and not tool.short.exists()
    m.locator("[data-tab=pick]").tap()                                # and everything goes on under the new name
    m.locator("#accept").tap()
    wait_until(lambda: len(read_csv(new / "cutlist.csv")) == 2, what="the second cut")

    # From the video: it goes on there, and a title typed just before comes along.
    m.locator("[data-tab=video]").tap()
    expect(m.locator("#t-title")).to_have_value(re.compile("Battlefield 6"))
    m.locator("#t-title").fill("Mine")
    m.locator("#ren").tap()
    field.fill("taken")
    m.locator("#ren-go").tap()
    expect(m.locator("#ren-err")).to_be_visible()
    wait_until(lambda: m.evaluate("$('built').readyState > 0"), what="the video to be back")
    field.fill("late")
    m.locator("#ren-go").tap()
    expect(m.locator("h1")).to_have_text("late")
    wait_until(lambda: m.evaluate("$('built').src.includes('/video/late.mp4') && $('built').readyState > 0"), what="the video")
    expect(m.locator("#t-title")).to_have_value("Mine")
    assert json.loads((tool.short.with_name("late") / "upload.json").read_text(encoding="utf-8")) == {"title": "Mine"}
    m.reload()
    expect(m.locator("h1")).to_have_text("late")
    m.locator("#back").tap()
    expect(m.locator(".short .n").filter(has_text="late")).to_have_count(1)


def test_the_thumbnail_goes_along_with_a_new_name(tool, phones):
    m = phones(ANDROID)
    with_video(tool)
    open_short(m, "video")
    text, new = m.locator("#th-text"), tool.short.with_name("Friday night")
    expect(m.locator("#th-save")).to_be_enabled()
    expect(text).to_have_value("demo")

    def rename(to: str):
        m.locator("#ren").tap()
        m.locator("#ren-name").fill(to)
        m.locator("#ren-go").tap()
        expect(m.locator("h1")).to_have_text(to)
    # A change the PC didn't get, then another name: it's saved with that one. The text is still the short's name.
    m.route("**/api/thumbnail", lambda r: r.abort())
    m.locator("#th-size").fill("200")
    rename("Friday night")
    m.unroute("**/api/thumbnail")
    wait_until(lambda: (new / "thumbnail.json").exists(), 15, "the size")
    assert json.loads((new / "thumbnail.json").read_text(encoding="utf-8"))["size"] == 200
    expect(text).to_have_value("Friday night", timeout=15_000)
    expect(m.locator("#th-save")).to_be_enabled()
    # The PC has this one: it goes with the folder.
    text.fill("Mine")
    expect(m.locator("#th-says")).to_have_text("Saved")
    rename("late")
    expect(text).to_have_value("Mine")
    with m.expect_download() as d:
        m.locator("#th-save").tap()
    assert d.value.suggested_filename == "late-thumbnail.jpg"


# ---------------------------------------------------------------- the video
def test_build_cancel_watch_save_and_copy(tool, phone: Page):
    m = phone
    open_short(m, "video")
    expect(m.locator("#b-go")).to_be_disabled()
    m.locator("[data-tab=pick]").tap()
    accept_all(m)
    m.locator("[data-tab=video]").tap()
    m.locator("#b-go").tap()
    m.locator("#b-cancel").tap()
    expect(m.locator("#b-text")).to_contain_text("Not built yet")
    assert not list(tool.short.glob("*.mp4")) and not (tool.root / "work" / "build" / "demo").exists()
    m.locator("#b-go").tap()
    expect(m.locator("#b-text")).to_contain_text("Building")
    expect(m.locator("#built")).to_be_visible(timeout=180_000)      # with other tests running on every core
    m.evaluate("$('built').play()")
    wait_until(lambda: m.evaluate("$('built').currentTime > 0.3"), what="the video to play")
    assert m.evaluate("$('built').playsInline && !document.fullscreenElement && !document.webkitFullscreenElement")

    apple = "iPhone" in m.evaluate("navigator.userAgent")
    expect(m.locator("#steps")).to_contain_text("Save Video" if apple else "gallery")
    expect(m.locator("#steps")).not_to_contain_text("gallery" if apple else "Files")
    with m.expect_download() as d:
        m.locator("#save").tap()
    assert d.value.suggested_filename == "demo.mp4" and d.value.path().stat().st_size == (tool.short / "demo.mp4").stat().st_size

    expect(m.locator("#t-title")).to_have_value(re.compile("Battlefield 6"))
    for what in ("title", "desc"):
        b = m.locator(f"[data-copy=t-{what}]")
        b.tap()
        expect(b).to_have_text("Copied")
        # Pasted into a field, as on YouTube's page.
        m.evaluate("document.body.insertAdjacentHTML('beforeend', '<textarea id=paste></textarea>')")
        m.locator("#paste").focus()
        m.keyboard.press("ControlOrMeta+v")
        assert m.locator("#paste").input_value() == m.locator(f"#t-{what}").input_value() != ""
        m.evaluate("$('paste').remove()")


def with_video(tool):
    """A short with a cut and a film, without the wait for a build."""
    from dev.synthetic import make_clip
    call(tool.url + "short/demo/api/accept", {"id": call(tool.url + "short/demo/api/state")[1]["candidates"][0]["id"]})
    make_clip(tool.short / "demo.mp4", 1, ["demo"])


def test_changing_the_title_and_description(tool, page: Page, phone: Page):
    m, f = phone, tool.short / "upload.json"
    with_video(tool)
    kept = lambda: json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}  # noqa: E731
    page.goto(tool.url + "short/demo/#video")
    title, desc = m.locator("#t-title"), m.locator("#t-desc")
    open_short(m, "video")
    expect(title).to_have_value(re.compile("Battlefield 6"))
    expect(m.locator("#t-title-n")).to_have_text(re.compile(r"^\d+ / 100$"))
    expect(m.locator("#t-title-again")).to_be_hidden()
    suggested = title.input_value()

    title.tap()
    title.fill("My title")
    expect(m.locator("#t-title-n")).to_have_text("Saved · 8 / 100")
    assert kept() == {"title": "My title"}
    title.press("Enter")                                      # done, not a second line
    expect(title).to_have_value("My title")
    expect(title).not_to_be_focused()
    page.evaluate("window.dispatchEvent(new Event('focus'))")                # the PC's page, left open, follows
    expect(page.locator("#up-title")).to_have_value("My title")

    desc.fill("Line one\nLine two")                           # and at once to another page: saved all the same
    m.locator("[data-tab=cuts]").tap()
    wait_until(lambda: kept() == {"title": "My title", "description": "Line one\nLine two"}, what="the description")
    m.reload()
    m.locator("[data-tab=video]").tap()
    expect(title).to_have_value("My title")
    expect(desc).to_have_value("Line one\nLine two")

    title.fill("x" * 101)
    expect(m.locator("#t-title-n")).to_have_text(re.compile("101 / 100: too long"))
    m.locator("#t-title-again").tap()
    assert "Replace your title?" in answer(m)
    expect(title).to_have_value(suggested)
    expect(m.locator("#t-title-again")).to_be_hidden()
    expect(desc).to_have_value("Line one\nLine two")
    wait_until(lambda: kept() == {"description": "Line one\nLine two"}, what="the suggested title")


IDEA = re.compile(r"^Idea [ABC] of Batch \w+$")


@pytest.fixture
def engine(tmp_path, monkeypatch):
    """The stand-in for the language model. Asked for before `phone`, whose tool it is for."""
    from dev.synthetic import fake_titles
    monkeypatch.setenv("BF6_TITLES", str(fake_titles(tmp_path / "titles")))
    return next((tmp_path / "titles").glob("engine-*"))


def test_the_dice_and_back(engine, tool, page: Page, phone: Page):
    m = phone
    with_video(tool)
    page.goto(tool.url + "short/demo/")                       # not its Video tab: that asks for a title by itself
    open_short(m, "video")
    title, dice, back = m.locator("#t-title"), m.locator("#tt-dice"), m.locator("#tt-back")
    expect(title).to_have_value(re.compile("Battlefield 6"))
    expect(dice).to_be_enabled()
    expect(back).to_be_disabled()
    (engine / "slow").write_text("1.5")
    title.fill("My title")
    dice.tap()                                                # before it was saved
    expect(m.locator("#t-title-n")).to_contain_text("Writing titles…")
    expect(title).not_to_be_editable()
    expect(dice).to_be_disabled()
    expect(title).to_have_value(IDEA)
    expect(title).to_be_editable()
    expect(m.locator("#t-title-n")).to_have_text(re.compile(r"^\d+ / 100$"))
    first = title.input_value()
    page.evaluate("window.dispatchEvent(new Event('focus'))")                # the PC's page, left open, follows
    expect(page.locator("#up-title")).to_have_value(first)
    back.tap()
    expect(title).to_have_value("My title")
    dice.tap()
    expect(title).to_have_value(first)
    dice.tap()
    expect(title).not_to_have_value(first)
    expect(title).to_have_value(IDEA)
    m.reload()
    expect(title).to_have_value(IDEA)

    # What went wrong is said once, not when the short is opened later.
    (engine / "fails").touch()
    for _ in range(3):
        expect(dice).to_be_enabled()
        dice.tap()
        m.wait_for_function("() => !rolling && jobOf(texts).state !== 'running'")
    expect(m.locator("#tt-err")).to_contain_text("The language model's program failed")
    expect(dice).to_be_enabled()
    m.reload()
    expect(dice).to_be_enabled()
    expect(m.locator("#tt-err")).to_be_hidden()


def test_no_dice_without_the_language_model(tool, phones):
    m = phones()
    with_video(tool)
    open_short(m, "video")
    expect(m.locator("#t-title")).to_have_value(re.compile("Battlefield 6"))
    for b in ("#tt-dice", "#tt-back"):
        expect(m.locator(b)).to_be_hidden()


def test_what_is_typed_while_the_pc_does_not_answer_is_saved_later(tool, phone: Page):
    m = phone
    with_video(tool)
    open_short(m, "video")
    title = m.locator("#t-title")
    expect(title).to_have_value(re.compile("Battlefield 6"))
    m.route("**/api/**", lambda r: r.abort())
    title.fill("Typed on the stairs")
    expect(m.locator("#t-title-n")).to_contain_text("Not saved yet")
    expect(m.locator("#offline")).to_be_visible()
    m.unroute("**/api/**")
    expect(m.locator("#t-title-n")).to_contain_text("Saved ·", timeout=15_000)
    expect(title).to_have_value("Typed on the stairs")
    assert json.loads((tool.short / "upload.json").read_text(encoding="utf-8")) == {"title": "Typed on the stairs"}


def test_the_thumbnail(tool, page: Page, phone: Page):
    import base64
    import cv2
    import numpy as np
    m, f = phone, tool.short / "thumbnail.json"
    with_video(tool)
    kept = lambda: json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}  # noqa: E731
    page.goto(tool.url + "short/demo/#video")
    expect(page.locator("#th-text")).to_have_value("demo")
    open_short(m, "video")
    text, save = m.locator("#th-text"), m.locator("#th-save")
    expect(text).to_have_value("demo")                                    # the short's name
    expect(save).to_be_enabled()
    expect(m.locator("#th-font option")).to_have_count(7)
    drawn = lambda: m.evaluate("$('th-canvas').toDataURL()")  # noqa: E731
    before = drawn()
    text.fill("WWWWW")
    m.locator("#th-position").select_option("bottom")
    m.locator("#th-background").fill("#7a3b12")
    m.locator("#th-font").select_option("Anton")
    wait_until(lambda: drawn() != before, what="the picture to follow")
    expect(m.locator("#th-says")).to_have_text("Saved")
    wait_until(lambda: {k: kept().get(k) for k in ("text", "position", "background", "font")} == {
        "text": "WWWWW", "position": "bottom", "background": "#7a3b12", "font": "Anton"}, what="the thumbnail")
    page.evaluate("window.dispatchEvent(new Event('focus'))")               # the PC's page, left open, follows
    expect(page.locator("#th-text")).to_have_value("WWWWW")

    # The file: YouTube's recommended size, with the text where the preview has it.
    apple = "iPhone" in m.evaluate("navigator.userAgent")
    if apple:
        save.tap()
        expect(m.locator("#th-pic")).to_be_visible()
        expect(m.locator("#th-steps")).to_contain_text("Save to Photos")
        data = base64.b64decode(m.locator("#th-pic").get_attribute("src").split(",", 1)[1])
    else:
        with m.expect_download() as d:
            save.tap()
        assert d.value.suggested_filename == "demo-thumbnail.jpg"
        expect(m.locator("#th-steps")).to_contain_text("Download")
        expect(m.locator("#th-pic")).to_be_hidden()
        data = d.value.path().read_bytes()
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    tall = img.shape[0] > img.shape[1]
    assert img.shape[:2] == ((3840, 2160) if tall else (2160, 3840))
    rows = np.flatnonzero((abs(img.astype(int) - [0x12, 0x3b, 0x7a]).max(axis=2) < 12).sum(axis=1) > 400) / img.shape[0]
    assert len(rows) and 0.6 < rows[0] and rows[-1] < 0.88

    # Changed after: the picture made before is gone, not saved by mistake.
    text.fill("Later")
    expect(m.locator("#th-made")).to_be_hidden()
    m.locator("[data-tab=cuts]").tap()                                     # at once to another page: saved all the same
    wait_until(lambda: kept()["text"] == "Later", what="the text")


def test_picking_the_thumbnails_frame(tool, page: Page, phone: Page):
    m, f = phone, tool.short / "thumbnail.json"
    with_video(tool)
    kept = lambda: json.loads(f.read_text(encoding="utf-8")).get("frame") if f.exists() else None  # noqa: E731
    page.goto(tool.url + "short/demo/#video")
    expect(page.locator("#upthumbsub")).to_contain_text("the biggest moment's last kill")
    open_short(m, "video")
    at, save = m.get_by_role("slider", name="Frame"), m.locator("#th-save")
    expect(save).to_be_enabled()
    expect(m.locator(".fstrip img")).to_have_js_property("naturalWidth", 1080, timeout=30000)      # ten pictures: seconds on a busy PC
    strip = m.locator(".fstrip")
    strip.scroll_into_view_if_needed()
    box = strip.bounding_box()
    assert at.bounding_box()["height"] == pytest.approx(box["height"] + 8, abs=1)          # the bar is as tall as the strip
    assert box["height"] >= 44 and box["x"] >= 0 and box["x"] + box["width"] <= m.viewport_size["width"]
    drawn = lambda: m.evaluate("$('th-canvas').toDataURL()")  # noqa: E731
    before = drawn()
    # A finger that scrolls the page over the strip picks nothing; a tap anywhere does.
    m.evaluate("""() => { const s = document.querySelector('.fstrip'), b = s.getBoundingClientRect(), x = b.left + 9, y = b.top + 9;
        s.setPointerCapture = () => {};
        for (const [t, dy] of [['down', 0], ['move', 3], ['cancel', 3], ['move', 9]])
          s.dispatchEvent(new PointerEvent('pointer' + t, {pointerId: 7, isPrimary: true, pointerType: 'touch', clientX: x, clientY: y + dy, bubbles: true, cancelable: true}));
        delete s.setPointerCapture; }""")
    expect(m.locator("#th-says")).to_have_text("")
    expect(m.locator("#th-from")).to_have_text("The biggest moment's last kill")
    strip.tap(position={"x": box["width"] * 0.2, "y": box["height"] / 2})
    expect(m.locator("#th-from")).to_have_text("The frame you picked")
    expect(m.locator("#th-says")).to_have_text("Saved")
    wait_until(lambda: drawn() != before, what="the picture to follow")
    expect(save).to_be_enabled()
    was = kept()["t"]
    for _ in range(3):                                                      # quickly: the last one counts
        m.get_by_role("button", name="A little later").tap()
    expect(save).to_be_disabled()                                           # not the picture of before by mistake
    wait_until(lambda: abs(kept()["t"] - was - 0.15) < 0.01, what="the frame")
    expect(save).to_be_enabled()
    page.evaluate("window.dispatchEvent(new Event('focus'))")               # the PC's page, left open, follows
    expect(page.locator("#upthumbsub")).to_contain_text("the frame you picked")

    # Its cut is taken out on the PC meanwhile: the phone says so, and shows the suggested one.
    cut = call(tool.url + "short/demo/api/state")[1]["cutlist"][0]
    call(tool.url + "short/demo/api/cutlist", {"items": [{**cut, "out": cut["in"] + 0.5}]})
    m.get_by_role("button", name="A little later").tap()
    expect(m.locator("#problem")).to_contain_text("isn't in it any more")
    expect(m.locator("#th-from")).to_have_text("The biggest moment's last kill")
    expect(save).to_be_enabled()


def test_a_thumbnail_in_a_font_of_the_pc(tool, phones):
    with_video(tool)
    call(tool.url + "short/demo/api/thumbnail-text", {"font": "Nope Sans", "face": "NopeSans-Bold"})
    m = phones(IPHONE)
    open_short(m, "video")
    expect(m.locator("#th-note")).to_have_text("Nope Sans is a font of your PC. Here the thumbnail is made in Roboto.")
    expect(m.locator("#th-font")).to_have_value("Nope Sans")
    m.locator("#th-size").fill("200")
    expect(m.locator("#th-says")).to_have_text("Saved")
    kept = json.loads((tool.short / "thumbnail.json").read_text(encoding="utf-8"))
    assert (kept["font"], kept["face"], kept["size"]) == ("Nope Sans", "NopeSans-Bold", 200)
    m.locator("#th-font").select_option("Anton")
    expect(m.locator("#th-note")).to_have_text("")


def test_a_thumbnail_changed_while_the_pc_does_not_answer_is_saved_later(tool, phones):
    with_video(tool)
    m = phones(ANDROID)
    open_short(m, "video")
    expect(m.locator("#th-save")).to_be_enabled()
    m.route("**/api/**", lambda r: r.abort())
    m.locator("#th-text").fill("On the stairs")
    expect(m.locator("#th-says")).to_have_text("Not saved yet")
    m.unroute("**/api/**")
    expect(m.locator("#th-says")).to_have_text("Saved", timeout=15_000)
    expect(m.locator("#th-text")).to_have_value("On the stairs")
    assert json.loads((tool.short / "thumbnail.json").read_text(encoding="utf-8"))["text"] == "On the stairs"


# What the browser shows of the page, its own bars taken off. The two phones above are 393x659 and 412x839.
SIZES = {"iPhone SE (1st)": (320, 454), "iPhone SE": (375, 553), "iPhone 14": (390, 664), "iPhone 17": (402, 681),
         "iPhone Pro Max": (440, 763), "Galaxy S": (360, 647), "Pixel": (412, 732), "Galaxy A": (480, 900),
         "iPhone on its side": (844, 340), "Android on its side": (800, 300)}


@pytest.mark.parametrize("size", SIZES)
def test_it_fits_common_phones(engine, tool, phones, size):
    """Nothing sticks out sideways, every button can be reached, and Undo covers neither Accept nor Skip."""
    width, height = SIZES[size]
    m = phones(ANDROID if size.startswith(("Galaxy", "Pixel", "Android")) else IPHONE)
    m.set_viewport_size({"width": width, "height": height})
    fits = "document.documentElement.scrollWidth <= innerWidth"
    assert m.evaluate(fits)
    with_video(tool)
    open_short(m)
    m.locator("[data-tab=pick]").tap()
    m.locator("#accept").tap()
    expect(m.locator("#undo")).to_be_visible()
    assert m.evaluate(fits)
    if height >= 553:
        for b in ("#accept", "#skip"):
            box = m.locator(b).bounding_box()
            assert 0 <= box["x"] and box["x"] + box["width"] <= width
            assert box["y"] + box["height"] <= m.locator("#undo").bounding_box()["y"]
    for t in ("cuts", "video"):
        m.locator(f"[data-tab={t}]").tap()
        assert m.evaluate(fits)
    expect(m.locator("#th-save")).to_be_enabled()
    assert m.evaluate(fits)
    for el in m.locator(".titles button").all():
        box = el.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width and box["width"] >= 44 and box["height"] >= 44
    m.locator(".fstrip").tap()                                    # a frame picked: the button to go back is there too
    expect(m.get_by_role("button", name="Suggested frame")).to_be_visible()
    for el in m.locator("#th-body :is(canvas, textarea, select, input, button)").all():
        box = el.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width and box["width"] >= 44
    m.locator("#ren").tap()
    box = m.locator("#ren-go").bounding_box()
    assert m.evaluate(fits) and box["x"] + box["width"] <= width and box["y"] + box["height"] <= height
    m.locator("#ren-no").tap()
    m.locator("#b-look").tap()                    # and how it looks, with every option there is
    expect(m.locator("#film")).to_be_visible()
    m.evaluate("L.watermark.text = 'rats3g'; StyleForm.fill(L.data); $('l-all').open = true")
    for s in ("s-tc", "s-kc", "s-pi"):
        m.locator(f".sw:has([data-for={s}])").tap()
    m.locator("#s-wm").tap()
    expect(m.locator("#s-wmo")).to_be_visible()
    assert m.evaluate(fits) and m.evaluate("innerWidth") == width
    box = m.locator("#bar-go").bounding_box()
    assert box["x"] + box["width"] <= width and box["y"] + box["height"] <= height
    m.evaluate("L = null; go('#/new')")
    expect(m.locator("#bar-go")).to_be_enabled()
    assert m.evaluate(fits)


# ---------------------------------------------------------------- a sequel
def hold(m: Page, el, ms: int = 700, move: int = 0):
    """A finger that stays on el, or moves up a little first."""
    b, s = wait_until(el.bounding_box, what="the short"), m.context.new_cdp_session(m)      # (the list may just be drawn again)
    x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
    s.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    if move:
        s.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": y - move}]})
    m.wait_for_timeout(ms)
    s.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    m.wait_for_timeout(100)


def test_a_sequel_under_the_built_video(tool, phone: Page):
    m = phone
    with_video(tool)
    m.reload()
    open_short(m, "video")
    expect(m.locator("#sq")).to_contain_text("2 moments left over")
    m.locator("#sq").get_by_text("Start a sequel").tap()
    expect(m.locator("#title")).to_have_text("demo 2")
    expect(m.locator("#accept")).to_be_in_viewport()
    expect(m.locator("#n-pick")).to_have_text("2")
    m.locator("#back").tap()                                # the list, not the short before
    expect(m.locator(".short")).to_have_count(2)
    # The first one leads to it now.
    m.locator('.short[data-name="demo"]').tap()
    m.locator("[data-tab=video]").tap()
    expect(m.locator("#sq")).to_contain_text("demo 2 goes on from this short")
    expect(m.locator("#sq").get_by_text("Start another")).to_be_visible()
    m.locator("#sq").get_by_text("Open demo 2").tap()
    expect(m.locator("#title")).to_have_text("demo 2")
    assert sorted(p.name for p in (tool.root / "shorts").iterdir() if p.is_dir()) == ["demo", "demo 2"]


def test_holding_a_short_in_the_list(tool, phone: Page):
    m, menu = phone, phone.locator("#menu-box")
    hold(m, m.locator(".short"))                            # not built: it says so, and the finger that lets go opens nothing
    expect(menu).to_contain_text("Build this short first")
    expect(m.locator("#title")).to_have_text("Shorts")
    m.touchscreen.tap(200, m.viewport_size["height"] - 20)              # beside it: closed
    expect(menu).to_be_hidden()
    expect(m.locator("#hold")).to_have_count(0)

    with_video(tool)
    m.reload()
    expect(m.locator("#hold")).to_be_visible()
    hold(m, m.locator(".short"), move=40)                   # scrolling
    expect(menu).to_be_hidden()
    hold(m, m.locator(".short"), ms=100)                    # a tap
    expect(m.locator("#tabs")).to_be_visible()
    m.locator("#back").tap()
    hold(m, m.locator(".short"))
    box, short = menu.bounding_box(), m.locator(".short").bounding_box()
    assert box["y"] >= short["y"] + short["height"] and box["x"] == short["x"]
    menu.get_by_text("Start a sequel").tap()
    expect(m.locator("#title")).to_have_text("demo 2")
    expect(menu).to_be_hidden()
    m.locator("#back").tap()
    expect(m.locator(".short")).to_have_count(2)
    hold(m, m.locator('.short[data-name="demo"]'))
    menu.get_by_text("Open demo 2").tap()
    expect(m.locator("#title")).to_have_text("demo 2")


def test_a_sequel_that_cannot_be_says_why(tool, phone: Page):
    m = phone
    with_video(tool)
    m.reload()
    open_short(m, "video")
    expect(m.locator("#sq").get_by_text("Start a sequel")).to_be_visible()
    # Meanwhile, on the PC (Windows refuses while the page is reading it).
    wait_until(lambda: [(tool.short / "demo.mp4").unlink()], what="the video to be free")
    m.locator("#sq").get_by_text("Start a sequel").tap()
    expect(m.locator("#problem")).to_contain_text("Build this short first")
    expect(m.locator("#done")).to_be_hidden()
    assert not (tool.root / "shorts" / "demo 2").exists()


def test_the_menu_fits_a_small_phone(tool, phones):
    m = phones(IPHONE)
    with_video(tool)
    for i in range(6):
        shutil.copytree(tool.short, tool.root / "shorts" / f"demo with a rather long name for a short {i}")
    m.set_viewport_size({"width": 320, "height": 454})
    m.reload()
    last = m.locator(".short").last
    last.scroll_into_view_if_needed()
    hold(m, last)
    b = m.locator("#menu-box").bounding_box()
    assert b["x"] >= 0 and b["x"] + b["width"] <= 320 and b["y"] >= 0 and b["y"] + b["height"] <= 454


# ---------------------------------------------------------------- a new short, and how a short looks
def own_presets(tool):
    """The owner's own recipe and style, with music from the PC."""
    (tool.root / "song.mp3").write_bytes(b"song")
    r, s = ((tool.root / d).read_text(encoding="utf-8") for d in ("recipes/all.yaml", "styles/vertical-1080p.yaml"))
    (tool.root / "recipes" / "my-m4.yaml").write_text(r.replace("weapons: any ", "weapons: [M4A1] ").replace("style: vertical-1080p", "style: my-style")
                                                      .replace("# Every kill, oldest first.", "# My M4A1."), encoding="utf-8")
    (tool.root / "styles" / "my-style.yaml").write_text(s.replace("music: null", "music: song.mp3").replace("framing: crop\n", "framing: blur\n"), encoding="utf-8")
    return {p: p.read_bytes() for d in ("recipes", "styles") for p in (tool.root / d).iterdir()}


def switch(m: Page, of: str):
    m.locator(f".sw:has({of})").tap()


COUNTER = "[data-for=s-kc]"


def test_a_new_short_from_the_phone(tool, page: Page, phone: Page):
    m, before = phone, own_presets(tool)
    m.locator("#new").tap()
    expect(m.locator("#bar-text")).to_have_text("3 moments match")
    m.locator("#w-more").tap()
    m.locator("#w-more").tap()
    m.locator("#w-more").tap()
    expect(m.locator("#bar-text")).to_have_text("1 moment matches")
    m.locator("#w-more").tap()
    expect(m.locator("#bar-text")).to_have_text("No moments match")
    expect(m.locator("#bar-go")).to_be_disabled()
    m.locator("#w-recipe").select_option("my-m4")
    expect(m.locator("#w-about")).to_have_text("My M4A1.")
    expect(m.locator(".pill")).to_have_text(re.compile("^M4A1"))
    expect(m.locator("#bar-text")).to_have_text("2 moments match")
    m.locator("#w-add").fill("scw")
    m.get_by_role("button", name="SCW-10").tap()
    expect(m.locator("#bar-text")).to_have_text("3 moments match")
    m.get_by_role("button", name="Last session").tap()
    expect(m.locator("#w-time")).not_to_be_empty()
    m.locator("#w-more").tap()
    expect(m.locator("#bar-text")).to_have_text("2 moments match")
    m.locator("#bar-go").tap()

    expect(m.locator("#film")).to_be_visible()
    expect(m.locator("#l-style")).to_have_value("my-style")                    # the recipe's
    expect(m.locator("#l-name")).to_have_value(re.compile(r"^my-m4-\d{4}-\d\d-\d\d$"))
    switch(m, COUNTER)
    m.locator("summary").tap()
    expect(m.locator("#l-form input[data-k='audio.music'], #l-form input[type=text]:not([data-k='title_cards.text']):not([data-w=text])")).to_have_count(0)
    expect(m.locator("#s-mv")).to_be_visible()
    switch(m, "#s-mu")
    expect(m.locator("#s-mv")).to_be_hidden()
    m.locator("#s-crf").fill("99")
    expect(m.locator("#bar-err")).to_have_text("Video, Quality (crf): from 0 to 51")
    expect(m.locator("#bar-go")).to_be_disabled()
    m.locator("#s-crf").fill("23")
    # Back to the first screen and here again: nothing is lost.
    m.locator("#back").tap()
    expect(m.locator("#w-kills")).to_have_text("2")
    m.locator("#bar-go").tap()
    expect(m.locator(COUNTER)).to_be_checked()
    m.locator("#l-name").fill("demo")
    m.locator("#bar-go").tap()
    expect(m.locator("#bar-err")).to_have_text("There is already a short called demo")
    m.locator("#l-name").fill("from the couch")
    page.goto(tool.url)
    expect(page.locator("#grid .short")).to_have_count(1)
    m.locator("#bar-go").tap()

    expect(m.locator("#p-n")).to_have_text("Triple · M4A1, M67")               # straight to picking
    expect(m.locator("#title")).to_have_text("from the couch")
    short = tool.root / "shorts" / "from the couch"
    text = (short / "style.yaml").read_text(encoding="utf-8")
    assert "crf: 23" in text and "music: null" in text and "kill_counter" in text
    assert "kills_min: 2" in (short / "recipe.yaml").read_text(encoding="utf-8")
    assert {p: p.read_bytes() for d in ("recipes", "styles") for p in (tool.root / d).iterdir()} == before
    expect(page.locator("#grid .short")).to_have_count(2, timeout=10_000)       # and there on the PC
    if "Android" in m.evaluate("navigator.userAgent"):
        m.go_back()
    else:
        m.locator("#back").tap()
    expect(m.locator(".short")).to_have_count(2)                               # not to the two screens


def test_weapons_are_added_by_name_and_taken_out_again(tool, phone: Page):
    m, f = phone, tool.root / "kills.csv"
    lines = f.read_text(encoding="utf-8").splitlines()
    row = next(r for r in lines if ",M4A1," in r)
    lines += [row.replace(",M4A1,", f",Gun-{i:02},") for i in range(1, 21) for _ in range(40 - i)]
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    m.locator("#new").tap()
    field, offered, pills, count = m.locator("#w-add"), m.locator("#w-list button"), m.locator(".pill"), m.locator("#bar-text")
    expect(count).to_have_text("3 moments match")
    expect(offered).to_have_count(0)                                           # no wall of buttons
    field.tap()
    expect(offered.first).to_have_text("Gun-01")                               # all of them, the most used first
    assert m.evaluate("document.documentElement.scrollWidth <= innerWidth")
    field.press_sequentially("gun1")                                           # without the dash
    expect(offered).to_have_count(10)
    assert offered.first.text_content() == "Gun-10"
    field.fill("scw 10")
    expect(offered).to_have_text(["SCW-10"])
    offered.first.tap()
    expect(pills).to_have_text([re.compile("^SCW-10")])
    expect(field).to_have_value("")
    expect(offered).to_have_count(0)
    expect(count).to_have_text("1 moment matches")
    field.fill("m4")
    field.press("Enter")                                                       # the first that matches
    expect(pills).to_have_text([re.compile("^SCW-10"), re.compile("^M4A1")])
    expect(count).to_have_text("3 moments match")
    field.fill("m4a1")                                                         # chosen already
    expect(m.locator("#w-none")).to_contain_text("matches “m4a1”")
    m.locator("#w-about").tap()                                                # half a name, and a tap elsewhere
    expect(field).to_have_value("")
    expect(pills).to_have_count(2)
    m.get_by_role("button", name="Remove M4A1").tap()
    expect(pills).to_have_text([re.compile("^SCW-10")])
    expect(count).to_have_text("1 moment matches")
    m.get_by_role("button", name="Remove SCW-10").tap()
    expect(count).to_have_text("3 moments match")                              # none chosen: any weapon
    field.fill("M67")
    m.locator("#w-about").tap()                                                # a whole name counts
    expect(pills).to_have_text([re.compile("^M67")])


def test_changing_how_a_short_looks_later(tool, phone: Page):
    m, before = phone, own_presets(tool)
    open_short(m, "video")
    m.locator("#b-look").tap()
    expect(m.locator("#film")).to_be_visible()
    expect(m.locator("#l-named")).to_be_hidden()
    switch(m, "[data-for=s-tc]")
    m.locator("#l-style").select_option("my-style")                            # with what was changed here
    expect(m.locator("#s-mu")).to_be_checked()
    expect(m.locator("[data-for=s-tc]")).to_be_checked()
    m.locator("#bar-go").tap()
    expect(m.locator("#b-go")).to_be_visible()
    assert "/video" in m.url
    assert "enabled: true" in (tool.short / "style.yaml").read_text(encoding="utf-8")
    assert "style: my-style" in (tool.short / "recipe.yaml").read_text(encoding="utf-8")
    m.locator("#b-look").tap()
    expect(m.locator("[data-for=s-tc]")).to_be_checked()
    m.locator("summary").tap()
    m.locator("#s-tcs").fill("90")
    m.get_by_role("button", name="Reset text size").tap()
    expect(m.locator("#s-tcs")).to_have_value("48")
    switch(m, COUNTER)
    m.locator("#back").tap()
    assert answer(m, yes=False).startswith("Leave without saving?")
    expect(m.locator("#film")).to_be_visible()
    m.locator("#back").tap()
    answer(m)
    expect(m.locator("#b-go")).to_be_visible()
    assert "kill_counter" not in (tool.short / "style.yaml").read_text(encoding="utf-8")
    assert {p: p.read_bytes() for d in ("recipes", "styles") for p in (tool.root / d).iterdir()} == before


# How many pixels of the preview differ from the ones before.
PIXELS = "[...$('lc').getContext('2d').getImageData(0, 0, $('lc').width, $('lc').height).data]"


def test_the_preview_follows_the_options(tool, phone: Page):
    m = phone
    open_short(m, "video")
    m.locator("#b-look").tap()
    expect(m.locator("#film")).to_be_visible()
    wait_until(lambda: m.evaluate("hasPlayed && !lv.paused && lv.currentTime > 7.1"), what="the moment to play")
    m.evaluate("lv.pause(); lv.currentTime = 12.8")
    wait_until(lambda: m.evaluate("!lv.seeking && lv.readyState >= 2"), what="the frame")
    changed = "was => { let n = 0; const now = " + PIXELS + "; for (let i = 0; i < now.length; i += 4) n += Math.abs(now[i] - was[i]) > 40; return n; }"
    seen = m.evaluate(PIXELS)
    m.evaluate("showWhere = () => {}")
    switch(m, COUNTER)
    n = m.evaluate(changed, seen)
    assert 50 < n < len(seen) / 4 / 5                          # a text in a corner
    m.evaluate("$('l-all').open = true")
    m.locator("#s-size").select_option("1920x1080")
    assert abs(m.evaluate("$('lc').width / $('lc').height") - 16 / 9) < 0.02


def test_the_preview_without_a_playing_video(tool, phones):
    """An iPhone that saves power doesn't start it: the moment's picture then, with the texts on it."""
    m = phones(IPHONE)
    m.route("**/preview/**", lambda r: r.abort())
    open_short(m, "video")
    m.locator("#b-look").tap()
    expect(m.locator("#film")).to_be_visible()
    wait_until(lambda: m.evaluate("still.naturalWidth > 0"), what="the picture")
    before = m.evaluate("drawLook(); $('lc').toDataURL()")
    switch(m, COUNTER)
    assert m.evaluate("$('lc').toDataURL()") != before and not m.evaluate("hasPlayed")


def test_the_blurred_frame_without_a_canvas_filter(tool, phones):
    """Safari's canvas has none: made another way there, about as blurred and as dark."""
    m = phones(IPHONE)
    open_short(m, "video")
    m.locator("#b-look").tap()
    expect(m.locator("#film")).to_be_visible()
    got = m.evaluate("""async () => {
        lv.pause(); hasPlayed = false; await still.decode();
        L.data.output.framing = 'blur';
        const seen = f => { blurred.filters = f; drawLook(); return """ + PIXELS + """; };
        const a = seen(true), b = seen(false);
        L.data.output.framing = 'fit'; const c = seen(true);
        const off = (x, y) => { let n = 0; for (let i = 0; i < x.length; i++) n += Math.abs(x[i] - y[i]); return n / x.length; };
        return [off(a, b), off(a, c)];
    }""")
    assert got[0] < 6 < got[1] / 3, got


def test_the_page_counts_on_nothing_that_needs_https():
    js = "".join((WEB / f).read_text(encoding="utf-8") for f in ("common.js", "phone.js", "phone-new.js", "phone-thumb.js", "thumb.js", "style.js", "quiet.js")) + (WEB / "phone-sign-in.js").read_text(encoding="utf-8")
    html = (WEB / "phone.html").read_text(encoding="utf-8")
    assert not re.findall(r"navigator\.(clipboard|share|canShare|serviceWorker|wakeLock)|crypto\.(subtle|randomUUID)|showSaveFilePicker", js)
    videos = re.findall(r"<video[^>]*>", html)
    assert len(videos) == 3 and all(" playsinline" in v for v in videos) and "cv.playsInline = true" in js
    assert not re.findall(r"\son\w+=", html + "".join((WEB / f).read_text(encoding="utf-8") for f in ("common.js", "style.js", "thumb.js", "phone-thumb.js")))                  # its Content-Security-Policy refuses those
