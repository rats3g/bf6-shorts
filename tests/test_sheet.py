"""Contact sheets of kills, for checking by eye (bf6/sheet.py)."""
from __future__ import annotations

import sys

import numpy as np
import pytest

from bf6 import kills as K
from bf6 import sheet
from bf6.util import CLIPS_JSON, atomic_imwrite, atomic_write_json, imread
from test_kill_review import CLIP, lib  # noqa: F401 - lib is a fixture


@pytest.fixture
def kills(lib):  # noqa: F811
    """Six kills (test_kill_review); one of them with the wide feed line and the picture detection saves."""
    atomic_write_json(CLIPS_JSON, {CLIP: {"name": "Jägermeister Night.mp4", "path": "/x/Night.mp4"}})
    atomic_imwrite(K.line_path(CLIP, 10), np.full((30, 900, 3), (0, 0, 200), np.uint8))
    atomic_imwrite(K.snap_path(CLIP, 10), np.full((270, 480, 3), (0, 200, 0), np.uint8))
    return K.load()


def test_a_tile_shows_the_picture_the_line_and_the_icon(kills):
    by_time = {float(r["timestamp"]): r for r in kills}
    full = sheet.tile(by_time[10.0], "Night.mp4")
    assert full.shape == (26 + 360 + 60, 640, 3)
    assert (full[26 + 180, 320] == (0, 200, 0)).all()
    assert (full[26 + 360 + 30, 4:636] == (0, 0, 200)).all() and (full[26 + 360 + 30, 637] == 40).all()  # cut at the edge
    K.snap_path(CLIP, 20).unlink()
    assert sheet.tile(by_time[20.0], "Night.mp4").shape == (86, 640, 3)


def test_sheets_are_made_afresh(kills, tmp_path):
    (tmp_path / "kills_09.jpg").write_text("of an earlier time")
    (tmp_path / "other_01.jpg").write_text("not mine")
    got = sheet.sheets(kills, tmp_path, cols=2, per_sheet=4)
    assert [p.name for p in got] == ["kills_01.jpg", "kills_02.jpg"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["kills_01.jpg", "kills_02.jpg", "other_01.jpg"]
    assert imread(got[0]).shape == (2 * 446, 1280, 3)          # all as high as the highest
    assert imread(got[1]).shape == (214, 1280, 3)              # the two left


def test_from_the_command_line(kills, tmp_path, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(sheet, "sheets", lambda rows, out: seen.append([float(r["timestamp"]) for r in rows]) or [out / "a.jpg"])

    def call(*args):
        monkeypatch.setattr(sys, "argv", ["sheet", *args, "--out", str(tmp_path)])
        sheet.main()
        return seen.pop()
    assert call() == [5, 10, 20, 30, 40, 50]
    assert call("night") == call(CLIP) == [5, 10, 20, 30, 40, 50] and call("day") == []
    low = [float(r["timestamp"]) for r in kills if float(r["confidence"] or 0) < 0.6]
    assert call("--low", "0.6") == sorted(low)
    assert str(tmp_path / "a.jpg") in capsys.readouterr().out
