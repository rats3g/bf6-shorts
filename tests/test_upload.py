"""Upload help (bf6/upload.py): the title, description and tags suggested for a short, and its
thumbnail frame."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from bf6 import backup as BK
from bf6 import build as B
from bf6 import shorts as R
from bf6 import upload as U
from bf6.moments import FIELDS as MOMENT_FIELDS
from bf6.moments import with_streaks
from bf6.util import ROOT, atomic_write_json, find_tool, write_csv
from conftest import REPO, delete

LABELS = {1: "single", 2: "double", 3: "triple", 4: "quad", 5: "penta", 6: "hexa"}


def moment(mid: str, kills: int, weapons: str = "M250", when: str = "2026-12-15T21:00:00", gap: float = 1.0,
           clip: str = "c1") -> dict:
    times = [10.0 + gap * i for i in range(kills)]
    return {"id": mid, "clip": clip, "recorded_at": when, "start": "7.00", "end": f"{times[-1] + 2:.2f}",
            "kills": str(kills), "label": LABELS.get(kills, f"{kills}-kill"), "weapons": weapons,
            "min_confidence": "0.90", "thumbnail": f"work/thumbs/{mid}.jpg", "preview": f"work/previews/{mid}.mp4",
            "kill_times": ";".join(f"{t:.2f}" for t in times), "preview_start": "0.00", "preview_end": "30.00",
            "clip_name": f"{clip}.mp4", "streak": "", "streak_id": ""}


def rows(*mids: str) -> list[dict]:
    return [{"order": i + 1, "moment_id": m, "in": "0.00", "out": "60.00"} for i, m in enumerate(mids)]


def by_id(*ms: dict) -> dict:
    return {m["id"]: m for m in ms}


def test_one_cut():
    s = U.suggest(rows("a"), by_id(moment("a", 5)))
    assert s["title"] == "PENTA kill with the M250 | Battlefield 6"
    assert s["description"] == ("PENTA kill with the M250.\n\n"
                                "Recorded 15 Dec 2026.\n\n"
                                "#Battlefield6 #BF6 #Shorts #M250")
    assert s["tags"][:2] == ["Battlefield 6", "BF6"]
    assert "penta kill" in s["tags"] and "M250" in s["tags"]
    assert s["tags_text"] == ", ".join(s["tags"])
    assert (s["kills"], s["cuts"], s["missing"]) == (5, 1, 0)


@pytest.mark.parametrize("kills, weapons, title", [
    (1, "M250", "Kill with the M250 | Battlefield 6"),
    (3, "M4A1; M67", "TRIPLE kill with the M4A1 and M67 | Battlefield 6"),
    (2, "unknown", "DOUBLE kill | Battlefield 6"),                       # an unnamed weapon is left out
    (8, "PW7A2", "8 kills in 7 seconds with the PW7A2 | Battlefield 6"),
])
def test_one_cut_titles(kills, weapons, title):
    assert U.suggest(rows("a"), by_id(moment("a", kills, weapons)))["title"] == title


def test_a_whole_streak_as_one_cut():
    ms = [moment("c1_1000", 3), moment("c1_4000", 2, "M250; Grenade")]
    for m in ms:
        m["streak"], m["streak_id"] = "5", "c1_1000"
    s = U.suggest(rows("streak_c1_1000"), with_streaks(ms))
    assert s["title"] == "5-kill streak with the M250 and Grenade | Battlefield 6"
    assert "kill streak" in s["tags"]


def test_several_cuts():
    ms = by_id(moment("a", 5, when="2026-12-01T20:00:00"), moment("b", 4, when="2026-12-03T21:00:00"),
               moment("c", 3, when="2026-12-02T19:00:00"))
    s = U.suggest(rows("c", "a", "b"), ms)
    assert s["title"] == "3 multi-kills with the M250: penta, quad, triple | Battlefield 6"
    assert s["description"] == ("3 multi-kills with the M250, 12 kills in all.\n\n"
                                "1. Triple kill (M250)\n"
                                "2. Penta kill (M250)\n"
                                "3. Quad kill (M250)\n\n"
                                "Recorded 1-3 Dec 2026.\n\n"
                                "#Battlefield6 #BF6 #Shorts #M250")
    for t in ("penta kill", "quad kill", "triple kill", "multi kill"):
        assert t in s["tags"]


def test_repeated_labels_and_singles():
    ms = by_id(moment("a", 4), moment("b", 4), moment("c", 1), moment("d", 1), moment("e", 2))
    s = U.suggest(rows("a", "b", "c", "d", "e"), ms)
    assert s["title"] == "12 kills with the M250: two quads, double, two singles | Battlefield 6"


def test_mixed_weapons_most_kills_first_and_hashtags():
    ms = by_id(moment("a", 2, "SVK-8.6", when="2025-12-28T19:00:00"),
               moment("b", 4, "Mk 24; NSW-4", when="2026-01-03T20:00:00"),
               moment("c", 3, "MK 1 Mod 0; unknown; Mk 24", when="2025-12-30T20:00:00"))
    s = U.suggest(rows("a", "b", "c"), ms)
    # Kills per weapon, a cut's kills shared by its weapons: Mk 24 2 + 1.5, SVK-8.6 2, NSW-4 2,
    # MK 1 Mod 0 1.5 (ties: first seen first). Four weapons: two are named.
    assert s["title"] == "3 multi-kills with the Mk 24, SVK-8.6 and more: quad, triple, double | Battlefield 6"
    assert "2. Quad kill (Mk 24, NSW-4)" in s["description"]
    assert "3. Triple kill (MK 1 Mod 0, Mk 24)" in s["description"]          # "unknown" is no weapon
    assert "Recorded 28 Dec 2025 to 3 Jan 2026." in s["description"]
    assert s["description"].endswith("#Battlefield6 #BF6 #Shorts #Mk24 #SVK86 #NSW4 #MK1Mod0")
    assert "unknown" not in s["tags"] and "unknown" not in s["description"]
    assert {"Mk 24", "NSW-4", "MK 1 Mod 0", "SVK-8.6"} <= set(s["tags"])


def test_trimmed_kills_are_not_counted():
    ms = by_id(moment("a", 3), moment("b", 2))
    cut = rows("a", "b")
    cut[0]["out"] = "11.50"     # kills at 10, 11 and 12: the third is cut off
    assert U.suggest(cut, ms)["kills"] == 4
    assert "4 kills in all" in U.suggest(cut, ms)["description"]


def test_a_trimmed_cut_is_named_after_what_it_still_shows():
    ms = by_id(moment("a", 3, "M4A1; M67"), moment("b", 2, "M250"), moment("e", 8, "PW7A2"), {**moment("s", 7), "moments": ["x", "y"]})
    cut = lambda mid, out: {"moment_id": mid, "in": "7.00", "out": out}  # noqa: E731       kills at 10, 11, 12 ...
    title = lambda *cuts, **k: U.suggest(list(cuts), ms, **k)["title"].removesuffix(" | Battlefield 6")  # noqa: E731
    assert title(cut("e", "11.50")) == "DOUBLE kill with the PW7A2"
    clip = ms["a"]["clip"]
    of = {f"{clip}@10.00": "M4A1", f"{clip}@11.00": "M4A1", f"{clip}@12.00": "M67"}
    assert title(cut("a", "14.00"), weapon_of=of) == "TRIPLE kill with the M4A1 and M67"
    assert title(cut("a", "11.50"), weapon_of=of) == "DOUBLE kill with the M4A1"
    assert title(cut("a", "11.50"), weapon_of={**of, f"{clip}@11.00": ""}) == "DOUBLE kill with the M4A1 and M67"      # one isn't known
    assert title(cut("a", "10.50"), weapon_of=of) == "Kill with the M4A1"
    assert title(cut("s", "12.50")).startswith("3-kill streak") and title(cut("s", "10.50")).startswith("Kill with")
    both = U.suggest([cut("a", "10.50"), cut("b", "14.00")], ms, of)
    assert both["title"] == "3 kills with the M250 and M4A1: double, single | Battlefield 6"
    assert both["description"].startswith("3 kills with the M250 and M4A1.\n\n1. Kill (M4A1)\n2. Double kill (M250)")
    assert "triple kill" not in both["tags"] and "double kill" in both["tags"]
    assert title(cut("a", "8.00"), weapon_of=of) == "TRIPLE kill with the M4A1 and M67"        # no kill in it: the moment's words


def test_a_split_cut_counts_once():
    ms = by_id(moment("a", 3, "M4A1"), moment("b", 4, "M250"))             # kills at 10, 11, 12 (and 13)
    split = [{"moment_id": "a", "in": "7.00", "out": "10.50"}, {"moment_id": "a", "in": "10.80", "out": "14.00"}]
    whole = [{"moment_id": "a", "in": "7.00", "out": "14.00"}]
    b = [{"moment_id": "b", "in": "7.00", "out": "15.00"}]
    assert U.suggest(split, ms) == U.suggest(whole, ms)
    assert U.suggest(split, ms)["title"] == "TRIPLE kill with the M4A1 | Battlefield 6"
    assert U.suggest(split + b, ms) == U.suggest(whole + b, ms)
    overlapping = [split[0], {**split[1], "in": "9.00"}]                   # the kill at 10 in both
    assert U.suggest(overlapping, ms)["kills"] == 3
    assert U.suggest([split[0]], ms)["kills"] == 1                         # the other part removed
    assert U.suggest([{"moment_id": "x"}, {"moment_id": "x"}], ms)["missing"] == 1


def test_long_lists_stay_under_youtubes_limits():
    weapons = [f"Very Long Weapon Name Number {i}" for i in range(40)]
    ms = {}
    for i in range(30):
        m = moment(f"m{i}", 2 + i % 9, "; ".join(weapons[i:i + 6]), when=f"2026-12-{1 + i % 28:02d}T20:00:00")
        ms[m["id"]] = m
    s = U.suggest(rows(*ms), ms)
    assert len(s["title"]) <= U.TITLE_MAX
    assert not s["title"].rstrip().endswith(("|", ",", ":", "and"))
    assert s["title"].endswith("| Battlefield 6") or s["title"].endswith("| BF6")
    assert len(s["description"]) <= U.DESCRIPTION_MAX
    hashtags = [w for w in s["description"].split() if w.startswith("#")]
    assert len(hashtags) <= 15 and "#Shorts" in hashtags
    assert U.tags_length(s["tags"]) <= U.TAGS_MAX
    assert s["tags"][:2] == ["Battlefield 6", "BF6"]
    assert all(t in weapons for t in s["tags"] if t.startswith("Very"))   # none cut short


def test_tags_length_counts_like_youtube():
    # Commas between tags, and quotes around a tag with a space.
    assert U.tags_length(["BF6", "Battlefield 6"]) == 3 + 1 + 15
    assert U.tags_length([]) == 0


def test_hashtag():
    assert [U.hashtag(w) for w in ("M250", "Mk 24", "NSW-4", "SVK-8.6", "<b>", "40", "")] == \
        ["#M250", "#Mk24", "#NSW4", "#SVK86", "#b", "", ""]


def test_a_missing_moment_is_left_out():
    s = U.suggest(rows("gone_1", "a"), by_id(moment("a", 4)))
    assert s["title"] == "QUAD kill with the M250 | Battlefield 6"
    assert (s["cuts"], s["missing"]) == (1, 1)


def test_nothing_left():
    s = U.suggest(rows("gone_1"), {})
    assert s["title"] == "Battlefield 6"
    assert s["description"] == "#Battlefield6 #BF6 #Shorts"
    assert s["tags"][:2] == ["Battlefield 6", "BF6"] and s["missing"] == 1


def test_build_timeline_starts():
    # Cuts of 5, 4 and 6 s: hard cut, then a 0.5 s fade (it overlaps); an intro of 2 s fading in.
    assert B.timeline([5, 4, 6], [("cut", 0), ("fade", 0.5)]) == [0, 5, 8.5]
    assert B.timeline([2, 5, 4], [("fade", 0.5), ("cut", 0)]) == [0, 1.5, 6.5]
    assert B.timeline([3], []) == [0]
    # A fade longer than a cut is shortened as the join does (to the cut's length less 0.05 s).
    assert B.timeline([5, 1], [("fade", 2)]) == [0, pytest.approx(4.05)]


# ---------------------------------------------------------------- the short and its thumbnail
def ffmpeg(*args):
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", *args], check=True)


def size(jpg) -> tuple[int, int]:
    import cv2
    h, w = cv2.imread(str(jpg)).shape[:2]
    return w, h


@pytest.fixture
def short():
    """Short 's' in the tests' data folder: a triple then a quad of clip c1 (20 s)."""
    for p in ("shorts", "recipes", "styles", "work", "clips"):
        shutil.rmtree(ROOT / p, ignore_errors=True)
    for d in ("recipes", "styles"):
        shutil.copytree(REPO / d, ROOT / d)
    (ROOT / "clips").mkdir()
    clip = ROOT / "clips" / "c1.mp4"
    clip.write_bytes(b"")       # made by the tests that look at it (media)
    (ROOT / "config.yaml").write_text("clip_sources: [clips/]\nplayer_name: Tester\n", encoding="utf-8")
    atomic_write_json(ROOT / "clips.json", {"c1": {"name": "c1.mp4", "path": str(clip), "duration": 20}})
    write_csv(ROOT / "moments.csv", [moment("c1_1000", 4, "M4A1"), {**moment("c1_1500", 3, "SCW-10"),
                                     "kill_times": "15.00;15.50;16.00"}], MOMENT_FIELDS)
    R.new_short("s", "all", hint=False)
    R.save_cutlist("s", [{"moment_id": "c1_1500", "in": 13, "out": 18}, {"moment_id": "c1_1000", "in": 8, "out": 15}])
    yield R.short_dir("s")
    for p in ("shorts", "recipes", "styles", "work", "clips"):
        shutil.rmtree(ROOT / p, ignore_errors=True)
    for f in ("config.yaml", "clips.json", "moments.csv"):
        delete(ROOT / f)


def test_for_short_suggests_from_the_cut_list(short):
    s = U.for_short("s")
    assert s["title"] == "2 multi-kills with the M4A1 and SCW-10: quad, triple | Battlefield 6"
    assert s["thumbnail"].startswith("api/thumbnail.jpg?v=") and s["thumbnail_name"] == "s-thumbnail.jpg"
    assert s["thumbnail_from"] == "clip" and s["from_video"] is False


def test_a_saved_thumbnail_is_next_to_the_video_and_goes_along_in_a_rename(short):
    jpeg = b"\xff\xd8 a picture"
    U.save_thumbnail_file("s", b"\xff\xd8 the one before")
    assert U.save_thumbnail_file("s", jpeg) == short / "s-thumbnail.jpg"
    R.rename("s", "t")
    assert R.thumbnail_file("t").read_bytes() == jpeg
    assert [f.name for f in R.short_dir("t").glob("*thumbnail*")] == ["t-thumbnail.jpg"]
    R.rename("t", "T")                                      # on Windows the same file
    assert [f.name for f in R.short_dir("T").glob("*thumbnail*")] == ["T-thumbnail.jpg"]


def test_a_thumbnail_open_in_another_program_is_said(short, monkeypatch):
    def refuse(*a):
        raise PermissionError
    monkeypatch.setattr("bf6.util.replace_file", refuse)
    with pytest.raises(SystemExit, match="s-thumbnail.jpg is open in another program"):
        U.save_thumbnail_file("s", b"\xff\xd8")
    assert not list(short.glob("*-thumbnail.jpg*"))


def test_the_thumbnail_is_from_the_part_of_a_split_cut_with_the_last_kill(short):
    R.save_cutlist("s", [{"moment_id": "c1_1500", "in": 15.8, "out": 18},     # one kill of three; the quad's: 10, 11, 12, 13
                         {"moment_id": "c1_1000", "in": 8, "out": 10.5}, {"moment_id": "c1_1000", "in": 12.5, "out": 15}])
    assert U.thumbnail_time("s") == ("clip", pytest.approx(13 + U.AFTER_KILL))
    R.video("s").write_bytes(b"video")
    B.write_timeline("s", R.load_short("s")["cutlist"], [0, 2.2, 4.7])
    assert U.thumbnail_time("s") == ("video", pytest.approx(4.7 + 13 - 12.5 + U.AFTER_KILL))


def test_the_thumbnail_is_of_the_most_kills_that_are_still_shown(short):
    """A quad trimmed to its last kill was still the biggest one."""
    R.save_cutlist("s", [{"moment_id": "c1_1000", "in": 12.5, "out": 15}, {"moment_id": "c1_1500", "in": 13, "out": 18}])
    assert U.for_short("s")["title"].startswith("4 kills with the ")
    assert U.thumbnail_time("s") == ("clip", pytest.approx(16 + U.AFTER_KILL))         # the triple's last


def test_the_thumbnail_is_of_a_multi_kill_in_two_recordings(short):
    """The title said "penta, quad" and the frame was the quad's: each part of the penta was counted by itself."""
    part = lambda n, at, **m: {**m, "multi_id": "c1_1500", "multi_part": f"{n}/2", "multi": "5", "multi_at": f"{at:.2f}"}  # noqa: E731
    write_csv(ROOT / "moments.csv", [moment("c1_1000", 4, "M4A1"),
                                     part(1, 0, **{**moment("c1_1500", 3, "SCW-10"), "kill_times": "15.00;15.50;16.00"}),
                                     part(2, 3, **{**moment("c1_1800", 2, "SCW-10"), "kill_times": "18.00;18.50"})], MOMENT_FIELDS)
    R.save_cutlist("s", [{"moment_id": "c1_1000", "in": 8, "out": 14}, {"moment_id": "c1_1500", "in": 14, "out": 17},
                         {"moment_id": "c1_1800", "in": 17, "out": 20}])
    assert "penta, quad" in U.for_short("s")["title"]
    assert U.thumbnail_time("s") == ("clip", pytest.approx(18.5 + U.AFTER_KILL))


def test_thumbnail_text_starts_as_the_name_and_is_kept(short):
    built = (short / "recipe.yaml").stat().st_mtime_ns
    assert U.for_short("s")["thumbnail_text"] == {**U.LOOK, "text": "s"}
    U.save_thumbnail_text("s", {"text": "M44 is INSANE", "font": "Anton", "size": 9999, "color": "#FF0000",
                                "background": "red", "opacity": 50, "position": "left", "other": 1})
    want = {**U.LOOK, "font": "Anton", "size": U.SIZES[1], "color": "#ff0000", "opacity": 50}   # bad values left out
    assert U.thumbnail_text("s") == {**want, "text": "M44 is INSANE"}
    assert (short / "recipe.yaml").stat().st_mtime_ns == built          # the build isn't out of date

    # Another short: its own name in the last look. An emptied text stays empty.
    R.new_short("s 2", "all", hint=False)
    assert U.thumbnail_text("s 2") == {**want, "text": "s 2"}
    U.save_thumbnail_text("s 2", {"text": "", "position": "bottom"})
    assert U.thumbnail_text("s 2")["text"] == ""
    assert U.thumbnail_text("s")["position"] == "top"

    # A font of the PC: with the face to use, or not at all.
    pc = {"font": "Impact", "face": "Impact-Bold"}
    U.save_thumbnail_text("s", pc)
    assert pc.items() <= U.thumbnail_text("s").items()
    for bad in ({"font": "Arial"}, {"font": "Arial", "face": 'a") x'}, {"font": "", "face": "x"}):
        U.save_thumbnail_text("s", bad)
        assert pc.items() <= U.thumbnail_text("s").items()
    U.save_thumbnail_text("s", {"font": "Anton", "face": "Impact"})
    assert U.thumbnail_text("s")["face"] == ""

    (short / "thumbnail.json").write_text("{", encoding="utf-8")        # broken: the defaults
    assert U.thumbnail_text("s")["text"] == "s"


def test_thumbnail_text_after_a_rename(short):
    U.save_thumbnail_text("s", {"text": "s", "position": "middle"})       # still the name: follows it
    R.rename("s", "t")
    look = U.thumbnail_text("t")
    assert (look["text"], look["position"]) == ("t", "middle")
    U.save_thumbnail_text("t", {"text": "my own"})
    R.rename("t", "s")
    assert U.thumbnail_text("s")["text"] == "my own"


def test_changed_text_is_kept_until_the_suggestions_are_asked_for_again(short):
    texts = lambda n="s": {k: U.for_short(n)[k] for k in ("title", "description", "tags_text")}  # noqa: E731
    first = texts()
    U.save_text("s", {"title": "My title", "other": 1, "tags": None})
    U.save_text("s", {"description": ""})                               # emptied is a change too
    assert texts() == {**first, "title": "My title", "description": ""}

    # Another cut list, and a new build: the text you left alone follows, yours stays.
    rows = R.load_short("s")["cutlist"][:1]
    R.save_cutlist("s", rows)
    R.video("s").write_bytes(b"video")
    B.write_timeline("s", rows, [0])
    new = U.suggest(rows, with_streaks())
    assert new["title"] != first["title"] and new["tags_text"] != first["tags_text"]
    assert texts() == {"title": "My title", "description": "", "tags_text": new["tags_text"]}
    assert "upload.json" in BK.SHORT_HAND

    R.rename("s", "t")
    U.save_text("t", {"title": new["title"]})                           # the suggestion again: follows it
    assert json.loads((R.short_dir("t") / "upload.json").read_text(encoding="utf-8")) == {"description": ""}
    U.save_text("t", {"again": True})
    assert not (R.short_dir("t") / "upload.json").exists()
    (R.short_dir("t") / "upload.json").write_text('{"title": 5, "tags":', encoding="utf-8")     # broken
    assert texts("t") == {k: new[k] for k in first}


def test_a_picked_frame_stays_the_same_one(short):
    auto = U.thumbnail_time("s")
    f = U.frames_view("s")
    assert (f["start"], f["end"], f["own"]) == (0, 12, False)                    # 5 s of the triple, 7 s of the quad
    assert f["kills"] == [2, 2.5, 3, 7, 8, 9, 10] and f["at"] == pytest.approx(10 + U.AFTER_KILL)
    assert [(c["moment"], c["start"], c["in"], c["out"]) for c in f["cuts"]] == [("c1_1500", 0, 13, 18), ("c1_1000", 5, 8, 15)]

    U.save_thumbnail_text("s", {"text": "Hi", "frame": {"moment": "c1_1500", "t": 14.5}})
    assert U.thumbnail_time("s") == ("clip", 14.5)
    assert (U.frames_view("s")["at"], U.frames_view("s")["own"]) == (1.5, True)
    U.save_thumbnail_text("s", {"size": 200})                                    # the look alone: the frame stays
    assert U.thumbnail_time("s") == ("clip", 14.5) and "frame" not in json.loads(U.LAST_LOOK.read_text(encoding="utf-8"))

    # Moved, trimmed and built, behind an intro of 2 s: the same picture, now in the video.
    cuts = [{"moment_id": "c1_1000", "in": 8, "out": 15}, {"moment_id": "c1_1500", "in": 14, "out": 18}]
    R.save_cutlist("s", cuts)
    assert U.frames_view("s")["at"] == 7.5
    R.video("s").write_bytes(b"video")
    B.write_timeline("s", R.load_short("s")["cutlist"], [2, 8.5])                 # half a second of transition
    assert U.thumbnail_time("s") == ("video", 9.0)
    f = U.frames_view("s")
    assert (f["start"], f["end"], f["at"]) == (2, 12.5, 9.0)

    # Trimmed out: the suggested one, until the cut has it again.
    R.video("s").unlink()
    R.save_cutlist("s", [cuts[0], {**cuts[1], "in": 15}])
    assert U.thumbnail_time("s") == auto and not U.frames_view("s")["own"]
    R.save_cutlist("s", cuts)
    assert U.thumbnail_time("s") == ("clip", 14.5)

    for bad in ("x", 5, {}, {"moment": "c1_1500"}, {"moment": "c1_1500", "t": "15"}, {"moment": "c1_1500", "t": True}, {"moment": "c1_1500", "t": float("nan")},
                {"moment": "nope", "t": 14.5}, {"moment": "c1_1500", "t": 3}):       # the last two: not in the short
        U.save_thumbnail_text("s", {"frame": bad})
        assert U.thumbnail_time("s") == ("clip", 14.5), bad
    U.save_thumbnail_text("s", {"frame": None})
    assert U.thumbnail_time("s") == auto and "frame" not in json.loads((short / "thumbnail.json").read_text(encoding="utf-8"))


def test_every_font_is_shipped_with_its_license():
    for f in U.FONTS:
        stem = f.lower().replace(" ", "-")
        assert (REPO / "bf6" / "web" / "fonts" / f"{stem}.woff2").is_file()
        assert (REPO / "bf6" / "web" / "fonts" / f"{stem}-LICENSE.txt").is_file()


@pytest.mark.media
def test_thumbnail_from_the_clip_then_from_the_built_video(short):
    ffmpeg("-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=20", "-c:v", "libx264",
           "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(ROOT / "clips" / "c1.mp4"))
    # Not built yet: the quad's last kill (13 s) + a little, in the clip, cropped to 9:16.
    f, src = U.thumbnail("s")
    assert src == "clip" and size(f) == (404, 720)

    # Built: from the video, at the quad's last kill on its timeline (the triple is first).
    ffmpeg("-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30:duration=12", "-c:v", "libx264",
           "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(R.video("s")))
    B.write_timeline("s", [{"moment_id": "c1_1500", "in": 13, "out": 18}, {"moment_id": "c1_1000", "in": 8, "out": 15}],
                     [0, 5])
    tl = json.loads((short / "timeline.json").read_text())
    assert [c["start"] for c in tl["cuts"]] == [0, 5]
    assert U.thumbnail_time("s") == ("video", pytest.approx(5 + 13 - 8 + U.AFTER_KILL))
    f, src = U.thumbnail("s")
    assert src == "video" and size(f) == (1080, 1920)
    s = U.for_short("s")
    assert s["thumbnail_from"] == "video" and s["from_video"] is True

    # The strip: ten frames side by side, made again only when what it shows changed.
    strip = U.strip("s")
    assert size(strip) == (U.TILES * U.TILE[0], U.TILE[1])
    made = strip.stat().st_mtime_ns
    assert U.strip("s").stat().st_mtime_ns == made
    v = U.frames_view("s")["v"]
    U.save_thumbnail_text("s", {"frame": {"moment": "c1_1500", "t": 14.5}})
    assert U.frames_view("s")["v"] == v and U.thumbnail_time("s") == ("video", 1.5)
    U.save_thumbnail_text("s", {"frame": None})

    # A video built again without a timeline (an older version): back to the clip.
    ffmpeg("-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30:duration=11", "-c:v", "libx264",
           "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(R.video("s")))
    assert U.thumbnail("s")[1] == "clip"
    assert U.frames_view("s")["v"] != v and size(U.strip("s")) == (U.TILES * U.TILE[0], U.TILE[1])     # from the recordings
