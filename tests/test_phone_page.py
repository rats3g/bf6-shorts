"""The phone page (bf6/web/phone.html) in a browser made as small as a phone, with touch: signing in with the
code on the home page, picking by button and swipe, the cut list, building, saving and copying."""
from __future__ import annotations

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
from conftest import REPO, free_port, wait_until
from test_phone import read_code

pytestmark = pytest.mark.browser
IPHONE, ANDROID = "iPhone 15", "Pixel 7"
# What plain http takes away; 127.0.0.1 would still have it.
PLAIN_HTTP = "for (const k of ['clipboard', 'share', 'canShare', 'serviceWorker', 'wakeLock']) delete Navigator.prototype[k];"


@pytest.fixture
def tool(library, tmp_path):
    """The home page with a phone access that stays on this PC (dev/phone_here.py), on a copy of the library."""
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
    m.locator("#accept").tap()
    wait_until(lambda: len(cuts(tool)) == 2, what="the second cut")
    page.evaluate("window.dispatchEvent(new Event('focus'))")                # back at the PC
    expect(page.locator("#nl")).to_have_text("(2)")
    page.evaluate("saveCut()")                                               # and its own changes are saved again
    expect(page.locator("#status")).to_have_text("Saved")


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
        expect(b).to_have_text("✓ Copied")
        # Pasted into a field, as on YouTube's page.
        m.evaluate("document.body.insertAdjacentHTML('beforeend', '<textarea id=paste></textarea>')")
        m.locator("#paste").focus()
        m.keyboard.press("ControlOrMeta+v")
        assert m.locator("#paste").input_value() == m.locator(f"#t-{what}").input_value() != ""
        m.evaluate("$('paste').remove()")


# What the browser shows of the page, its own bars taken off. The two phones above are 393x659 and 412x839.
SIZES = {"iPhone SE (1st)": (320, 454), "iPhone SE": (375, 553), "iPhone 14": (390, 664), "iPhone 17": (402, 681),
         "iPhone Pro Max": (440, 763), "Galaxy S": (360, 647), "Pixel": (412, 732), "Galaxy A": (480, 900),
         "iPhone on its side": (844, 340), "Android on its side": (800, 300)}


@pytest.mark.parametrize("size", SIZES)
def test_it_fits_common_phones(phones, size):
    """Nothing sticks out sideways, every button can be reached, and Undo covers neither Accept nor Skip."""
    width, height = SIZES[size]
    m = phones(ANDROID if size.startswith(("Galaxy", "Pixel", "Android")) else IPHONE)
    m.set_viewport_size({"width": width, "height": height})
    fits = "document.documentElement.scrollWidth <= innerWidth"
    assert m.evaluate(fits)
    open_short(m)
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


def test_the_page_counts_on_nothing_that_needs_https():
    js = (WEB / "phone.js").read_text(encoding="utf-8") + (WEB / "phone-sign-in.js").read_text(encoding="utf-8")
    html = (WEB / "phone.html").read_text(encoding="utf-8")
    assert not re.findall(r"navigator\.(clipboard|share|canShare|serviceWorker|wakeLock)|crypto\.(subtle|randomUUID)|showSaveFilePicker", js)
    videos = re.findall(r"<video[^>]*>", html)
    assert len(videos) == 2 and all(" playsinline" in v for v in videos) and "cv.playsInline = true" in js
    assert not re.findall(r"\son\w+=", html)                  # its Content-Security-Policy refuses those
