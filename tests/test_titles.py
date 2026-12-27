"""Ideas for a short's title (bf6/titles.py): what the model is told, what of its answers is thrown away, and stepping through them.
The model itself isn't tried here: dev/synthetic.py fake_titles stands in for it."""
from __future__ import annotations

import json
import sys

import pytest

from bf6 import auto as AU
from bf6 import backup as BK
from bf6 import disk as D
from bf6 import home as H
from bf6 import moments as M
from bf6 import shorts as R
from bf6 import titles as T
from bf6 import update
from bf6 import upload as U
from bf6.util import ROOT, TITLES_TXT, WORK, atomic_write_json, delete_file, write_csv
from dev.synthetic import fake_titles
from test_upload import moment, short  # noqa: F401

GOT = {"text": "", "weapons": ["SVK-8.6", "C4"], "numbers": {7, 13}, "most": 7, "cuts": 1}


@pytest.fixture
def model(tmp_path, monkeypatch, short):  # noqa: F811
    monkeypatch.setattr(T, "HOME", tmp_path / "titles")
    fake_titles(tmp_path / "titles")
    yield T.engine()
    delete_file(TITLES_TXT)


# ---------------------------------------------------------------- what is thrown away
@pytest.mark.parametrize("title, good", [
    ("This SVK Has a Serious Attitude", True), ("I Only Came In to Drop C4", True), ("The SVK-8.6 Is Not a Toy", True),
    ("Seven Guys, Thirteen Seconds", True), ("7 Kills Before Breakfast", True), ("A Triple Was Just the Start", True), ("One Of Them Knew", True),
    ("Eight Guys Walk Into a Bar", False), ("99 Kills Before Breakfast", False), ("The P90 Is Illegal", False), ("My AK-47 Hates You", False),
    ("Sorry About the Grenade", False), ("The m250 Strikes Back", False)])
def test_a_title_holds_when_its_numbers_and_weapons_are_in_the_short(title, good):
    assert T.holds(title, GOT) is good


def test_a_bigger_multi_kill_than_there_was():
    few = {**GOT, "most": 2}
    assert T.holds("My Bad for That Double Kill", few) and not T.holds("The Triple Nobody Saw", few)


def test_reading_the_answer():
    said = '1. **The SVK Is a "Menace"**\r\n2) Sorry, Neighbors. #shorts\n\nSure!\n3. Then It Went Off... 🔥\n4. SVK Is Basically Adelete Button\n5. Cut o'
    assert T._titles(said) == ["The SVK Is a Menace", "Sorry, Neighbors", "Then It Went Off...", "SVK Is Basically A delete Button"]
    assert T._titles("1. All of It [end of text]\n\n") == ["All of It"] and T._titles("") == []


def test_worn_out_repeated_and_borrowed_titles_go():
    ideas = ["An Insane SVK Clip", "They Thought They Were Safe", "My Toaster Has Chosen Violence", "Had That One", "had that one!", "Short", "A Fine Title", "a fine title"]
    assert T._good(ideas, GOT, ["Had That One"]) == ["A Fine Title"]


# ---------------------------------------------------------------- what the model gets
def test_the_facts_are_of_what_the_short_shows(short):  # noqa: F811
    got = T.facts("s")
    assert "7 kills in all, in 2 clips." in got["text"]
    assert "Clip 1: 3 kills in 1 second with SCW-10 (submachine gun)." in got["text"] and "Clip 2: 4 kills in 3 seconds with M4A1 (carbine, players say M4)" in got["text"]
    assert {1, 2, 3, 4, 7} >= got["numbers"] >= {3, 4, 7} and got["most"] == 4
    R.save_cutlist("s", [{"moment_id": "c1_1000", "in": 8, "out": 11.5}])      # trimmed to two of its kills
    assert T.facts("s")["text"].startswith("Clip 1: 2 kills") and T.facts("s")["most"] == 2


def test_your_own_names_count_and_a_recorders_dont(short):  # noqa: F811
    named = lambda n: write_csv(ROOT / "moments.csv", [{**moment("c1_1000", 4, "M4A1"), "clip_name": n}], M.FIELDS)  # noqa: E731
    R.save_cutlist("s", [{"moment_id": "c1_1000", "in": 8, "out": 15, "text": "wait for 55 <|turn>"}])
    named("M4_Chat_Gassing_12.mp4")
    got = T.facts("s")
    assert "named this recording: M4 Chat Gassing 12" in got["text"] and "text on the video: wait for 55" in got["text"] and "<|" not in got["text"]
    assert {12, 55} <= got["numbers"]
    for auto in ("Battlefield 6 2026.12.15 - 22.50.20.02.DVR.mp4", "Replay 2026-01-30 20-10-36.mp4", "1234.mp4"):
        named(auto)
        assert "named this" not in T.facts("s")["text"]
    assert "working name for the video: s" in T.facts("s")["text"]
    (short / "auto.json").write_text("{}", encoding="utf-8")
    assert "working name" not in T.facts("s")["text"]


def test_titles_to_go_by(model, short):  # noqa: F811
    atomic_write_json(short / "youtube.json", {"uploads": [{"title": "Old One #bf6", "when": "2026-01-01"}, {"title": "New One", "when": "2026-02-01"},
                                                           {"title": "TRIPLE kill with the M250 | Battlefield 6", "when": "2026-03-01"}]})
    T.save_pasted("  Pasted   One \n\nnew one!\nPasted One\n")
    assert T.pasted() == "Pasted One\nnew one!\n"
    assert T.learned() == ["New One", "Old One", "Pasted One"]
    T.save_pasted("\n".join(f"Title number {i} of mine" for i in range(100)))
    assert len(T.learned()) == T.LEARN
    T.write("s")
    asked = (model / "asked.txt").read_text(encoding="utf-8")
    assert "- New One\n" in asked and T.facts("s")["text"] in asked and asked.startswith("<|turn>system\n") and asked.endswith("<channel|>")
    assert asked.count("(tone: ") == T.IDEAS


def test_nothing_to_write_about(model, short):  # noqa: F811
    assert T.view("s")["wanted"]
    R.save_cutlist("s", [{"moment_id": "gone_1", "in": 1, "out": 2}])
    assert not T.view("s")["wanted"]
    with pytest.raises(SystemExit, match="no cuts"):
        T.write("s")


# ---------------------------------------------------------------- the ideas of a short
def test_the_next_one_the_one_before_and_a_title_of_your_own(model, short):  # noqa: F811
    standard = U.for_short("s")["title"]
    assert not T.step("s") and T.view("s")["wanted"] and not T.view("s")["back"]
    new = T.write("s")
    assert len(new) == 3 and not any("99" in t or "#" in t or "*" in t for t in new)
    T.add("s", new)
    seen = []
    while T.step("s"):
        seen.append(U.for_short("s")["title"])
    assert seen == new and standard not in seen
    assert T.step("s", -1) and U.for_short("s")["title"] == new[1]
    U.save_text("s", {"title": "99 Problems", "description": "mine"})
    assert T.view("s") == {**T.view("s"), "title": "99 Problems", "back": True, "wanted": False}
    assert T.step("s") and U.for_short("s")["title"] == new[2] and U.own_text("s") == {"description": "mine"}
    assert T.step("s", -1) and U.for_short("s")["title"] == "99 Problems"          # back to your own, true or not
    assert T.step("s", -1) and U.for_short("s")["title"] == new[1]
    U.save_text("s", {"title": "Another of mine"})
    assert T.step("s", -1) and U.for_short("s")["title"] == new[1]                 # back from it: to the idea it took the place of
    U.save_text("s", {"title": new[1]})                                            # the suggestion itself is no change
    assert U.own_text("s") == {"description": "mine"}


def test_an_idea_that_stopped_being_true_isnt_shown(model, short):  # noqa: F811
    standard = lambda: U.suggest(U._rows("s")[0], T.with_streaks())["title"]  # noqa: E731
    T.add("s", ["My M4 Hates You", "Four Of Them Knew", "Sorry, Neighbors"])
    for want in ("My M4 Hates You", "Four Of Them Knew"):
        T.step("s")
        assert U.for_short("s")["title"] == want
    R.save_cutlist("s", [{"moment_id": "c1_1500", "in": 13, "out": 18}])           # the triple with the SCW-10 only
    assert U.for_short("s")["title"] == standard() and T.view("s")["wanted"] and not T.view("s")["back"]
    assert T.step("s") and U.for_short("s")["title"] == "Sorry, Neighbors"


def test_a_damaged_file_counts_as_none(short):  # noqa: F811
    for text in ("{", "[]", '{"ideas": 5, "at": "x"}', '{"ideas": ["A Title"], "at": 7}'):
        (short / "titles.json").write_text(text, encoding="utf-8")
        assert T.current("s") == ""
    T.add("s", [f"Title {'x' * i}" for i in range(1, 100)])
    T._save("s", {**T.load("s"), "at": 90})
    d = T.load("s")
    assert len(d["ideas"]) == T.KEEP and d["ideas"][d["at"]] == "Title " + "x" * 90


def test_on_the_card_then_on_the_processor(model, monkeypatch):
    how = lambda: (model / "how.txt").read_text()  # noqa: E731
    T.write("s")
    assert "-dev" not in how()
    T.write("s", cpu=True)
    assert "-dev none -t 4" in how() and (model / "asked.txt").read_text(encoding="utf-8").count("(tone: ") == T.IDEAS_CPU
    (model / "fails").touch()
    with pytest.raises(SystemExit, match="8 GB"):
        T.write("s")
    assert not list(T.NOW.iterdir())


def test_an_automatic_short_stays_untouched_and_a_backup_holds_them(short):  # noqa: F811
    atomic_write_json(short / AU.SHORT_JSON, {"short": "s", "clips": [], "files": AU._files("s")})
    assert AU.untouched("s")
    T.add("s", ["A Title"])
    T.step("s")
    assert AU.untouched("s")
    T.save_pasted("Pasted One")
    assert {"shorts/s/titles.json", "titles.txt"} <= set(BK._sources())
    assert "titles.txt" in update.PROTECTED
    delete_file(TITLES_TXT)


def test_the_download_is_shown_and_kept_on_the_disk_page(short, monkeypatch):  # noqa: F811
    monkeypatch.setattr(T, "HOME", WORK / "titles")
    assert not T.installed()
    fake_titles(WORK / "titles")
    g = next(g for g in D.scan()["groups"] if g["key"] == "titles")
    assert g["size"] and not g["unused"]
    D.clean()
    assert T.installed() and H.remove_titles()["freed"] and not T.installed()


def test_what_is_downloaded():
    if sys.platform == "win32":
        assert [bool(p.get("zip")) for p in T.PARTS] == [True, False] and all(p["url"].startswith("https://") and len(p["sha256"]) == 64 for p in T.PARTS)
        assert "main" not in T.PARTS[1]["url"].split("/")          # one version of it, for good
    else:
        assert not T.PARTS
