"""The review-kills page in a real browser (Microsoft Edge via Playwright): confirming one
icon names its look-alikes, and the page moves on to the next kill that still needs a look."""
from __future__ import annotations

import os
import subprocess
import sys
import urllib.request

import pytest
from playwright.sync_api import Page, expect

from conftest import REPO, double_click, free_port, wait_until
from test_kill_review import make_lib, make_text

pytestmark = pytest.mark.browser


@pytest.fixture
def kills_page(tmp_path, request):
    make_lib(tmp_path)
    if getattr(request, "param", "") == "text":
        make_text(tmp_path)
    port = free_port()
    proc = subprocess.Popen([sys.executable, str(REPO / "run.py"), "review-kills", "--no-browser", "--port", str(port)],
                            env={**os.environ, "BF6_ROOT": str(tmp_path)},
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    url = f"http://127.0.0.1:{port}/kills/"

    def up():
        if proc.poll() is not None:
            raise AssertionError(f"review-kills exited: {proc.stderr.read().decode(errors='replace')}")
        try:
            return urllib.request.urlopen(url + "api/kills", timeout=1).status == 200
        except OSError:
            return False

    wait_until(up, 30, "the review-kills server")
    yield url
    proc.terminate()
    proc.wait(10)


def test_confirming_an_icon_names_its_look_alikes(page: Page, kills_page):
    page.goto(kills_page)
    expect(page.locator(".gh").first).to_have_text("Look-alike icons, group 01")
    expect(page.locator(".gh")).to_have_count(3)    # group 01, group 02, low confidence
    expect(page.locator("#progress")).to_have_text("0 of 6 checked")

    page.fill("#wpn", "SCW-10")
    page.keyboard.press("Enter")
    expect(page.locator("#status")).to_contain_text("named 2 look-alike kills too")
    expect(page.locator("#progress")).to_have_text("1 of 6 checked, 2 named from your icons")
    expect(page.locator(".dot.auto")).to_have_count(2)
    expect(page).to_have_title("2 kills to name · bf6-shorts")
    # The next kill shown is the first pistol (group 02), not a rifle that was just named.
    expect(page.locator(".q.sel .t")).to_contain_text("? · c1 @ 0:30.0")

    # Looking at a named look-alike shows where its name came from.
    page.locator(".q").nth(1).click()
    expect(page.locator(".current .w")).to_have_text("SCW-10")
    expect(page.locator(".current")).to_contain_text("Named from an icon you confirmed")


def test_a_double_click_decides_one_kill(page: Page, kills_page):
    page.goto(kills_page)
    first = page.locator(".q.sel .t").inner_text()
    double_click(page.get_by_role("button", name="Not a kill"), lambda: expect(page.locator("#status")).to_contain_text("Saved"))
    page.wait_for_timeout(300)
    expect(page.locator("#progress")).to_contain_text("1 of 6 checked")
    expect(page.locator(".q.sel .t")).not_to_have_text(first)              # on the next one, which waits for you


@pytest.mark.parametrize("kills_page", ["text"], indirect=True)
def test_confirming_a_new_weapons_text_names_the_kills_with_it(page: Page, kills_page, tmp_path):
    (tmp_path / "clips.json").write_text('{"c1": {"name": "c1", "path": "/x/c1.mp4"}}', encoding="utf-8")
    page.goto(kills_page + "?clip=c1")                              # every kill: 0:20 was taken for a listed name
    page.locator(".q", has_text="0:10.0").click()
    expect(page.locator(".cand .n")).to_have_text(["AK-203", "AK-205"])
    expect(page.locator("#wpn")).to_have_value("AK-203")
    page.keyboard.press("Enter")
    expect(page.locator("#status")).to_have_text("Saved: AK-203; named 2 kills with that text too")
    expect(page.locator("#toastt")).to_have_text("Kill at 0:10.0 named AK-203, and 2 kills with that text")
    expect(page.locator("#progress")).to_have_text("1 of 6 checked, 2 named from your answers")
    page.locator(".q", has_text="0:20.0").click()
    expect(page.locator(".current .w")).to_have_text("AK-203")
    expect(page.locator(".current")).to_contain_text("confidence 0.90")
    expect(page.locator(".current")).to_contain_text("Named from weapon text you confirmed")
    page.locator(".q", has_text="0:10.0").click()                   # change of mind: they get their old names back
    page.keyboard.press("n")
    expect(page.locator(".q", has_text="0:20.0")).to_contain_text("AK-205")
    expect(page.locator(".dot.auto")).to_have_count(0)


def test_the_low_color_follows_low_confidence(page: Page, kills_page, tmp_path):
    """It was always 0.7, and another rule kept the color from showing at all."""
    page.goto(kills_page + "?weapon=M4A1")                          # one kill, confidence 0.50
    line, name = page.locator(".current .c", has_text="confidence 0.50"), page.locator(".current .c").first
    expect(line).to_be_visible()
    color = lambda of: of.evaluate("e => getComputedStyle(e).color")  # noqa: E731
    assert color(line) != color(name)
    with open(tmp_path / "config.yaml", "a", encoding="utf-8") as f:
        f.write("\nlow_confidence: 0.4\n")
    page.reload()
    expect(line).to_be_visible()
    assert color(line) == color(name)


def saved_weapon(root, t: float) -> tuple[str, str]:
    """(weapon, manual) of the kill at `t` seconds in kills.csv under `root`."""
    import csv
    with open(root / "kills.csv", newline="", encoding="utf-8") as f:
        row = next(r for r in csv.DictReader(f) if float(r["timestamp"]) == t)
    return row["weapon"], row["manual"]


def test_enter_on_a_focused_button_presses_that_button(page: Page, kills_page, tmp_path):
    """A keyboard user who tabs to "Not a kill" and presses Enter marks it not a kill; Enter
    used to confirm the weapon in the text box whatever had focus."""
    page.goto(kills_page)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")
    page.fill("#wpn", "SCW-10")
    page.get_by_role("button", name="Not a kill").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#status")).to_have_text("Saved: not a kill")
    assert saved_weapon(tmp_path, 10.0) == ("not a kill", "true")

    # Enter on a focused Next button moves on and saves nothing.
    page.locator(".q").nth(1).click()
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:20.0")
    page.get_by_role("button", name="Next").focus()
    page.keyboard.press("Enter")
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:40.0")
    assert saved_weapon(tmp_path, 20.0) == ("", "false")

    # Letter shortcuts still work while a button has focus.
    page.keyboard.press("n")
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:30.0")
    assert saved_weapon(tmp_path, 40.0) == ("not a kill", "true")


def test_enter_in_the_weapon_box_or_on_the_page_confirms_the_weapon(page: Page, kills_page, tmp_path):
    page.goto(kills_page)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")
    page.fill("#wpn", "SCW-10")
    page.press("#wpn", "Enter")
    expect(page.locator("#status")).to_contain_text("Saved: SCW-10")
    assert saved_weapon(tmp_path, 10.0) == ("SCW-10", "true")

    # Nothing focused: Enter still confirms the weapon shown.
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:30.0")
    # Typing an N (the "Not a kill" shortcut) in the box types it.
    expect(page.locator("#wpn")).to_have_value("SCW-10")     # the suggestion, which loads after the kill
    page.fill("#wpn", "")
    page.locator("#wpn").press_sequentially("NSW-4")
    expect(page.locator("#wpn")).to_have_value("NSW-4")
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("Enter")
    expect(page.locator("#status")).to_contain_text("Saved: NSW-4")
    assert saved_weapon(tmp_path, 30.0) == ("NSW-4", "true")


def test_typing_replaces_a_suggestion_that_arrives_late(page: Page, kills_page):
    held = []
    page.route("**/api/candidates*", lambda route: held.append(route))
    page.goto(kills_page)
    expect(page.locator("#cands-wait")).to_be_visible()
    page.evaluate("pick = $('wpn').value = ''")       # a kill without a name yet
    page.locator("#wpn").click()
    page.wait_for_timeout(200)
    assert held
    for route in held:
        route.fulfill(json={"candidates": [{"weapon": "SCW-10", "sim": 0.9, "icon": "", "text": "SCW-10"}]})
    expect(page.locator("#wpn")).to_have_value("SCW-10")
    page.keyboard.type("NSW-4")
    expect(page.locator("#wpn")).to_have_value("NSW-4")


# The queue in make_lib's order: 0:10, 0:20, 0:40 (group 01), 0:30, 0:50 (group 02), 0:05 (M4A1).

def test_search_filters_the_queue(page: Page, kills_page):
    page.goto(kills_page)
    expect(page.locator(".q")).to_have_count(6)
    page.locator("#find").fill("0:4")
    expect(page.locator(".q:visible")).to_have_count(1)
    expect(page.locator(".q:visible .t")).to_contain_text("c1 @ 0:40.0")
    expect(page.locator("#count")).to_have_text("1 of 6")
    expect(page.locator("#progress")).to_have_text("0 of 6 checked")     # still about the whole list

    # Every word must match, in any field: group, clip, weapon, time.
    page.locator("#find").fill("GROUP 02")
    expect(page.locator(".q:visible")).to_have_count(2)
    expect(page.locator(".gh:visible")).to_have_text(["Look-alike icons, group 02"])
    page.locator("#find").fill("group 02 0:5")
    expect(page.locator(".q:visible .t")).to_have_text(["? · c1 @ 0:50.0"])
    page.locator("#find").fill("c1 m4a1")
    expect(page.locator(".q:visible .t")).to_have_text(["M4A1 · c1 @ 0:05.0"])
    page.locator("#find").fill("c1 zzz")
    expect(page.locator(".q:visible")).to_have_count(0)
    expect(page.locator("#count")).to_have_text("0 of 6")

    # Esc clears it; "/" from the page focuses it.
    page.press("#find", "Escape")
    expect(page.locator("#find")).to_have_value("")
    expect(page.locator(".q:visible")).to_have_count(6)
    expect(page.locator("#count")).to_have_text("")
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("/")
    expect(page.locator("#find")).to_be_focused()
    expect(page.locator("#find")).to_have_value("")


def test_enter_in_search_shows_the_first_match_and_arrows_stay_in_matches(page: Page, kills_page, tmp_path):
    page.goto(kills_page)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")
    before = (tmp_path / "kills.csv").read_bytes()
    page.locator("#find").fill("group 02")
    page.press("#find", "Enter")
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:30.0")
    expect(page.locator(".meta")).to_contain_text("c1 @ 0:30.0")
    page.keyboard.press("ArrowRight")
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:50.0")
    page.keyboard.press("ArrowRight")                   # the last match: stays
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:50.0")
    page.keyboard.press("ArrowLeft")
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:30.0")
    page.get_by_role("button", name="Next").click()
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:50.0")
    expect(page.locator("#status")).to_have_text("")
    assert (tmp_path / "kills.csv").read_bytes() == before


def test_deciding_moves_on_within_the_search_and_a_reload_keeps_it(page: Page, kills_page, tmp_path):
    page.goto(kills_page)
    page.locator("#find").fill("c1 5")
    expect(page.locator("#count")).to_have_text("2 of 6")
    page.press("#find", "Enter")
    page.keyboard.press("ArrowRight")
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:05.0")
    page.fill("#wpn", "M4A1")
    page.press("#wpn", "Enter")
    expect(page.locator("#status")).to_contain_text("Saved: M4A1")
    assert saved_weapon(tmp_path, 5.0) == ("M4A1", "true")
    # The next unsettled match (wrapping round), not the first kill on the whole list.
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:50.0")

    # "Not checked" hides kills already decided.
    page.get_by_label("Not checked").check()
    expect(page.locator(".q:visible .t")).to_have_text(["? · c1 @ 0:50.0"])
    expect(page.locator("#count")).to_have_text("1 of 6")

    page.reload()
    expect(page.locator("#find")).to_have_value("c1 5")
    expect(page.get_by_label("Not checked")).to_be_checked()
    expect(page.locator("#count")).to_have_text("1 of 5")      # the named M4A1 kill left the queue
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:50.0")     # the first match is shown

RIFLES, PISTOLS = {"SCW-10", "M4A1"}, {"ES 5.7", "Mk 24"}


def save_icons(root):
    """Saved icons for two rifles and two pistols in `root`/icons (the page loads them with
    the list)."""
    import cv2
    from test_kill_review import icon
    (root / "icons").mkdir(exist_ok=True)
    for name, shape, seed in (("SCW-10", "rifle", 99), ("M4A1", "rifle", 98), ("ES 5.7", "pistol", 96), ("Mk 24", "pistol", 95)):
        cv2.imwrite(str(root / "icons" / f"{name}.png"), icon(shape, seed=seed))


def names(page: Page) -> list[str]:
    return page.locator(".cand .n").all_text_contents()


def test_candidates_come_for_the_kill_shown_and_keys_pick_them(page: Page, kills_page, tmp_path):
    save_icons(tmp_path)
    page.goto(kills_page)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")
    expect(page.locator(".cand")).to_have_count(3)
    first = names(page)
    assert first[0] in RIFLES and first[1] in RIFLES
    expect(page.locator("#wpn")).to_have_value(first[0])
    expect(page.locator(".cand.pick .n")).to_have_text(first[0])
    page.keyboard.press("2")
    expect(page.locator("#wpn")).to_have_value(first[1])
    expect(page.locator(".cand.pick .n")).to_have_text(first[1])
    page.keyboard.press("3")
    expect(page.locator("#wpn")).to_have_value(first[2])
    page.keyboard.press("1")
    expect(page.locator("#wpn")).to_have_value(first[0])

    # Moving on shows the next kill's candidates (a pistol's).
    page.locator(".q").nth(3).click()
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:30.0")
    expect(page.locator(".cand").first).to_be_visible()
    assert names(page)[0] in PISTOLS
    expect(page.locator("#wpn")).to_have_value(names(page)[0])
    page.keyboard.press("ArrowLeft")
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:40.0")
    expect(page.locator("#wpn")).to_have_value(first[0])

    # Enter confirms the default pick: the closest icon.
    page.locator(".q").first.click()
    expect(page.locator("#wpn")).to_have_value(first[0])
    page.keyboard.press("Enter")
    expect(page.locator("#status")).to_contain_text(f"Saved: {first[0]}")
    assert saved_weapon(tmp_path, 10.0) == (first[0], "true")


def test_what_you_type_before_the_candidates_come_stays(page: Page, kills_page, tmp_path):
    save_icons(tmp_path)
    held = []
    page.route("**/api/candidates*", lambda route: held.append(route))

    def release(t: float):
        """Let the held candidates request for the kill at `t` seconds through."""
        route = next(r for r in held if r.request.url.endswith(f"key=c1%40{t:.2f}"))
        held.remove(route)
        with page.expect_response(lambda r: r.url == route.request.url):
            route.continue_()

    page.goto(kills_page)
    expect(page.locator("#cands-wait")).to_be_visible()
    expect(page.locator("#wpn")).to_have_value("")
    page.locator("#wpn").press_sequentially("NSW-4")
    release(10)
    expect(page.locator(".cand")).to_have_count(3)
    assert names(page)[0] in RIFLES
    expect(page.locator("#wpn")).to_have_value("NSW-4")
    expect(page.locator(".cand.pick")).to_have_count(0)

    # A kill's candidates that come after you moved on change nothing on the kill shown.
    page.locator(".q").nth(1).click()
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:20.0")
    page.locator(".q").nth(3).click()
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:30.0")
    release(20)
    expect(page.locator("#cands-wait")).to_be_visible()
    expect(page.locator("#wpn")).to_have_value("")

    for r in held:
        r.continue_()
    page.unroute("**/api/candidates*")
    expect(page.locator(".cand")).to_have_count(3)
    assert names(page)[0] in PISTOLS
    expect(page.locator("#wpn")).to_have_value(names(page)[0])


def test_browser_shortcuts_decide_nothing(page: Page, kills_page, tmp_path):
    page.goto(kills_page)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")
    before = (tmp_path / "kills.csv").read_bytes()
    page.fill("#wpn", "SCW-10")
    page.evaluate("document.activeElement.blur()")
    for keys in ("Alt+n", "Control+Enter", "Alt+ArrowRight"):
        page.keyboard.press(keys)
    page.wait_for_timeout(300)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")
    assert (tmp_path / "kills.csv").read_bytes() == before


def tool_answers(page: Page, on: bool):
    """Whether the page's requests reach the tool. Not page.route: on a busy machine a request made
    right after it now and then still gets through."""
    page.evaluate("""on => { window.realFetch ??= window.fetch;
        window.fetch = on ? realFetch : async () => { throw new TypeError('Failed to fetch'); }; }""", on)


def test_a_decision_that_cant_reach_the_tool_says_so(page: Page, kills_page, tmp_path):
    page.goto(kills_page)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")
    tool_answers(page, False)                                             # its window was closed
    page.keyboard.press("n")
    expect(page.locator("#status")).to_contain_text("Not saved: the tool isn't answering")
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")
    tool_answers(page, True)
    page.keyboard.press("n")
    expect(page.locator("#status")).to_have_text("Saved: not a kill")
    assert saved_weapon(tmp_path, 10.0) == ("not a kill", "true")


def test_holding_a_key_decides_one_kill(page: Page, kills_page, tmp_path):
    page.goto(kills_page)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")
    for _ in range(5):
        page.keyboard.down("n")                    # again without a release in between: it repeats
        page.wait_for_timeout(60)
    page.keyboard.up("n")
    page.wait_for_timeout(300)
    expect(page.locator("#progress")).to_contain_text("1 of 6 checked")


def test_a_quick_second_press_skips_no_kill(page: Page, kills_page):
    page.goto(kills_page)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")
    page.evaluate("() => { notAKill(); notAKill(); }")      # the second before the first is saved
    page.wait_for_timeout(400)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:20.0")


def test_keys_do_nothing_on_an_empty_list(page: Page, kills_page):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(kills_page + "?clip=none")
    expect(page.locator("#main")).to_contain_text("Nothing to check")
    for key in ("1", "n", "Enter", "p", "ArrowRight"):
        page.keyboard.press(key)
    page.wait_for_timeout(200)
    assert errors == []


def test_a_weapon_with_an_apostrophe_can_be_picked(page: Page, kills_page, tmp_path):
    save_icons(tmp_path)
    (tmp_path / "icons" / "M4A1.png").rename(tmp_path / "icons" / "Rat's gun.png")
    page.goto(kills_page)
    pick = page.locator(".cand", has_text="Rat's gun")
    expect(pick).to_be_visible()
    page.fill("#wpn", "")
    pick.click()
    expect(page.locator("#wpn")).to_have_value("Rat's gun")


def test_u_undoes_the_last_decision_and_goes_back_to_the_kill(page: Page, kills_page, tmp_path):
    page.goto(kills_page)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")
    expect(page.locator("#toast")).to_be_hidden()
    page.fill("#wpn", "SCW-10")
    page.keyboard.press("Enter")
    expect(page.locator("#toastt")).to_have_text("Kill at 0:10.0 named SCW-10, and 2 look-alikes")
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:30.0")
    page.locator("#wpn").press("u")                                   # typed, not a shortcut
    expect(page.locator("#progress")).to_have_text("1 of 6 checked, 2 named from your icons")
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("u")
    expect(page.locator("#status")).to_have_text("Undone: Kill at 0:10.0 named SCW-10, and 2 look-alikes")
    expect(page.locator("#toast")).to_be_hidden()
    expect(page.locator(".q.sel .t")).to_have_text("? · c1 @ 0:10.0")
    expect(page.locator(".current .w")).to_have_text("none")
    expect(page.locator("#progress")).to_have_text("0 of 6 checked")
    expect(page.locator(".dot.auto, .dot.done")).to_have_count(0)
    assert [saved_weapon(tmp_path, t) for t in (10.0, 20.0, 40.0)] == [("", "false")] * 3
    assert not list((tmp_path / "icons").glob("*.png"))


def test_the_undo_button_takes_back_not_a_kill_and_u_works_after_the_note_is_gone(page: Page, kills_page, tmp_path):
    page.goto(kills_page)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")
    page.keyboard.press("n")
    expect(page.locator("#toastt")).to_have_text("Kill at 0:10.0 marked not a kill")
    page.locator("#toast button").click()
    expect(page.locator(".q.sel .t")).to_have_text("? · c1 @ 0:10.0")
    assert saved_weapon(tmp_path, 10.0) == ("", "false")

    page.keyboard.press("n")
    expect(page.locator("#toast")).to_be_visible()
    expect(page.locator("#toast")).to_be_hidden(timeout=9000)
    page.keyboard.press("u")
    expect(page.locator("#status")).to_have_text("Undone: Kill at 0:10.0 marked not a kill")
    assert saved_weapon(tmp_path, 10.0) == ("", "false")
    page.keyboard.press("u")                                          # nothing left to undo
    page.wait_for_timeout(200)
    expect(page.locator("#progress")).to_have_text("0 of 6 checked")


def test_an_undo_that_cant_reach_the_tool_can_be_tried_again(page: Page, kills_page, tmp_path):
    page.goto(kills_page)
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:10.0")      # loaded
    page.keyboard.press("n")
    expect(page.locator(".q.sel .t")).to_contain_text("c1 @ 0:20.0")
    tool_answers(page, False)
    page.keyboard.press("u")
    expect(page.locator("#status")).to_contain_text("Not undone: the tool isn't answering")
    tool_answers(page, True)
    page.keyboard.press("u")
    expect(page.locator(".q.sel .t")).to_have_text("? · c1 @ 0:10.0")
    assert saved_weapon(tmp_path, 10.0) == ("", "false")


def test_the_tab_says_what_is_left(page: Page, kills_page):
    page.goto(kills_page)
    expect(page).to_have_title("5 kills to name · bf6-shorts")
    page.evaluate("for (const k of D.kills) if (!k.weapon) k.decision = 'not a kill'; renderQueue()")
    expect(page).to_have_title("1 kill to check · bf6-shorts")                   # its name is there, with low confidence
    page.evaluate("for (const k of D.kills) k.decision = 'M4A1'; renderQueue()")
    expect(page).to_have_title("✓ Kills checked · bf6-shorts")
    page.goto(kills_page + "?weapon=M4A1")                          # to look through, not to get done
    expect(page).to_have_title("All M4A1 kills · bf6-shorts")


def test_only_the_kills_left_to_check(page: Page, kills_page):
    page.goto(kills_page)
    page.fill("#wpn", "PW7A2")
    page.keyboard.press("Enter")                              # one rifle by hand, its two look-alikes by its icon
    expect(page.locator("#progress")).to_have_text("1 of 6 checked, 2 named from your icons")
    page.check("#todo")
    expect(page.locator("#count")).to_have_text("5 of 6")
    expect(page.locator(".q:visible")).to_have_count(5)
    page.reload()                                             # kept in the address; the list starts afresh
    expect(page.locator("#todo")).to_be_checked()


def test_play_shows_the_kill_in_the_moments_preview(page: Page, review):
    url = review.url.split("short/")[0]
    page.goto(url + "kills/?weapon=SCW-10")                   # at 0:40, on its own
    page.get_by_role("button", name="Play").click()
    page.wait_for_function("() => document.querySelector('#media video')?.currentTime > 0", timeout=15000)
    start, at = page.evaluate("() => [D.kills[cur].preview_start, document.querySelector('#media video').currentTime]")
    assert 38 <= start + at < 40                              # from two seconds before it


def test_kills_that_cant_be_shown_say_why(page: Page, kills_page, tmp_path):
    page.goto(kills_page)
    expect(page.locator(".q")).to_have_count(6)
    (tmp_path / "config.yaml").write_text("player_name: [\n", encoding="utf-8")
    page.reload()
    expect(page.locator("#main")).to_contain_text("The kills can't be shown: config.yaml can't be read: line 2")
