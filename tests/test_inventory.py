"""Finding clips (bf6/inventory.py, stage 1)."""
from __future__ import annotations

from bf6 import inventory as I


def names(*sources) -> list[str]:
    return [p.name for p, _ in I.discover([str(s) for s in sources], [], ["mp4"])]


def test_a_folder_or_file_with_brackets_in_its_name(tmp_path):
    """[ ] also mean something in a pattern, so such a folder was searched as one: nothing found."""
    folder = tmp_path / "Clips [BF6]"
    folder.mkdir()
    (folder / "a [1].mp4").write_bytes(b"a")
    (folder / "b.mp4").write_bytes(b"b")
    assert names(folder) == ["a [1].mp4", "b.mp4"]
    assert names(folder / "a [1].mp4") == ["a [1].mp4"]


def test_patterns_still_work(tmp_path):
    for n in ("a1.mp4", "a2.mp4", "b1.mp4"):
        (tmp_path / n).write_bytes(b"x")
    assert names(tmp_path / "a*.mp4") == ["a1.mp4", "a2.mp4"]
    assert names(tmp_path / "[ab]1.mp4") == ["a1.mp4", "b1.mp4"]
