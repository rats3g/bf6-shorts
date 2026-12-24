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


# ---------------------------------------------------------------- names you confirmed by hand
def row(t: float, weapon: str, text: str, manual: bool = False, conf: str = "0.50") -> dict:
    return {"clip": "c1", "timestamp": f"{t:.2f}", "weapon": weapon, "method": "manual" if manual else "text",
            "confidence": conf, "manual": "true" if manual else "false", "detect_conf": "0.90", "weapon_text": text}


def test_a_name_you_confirmed_is_known():
    assert T.snap("SCW-12") == ("SCW-10", 0.85) and T.snap("VECTOR") == ("VECTOR", 0.5)
    by_hand = T.Known([row(1, "SCW-12", "SCW-12", True), row(2, "VECTOR", "", True)])
    assert T.snap("SCW-12", by_hand) == ("SCW-12", 1.0)
    assert T.snap("vector", by_hand) == ("VECTOR", 1.0)         # named on an icon line: known in text too
    assert T.snap("VECT0R", by_hand) == ("VECTOR", 0.95)        # and read past OCR errors like a listed name
    assert T.snap("SCW-10", by_hand) == ("SCW-10", 1.0)         # the list still has its own


def test_only_your_own_names_teach_and_only_from_texts_like_them():
    known = T.Known([row(1, "VECTOR", "VECTOR"), row(2, "not a kill", "FAMAS", True), row(3, "unknown", "?", True),
                     row(4, "M67", "CLAN", True), row(5, "M4A1", "M4A1X", True)])
    assert known.names == ["M67", "M4A1"] and known.texts == {"m4a1x": "M4A1"}      # never a clan tag
    twice = [row(1, "SCW-12", "SCW-12", True), row(2, "SCW-10", "SCW-12", True)]
    assert T.Known(twice).texts == {}                           # one each way: nothing learned
    assert T.Known([*twice, row(3, "SCW-12", "SCW-12", True)]).texts == {"scw12": "SCW-12"}


def test_naming_a_kill_names_the_others_with_its_text():
    rows = [row(1, "SCW-12", "SCW-12", True), row(2, "SCW-12", "SCW-12"), row(3, "SCW-10", "scw-12", conf="0.85"),
            row(4, "SCW-10", "SCW-10", conf="0.75"), row(5, "B36A4", "SCW-12", True), row(6, "VECTOR", "VECTOR"),
            row(7, "not a kill", "SCW-12"), row(8, "unknown", "?")]
    rows.append(row(9, "SCW-12", "SCW-12", True))
    was = T.name_same_text(rows, {"SCW-12"})
    assert {k: r["weapon"] for k, r in was.items()} == {"c1@2.00": "SCW-12", "c1@3.00": "SCW-10"}
    assert [(r["weapon"], r["confidence"]) for r in rows[:6]] == [
        ("SCW-12", "0.50"), ("SCW-12", "0.90"), ("SCW-12", "0.90"), ("SCW-10", "0.75"), ("B36A4", "0.50"), ("VECTOR", "0.50")]
    assert [r["weapon"] for r in rows[6:8]] == ["not a kill", "unknown"]
    # A listed name teaches nothing: one unsure read of it isn't made sure by another kill.
    rows = [row(1, "M4A1", "M4A1", True), row(2, "M4A1", "M4A1", conf="0.75")]
    assert T.name_same_text(rows, {"M4A1"}) == {}


def test_known_follows_kills_csv(monkeypatch, tmp_path):
    from bf6 import kills as K
    from bf6.util import write_csv
    for module in (T, K):
        monkeypatch.setattr(module, "KILLS_CSV", tmp_path / "kills.csv")
    assert T.snap("VECTOR")[1] == 0.5                           # no file yet
    write_csv(T.KILLS_CSV, [row(1, "VECTOR", "VECTOR", True)], K.FIELDS)
    assert T.snap("VECTOR")[1] == 1.0
    write_csv(T.KILLS_CSV, [row(1, "not a kill", "VECTOR", True)], K.FIELDS)
    assert T.snap("VECTOR")[1] == 0.5
