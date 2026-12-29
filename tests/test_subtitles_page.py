"""Subtitles on the review page, in a real browser on the synthetic library. What is "heard" is the pitch of a track's tone
(dev/synthetic.py fake_speech), at 1 s and every 5 s: 660 hertz is Mic, 550 Discord, 440 Battlefield."""
from __future__ import annotations

import base64
import json
import subprocess

import cv2
import numpy as np
import pytest
from playwright.sync_api import Page, expect

from bf6 import looks as L
from bf6 import speech as SP
from conftest import answer, serve_review, wait_until
from dev.synthetic import fake_speech, ffmpeg
from test_review_page import accept_all, api

pytestmark = pytest.mark.browser


@pytest.fixture
def said(library, tmp_path, monkeypatch):
    """The review server with the stand-in for the speech program."""
    monkeypatch.setenv("BF6_SPEECH", str(fake_speech(tmp_path / "speech")))
    yield from serve_review(library, tmp_path)


def lines(review) -> list[dict]:
    f = review.short / "subtitles.json"
    got = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"clips": {}}
    return [x for c in got["clips"].values() for x in c["lines"]]


def open_subtitles(page: Page, review, i: int = 0):
    page.goto(review.url + f"#cut/{i}")
    page.wait_for_function("() => Subs.data && vid && vid.readyState >= 2 && !vid.seeking", timeout=15000)
    page.click("#side-u")


def make(page: Page):
    page.get_by_role("button", name="Make for this cut").click()
    expect(page.locator("#said")).to_contain_text("subtitle lines made", timeout=30000)       # (a program that starts, on a busy PC)


def test_making_them_and_seeing_them(page: Page, said):
    accept_all(said)
    open_subtitles(page, said)
    expect(page.locator("#lanes")).to_be_hidden()
    make(page)
    assert {(x["voice"], x["text"]) for x in lines(said)} == {("voice_1", "Tone of 660 hertz."), ("voice_2", "Tone of 550 hertz.")}
    expect(page.locator("#s-su")).to_be_checked()                       # making them switches them on, for this short
    wait_until(lambda: api(said, "api/state")["own_style"]["data"]["subtitles"]["enabled"], what="the style's change")
    expect(page.locator(".lane")).to_have_count(2)
    rows = page.locator(".srow")
    assert rows.count() == page.evaluate("Subs.forCut(S.cutlist[0]).length") > 1
    rows.first.locator(".stx").click()
    page.wait_for_function("() => !vid.seeking && drawStage().subtitle")
    expect(page.get_by_text("make sure they're fine with that")).to_be_visible()
    page.get_by_role("button", name="Got it").click()
    page.reload()
    page.wait_for_function("() => Subs.data")
    page.click("#side-u")
    expect(rows).not_to_have_count(0)
    expect(page.get_by_text("make sure they're fine with that")).to_be_hidden()


def test_correcting_text_and_times(page: Page, said):
    accept_all(said)
    open_subtitles(page, said)
    make(page)
    row = page.locator(".srow").nth(1)
    id = row.get_attribute("data-line")
    mine = lambda: next((x for x in lines(said) if x["id"] == id), None)  # noqa: E731
    was = mine()
    row.locator(".stx").fill("Behind you!")
    expect(page.locator(f".sblk[data-line='{id}'] span")).to_have_text("Behind you!")       # as you type
    wait_until(lambda: mine()["text"] == "Behind you!" and mine()["hand"], what="the text")
    start = row.locator("[data-time=start]")
    start.fill("0:0" + f"{was['start'] + 0.25:.2f}" if was["start"] < 9.7 else f"{was['start'] + 0.25:.2f}")
    start.press("Enter")
    wait_until(lambda: mine()["start"] == pytest.approx(was["start"] + 0.25), what="the start")
    start.press("ArrowDown")
    wait_until(lambda: mine()["start"] == pytest.approx(was["start"] + 0.15), what="0.1 s earlier")
    start.fill("99")
    start.press("Enter")
    expect(page.locator("#status")).to_have_text("A line has to end after it starts")
    assert mine()["start"] == pytest.approx(was["start"] + 0.15)
    # To the other voice, away, and back again.
    row.get_by_role("button", name="Said on").click()
    wait_until(lambda: mine()["voice"] != was["voice"], what="the other voice")
    kept = mine()
    page.locator(f".srow[data-line='{id}'] [data-do=remove]").click()
    wait_until(lambda: mine() is None, what="the line gone")
    page.locator("#toast button").click()
    wait_until(lambda: mine() == kept, what="the line back")


def test_lines_changed_while_the_tool_is_away_are_saved_when_its_back(page: Page, said):
    """The page went on showing them, but they were gone the next time."""
    accept_all(said)
    open_subtitles(page, said)
    make(page)
    row = page.locator(".srow")
    fixed, gone = (row.nth(i).get_attribute("data-line") for i in (0, 1))
    away = [True]
    page.route("**/api/**", lambda r: r.abort() if away else r.continue_())
    row.nth(0).locator(".stx").fill("Behind you!")
    expect(page.locator("#offline")).to_be_visible()
    page.locator(f".srow[data-line='{gone}'] [data-do=remove]").click()
    expect(page.locator(f".srow[data-line='{gone}']")).to_have_count(0)
    page.wait_for_function("Subs.waiting.size === 2")
    away.clear()
    expect(page.locator("#offline")).to_be_hidden()
    wait_until(lambda: {x["id"]: x["text"] for x in lines(said)}.get(fixed) == "Behind you!", what="the text")
    wait_until(lambda: gone not in {x["id"] for x in lines(said)}, what="the removed line")
    assert page.evaluate("Subs.waiting.size") == 0


def test_a_character_the_video_cant_show_is_said(page: Page, said):
    """The preview has it, in another font: the built video had an empty box."""
    accept_all(said)
    open_subtitles(page, said)
    make(page)
    field = page.locator(".srow .stx").first
    field.click()
    page.wait_for_function("() => !vid.seeking && drawStage().subtitle")
    expect(page.locator("#twarn")).to_have_text("")
    field.fill("Got him \U0001F602")
    expect(page.locator("#twarn")).to_have_text("The built video can't show \U0001F602: its font doesn't have it.")
    field.fill("Got him")
    expect(page.locator("#twarn")).to_have_text("")


def test_a_damaged_file_is_said_in_the_tab(page: Page, said):
    """The tab was empty, without a word."""
    accept_all(said)
    open_subtitles(page, said)
    make(page)
    expect(page.locator(".srow")).not_to_have_count(0)
    f = said.short / "subtitles.json"
    good = f.read_bytes()
    f.write_text("{", encoding="utf-8")
    page.reload()
    page.click("#side-u")
    expect(page.locator("#subs [role=alert]")).to_contain_text("subtitles.json can't be read")
    expect(page.locator("#subs [role=alert]")).to_contain_text("Go back to a backup")
    assert f.read_text(encoding="utf-8") == "{"                           # left alone
    f.write_bytes(good)
    page.evaluate("Subs.load()")                                          # mended
    expect(page.locator(".srow")).not_to_have_count(0)
    expect(page.locator("#subs [role=alert]")).to_have_count(0)


def test_dragging_a_block(page: Page, said):
    accept_all(said)
    open_subtitles(page, said)
    make(page)
    block = page.locator(".sblk:not(.out)").first
    id = block.get_attribute("data-line")
    mine = lambda: next(x for x in lines(said) if x["id"] == id)  # noqa: E731
    was = mine()
    second = page.evaluate("$('tl').clientWidth / (S.cutlist[0].preview_end - S.cutlist[0].preview_start)")

    def drag(at: float, by: float):
        box = page.locator(f".sblk[data-line='{id}']").bounding_box()
        x, y = box["x"] + box["width"] * at, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + by * second / 2, y)
        page.mouse.move(x + by * second, y)
        page.mouse.up()
    drag(0.5, 0.5)
    wait_until(lambda: mine()["start"] == pytest.approx(was["start"] + 0.5, abs=0.05) and mine()["end"] == pytest.approx(was["end"] + 0.5, abs=0.05), what="the move")
    moved = mine()
    drag(0.995, 0.6)
    wait_until(lambda: mine()["end"] == pytest.approx(moved["end"] + 0.6, abs=0.05) and mine()["start"] == moved["start"], what="a later end")
    drag(0.5, 30)                                                         # up to the next line of that voice, no further
    after = sorted((x for x in lines(said) if x["voice"] == was["voice"] and x["id"] != id and x["start"] > was["start"]), key=lambda x: x["start"])
    wait_until(lambda: mine()["end"] == pytest.approx(after[0]["start"], abs=0.02), what="its place before the next")
    assert page.evaluate("side") == "u"


def test_a_line_of_your_own(page: Page, said):
    accept_all(said)
    open_subtitles(page, said, 2)                                         # one track without a name: no voice can be on it
    expect(page.locator("#subs")).to_contain_text("everything mixed on one track")
    page.get_by_role("button", name="Add line").click()
    page.keyboard.press("Escape")                                         # nothing written: no line
    expect(page.locator(".srow")).to_have_count(0)
    page.get_by_role("button", name="Add line").click()
    page.keyboard.type("Four in a row")
    wait_until(lambda: [(x["text"], x["hand"]) for x in lines(said)] == [("Four in a row", True)], what="the line")
    page.keyboard.press("Enter")
    page.get_by_role("button", name="Show them").click()
    page.wait_for_function("() => drawStage().subtitle")


def test_typing_and_leaving_at_once_keeps_it(page: Page, said):
    accept_all(said)
    open_subtitles(page, said)
    make(page)
    page.locator(".srow .stx").first.fill("typed and gone")
    page.reload()
    wait_until(lambda: any(x["text"] == "typed and gone" for x in lines(said)), what="the text")


def test_a_track_with_the_wrong_name(page: Page, said):
    accept_all(said)
    open_subtitles(page, said)
    make(page)
    page.locator("[data-track=voice_1]").select_option("2")
    wait_until(lambda: {x["text"] for x in lines(said) if x["voice"] == "voice_1"} == {"Tone of 440 hertz."}, what="the other track's lines")
    expect(page.locator("[data-track=voice_1]")).to_have_value("2")
    assert "550" in " ".join(x["text"] for x in lines(said) if x["voice"] == "voice_2")
    # The other cut of that recording too, when its turn comes.
    page.get_by_role("button", name="The next cut").click()
    expect(page.locator("[data-track=voice_1]")).to_have_value("2")
    # Again: what was corrected is asked about first.
    page.get_by_role("button", name="The cut before").click()
    page.locator(".srow .stx").first.fill("mine")
    wait_until(lambda: any(x["text"] == "mine" for x in lines(said)), what="the text")
    page.get_by_role("button", name="Make again").click()
    answer(page, yes=False)
    assert any(x["text"] == "mine" for x in lines(said))
    page.get_by_role("button", name="Make again").click()
    answer(page)
    wait_until(lambda: not any(x["text"] == "mine" for x in lines(said)), what="new lines")


def test_a_voices_track_is_picked_from_those_there_are(page: Page, said):
    accept_all(said)
    open_subtitles(page, said)
    make(page)
    page.click("#side-s")
    pick = page.locator("#s-su1t")
    expect(pick).to_have_value("Mic")
    assert sorted(pick.locator("option").all_inner_texts()) == ["Battlefield", "Discord", "Full Mix", "Mic", "none"]
    pick.select_option("Battlefield")
    wait_until(lambda: api(said, "api/state")["own_style"]["data"]["subtitles"]["voice_1"]["track"] == "Battlefield", what="the track")
    page.click("#side-u")
    expect(page.locator("[data-track=voice_1]")).to_have_value("2")       # the recording's track of that name
    # A style's own page has those of the latest recordings; a name that none of them has says so.
    page.goto(said.url.split("/short/")[0] + "/presets/#style=vertical-1080p")
    page.check("#s-su")
    assert {"Mic", "Discord", "Battlefield", "Full Mix"} <= set(page.locator("#s-su2t option").all_inner_texts())
    page.evaluate("() => { StyleForm.tracks = ['Game']; const d = StyleForm.collect(LIST.defaults.style); d.subtitles.voice_1.track = 'mic'; StyleForm.fill(d); }")
    assert page.locator("#s-su1t option").all_inner_texts() == ["none", "Game", "mic (not found)"]
    assert page.evaluate("StyleForm.collect(LIST.defaults.style).subtitles.voice_1.track") == "mic"


def test_enabling_says_what_it_downloads(page: Page, library, tmp_path, monkeypatch):
    monkeypatch.setenv("BF6_SPEECH", str(tmp_path / "speech"))
    server = serve_review(library, tmp_path)
    review = next(server)
    try:
        accept_all(review)
        open_subtitles(page, review)
        size = sum(p["size"] for p in SP.PARTS) / 2**20
        expect(page.get_by_role("button", name=f"Enable subtitles ({size:.0f} MB)")).to_be_visible()
        expect(page.locator("#subs")).to_contain_text("Moondream (CC BY 4.0)")
        expect(page.get_by_role("button", name="Add line")).to_be_hidden()
        page.evaluate("() => Subs.take({...Subs.data, job: {id: 1, state: 'failed', error: 'The download stopped', short: null}})")
        expect(page.locator("#subs [role=alert]")).to_have_text("The download stopped")
    finally:
        next(server, None)


FONTS = [L.STANDARD, *L.FONTS]
TEXTS = ["I can not believe that he did not see me standing right there", "Behind you! No, the OTHER side: up the stairs, M4A1 on the roof",
         "WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW ok", "yes", "it's 5-0, he's got 100% & I'm at 1/2 \"health\" (again)"]


def test_the_preview_breaks_lines_where_the_build_does(page: Page, said):
    """In every font: each character as wide, and so the rows the same."""
    from bf6 import build as B
    page.goto(said.url)
    page.wait_for_function("() => S && Subs.data")
    for font in FONTS:
        name = "" if font == L.STANDARD else font
        if name:
            page.evaluate("f => document.fonts.load(`90px 'T ${f}'`).then(x => x.length)", name)
        wide = L.advances(B.font_path().replace(r"\:", ":") if not name else L.font_file(font))
        chars = "".join(map(chr, range(32, 127)))
        got = page.evaluate("([f, s]) => { const w = charWidths($('sv')?.getContext('2d') || document.createElement('canvas').getContext('2d'), f); return [...s].map(w); }", [name, chars])
        off = {c: (a, wide[ord(c)]) for c, a in zip(chars, got) if abs(a - wide[ord(c)]) > 1}
        assert not off, font
        for room in (9000, 14500, 18076):
            rows = page.evaluate("([f, ts, r]) => { const w = charWidths(document.createElement('canvas').getContext('2d'), f); return ts.map(t => wrapRows(t, w, r)); }",
                                 [name, TEXTS, room])
            assert rows == [L.wrap(t, wide, room) for t in TEXTS], (font, room)


def test_the_built_video_shows_them_where_the_preview_does(page: Page, said):
    accept_all(said)
    one = api(said, "api/state")["cutlist"][0]
    api(said, "api/cutlist", {"items": [{"moment_id": one["moment_id"], "in": one["in"], "out": one["out"], "transition": "", "audio": ""}]})
    a = one["in"]
    api(said, "api/subtitles-line", {"clip": one["clip"], "put": [
        {"id": "aaaa", "voice": "voice_1", "start": a + 1, "end": a + 3, "text": "I can not believe that he did not see me"},
        {"id": "bbbb", "voice": "voice_2", "start": a + 1, "end": a + 3, "text": "Behind you, up there, gjpqy"}]})
    api(said, "api/style_changes", {"changes": {
        "output": {"framing": "fit", "preset": "ultrafast"}, "title_cards": {"enabled": False},
        "subtitles": {"enabled": True, "size": 80, "font": "Anton", "voice_1": {"color": "#ff8800", "margin": {"x": 200, "y": 250}},
                      "voice_2": {"color": "#ff2fd0", "position": "top-left", "margin": {"x": 60, "y": 120}}}}})
    api(said, "api/build", {"start": True})
    job = wait_until(lambda: (j := api(said, "api/build")["job"]) and j["state"] != "running" and j, 60, "the build")
    assert job["state"] == "done", job
    assert len(lines(said)) == 2 + 6 or len(lines(said)) > 2             # the build made the ones that were missing, and kept these

    def frame(t):
        raw = subprocess.run([ffmpeg(), "-v", "error", "-ss", str(t), "-i", str(said.short / "demo.mp4"), "-frames:v", "1", "-vf",
                              "scale=in_color_matrix=bt709", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(1920, 1080, 3)
    page.goto(said.url + "#cut/0")
    page.wait_for_function("() => Subs.data && vid && vid.readyState >= 2 && !vid.seeking")
    draw = """() => { const o = document.createElement('canvas'), c = S.cutlist[0];
        Object.defineProperty(o, 'clientWidth', {value: 1080 / devicePixelRatio});
        drawStyled(o, vid, own.data, {...c, offset: 0, subtitles: Subs.forCut(c)}, c.in + 2.5);
        return o.toDataURL('image/png').split(',')[1]; }"""
    page.evaluate(draw)
    page.wait_for_function("() => document.fonts.check(`90px 'T Anton'`)")
    shown = cv2.imdecode(np.frombuffer(base64.b64decode(page.evaluate(draw)), np.uint8), cv2.IMREAD_COLOR)

    def look(img, rows, bgr):
        part = img[rows].astype(int)
        ys, xs = np.where(abs(part - bgr).max(2) < 60)
        assert len(xs) > 1000
        return [xs.min(), ys.min(), xs.max(), ys.max()]
    built = frame(2.5)
    for rows, bgr in ((slice(1300, 1920), (0, 136, 255)), (slice(0, 600), (208, 47, 255))):
        assert look(built, rows, bgr) == pytest.approx(look(shown, rows, bgr), abs=3)
