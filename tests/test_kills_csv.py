"""kills.csv edited by hand (bf6/kills.py): as Excel saves it, and when it can't be read."""
from __future__ import annotations

import csv
import io
import shutil

import pytest

from bf6 import backup as BK
from bf6 import disk as D
from bf6 import home as H
from bf6 import kills as K
from bf6 import moments as M
from bf6 import previews as P
from bf6.util import KILLS_CSV, MOMENTS_CSV, ROOT, SHORTS, WORK, atomic_write_json, load_config, read_csv

CLIP = {"name": "a.mp4", "path": "/x/a.mp4", "duration": 60, "recorded_at": "2026-12-15T21:46:58"}


def row(t: str, weapon: str) -> dict:
    return {"clip": "a1b2c3d4e5f6", "timestamp": t, "recorded_at": "2026-12-15T21:46:58", "weapon": weapon, "method": "template",
            "confidence": "0.90", "manual": "false", "victim": "Jörg", "detect_conf": "0.95"}


@pytest.fixture
def kills():
    """Two kills, as the tool writes them."""
    def clean():
        for p in (WORK, SHORTS):
            shutil.rmtree(p, ignore_errors=True)
        for f in (KILLS_CSV, MOMENTS_CSV, ROOT / "clips.json", ROOT / "config.yaml"):
            f.unlink(missing_ok=True)
    clean()
    (ROOT / "config.yaml").write_text("player_name: Tester\nclip_sources: [clips/]\n", encoding="utf-8")
    atomic_write_json(ROOT / "clips.json", {"a1b2c3d4e5f6": CLIP})
    K.save([row("10.00", "M4A1"), row("20.50", "M67")])
    M.run_moments(load_config())
    yield
    clean()


def edited(sep: str = ",", **change) -> str:
    """kills.csv after its first weapon was changed by hand; change: other values, for each row."""
    rows = [{**r, **change} for r in read_csv(KILLS_CSV)]
    rows[0]["weapon"] = "Gewehr Ä"
    out = io.StringIO()
    w = csv.DictWriter(out, K.FIELDS, delimiter=sep)
    w.writeheader()
    w.writerows(rows)
    return out.getvalue()


@pytest.mark.parametrize("save", [
    lambda: edited(";").encode("utf-8-sig"),                 # "CSV UTF-8" where a comma is used for decimals
    lambda: edited(";").encode("cp1252"),                    # "CSV"
    lambda: edited("\t").encode("utf-16"),                   # "Unicode text"
    lambda: (edited() + "," * 9 + "\r\n" + "," * 11 + "\r\n\r\n").encode(),      # rows that were emptied
    lambda: edited(";", confidence="0,9", detect_conf="0,95").encode("utf-8-sig"),
    lambda: edited(recorded_at="12/15/2026 21:46", manual="FALSE").encode(),
], ids=["semicolons", "Windows' code page", "Unicode text", "empty rows", "decimal commas", "another date"])
def test_a_weapon_typed_in_excel(kills, save):
    KILLS_CSV.write_bytes(save())
    assert not H.status()["config"]["problem"]
    M.run_moments(load_config())
    got = K.load()
    assert [(r["weapon"], r["manual"], float(r["timestamp"])) for r in got] == [("Gewehr Ä", "true", 10), ("M67", "false", 20.5)]
    assert {r["recorded_at"] for r in got} == {"2026-12-15T21:46:58"} and {float(r["confidence"]) for r in got} == {1, 0.9}
    assert [m["weapons"] for m in M.load()] == ["Gewehr Ä", "M67"]
    assert KILLS_CSV.read_text(encoding="utf-8").startswith("clip,timestamp,")          # the tool's own way again


@pytest.mark.parametrize("damaged, why", [
    (b"\0" * 300, "it has no timestamp column"), (b"", "it has no timestamp column"), (b"PK\x03\x04 a workbook", "it has no timestamp column"),
    ("clip,timestamp\na1b2c3d4e5f6,ten\n".encode(), "line 2: timestamp must be a number, not 'ten'"),
    ("clip,timestamp\na1b2c3d4e5f6,1\n,2\n".encode(), "line 3 has no clip"),
    ("clip,timestamp\n5.7E+11,1\n".encode(), "line 2: Excel made a number of the clip's name (5.7E+11)"),
], ids=["zeros", "empty", "a workbook", "no number", "no clip", "a clip as a number"])
def test_one_that_cant_be_read_says_why_and_is_left_alone(kills, damaged, why):
    """It was saved as a list of no kills, or every page and analysis failed with "'clip'"."""
    BK.make("before")
    KILLS_CSV.write_bytes(damaged)
    st = H.status()
    assert st["config"]["problem"] == f"kills.csv can't be read: {why}. Correct it, or go back to a backup on the Disk use page."
    assert st["counts"]["kills"] == 0 and H.library()["weapons"] == []
    with pytest.raises(SystemExit, match="kills.csv can't be read"):
        M.run_moments(load_config())
    assert KILLS_CSV.read_bytes() == damaged and len(M.load()) == 2
    BK.restore(BK.listing()[-1]["name"])
    assert [r["weapon"] for r in K.load()] == ["M4A1", "M67"] and not H.status()["config"]["problem"]


def test_a_damaged_clips_json_says_so_and_can_be_put_back(kills):
    BK.make("before")
    (ROOT / "clips.json").write_bytes(b"\0" * 200)
    assert H.status()["config"]["problem"].startswith("clips.json can't be read: ")
    with pytest.raises(SystemExit, match="clips.json can't be read"):
        D.scan()
    BK.restore(BK.listing()[-1]["name"])
    assert not H.status()["config"]["problem"] and D.scan()


def test_a_bad_cut_list_doesnt_keep_the_others_from_their_previews(kills, capsys):
    for name, text in (("good", "order,moment_id,in,out\n1,streak_x_1000,1,2\n"), ("bad", "nonsense\n1\n")):
        (SHORTS / name).mkdir(parents=True)
        (SHORTS / name / "cutlist.csv").write_text(text, encoding="utf-8")
    assert P.in_cut_lists() == {"streak_x_1000"} and "bad's cut list can't be read" in capsys.readouterr().out
