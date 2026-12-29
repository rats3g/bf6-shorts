"""Upload to YouTube on the review page (bf6/web/youtube.js), in a real browser on the synthetic library, against a
stand-in for Google on this PC (dev/fake_google.py)."""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from playwright.sync_api import Page, expect

from conftest import REPO, delete, free_port, wait_until
from dev.fake_google import CLIENT, FakeGoogle

pytestmark = pytest.mark.browser


@pytest.fixture
def tube(library, tmp_path):
    """The tool with a Google client file, on short "demo" with a video (one of the clips: it needs no build)."""
    root, g, port = tmp_path / "lib", FakeGoogle(), free_port()
    shutil.copytree(library, root)
    shutil.copy(next((root / "clips").glob("*21-46*.mp4")), root / "shorts" / "demo" / "demo.mp4")
    (root / "google-client.json").write_text(json.dumps(CLIENT))
    proc = subprocess.Popen([sys.executable, str(REPO / "run.py"), "review", "demo", "--no-browser", "--port", str(port)],
                            env={**os.environ, "BF6_ROOT": str(root), "BF6_GOOGLE": g.url}, stdout=subprocess.DEVNULL)
    home = f"http://127.0.0.1:{port}/"

    def up():
        try:
            return urllib.request.urlopen(home + "api/ping", timeout=1).status == 200
        except OSError:
            return False
    wait_until(up, 30, "the review server")
    state = json.load(urllib.request.urlopen(home + "short/demo/api/state"))       # a cut, for a thumbnail
    urllib.request.urlopen(urllib.request.Request(home + "short/demo/api/accept", json.dumps({"id": state["candidates"][0]["id"]}).encode(),
                                                  {"Content-Type": "application/json"}))
    yield SimpleNamespace(url=home + "short/demo/#video", home=home, root=root, google=g, short=root / "shorts" / "demo")
    proc.terminate()
    proc.wait(10)
    g.close()


@pytest.fixture
def signed_in(page: Page, tube):
    page.goto(tube.url)
    with page.context.expect_page() as opened:
        page.get_by_role("button", name="Sign in to YouTube").click()
    tab = opened.value
    tab.click("#allow")
    expect(tab.get_by_role("heading")).to_have_text("Signed in")
    assert tab.url == tube.home + "youtube"                 # the code isn't in the address, nor in the history
    tab.close()
    expect(page.locator("#yt-upload")).to_be_visible(timeout=10000)
    return tube


def ask(page: Page):
    """The dialog."""
    page.locator("#yt-upload").click()
    dlg = page.get_by_role("dialog", name="Upload to YouTube")
    expect(dlg).to_be_visible()
    return dlg


def test_nothing_shows_without_a_client_file(page: Page, tube):
    delete(tube.root / "google-client.json")
    page.goto(tube.url)
    expect(page.locator("#upload")).to_be_visible()                    # the upload help stays as it is
    expect(page.locator("#upthumb")).to_be_visible(timeout=15000)
    expect(page.locator("#yt")).to_be_hidden()
    assert tube.google.asked == []


def test_sign_in_and_upload(page: Page, signed_in):
    g, errors = signed_in.google, []
    page.on("pageerror", lambda e: errors.append(str(e)))
    assert page.locator("#yt .logo img").evaluate("i => i.complete && i.naturalWidth > 0")
    page.locator("#up-title").fill("Three in a row")                   # not saved yet when Upload is pressed
    expect(page.locator("#upthumb")).to_be_visible(timeout=15000)
    dlg = ask(page)
    expect(dlg.locator("#ytd-channel")).to_have_text("Fake Channel")
    expect(dlg.locator("#ytd-title")).to_have_text("Three in a row")
    expect(dlg.get_by_label("Private")).to_be_checked()
    go = dlg.locator("#ytd-go")
    expect(go).to_be_disabled()                                        # made for kids? is for you to say
    dlg.get_by_label("No", exact=True).check()
    expect(go).to_have_text("Upload as private")
    g.slow = 0.05
    go.click()
    expect(dlg).to_be_hidden()
    expect(page.locator("#yt-phase")).to_contain_text("%")
    g.slow = 0
    shown = page.locator("#yt-list li")
    expect(shown).to_contain_text("Private on YouTube since", timeout=15000)
    expect(shown).to_contain_text("With your thumbnail.", timeout=15000)
    (vid, v), = g.videos.items()
    expect(shown.get_by_role("link", name="Open video")).to_have_attribute("href", f"https://www.youtube.com/shorts/{vid}")
    assert v["data"] == (signed_in.short / "demo.mp4").read_bytes()
    assert v["about"]["snippet"]["title"] == "Three in a row" and v["about"]["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False}
    assert v["thumbnail"].startswith(b"\xff\xd8") and len(v["thumbnail"]) > 20000
    # On the home page it stays among those to do, with its link.
    page.goto(signed_in.home)
    card = page.locator(".short[data-name=demo]")
    expect(card.locator(".pst")).to_contain_text("On YouTube (private)")
    expect(page.locator(".short[data-name=demo] .tag.posted")).to_have_count(0)
    assert errors == []


def test_the_frame_picked_just_before_goes_along(page: Page, signed_in):
    """The strip under the thumbnail saves a frame a moment after it was picked: the upload waits for that."""
    expect(page.locator("#upthumb")).to_be_visible(timeout=15000)
    expect(page.locator(".fstrip img")).to_have_js_property("naturalWidth", 1080, timeout=30000)      # ten pictures: seconds on a busy PC
    drawn = lambda: base64.b64decode(page.evaluate("""async () => {
        const b = new Uint8Array(await (await Thumb.file(thumbImg, thumbLook(), await thumbFace())).arrayBuffer());
        let s = ''; for (const x of b) s += String.fromCharCode(x);
        return btoa(s); }"""))  # noqa: E731
    before = drawn()
    page.get_by_role("slider", name="Frame").press("Home")
    dlg = ask(page)
    dlg.get_by_label("No", exact=True).check()
    dlg.get_by_role("button", name="Upload as private").click()
    expect(page.locator("#yt-list li")).to_contain_text("With your thumbnail.", timeout=15000)
    assert json.loads((signed_in.short / "thumbnail.json").read_text())["frame"]
    (v,) = signed_in.google.videos.values()
    # Compared as pictures: drawn twice, the browser's file can differ in a few bytes.
    look = lambda jpeg: cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR).astype(int)  # noqa: E731
    sent, now, was = look(v["thumbnail"]), look(drawn()), look(before)
    same, other = abs(sent - now).mean(), abs(sent - was).mean()
    assert same < 0.5 and other > 10 * max(same, 0.1), (same, other)


def test_the_thumbnail_goes_along_when_its_frame_comes_late(page: Page, signed_in):
    def slowly(route):
        got = route.fetch()
        page.wait_for_timeout(700)
        route.fulfill(response=got)
    page.route("**/api/thumbnail.jpg*", slowly)
    page.reload()
    dlg = ask(page)
    expect(dlg).to_contain_text("and the thumbnail go along")


def test_the_panel_goes_with_the_built_video(page: Page, signed_in):
    """While the quick draft plays there, the page doesn't offer to upload: what goes up is the built video."""
    video = signed_in.root / "work" / "drafts" / "demo.mp4"
    video.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(signed_in.short / "demo.mp4", video)
    st = video.stat()
    (video.parent / "demo.json").write_text(json.dumps({"video": {"size": st.st_size, "mtime": st.st_mtime}, "made_from": {"cutlist": "x"},
                                                        "width": 540, "height": 960}))
    page.reload()
    expect(page.locator("#yt-upload")).to_be_visible()
    page.locator("#vp-draft").click()
    expect(page.locator("#vname")).to_have_text("Quick draft")
    expect(page.locator("#yt")).to_be_hidden()
    page.evaluate("refreshBuild()")                                    # nor when the page looks again
    page.wait_for_timeout(300)
    expect(page.locator("#yt")).to_be_hidden()
    page.locator("#vp-built").click()
    expect(page.locator("#yt-upload")).to_be_visible()


def test_a_second_time_only_when_you_say_so(page: Page, signed_in):
    g = signed_in.google
    dlg = ask(page)
    dlg.get_by_label("Public").check()
    dlg.get_by_label("Yes", exact=True).check()
    dlg.get_by_role("button", name="Upload as public").click()
    expect(page.locator("#yt-list li")).to_contain_text("Public on YouTube", timeout=15000)
    assert json.loads((signed_in.short / "posted.json").read_text())["link"].endswith(next(iter(g.videos)))
    dlg = ask(page)
    expect(dlg.locator(".note")).to_contain_text("This build is on YouTube already: public")
    expect(dlg.get_by_label("Private")).to_be_checked()                # each time anew
    dlg.get_by_label("No", exact=True).check()
    expect(dlg.locator("#ytd-go")).to_be_disabled()
    dlg.get_by_label("Upload it once more").check()
    dlg.locator("#ytd-go").click()
    expect(page.locator("#yt-list li")).to_have_count(2, timeout=15000)
    assert len(g.videos) == 2


def test_schedule_it(page: Page, signed_in):
    g = signed_in.google
    dlg = ask(page)
    expect(dlg).to_contain_text("The game itself can only be set in YouTube Studio")
    dlg.get_by_label("No", exact=True).check()
    go, when = dlg.locator("#ytd-go"), dlg.get_by_label("Day and time")
    dlg.get_by_label("Scheduled").check()
    expect(go).to_contain_text("Upload, public ")                      # tomorrow, unless you choose another time
    when.fill("2020-01-01T10:00")
    expect(go).to_be_disabled()
    dlg.get_by_label("Private").check()
    expect(go).to_be_enabled()
    when.fill("2090-06-01T18:30")                                      # chooses Scheduled by itself
    expect(dlg.get_by_label("Scheduled")).to_be_checked()
    expect(go).to_contain_text("2090")
    at = page.evaluate("new Date('2090-06-01T18:30').toISOString().replace('.000', '')")
    go.click()
    shown = page.locator("#yt-list li")
    expect(shown).to_contain_text("Scheduled for", timeout=15000)
    expect(shown).to_contain_text("2090")
    expect(shown).to_contain_text("The game can only be set in YouTube Studio")
    (v,) = g.videos.values()
    assert v["about"]["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "publishAt": at}
    expect(shown).to_contain_text("With your thumbnail.", timeout=15000)
    assert not (signed_in.short / "posted.json").exists()
    page.locator("#yt-upload").click()
    expect(page.locator(".ytd .note")).to_contain_text("scheduled for")
    page.goto(signed_in.home)
    expect(page.locator(".short[data-name=demo] .pst")).to_contain_text("On YouTube (scheduled for")


def test_closing_the_dialog_uploads_nothing(page: Page, signed_in):
    dlg = ask(page)
    dlg.get_by_label("No", exact=True).check()
    page.keyboard.press("Escape")
    expect(dlg).to_be_hidden()
    dlg = ask(page)
    dlg.get_by_role("button", name="Cancel").click()
    expect(dlg).to_be_hidden()
    assert "videos.insert" not in signed_in.google.asked


def test_cancel_and_what_went_wrong(page: Page, signed_in):
    g = signed_in.google
    dlg = ask(page)
    dlg.get_by_label("No", exact=True).check()
    g.slow = 0.2
    dlg.locator("#ytd-go").click()
    page.locator("#yt-cancel").click()
    expect(page.locator("#yt-said")).to_have_text("Cancelled: nothing was uploaded.")
    expect(page.locator("#yt-upload")).to_be_visible()
    assert g.videos == {} and not (signed_in.short / "youtube.json").exists()
    g.slow = 0
    g.fail("videos.insert", 403, "quotaExceeded")
    dlg = ask(page)
    dlg.get_by_label("No", exact=True).check()
    dlg.locator("#ytd-go").click()
    expect(page.locator("#yt-bad")).to_contain_text("Today's uploads are used up", timeout=10000)
    g.channel = None
    page.locator("#yt-upload").click()
    expect(page.locator("#yt-bad")).to_contain_text("has no YouTube channel yet")
    g.withdraw()
    page.locator("#yt-upload").click()
    expect(page.locator("#yt-bad")).to_contain_text("you withdrew access")
    expect(page.get_by_role("button", name="Sign in to YouTube")).to_be_visible()


def test_sign_out(page: Page, signed_in):
    page.get_by_role("button", name="Sign out").click()
    expect(page.get_by_role("button", name="Sign in to YouTube")).to_be_visible()
    assert signed_in.google.grants == {} and not (signed_in.root / "google-token.dat").exists()


def test_saying_no_on_googles_page(page: Page, tube):
    page.goto(tube.url)
    with page.context.expect_page() as opened:
        page.get_by_role("button", name="Sign in to YouTube").click()
    expect(page.locator("#yt-wait")).to_be_visible()
    opened.value.get_by_role("button", name="Cancel").click()
    expect(opened.value.get_by_role("heading")).to_have_text("Not signed in")
    expect(page.locator("#yt-bad")).to_contain_text("You didn't allow it", timeout=10000)
    expect(page.get_by_role("button", name="Sign in to YouTube")).to_be_visible()
