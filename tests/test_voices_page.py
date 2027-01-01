"""Remove voices on the review page and in the home page's settings, in a real browser on the synthetic library. The stand-in for
the model (dev/synthetic.py fake_voices) takes 550 Hz, the Discord track, for a voice; 440 is Battlefield."""
from __future__ import annotations

import csv
import json
import subprocess
import urllib.error

import numpy as np
import pytest
from playwright.sync_api import Page, expect

from bf6 import voices as V
from conftest import answer, serve_review, wait_until
from dev.synthetic import fake_voices, ffmpeg
from test_review_page import accept_all, api, open_cut

pytestmark = pytest.mark.browser


@pytest.fixture
def quiet(library, tmp_path, monkeypatch):
    """The review server with the stand-in for the model."""
    monkeypatch.setenv("BF6_VOICES", str(fake_voices(tmp_path / "voices")))
    yield from serve_review(library, tmp_path)


@pytest.fixture
def bare(library, tmp_path, monkeypatch):
    """Without the download."""
    monkeypatch.setenv("BF6_VOICES", str(tmp_path / "voices"))
    yield from serve_review(library, tmp_path)


def rows(review) -> list[dict]:
    with open(review.short / "cutlist.csv", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def tones(f) -> dict[int, float]:
    x = np.frombuffer(subprocess.run([ffmpeg(), "-v", "error", "-i", str(f), "-map", "0:a:0", "-ac", "1", "-ar", "48000", "-f", "f32le", "-"],
                                     check=True, capture_output=True).stdout, dtype="<f4")
    t = np.arange(len(x)) / 48000
    return {hz: 2 * abs(np.mean(x * np.exp(-2j * np.pi * hz * t))) for hz in (330, 440, 550)}


def playing(page: Page, review):
    """The file that the editor plays beside the video."""
    src = page.wait_for_function("() => { const e = document.getElementById('ea'); return e && e.src && e.readyState >= 1 && document.getElementById('vbusy')?.hidden !== false && e.src; }").json_value()
    return review.root / src.split("/media/")[1]


def test_a_cut_without_voices_is_heard_and_built(page: Page, quiet):
    accept_all(quiet)
    open_cut(page, quiet, 0)
    page.locator("#aud .trk", has_text="Discord").get_by_role("checkbox").check()
    before = playing(page, quiet)
    assert tones(before)[550] > 0.05
    page.get_by_label("Remove voices").check()
    wait_until(lambda: rows(quiet)[0].get("voices") == "remove", what="the choice saved")
    page.wait_for_function("was => !document.getElementById('ea').src.endsWith(was)", arg=before.name)
    got = tones(playing(page, quiet))
    assert got[550] < 0.003 and got[440] > 0.05
    expect(page.locator(".item").first).to_contain_text("voices removed")
    expect(page.locator(".item").nth(1)).not_to_contain_text("voices removed")
    # Trimmed, the build takes the same sound: nothing is worked out again.
    page.evaluate("() => nudge('in', 0.5)")
    page.evaluate("() => saving")
    runs = quiet.root.parent / "voices" / f"engine-{V.VERSION}" / "onnxruntime" / "runs.txt"
    assert runs.read_text().split() == ["card"]
    page.locator("#buildbtn").click()
    wait_until(lambda: api(quiet, "api/build")["job"]["state"] in ("done", "failed"), 90, "the build")
    assert api(quiet, "api/build")["job"]["state"] == "done", api(quiet, "api/build")["job"]
    assert runs.read_text().split() == ["card"]
    first = json.loads((quiet.short / "timeline.json").read_text(encoding="utf-8"))["cuts"]
    assert first[0]["no_voices"] is True and "no_voices" not in first[1]
    # Unticked: as it was, and the cut list too. (The page shows the video once it's built: back to the cut first.)
    expect(page.locator("#tab-v")).to_have_class("on")
    page.click("#tab-l")
    page.get_by_label("Remove voices").uncheck()
    wait_until(lambda: "voices" not in rows(quiet)[0], what="the column gone")


def test_a_recording_with_one_track_has_it_too(page: Page, quiet):
    accept_all(quiet)
    open_cut(page, quiet, 2)
    expect(page.locator("#aud .trk")).to_have_count(0)
    assert not page.evaluate("vid.dataset.silenced")
    page.get_by_label("Remove voices").check()
    assert "_clean-" not in playing(page, quiet).name and page.evaluate("vid.dataset.silenced")
    without = page.evaluate("$('ea').src")
    page.get_by_label("Remove voices").uncheck()           # the sound as it was, not silence
    page.wait_for_function("was => $('ea').src !== was", arg=without)
    assert tones(playing(page, quiet))[330] > 0.05
    page.evaluate("() => vid.play()")
    page.wait_for_function("() => !$('ea').paused && $('ea').currentTime > 0.2 && Math.abs($('ea').currentTime - vid.currentTime) < 0.3")


def test_the_default_and_a_cut_that_says_otherwise(page: Page, quiet):
    accept_all(quiet)
    config = quiet.root / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8") + "remove_voices: true\n", encoding="utf-8")
    open_cut(page, quiet, 1)
    expect(page.get_by_label("Remove voices")).to_be_checked()
    expect(page.locator("#aud")).to_contain_text("as in the settings")
    assert "voices" not in rows(quiet)[1]
    page.get_by_label("Remove voices").uncheck()
    wait_until(lambda: [r.get("voices") for r in rows(quiet)] == ["", "keep", ""], what="the choice saved")
    expect(page.locator("#aud")).to_contain_text("This cut only")
    page.reload()
    expect(page.get_by_label("Remove voices")).not_to_be_checked()


def test_a_split_keeps_the_choice_and_removing_can_be_undone(page: Page, quiet):
    accept_all(quiet)
    open_cut(page, quiet, 0)
    page.get_by_label("Remove voices").check()
    page.evaluate("() => { vid.currentTime = S.cutlist[0].in - S.cutlist[0].preview_start + 1.5; }")
    page.wait_for_function("() => !vid.seeking")
    page.keyboard.press("x")
    wait_until(lambda: [r.get("voices") for r in rows(quiet)] == ["remove", "remove", "", ""], what="the split")


def test_the_first_time_asks_before_it_downloads(page: Page, bare):
    accept_all(bare)
    asked = []

    def enable(route):          # (nothing is downloaded in a test)
        asked.append(1)
        route.fulfill(json={"able": True, "installed": False, "size": 105892557, "job": {"id": 7, "state": "running", "progress": 0.25}})
    page.route("**/api/voices-enable", enable)
    states = [{"state": "running", "progress": 0.5}]
    open_cut(page, bare, 0)
    tick = page.get_by_label("Remove voices")
    tick.click()
    assert "101 MB" in answer(page, yes=False)
    expect(tick).not_to_be_checked()
    assert not asked and "voices" not in rows(bare)[0]
    page.route("**/api/voices", lambda route: route.fulfill(json={"able": True, "installed": states[0]["state"] == "done", "size": 105892557, "job": {"id": 7, "error": "", **states[0]}}))
    tick.click()
    answer(page)
    expect(page.locator("#aud")).to_contain_text("Downloading: 50% of 101 MB")
    page.evaluate("() => { $('vbar').dataset.same = 1; }")
    states[0] = {"state": "running", "progress": 0.75}
    expect(page.locator("#aud")).to_contain_text("Downloading: 75% of 101 MB")
    assert page.evaluate("$('vbar').dataset.same") == "1"           # drawn once: Cancel can be pressed
    assert "voices" not in rows(bare)[0]
    states[0] = {"state": "done", "progress": 1}
    expect(tick).to_be_enabled()            # (the page's requests are only answered while the test asks something of it)
    wait_until(lambda: rows(bare)[0].get("voices") == "remove", what="the cut that was ticked")


def test_without_the_download_the_page_and_the_build_say_so(page: Page, bare):
    accept_all(bare)
    items = [{**{k: c[k] for k in ("moment_id", "in", "out", "transition", "audio", "text")}, "voices": "remove"} for c in api(bare, "api/state")["cutlist"]]
    api(bare, "api/cutlist", {"items": items})
    open_cut(page, bare, 0)
    expect(page.locator("#aud")).to_contain_text("Voices are still heard here")
    page.locator("#buildbtn").click()
    wait_until(lambda: api(bare, "api/build")["job"]["state"] == "failed", 60, "the build to stop")
    assert "has to be downloaded first" in api(bare, "api/build")["job"]["error"]
    assert not (bare.short / "demo.mp4").exists()
    with pytest.raises(urllib.error.HTTPError):
        api(bare, "api/voices-nonsense", {"x": 1})


def test_the_default_is_set_on_the_home_page(page: Page, quiet):
    home = quiet.url.split("/short/")[0] + "/"
    page.goto(home)
    page.get_by_role("button", name="Change…").first.click()
    tick = page.get_by_label("Remove voices from every cut")
    expect(tick).not_to_be_checked()
    tick.check()
    page.get_by_role("button", name="Save", exact=True).click()
    wait_until(lambda: "remove_voices: true" in (quiet.root / "config.yaml").read_text(encoding="utf-8"), what="the setting")
    expect(page.locator("#st-note")).to_contain_text("The default sound is changed")
    accept_all(quiet)
    assert api(quiet, "api/state")["remove_voices"] is True
