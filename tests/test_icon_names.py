"""Icon file names on Windows drives that make 8.3 short names.

Windows gives a long name a short alias: USG-90~14.png gets USG-90~1.PNG, USG-90~15.png gets
USG-90~2.PNG, and so on (first six letters, ~1 .. ~4, then a hashed name). Creating a file
whose name is already another file's alias opens that file instead: git writes a fresh
checkout in name order, so USG-90~2.png (written after ~14 .. ~17) went into USG-90~15.png and
every new worktree started with three icons missing and three overwritten.

So icons are named `<weapon>.png`, `<weapon> (2).png`, `<weapon> (3).png` ...: a name without
"~" can never be an alias, and one with a space is never an 8.3 name either. Installs still
have `<weapon>~N.png` files (shipped by older releases or saved by the user): they are read
as before and renamed to the new form, never over another icon.
"""
from __future__ import annotations

import ctypes
import shutil
import sys

import cv2
import numpy as np
import pytest

from bf6 import weapons as W
from bf6.util import ROOT
from conftest import REPO

ICON = np.full((30, 150, 3), 200, np.uint8)
LEGAL = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!#$%&'()-@^_`{}~")


def dos_name(name: str) -> bool:
    stem, _, ext = name.partition(".")
    return "." not in ext and 1 <= len(stem) <= 8 and len(ext) <= 3 and all(c in LEGAL for c in (stem + ext).upper())


def overwritten(names: list[str]) -> list[tuple[str, str]]:
    """Files created in this order on NTFS with short names on: (name written, file it landed on)."""
    taken: dict[str, str] = {}               # NAME or ALIAS (upper case) -> the long name it belongs to
    out = []
    for n in names:
        if n.upper() in taken:
            out.append((n, taken[n.upper()]))
            continue
        taken[n.upper()] = n
        if dos_name(n):
            continue
        stem, _, ext = n.rpartition(".")
        clean = "".join(c if c in LEGAL else "_" for c in stem.upper().replace(" ", "").replace(".", ""))
        for k in range(1, 5):
            alias = f"{clean[:6]}~{k}.{ext.upper()[:3]}"
            if alias not in taken:
                taken[alias] = n
                break                        # (the 5th and later get hashed names, which nothing matches)
    return out


def test_the_model_finds_the_clash_git_hit():
    old = ["USG-90.png", "USG-90~14.png", "USG-90~15.png", "USG-90~16.png", "USG-90~17.png",
           *(f"USG-90~{i}.png" for i in range(2, 10))]
    assert overwritten(sorted(old)) == [("USG-90~2.png", "USG-90~15.png"), ("USG-90~3.png", "USG-90~16.png"),
                                        ("USG-90~4.png", "USG-90~17.png")]
    assert overwritten(["USG-90~2.png", "USG-90~14.png", "USG-90~15.png"]) == []    # ~2 first: no clash


def test_no_icon_is_written_over_in_a_fresh_checkout():
    names = sorted(p.name for p in (REPO / "icons").iterdir())   # git's order: by name, byte by byte
    assert overwritten(names) == []


def test_no_shipped_icon_name_has_a_tilde():
    assert [p.name for p in (REPO / "icons").iterdir() if "~" in p.name] == []


def test_new_icons_get_names_that_check_out_whole(library):
    for weapon in ("USG-90", "PW7A2", "Mk 24", "SVK-8.6"):
        for _ in range(14):
            W.save_template(weapon, ICON)
    names = sorted(p.name for p in (ROOT / "icons").iterdir())
    assert overwritten(names) == [] and not any("~" in n for n in names)
    assert [n for n in names if n.startswith("USG-90")] == sorted(
        ["USG-90.png", *(f"USG-90 ({i}).png" for i in range(2, 15))])
    assert [W.icon_file("USG-90", k) for k in (1, 2, 9, 10, 12)] == [
        "USG-90.png", "USG-90 (2).png", "USG-90 (9).png", "USG-90 (10).png", "USG-90 (12).png"]


@pytest.mark.parametrize("stem, weapon, k", [
    ("USG-90", "USG-90", 1), ("USG-90 (2)", "USG-90", 2), ("USG-90 (13)", "USG-90", 13),
    ("SCW-10", "SCW-10", 1), ("SCW-10 (3)", "SCW-10", 3), ("ES 5.7", "ES 5.7", 1), ("ES 5.7 (2)", "ES 5.7", 2),
    ("MK 1 Mod 0 (12)", "MK 1 Mod 0", 12), ("SVK-8.6", "SVK-8.6", 1),
    # the old form, still in installs
    ("USG-90~2", "USG-90", 2), ("USG-90~50", "USG-90", 50), ("SVK-8.6~6", "SVK-8.6", 6), ("MK 1 Mod 0~9", "MK 1 Mod 0", 9),
])
def test_icon_names_read_back_as_their_weapon(stem, weapon, k):
    assert W.icon_name(stem) == (weapon, k)


@pytest.mark.parametrize("name", ["USG-90", "SCW-10", "ES 5.7", "MK 1 Mod 0", "not a kill", "A~1", "A~B",
                                  "Gun (2)", "Gun (Burst)", "x/y:z", "  padded  "])
def test_every_weapon_name_makes_icon_names_that_read_back(name):
    base = W.safe_file(name)
    assert "~" not in base
    for k in (1, 2, 10, 99):
        f = W.icon_file(base, k)
        assert "~" not in f and W.icon_name(f[:-4]) == (base, k)


def test_load_templates_reads_both_forms(library):
    rifle = np.full((30, 150, 3), 30, np.uint8)
    cv2.rectangle(rifle, (20, 12), (90, 17), (235, 235, 235), -1)
    icons = ROOT / "icons"
    icons.mkdir()
    for n in ("USG-90.png", "USG-90~2.png", "USG-90 (3).png", "SCW-10~2.png"):
        cv2.imwrite(str(icons / n), rifle)
    assert sorted(w for w, _, _, _ in W.load_templates()) == ["SCW-10", "USG-90", "USG-90", "USG-90"]
    assert sorted(p.name for p in icons.iterdir()) == ["SCW-10 (2).png", "USG-90 (2).png", "USG-90 (3).png",
                                                       "USG-90.png"]


# ---------------------------------------------------------------- old names in installs
def _icons(files: dict[str, bytes]):
    """Writes the old names first, as they came: written after USG-90 (3).png, which may have
    the alias USG-90~3.PNG, USG-90~3.png would land on it (the 8.3 clash again)."""
    d = ROOT / "icons"
    d.mkdir(exist_ok=True)
    for n in sorted(files, key=lambda n: "~" not in n):
        (d / n).write_bytes(files[n])


def _on_disk() -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in (ROOT / "icons").iterdir()}


def test_old_names_are_renamed_keeping_their_number(library):
    _icons({"USG-90.png": b"1", "USG-90~2.png": b"2", "USG-90~50.png": b"50", "M4A1~3.png": b"m3",
            "notes.txt": b"n"})
    assert W.migrate_icon_names() == 3
    assert _on_disk() == {"USG-90.png": b"1", "USG-90 (2).png": b"2", "USG-90 (50).png": b"50",
                          "M4A1 (3).png": b"m3", "notes.txt": b"n"}


def test_renaming_old_names_never_writes_over_an_icon(library):
    """An update can bring USG-90 (2).png next to the user's own USG-90~2.png: theirs takes the
    next free number (a gap first), and a byte-identical copy is just dropped."""
    _icons({"USG-90 (2).png": b"shipped2", "USG-90~2.png": b"mine2", "USG-90 (3).png": b"shipped3",
            "USG-90 (5).png": b"shipped5", "USG-90~3.png": b"mine3", "USG-90~5.png": b"shipped5"})
    W.migrate_icon_names()
    assert _on_disk() == {"USG-90 (2).png": b"shipped2", "USG-90 (3).png": b"shipped3", "USG-90 (5).png": b"shipped5",
                          "USG-90 (4).png": b"mine2", "USG-90 (6).png": b"mine3"}


def test_renaming_old_names_treats_names_differing_in_case_as_taken(library):
    _icons({"usg-90 (2).png": b"a", "USG-90~2.png": b"b"})
    W.migrate_icon_names()
    assert _on_disk() == {"usg-90 (2).png": b"a", "USG-90 (3).png": b"b"}


def test_renaming_old_names_twice_changes_nothing(library):
    _icons({"X.png": b"1", "X~2.png": b"2", "X~4.png": b"4"})
    W.migrate_icon_names()
    first = _on_disk()
    assert W.migrate_icon_names() == 0 and _on_disk() == first == {"X.png": b"1", "X (2).png": b"2", "X (4).png": b"4"}


def test_saving_an_icon_renames_old_names_first(library):
    _icons({"X.png": b"1", "X~2.png": b"2"})
    p = W.save_template("X", ICON)
    assert p.name == "X (3).png" and sorted(_on_disk()) == ["X (2).png", "X (3).png", "X.png"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 8.3 short names")
def test_old_names_are_renamed_whole_on_a_drive_with_short_names(tmp_path, monkeypatch):
    """The renamed files get aliases such as USG-90~2.PNG: the name an old icon just gave up.
    Opening USG-90~2.png then finds the renamed file, so checks go by the folder's listing."""
    if not short_names_on(tmp_path):
        pytest.skip("this drive makes no 8.3 short names")
    icons = tmp_path / "icons"
    icons.mkdir()
    monkeypatch.setattr(W, "ICONS", icons)
    old = {"USG-90.png": b"1", **{f"USG-90~{i}.png": bytes([i]) * 9 for i in (*range(2, 10), 50, 51, 52, 53)}}
    for n in sorted(old):
        (icons / n).write_bytes(old[n])
    assert W.migrate_icon_names() == 12
    got = {p.name: p.read_bytes() for p in icons.iterdir()}
    want = {"USG-90.png": b"1", **{f"USG-90 ({i}).png": bytes([i]) * 9 for i in (*range(2, 10), 50, 51, 52, 53)}}
    assert got == want
    assert W.migrate_icon_names() == 0                    # aliases like USG-90~2.PNG aren't old icons
    W.save_template("USG-90", ICON)
    assert {p.name for p in icons.iterdir()} == {*want, "USG-90 (10).png"}


def short_names_on(folder) -> bool:
    p = folder / "a long file name.txt"
    p.write_text("x")
    buf = ctypes.create_unicode_buffer(1024)
    ctypes.windll.kernel32.GetShortPathNameW(str(p), buf, 1024)
    p.unlink()
    return buf.value.rsplit("\\", 1)[-1] != p.name


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 8.3 short names")
def test_icons_written_in_checkout_order_all_survive(tmp_path):
    """What git does on this drive: every icon written in name order reads back as itself."""
    if not short_names_on(tmp_path):
        pytest.skip("this drive makes no 8.3 short names")
    src = {p.name: p.read_bytes() for p in (REPO / "icons").iterdir()}
    out = tmp_path / "icons"
    out.mkdir()
    for name in sorted(src):
        with open(out / name, "wb") as f:
            f.write(src[name])
    got = {p.name: p.read_bytes() for p in out.iterdir()}
    assert sorted(set(src) - set(got)) == []                                  # missing
    assert sorted(n for n in got if got[n] != src[n]) == []                   # written over


@pytest.fixture
def library():
    shutil.rmtree(ROOT / "icons", ignore_errors=True)
    yield ROOT
    shutil.rmtree(ROOT / "icons", ignore_errors=True)


