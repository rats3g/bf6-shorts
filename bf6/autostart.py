"""Start with Windows: a shortcut in this user's Startup folder that opens the tool in a minimized window, without the
browser. The home page's tick (`switch`) makes and deletes it; nothing else remembers it, so whoever deletes the
shortcut by hand has switched it off too.

There is one shortcut for all copies of the tool: it is this copy's when it starts in this copy's folder. Windows can
leave it out all the same, when it's switched off under Settings > Apps > Startup (or in Task Manager). That is the
user's choice, so it's only read here, and said on the page.

BF6_STARTUP=<folder>: used instead of the Startup folder (the tests). Without it a test copy (BF6_ROOT) can't be
started with Windows: a shortcut can't say BF6_ROOT, so it would start the real one.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path

from .serving import Refused
from .util import APP, FROZEN, ROOT, delete_file, log

if sys.platform == "win32":       # up here: after an update nothing can be imported any more (bf6/update.py)
    import winreg

NAME = "bf6-shorts.lnk"
ARGS = ["home", "--no-browser"]
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder"     # what Windows' settings switched off
CSIDL_STARTUP, SW_SHOWMINNOACTIVE = 7, 7


def possible() -> bool:
    return sys.platform == "win32" and (ROOT == APP or bool(os.environ.get("BF6_STARTUP")))


def link() -> Path:
    if os.environ.get("BF6_STARTUP"):
        return Path(os.environ["BF6_STARTUP"]) / NAME
    buf = ctypes.create_unicode_buffer(1024)
    err = ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_STARTUP, None, 0, buf)
    if err or not buf.value:
        raise OSError(f"Windows doesn't say where its Startup folder is (error {err & 0xffffffff:#x})")
    return Path(buf.value) / NAME


def status() -> dict | None:
    """For the page: "on", "other" (the folder of another copy, which starts instead) and "blocked" (switched off in
    Windows' settings). None: not possible here."""
    if not possible():
        return None
    try:
        f = link()
        folder = _folder(f)
    except OSError:          # not a shortcut, or being replaced: switching it on writes a new one
        return {"on": False, "other": "", "blocked": False}
    mine = folder is not None and _same(folder, APP)
    return {"on": mine, "other": "" if mine or folder is None else folder, "blocked": mine and switched_off()}


def switch(on) -> dict:
    if not isinstance(on, bool):
        raise Refused("Send on: true or false")
    if not possible():
        raise Refused("Only the tool itself can start with Windows, not a test copy" if sys.platform == "win32" else
                      "Only possible on Windows")
    now = status()
    try:
        if on and not now["on"]:
            f = link()
            f.parent.mkdir(parents=True, exist_ok=True)
            write(f, *program(), APP)
            log(f"Starts with Windows from now on ({f})")
        elif not on and now["on"]:
            delete_file(link())
            log("Doesn't start with Windows any more")
    except OSError as e:
        raise Refused(f"Could not change the Startup folder: {e.strerror or e}") from None
    return status()


def program() -> tuple[str, list[str]]:
    """What the shortcut starts, and with what."""
    return sys.executable, ARGS if FROZEN else [str(APP / "run.py"), *ARGS]


def switched_off() -> bool:
    """Is it switched off in Windows' settings?"""
    if os.environ.get("BF6_STARTUP"):
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED) as k:
            return _off(winreg.QueryValueEx(k, NAME)[0])
    except OSError:          # never switched there
        return False


def _off(value) -> bool:
    """Of the bytes Windows keeps of it, the first is odd when it's off (2 and 6: on, 3 and 7: off)."""
    return isinstance(value, bytes) and bool(value[:1]) and value[0] % 2 == 1


def _same(a, b) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:          # one of them is gone
        return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


_read: dict = {}        # the shortcut last read, as the page asks every second: {"key", "folder"}


def _folder(f: Path) -> str | None:
    """The folder that the shortcut starts in; None when there is no shortcut."""
    try:
        st = f.stat()
    except FileNotFoundError:
        return None
    key = (str(f), st.st_mtime_ns, st.st_size)
    if _read.get("key") != key:
        _read.update(key=key, folder=read(f)["folder"])
    return _read["folder"]


# ---------------------------------------------------------------- shortcuts, as Windows makes them (Windows only)
class _Guid(ctypes.Structure):
    _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]


SHELL = (0xC0, 0, 0, 0, 0, 0, 0, 0x46)
SHELL_LINK = _Guid(0x00021401, 0, 0, SHELL)            # CLSID_ShellLink
I_SHELL_LINK = _Guid(0x000214F9, 0, 0, SHELL)          # IShellLinkW
I_PERSIST_FILE = _Guid(0x0000010B, 0, 0, SHELL)        # IPersistFile


def _call(obj, index: int, *args, types=()):
    """Calls a COM object's function by its place in the interface; OSError when it fails."""
    ctypes.WINFUNCTYPE(ctypes.HRESULT, *types)(index, "COM")(obj, *args)


def _release(obj):
    ctypes.WINFUNCTYPE(ctypes.c_ulong)(2, "Release")(obj)


@contextmanager
def _shell_link():
    """A new shortcut of Windows' own: (IShellLinkW, its IPersistFile)."""
    ole = ctypes.WinDLL("ole32")
    ole.CoCreateInstance.argtypes = [ctypes.POINTER(_Guid), ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Guid),
                                     ctypes.POINTER(ctypes.c_void_p)]
    ole.CoCreateInstance.restype = ctypes.HRESULT
    begun = ole.CoInitializeEx(None, 2) >= 0            # apartment threaded; fails when this thread is another kind, which will do
    try:
        obj, file = ctypes.c_void_p(), ctypes.c_void_p()
        ole.CoCreateInstance(ctypes.byref(SHELL_LINK), None, 1, ctypes.byref(I_SHELL_LINK), ctypes.byref(obj))
        try:
            _call(obj, 0, ctypes.byref(I_PERSIST_FILE), ctypes.byref(file),
                  types=(ctypes.POINTER(_Guid), ctypes.POINTER(ctypes.c_void_p)))
            try:
                yield obj, file
            finally:
                _release(file)
        finally:
            _release(obj)
    finally:
        if begun:
            ole.CoUninitialize()


def write(f: Path, exe: str, args: list[str], folder: Path):
    """Makes the shortcut, over one that is there: exe with args, in that folder, in a minimized window."""
    text = (wintypes.LPCWSTR,)
    with _shell_link() as (obj, file):
        _call(obj, 20, str(exe), types=text)                              # SetPath
        _call(obj, 11, subprocess.list2cmdline(args), types=text)         # SetArguments
        _call(obj, 9, str(folder), types=text)                            # SetWorkingDirectory
        _call(obj, 7, "Finds your kills and makes shorts of them", types=text)      # SetDescription
        _call(obj, 15, SW_SHOWMINNOACTIVE, types=(ctypes.c_int,))         # SetShowCmd
        _call(file, 6, str(f), True, types=(wintypes.LPCWSTR, wintypes.BOOL))       # Save


def read(f: Path) -> dict:
    """What a shortcut starts: {"exe", "args", "folder", "show"}. OSError when it isn't one."""
    buf, show, text = ctypes.create_unicode_buffer(2048), ctypes.c_int(), (wintypes.LPWSTR, ctypes.c_int)
    with _shell_link() as (obj, file):
        _call(file, 5, str(f), 0, types=(wintypes.LPCWSTR, wintypes.DWORD))         # Load
        out = {}
        _call(obj, 3, buf, len(buf), None, 0, types=(*text, ctypes.c_void_p, wintypes.DWORD))      # GetPath
        out["exe"] = buf.value
        for key, index in (("args", 10), ("folder", 8)):                  # GetArguments, GetWorkingDirectory
            _call(obj, index, buf, len(buf), types=text)
            out[key] = buf.value
        _call(obj, 14, ctypes.byref(show), types=(ctypes.POINTER(ctypes.c_int),))   # GetShowCmd
    return {**out, "show": show.value}
