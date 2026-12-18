"""icons/ checks out whole on Windows drives that make 8.3 short names.

Windows gives a long name a short alias: USG-90~14.png gets USG-90~1.PNG, USG-90~15.png gets
USG-90~2.PNG, and so on (first six letters, ~1 .. ~4, then a hashed name). Creating a file
whose name is already another file's alias opens that file instead: git writes a fresh
checkout in name order, so USG-90~2.png (written after ~14 .. ~17) went into USG-90~15.png and
every new worktree started with three icons missing and three overwritten.
"""
from __future__ import annotations

import ctypes
import shutil
import sys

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


def test_new_icons_get_names_that_check_out_whole(library):
    for weapon in ("USG-90", "PW7A2", "Mk 24", "SVK-8.6"):
        for _ in range(14):
            W.save_template(weapon, ICON)
    names = sorted(p.name for p in (ROOT / "icons").iterdir())
    assert overwritten(names) == []
    usg = [n for n in names if n.startswith("USG-90")]
    assert sorted(usg, key=lambda n: int(n[7:-4] or 1)) == [
        "USG-90.png", *(f"USG-90~{i}.png" for i in range(2, 10)), *(f"USG-90~{i}.png" for i in range(50, 55))]
    assert "PW7A2~14.png" in names and "Mk 24~14.png" in names       # these never clash: numbered as before
    assert [W.icon_file("USG-90", k) for k in (1, 2, 9, 10, 12)] == [
        "USG-90.png", "USG-90~2.png", "USG-90~9.png", "USG-90~50.png", "USG-90~52.png"]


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


