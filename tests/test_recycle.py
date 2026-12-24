"""The Recycle Bin (bf6/recycle.py): what it can't keep is refused, as Windows would delete it for good without a word.
The rules are tested everywhere; the real bin on Windows in CI only, where the tests change its settings."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from bf6 import recycle as RB
from conftest import made_once

GB = 1024 ** 3


@pytest.fixture
def windows(monkeypatch):
    """As on a Windows PC with one drive: windows(kind, settings) says what it is."""
    monkeypatch.delenv("BF6_RECYCLE", raising=False)
    monkeypatch.setattr(RB.sys, "platform", "win32")
    monkeypatch.setattr(RB, "_root", lambda path: "D:\\")
    monkeypatch.setattr(RB, "_delete", lambda path: pytest.fail("Windows was asked to delete it"))

    def drive(kind: int, settings=(50 * GB, False, 0)):
        monkeypatch.setattr(RB, "_drive_type", lambda root: kind)
        monkeypatch.setattr(RB, "_settings", lambda root: settings)
    return drive


@pytest.fixture
def clip(tmp_path) -> Path:
    f = tmp_path / "Replay.mp4"
    f.write_bytes(b"x" * 5000)
    return f


@pytest.mark.parametrize("kind, what", [(4, "network drive"), (2, "USB stick"), (5, "CD"), (0, "can't tell")])
def test_a_drive_without_a_recycle_bin_is_refused(windows, clip, kind, what):
    windows(kind)
    with pytest.raises(RB.NoBin, match=what):
        RB.recycle(clip)
    assert clip.read_bytes() == b"x" * 5000 and [p.name for p in clip.parent.iterdir()] == ["Replay.mp4"]


@pytest.mark.parametrize("settings, why", [((4999, False, 0), "bigger .* than the Recycle Bin of D: can hold"),
                                           ((9000, False, 4001), "too full: it has room for"),
                                           ((50 * GB, True, 0), "switched off for D:"),
                                           (None, "doesn't say how much")])
def test_what_the_recycle_bin_would_not_keep_is_refused(windows, clip, settings, why):
    windows(3, settings)
    with pytest.raises(RB.NoBin, match=why):
        RB.recycle(clip)
    assert clip.is_file()


def test_a_file_that_didnt_reach_the_bin_is_put_back(windows, clip, monkeypatch):
    """Whatever Windows was asked and said: if it deleted the file, nothing is lost."""
    windows(3)
    monkeypatch.setattr(RB, "_delete", lambda path: path.unlink() or 0)
    with pytest.raises(RB.NoBin, match="put back: nothing is lost"):
        RB.recycle(clip)
    assert clip.read_bytes() == b"x" * 5000 and [p.name for p in clip.parent.iterdir()] == ["Replay.mp4"]


def test_a_file_that_reached_the_bin_leaves_nothing_behind(windows, clip, tmp_path, monkeypatch):
    windows(3)
    (tmp_path / "bin").mkdir()
    monkeypatch.setattr(RB, "_delete", lambda path: os.rename(path, tmp_path / "bin" / "$R1.mp4") or 0)
    RB.recycle(clip)
    assert [p.name for p in tmp_path.iterdir()] == ["bin"] and (tmp_path / "bin" / "$R1.mp4").stat().st_nlink == 1


def test_a_file_that_is_open_or_cant_be_kept_stays(windows, clip, monkeypatch):
    windows(3)
    monkeypatch.setattr(RB, "_delete", lambda path: 0x20)
    with pytest.raises(OSError, match="error 0x20.*open"):
        RB.recycle(clip)
    assert [p.name for p in clip.parent.iterdir()] == ["Replay.mp4"]
    monkeypatch.setattr(RB, "_delete", lambda path: pytest.fail("Windows was asked to delete it"))
    monkeypatch.setattr(RB.os, "link", lambda a, b: (_ for _ in ()).throw(OSError(1, "Incorrect function")))      # exFAT
    with pytest.raises(RB.NoBin, match="can't be made sure"):
        RB.recycle(clip)
    assert clip.is_file()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has one")
def test_elsewhere_than_windows_nothing_is_moved(clip, monkeypatch):
    monkeypatch.delenv("BF6_RECYCLE", raising=False)
    with pytest.raises(RB.NoBin, match="Only Windows"):
        RB.recycle(clip)
    assert clip.is_file()


# ---------------------------------------------------------------- the real one
@pytest.fixture
def real_bin(tmp_path, tmp_path_factory, monkeypatch):
    """real_bin(holds in MB, off): sets up the Recycle Bin of the drive that tmp_path is on, one test at a time."""
    if sys.platform != "win32" or not os.environ.get("CI"):
        pytest.skip("the real Recycle Bin: Windows on CI only (it would change the owner's settings)")
    import winreg

    from filelock import FileLock
    monkeypatch.delenv("BF6_RECYCLE", raising=False)
    root = RB._root(tmp_path.resolve())
    with FileLock(made_once(tmp_path_factory, "bin", lambda p: p.mkdir(parents=True) or p).with_name("bin.lock")):
        (tmp_path / "first.mp4").write_bytes(b"1")
        RB.recycle(tmp_path / "first.mp4")            # now it has its settings
        was = RB._settings(root)

        def put(holds: int, off: bool = False):
            buf = RB.ctypes.create_unicode_buffer(128)
            RB.ctypes.windll.kernel32.GetVolumeNameForVolumeMountPointW(RB.ctypes.c_wchar_p(root), buf, 128)
            key = f"{RB.VOLUMES}\\{buf.value[buf.value.find('{'):buf.value.find('}') + 1]}"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, "MaxCapacity", 0, winreg.REG_DWORD, holds)
                winreg.SetValueEx(k, "NukeOnDelete", 0, winreg.REG_DWORD, int(off))
        yield put
        put(was[0] // RB.MB)


def big(folder: Path, name: str = "Replay ü.mp4", mb: int = 3) -> Path:
    f = folder / name
    f.write_bytes(b"x" * mb * RB.MB)
    return f


def test_the_real_bin_takes_files_and_folders(real_bin, tmp_path):
    before = RB.bin_of(tmp_path).used
    RB.recycle(big(tmp_path))
    d = tmp_path / "a short"
    (d / "sub").mkdir(parents=True)
    big(d / "sub")
    RB.recycle(d)
    assert list(tmp_path.iterdir()) == [] and RB.bin_of(tmp_path).used == before + 6 * RB.MB
    with pytest.raises(OSError, match="doesn't exist"):
        RB.recycle(d)


def test_the_real_bin_refuses_what_it_would_not_keep(real_bin, tmp_path):
    f = big(tmp_path)
    real_bin(2)
    with pytest.raises(RB.NoBin, match="bigger"):
        RB.recycle(f)
    real_bin(5000, off=True)
    with pytest.raises(RB.NoBin, match="switched off"):
        RB.recycle(f)
    real_bin(5000)
    RB.recycle(big(tmp_path, "older.mp4"))
    real_bin(RB.bin_of(tmp_path).used // RB.MB + 2)
    with pytest.raises(RB.NoBin, match="too full"):
        RB.recycle(f)
    assert f.stat().st_size == 3 * RB.MB
    share = Path("\\\\localhost\\" + str(f.resolve()).replace(":", "$", 1))
    assert share.is_file()                            # this PC's own drive, by way of the network
    with pytest.raises(RB.NoBin, match="network drive"):
        RB.recycle(share)
    assert [p.name for p in tmp_path.iterdir()] == [f.name]


def test_windows_deleting_it_for_good_after_all_loses_nothing(real_bin, tmp_path, monkeypatch):
    """The settings were read wrong, say: Windows does delete it, and it's put back."""
    f = big(tmp_path)
    real_bin(1)
    monkeypatch.setattr(RB, "bin_of", lambda path: RB.Bin("C:"))
    with pytest.raises(RB.NoBin, match="put back: nothing is lost"):
        RB.recycle(f)
    assert f.stat().st_size == 3 * RB.MB and [p.name for p in tmp_path.iterdir()] == [f.name]


def test_a_file_in_use_stays_in_the_folder(real_bin, tmp_path):
    f = big(tmp_path)
    with open(f, "rb"), pytest.raises(OSError, match="open"):
        RB.recycle(f)
    assert [p.name for p in tmp_path.iterdir()] == [f.name]
