import pytest

from bf6 import weapon_text as T
from bf6 import weapons


@pytest.fixture(autouse=True)
def weapon_list(monkeypatch):
    lines = ["M4A1", "M67", "SCW-10", "B36A4", "USG-90", "P90 = USG-90"]
    monkeypatch.setattr(weapons, "_weapon_lines", lambda: lines)


@pytest.mark.parametrize("raw, want", [
    ("M4A1", ("M4A1", 1.0)),        # exact
    ("m4a1", ("M4A1", 1.0)),
    ("P90", ("USG-90", 1.0)),       # alias
    ("M4AI", ("M4A1", 0.95)),       # look-alike characters
    ("SCW-1O", ("SCW-10", 0.95)),
    ("B36A", ("B36A4", 0.85)),      # close enough
    ("Zzqx!", ("Zzqx", 0.5)),       # not a listed weapon: kept as read, cleaned
])
def test_snap(raw, want):
    assert T.snap(raw) == want


def test_fold_treats_look_alikes_as_equal():
    assert T._fold("SCW-1O") == T._fold("SCW-10")
    assert T._fold("M67") != T._fold("M4A1")
