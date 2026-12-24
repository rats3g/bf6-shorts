"""The Windows Recycle Bin, and nothing but the Recycle Bin.

Windows deletes a file for good, without a word, when it's asked to put one in the bin (SHFileOperationW, no
questions) that can't go there. Seen on Windows with a test file each (tests/test_recycle.py):
  a drive without a bin     a network drive; a USB stick or memory card
  a file too big for it     each drive's bin holds so much (its Properties; about 5% of the drive)
  a bin that is off         "Don't move files to the Recycle Bin" in its Properties
And a full bin makes room by deleting what is oldest in it, some time later: moving several files that fit one
by one can push the first of them out. So `recycle` looks at all that first (`bin_of`, `Bin.check`) and refuses:
NoBin says why.

It doesn't rely on that alone. While Windows moves a file, a second name for it (a hard link) keeps it: if the bin
didn't get it, it goes back to its own name. A drive that can't make one (exFAT) is refused too.

BF6_RECYCLE=0 (the tests, test copies): files go to recycled/ in the data folder instead, and no bin is asked.
"""
from __future__ import annotations

import ctypes
import os
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from .util import ROOT, log

if sys.platform == "win32":       # up here: after an update nothing can be imported any more (bf6/update.py)
    import winreg

STAND_IN = ROOT / "recycled"
KEEP = ".bf6-keep"                # added to the name of the hard link, there for a moment
FIXED, KINDS = 3, {2: "a USB stick or memory card", 4: "a network drive", 5: "a CD or DVD", 6: "a RAM disk"}      # GetDriveTypeW
VOLUMES = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume"      # each bin's settings
MB = 1024 * 1024
ENLARGE = "You can make it bigger: right-click the Recycle Bin on the desktop, Properties."


class NoBin(OSError):
    """It can't go to the Recycle Bin: Windows would delete it for good. Nothing was done to it."""


@dataclass
class Bin:
    drive: str                    # "C:"
    holds: int | None = None      # bytes; None: no limit (BF6_RECYCLE=0)
    used: int = 0

    @property
    def room(self) -> int | None:
        return None if self.holds is None else max(0, self.holds - self.used)

    def check(self, size: int):
        """NoBin when something of `size` bytes doesn't fit."""
        if self.holds is None:
            return
        if size > self.holds:
            raise NoBin(f"It is bigger ({_gb(size)}) than the Recycle Bin of {self.drive} can hold ({_gb(self.holds)}), "
                        f"so Windows would delete it for good. {ENLARGE}")
        if size > self.room:
            raise NoBin(f"The Recycle Bin of {self.drive} is too full: it has room for {_gb(self.room)}, and this is {_gb(size)}. "
                        f"Windows would delete the oldest things in it for good. Empty it first. {ENLARGE}")


def _gb(n: int) -> str:
    return f"{n / MB / 1024:.1f} GB" if n >= 1024 * MB else f"{n / MB:.1f} MB"


def test_copy() -> bool:
    return os.environ.get("BF6_RECYCLE") == "0"


def bin_of(path: Path, known: dict[str, Bin | NoBin] | None = None) -> Bin:
    """The bin that a file goes to; NoBin when there is none that keeps it. known: those of the drives looked at
    before, for a list of files."""
    if test_copy():
        return Bin("the test copy")
    if sys.platform != "win32":
        raise NoBin("Only Windows has the Recycle Bin that this needs.")
    root = _root(Path(path).resolve())
    known = {} if known is None else known
    if root not in known:
        try:
            known[root] = _look(root)
        except NoBin as e:
            known[root] = e
    if isinstance(known[root], NoBin):
        raise NoBin(str(known[root]))
    return known[root]


def _look(root: str) -> Bin:
    """The bin of the drive (or mounted folder) at `root`."""
    drive = root.rstrip("\\")
    kind = _drive_type(root)
    if kind != FIXED:
        what = KINDS.get(kind, "a drive Windows can't tell the kind of")
        raise NoBin(f"{drive} is {what}, which has no Recycle Bin: Windows would delete it for good.")
    got = _settings(root)
    if got is None:
        raise NoBin(f"Windows doesn't say how much the Recycle Bin of {drive} holds, so it might delete it for good.")
    holds, off, used = got
    if off:
        raise NoBin(f"The Recycle Bin is switched off for {drive} (its Properties say \"Don't move files to the Recycle Bin\"): "
                    "Windows would delete it for good.")
    return Bin(drive, holds, used)


# ---------------------------------------------------------------- what Windows says (Windows only)
class _BinInfo(ctypes.Structure):      # SHQUERYRBINFO (64-bit)
    _fields_ = [("cbSize", ctypes.c_uint32), ("i64Size", ctypes.c_int64), ("i64NumItems", ctypes.c_int64)]


class _FileOp(ctypes.Structure):       # SHFILEOPSTRUCTW
    _fields_ = [("hwnd", ctypes.c_void_p), ("wFunc", ctypes.c_uint), ("pFrom", ctypes.c_void_p),
                ("pTo", ctypes.c_wchar_p), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", ctypes.c_int),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_wchar_p)]


def _root(path: Path) -> str:
    r"""Where the path's drive begins: C:\, \\server\share\ or a folder a drive is mounted in."""
    buf = ctypes.create_unicode_buffer(1024)
    if not ctypes.windll.kernel32.GetVolumePathNameW(ctypes.c_wchar_p(str(path)), buf, len(buf)):
        raise NoBin(f"Windows can't tell which drive {path} is on, so it might delete it for good.")
    return buf.value


def _drive_type(root: str) -> int:
    return ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root))


def _settings(root: str) -> tuple[int, bool, int] | None:
    """(bytes the bin holds, is it off, bytes in it now); None when Windows doesn't say."""
    buf = ctypes.create_unicode_buffer(128)
    if not ctypes.windll.kernel32.GetVolumeNameForVolumeMountPointW(ctypes.c_wchar_p(root), buf, len(buf)):
        return None
    volume = buf.value[buf.value.find("{"):buf.value.find("}") + 1]
    info = _BinInfo(cbSize=ctypes.sizeof(_BinInfo))
    if ctypes.windll.shell32.SHQueryRecycleBinW(ctypes.c_wchar_p(root), ctypes.byref(info)):
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{VOLUMES}\\{volume}") as k:
            holds, off = winreg.QueryValueEx(k, "MaxCapacity")[0], bool(winreg.QueryValueEx(k, "NukeOnDelete")[0])
    except FileNotFoundError:           # never used yet: it gets Windows' usual size
        total = shutil.disk_usage(root).total // MB
        holds, off = min(total, 40960) // 10 + max(0, total - 40960) // 20, False
    return holds * MB, off, info.i64Size


def _delete(path: Path) -> int:
    """Asks Windows to put it in the bin, without questions or a progress window; returns its error (0: none)."""
    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
    paths = ctypes.create_unicode_buffer(str(path) + "\0")    # a list of paths: each NUL-ended, then a NUL
    op = _FileOp(wFunc=FO_DELETE, pFrom=ctypes.addressof(paths),
                 fFlags=FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI)
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))


# ---------------------------------------------------------------- moving
def size_of(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.is_dir() else path.stat().st_size


def recycle(path: Path):
    """Moves a file or folder to the Recycle Bin. NoBin when Windows would delete it for good instead, OSError when
    it can't be moved: either way it's still where it was."""
    path = Path(path).resolve()
    if not path.exists():
        raise OSError(f"{path} doesn't exist")
    bin_of(path).check(size_of(path))
    if test_copy():
        return _stand_in(path)
    if path.is_dir():                   # (a folder can't have a second name)
        err = _delete(path)
    else:
        err = _delete_kept(path)
    if path.exists():
        raise OSError(f"Couldn't move {path.name} to the Recycle Bin (error {err:#x}); is it, or a file in it, open?")


def _delete_kept(path: Path) -> int:
    """_delete for a file, which is put back when it didn't get to the bin after all."""
    keep = path.with_name(path.name + KEEP)
    if keep.exists() and keep.samefile(path):       # the tool was stopped in the middle, and you put the file back
        keep.unlink()
    names = path.stat().st_nlink
    try:
        os.link(path, keep)
    except OSError as e:
        raise NoBin(f"It can't be made sure that {path.name} reaches the Recycle Bin ({e.strerror or e}), so it stays where it is.") from None
    try:
        return _delete(path)
    finally:
        if path.exists() or keep.stat().st_nlink > names:
            _let_go(keep)
        else:                                       # `keep` is all that is left of it
            os.rename(keep, path)
            raise NoBin(f"Windows didn't put {path.name} in the Recycle Bin but deleted it. It was put back: nothing is lost.")


def _let_go(keep: Path, wait: float = 3.0):
    """Takes the second name away, trying for a moment: a virus scanner can have it open."""
    end = time.monotonic() + wait
    while True:
        try:
            return keep.unlink(missing_ok=True)
        except OSError as e:
            if time.monotonic() >= end:
                return log(f"Could not delete {keep} ({e.strerror or e}): you can.")
            time.sleep(0.05)


def _stand_in(path: Path):
    STAND_IN.mkdir(parents=True, exist_ok=True)
    dest, n = STAND_IN / path.name, 2
    while dest.exists():
        dest, n = STAND_IN / f"{path.stem} ({n}){path.suffix}", n + 1
    shutil.move(str(path), str(dest))
