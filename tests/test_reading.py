"""Reading a kill-feed line: weapons written as text (bf6/weapon_text.py), and telling kill lines from others (bf6/detect.py). Whole clips: test_detect_feed.py."""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from bf6 import detect as D
from bf6 import weapon_text as WT
from bf6 import weapons as W
from conftest import REPO

RED, PALE, GREEN, WHITE = (60, 80, 240), (205, 250, 220), (90, 220, 120), (245, 245, 245)


def written(text: str, color=(255, 255, 255), w: int = 300, h: int = 30, x: int = 5) -> np.ndarray:
    img = np.zeros((h, w, 3), np.uint8)
    cv2.putText(img, text, (x, h - 9), cv2.FONT_HERSHEY_DUPLEX, 0.6, color, 1, cv2.LINE_AA)
    return img


# ---------------------------------------------------------------- weapons as text
@pytest.fixture
def reads(monkeypatch):
    """reads([...], [...]): read_groups finds these texts in one line after the other. .left: lines not read."""
    monkeypatch.setattr(W, "ASSETS", REPO / "assets")             # the list of weapons

    def use(*groups):
        left = list(groups)
        monkeypatch.setattr(WT, "read_groups", lambda *a: left.pop(0))
        use.left = left
        return WT.read_weapon([None] * len(groups), 0, 1.0, use.sure)
    use.sure = False
    return use


def test_two_reads_that_agree_settle_a_weapon(reads):
    got = reads(["SCW-10"], ["SCW-1O"], ["never read"])
    assert (got["weapon"], got["text"]) == ("SCW-10", "SCW-10") and got["conf"] >= 0.9
    assert len(reads.left) == 1


def test_a_clan_tag_isnt_the_weapon(reads):
    assert reads(["XYZW", "M4A1"], ["XYZW", "M4A1"])["weapon"] == "M4A1"


def test_a_listed_weapon_beats_garbled_reads(reads):
    got = reads(["xxqqxx"], ["zzkkzz"], ["M4A1"])
    assert got["weapon"] == "M4A1" and got["conf"] <= 0.75              # one read of it: worth a look
    got = reads(["Zorbgun"], ["Zorbgun"])                                # not in the list: as the game wrote it
    assert got["weapon"] == "Zorbgun" and got["conf"] <= 0.5


def test_a_line_without_brackets_is_an_icon_line(reads):
    assert reads([], [], ["M4A1"]) is None
    assert reads(["M4A1"], [], []) is None                               # one read among nothing: noise on an icon
    reads.sure = True                                                    # other lines of the clip were text
    assert reads([], []) == {"weapon": "unknown", "text": "?", "conf": 0.3}
    assert reads(["M4A1"], [], [])["weapon"] == "M4A1"


def test_a_new_weapon_close_to_a_listed_one_is_kept_as_written(reads):
    got = reads(*[["AK-203"]] * 6)                                       # AK-205 is on the list
    assert (got["weapon"], got["text"], got["conf"], got["clear"]) == ("AK-203", "AK-203", 0.5, True)


@pytest.mark.parametrize("groups", [
    [["CZ73A1"], ["CZ3A1X"]],                       # errors that differ: OCR
    [["ez3ar"], ["EZ3A1"]],                         # one read is the listed name but for look-alike characters
    [["CZ73A1"], ["CZ73A1"], ["CZ3A1"]],                  # one read is the listed name
    [["CZ73A1"]],                                   # read once: could be anything
])
def test_an_ocr_error_is_still_the_listed_weapon(reads, groups):
    got = reads(*groups)
    assert got["weapon"] == "CZ3A1" and got["conf"] >= 0.7 and "clear" not in got


# ---------------------------------------------------------------- what a line is
@pytest.mark.parametrize("text, wipe", [("Echo SQUAD", True), ("Echo SQUAR", True), ("SoUAD", True), ("CREEP SQUAD 194", False),
                                        ("Squadron42", False), ("", False), (None, False)])
def test_squad_wipe_lines(text, wipe):
    assert D.is_squad_wipe_text(text) is wipe


@pytest.mark.parametrize("text, ping", [
    ("Pinged a location", True), ("Pingeda location", True), ("— Pingcd a locatlon", True), ("Canceled ping", True), ("Cancelled pinq", True),
    ("Waspinator", False), ("Wasping?tor", False), ("== Shopping_Cart", False), ("xX_Camping_Xx", False), ("PingPong", False),
    ("Ping a ling", False), ("cancelled", False), ("", False)])
def test_pings_and_players_with_ping_in_their_name(text, ping):
    assert bool(D.NOT_A_KILL_TEXT.search(text)) is ping


def strip(red_at: int | None = 80, icon: bool = True) -> np.ndarray:
    """What follows my name: a pale weapon from column 10 to 60, the victim's name in red."""
    img = np.full((30, 150, 3), 40, np.uint8)
    if icon:
        cv2.rectangle(img, (10, 12), (60, 17), PALE, -1)
        cv2.rectangle(img, (30, 17), (36, 26), PALE, -1)
    if red_at is not None:
        cv2.rectangle(img, (red_at, 10), (red_at + 40, 20), RED, -1)
    return img


def test_the_icon_and_the_victim_after_my_name():
    icon, victim = D.split_icon_victim(strip(), 1.0)
    assert icon.shape[1] == pytest.approx(51 + 4, abs=2) and victim.shape[1] == pytest.approx(150 - 80, abs=2)
    icon, victim = D.split_icon_victim(strip(icon=False), 1.0)
    assert icon is None and victim is not None
    icon, victim = D.split_icon_victim(strip(red_at=None), 1.0)
    assert icon is not None and victim is None
    assert D.split_icon_victim(strip(red_at=None, icon=False), 1.0) == (None, None)


def test_red_and_pale_columns():
    assert D.red_start(strip()) == pytest.approx(80, abs=1) and D.red_start(strip(red_at=None)) is None
    assert D.red_columns(strip()) == pytest.approx(41, abs=2) and D.red_columns(strip(red_at=None)) == 0
    assert D.pale_icon_columns(strip()) >= 50 and D.pale_icon_columns(strip(red_at=12, icon=False)) == 0


def test_a_teammates_name_is_green_or_blue():
    name = lambda color: written("Friendly", color, w=88)      # noqa: E731
    assert D.team_coloured(name(GREEN)) > 0.9 and D.team_coloured(name((235, 170, 60))) > 0.9
    assert D.team_coloured(name(WHITE)) < 0.1
    assert D.team_coloured(None) == 0.0


def test_the_look_of_a_line():
    a, b = written("Waspinator", RED), written("Mig", RED, x=60)
    fine = [D.signature(x) for x in (a, np.roll(a, 3, axis=1), b)]
    assert D.sig_sim(fine[0], fine[1]) > 0.95 > D.SAME_LINE > D.sig_sim(fine[0], fine[2])    # a little to the side: the same
    assert D.signature(np.zeros((30, 200, 3), np.uint8)) is None and D.signature(a[:, :20]) is None
    assert D.sig_sim(fine[0], None) is None
    coarse = [D.coarse_signature(x) for x in (a, a, np.fliplr(b))]
    assert D.coarse_sim(coarse[0], coarse[1]) == pytest.approx(1) and D.coarse_sim(coarse[0], coarse[2]) < 0.9
    assert D.coarse_sim(None, coarse[0]) == 0.0 and D.coarse_signature(np.zeros((30, 200, 3), np.uint8)) is None


@pytest.mark.parametrize("steps, sways", [([0] * 40, False), ([0] * 30 + [1] * 10, False), ([5] * 10, False),      # too few to tell
                                          ([1, 2, 3, 4] * 10, True), ([0] * 32 + [3] * 8, True)])
def test_whether_the_hud_sways(steps, sways):
    assert D.hud_sways(steps) is sways


def sway(*samples) -> list[tuple[float, float, int]]:
    """The lines a swaying HUD's tracker makes of [(time, [(y, x, look), ...]), ...]."""
    tr = D.SwayingTracker(1.0)
    for t, hits in samples:
        tr.step(t, [(y, x, 0.95, look, None, None) for y, x, look in hits])
    return sorted((k.first_t, k.last_t, k.hits) for k in tr.result())


def test_a_swaying_line_stays_one_and_a_new_look_is_a_new_line():
    wasp, taylor = D.signature(written("Waspinator", RED)), D.signature(written("taylorisdope", RED))
    shift = [0, 4, 8, 3, -2, -6, -1, 5]
    one = [(i / 3, [(137 + s // 3, 293 + s, wasp)]) for i, s in enumerate(shift)]
    assert sway(*one) == [(0, 7 / 3, 8)]
    # At the next sample that line is gone and another of mine is in its place, looking otherwise.
    both = [(i / 3, [(107, 293 + s, wasp), (137, 293 + s, taylor)]) for i, s in enumerate(shift, 8)]
    assert sway(*one, *both) == [(0, 5, 16), (8 / 3, 5, 8)]
