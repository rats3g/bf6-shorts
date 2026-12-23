"""stars.txt (bf6/stars.py): the moments starred on a review page."""
from __future__ import annotations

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


def test_an_update_leaves_them_alone():
    assert STARS_TXT.name in PROTECTED
