"""stars.txt (bf6/stars.py): the moments starred on a review page."""
from __future__ import annotations

import shutil

import pytest

from bf6 import stars as ST
from bf6.update import PROTECTED
from bf6.util import STARS_TXT


@pytest.fixture(autouse=True)
def none():
    STARS_TXT.unlink(missing_ok=True)
    yield
    STARS_TXT.unlink(missing_ok=True)


def test_stars_are_kept_by_moment():
    assert ST.load() == []
    ST.put("a", False)
    assert not STARS_TXT.exists()                     # nothing to say
    for mid in ("a", "b", "a"):
        ST.put(mid, True)
    assert ST.load() == ["a", "b"]
    ST.put("a", False)
    assert STARS_TXT.read_text(encoding="utf-8") == ST.ABOUT + "b\n"
    ST.put("b", False)
    assert ST.load() == [] and STARS_TXT.exists()     # a backup of no stars is one too


@pytest.mark.parametrize("saved", ["utf-16", "utf-8-sig"])
def test_lists_that_another_program_saved(saved):
    """Every review page said "'utf-8' codec can't decode byte 0xff", or the first line was lost."""
    from bf6 import shorts as R
    STARS_TXT.write_bytes("a\nb\n".encode(saved))
    assert ST.load() == ["a", "b"]
    ST.put("c", True)
    assert STARS_TXT.read_text(encoding="utf-8") == ST.ABOUT + "a\nb\nc\n"

    d = R.short_dir("friday 2")
    try:
        d.mkdir(parents=True)
        (d / "recipe.yaml").write_text("style: x\n", encoding="utf-8")
        (d / "skipped.txt").write_bytes("a\nb\n".encode(saved))
        (d / "used.txt").write_bytes((R.USED_ABOUT.format("friday") + "c\n").encode(saved))
        s = R.load_short("friday 2")
        assert (s["skipped"], s["used"]) == (["a", "b"], ["c"])
        assert R.sequels() == {"friday": ["friday 2"]}
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_an_update_leaves_them_alone():
    assert STARS_TXT.name in PROTECTED
