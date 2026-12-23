"""New recordings analyzed by themselves while the tool is open, and never at the cost of a game.

A thread of the home page's server looks every few seconds whether the game runs (config.yaml:
game_process), only by the names in the system's list of programs: the game itself is never touched.
  the game starts   an analysis that runs is paused (util.Pause): it lets go of the graphics card
  while it runs     nothing is started, and the clip folders aren't read
  it was closed     after a minute (it may have crashed and be started again, and the last recording may
                    still be being saved) the analysis goes on, or new recordings are analyzed
  otherwise         the clip folders are read once a minute; new recordings that are finished are analyzed
Who presses a button of the page while the game runs gets the analysis anyway.
"""
from __future__ import annotations

import ctypes
import os
import re
import sys
import time
from ctypes import wintypes

from .inventory import SETTLED, being_written, discover
from .util import load_config, log

GAME_EVERY = 5          # seconds between looks whether the game runs
LOOK_EVERY = 60         # seconds between looks for new recordings
AFTER_GAME = 60         # seconds after the game was closed before anything starts
NAMES = {"bf6.exe": "Battlefield 6"}


class _Entry(ctypes.Structure):     # PROCESSENTRY32W
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]


def programs() -> set[str]:
    """The file names of the programs that run, in lower case."""
    if sys.platform == "win32":
        return _windows_programs()
    out = set()
    for pid in os.listdir("/proc") if os.path.isdir("/proc") else []:
        if pid.isdigit():
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    first = f.read().split(b"\0")[0].decode("utf-8", "replace")
            except OSError:      # it just ended
                continue
            out.add(re.split(r"[\\/]", first)[-1].lower())
    return out - {""}


def _windows_programs() -> set[str]:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    for f in (k32.Process32FirstW, k32.Process32NextW):
        f.argtypes, f.restype = [wintypes.HANDLE, ctypes.POINTER(_Entry)], wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    TH32CS_SNAPPROCESS = 2
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap in (None, ctypes.c_void_p(-1).value):
        raise OSError(f"can't list the running programs (error {ctypes.get_last_error()})")
    out = set()
    try:
        e = _Entry(dwSize=ctypes.sizeof(_Entry))
        more = k32.Process32FirstW(snap, ctypes.byref(e))
        while more:
            out.add(e.szExeFile.lower())
            more = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return out


def games(cfg: dict) -> list[str]:
    """game_process of config.yaml: a program's name or several; [], "" or false for none."""
    got = cfg.get("game_process") or []
    return [str(g).strip().lower() for g in (got if isinstance(got, list) else [got]) if str(g).strip()]


def running_game(cfg: dict) -> str:
    """The game that runs, as the page calls it; "" when none does."""
    names = games(cfg)
    if not names:
        return ""
    there = programs()
    return next((NAMES.get(n, n) for n in names if n in there or f"{n}.exe" in there), "")


class Watch:
    """start(): begins an analysis of the new clips; it may refuse (an exception of type `refused`).
    job(): the analysis that runs (with .pause, a util.Pause, and .anyway: not for a game), or None.
    ready(): can an analysis start at all?"""

    def __init__(self, start, job, ready, refused: type[Exception]):
        self.start, self.job, self.ready, self.refused = start, job, ready, refused
        self.auto = False           # analyze new recordings (not with --no-analyze)
        self.on = False             # the same, and config.yaml allows it
        self.owed = False           # the analysis at the start waits for the game to close
        self.game = ""              # the one that runs
        self.closed: float | None = None     # when it was closed
        self.next_look = 0.0
        self.seen: dict[str, tuple] = {}     # the recordings there were at the last analysis
        self.trouble = ""

    # -- the game
    def look_for_game(self, cfg: dict, now: float):
        was, self.game = self.game, running_game(cfg)
        if was and not self.game:
            self.closed, self.next_look = now, 0.0
        elif self.game and not was:
            self.closed = None

    def clear(self, now: float) -> bool:
        """No game runs, nor did a moment ago."""
        return not self.game and (self.closed is None or now - self.closed >= AFTER_GAME)

    # -- the recordings
    @staticmethod
    def recordings(cfg: dict) -> dict[str, tuple]:
        out = {}
        for path, _ in discover(cfg["clip_sources"], cfg.get("exclude", []), cfg.get("extensions", []), quiet=True):
            try:
                st = path.stat()
            except OSError:         # gone since
                continue
            out[str(path)] = (st.st_size, st.st_mtime)
        return out

    def note(self, cfg: dict):
        """An analysis starts: the recordings it finds are no longer new, also those it can't read or
        that are copies. Those it leaves because they may still be being written are."""
        now = time.time()
        self.seen = {p: st for p, st in self.recordings(cfg).items() if abs(now - st[1]) >= SETTLED}

    def something_new(self, cfg: dict) -> bool:
        for path, st in self.recordings(cfg).items():
            if self.seen.get(path) != st:
                try:
                    if not being_written(path, st[1]):
                        return True
                except OSError:
                    continue
        return False

    # -- both
    def tick(self, now: float):
        if not self.ready():
            self.on = False
            return
        cfg = load_config()
        self.on = self.auto and cfg.get("auto_analyze") is not False
        self.look_for_game(cfg, now)
        job = self.job()
        if job:
            if not self.game:
                job.anyway = False       # that was for this time the game ran
            if self.game and not job.anyway:
                if not job.pause.held:
                    job.pause.hold()
                    log(f"Paused: {self.game} is running. Goes on after you close it.")
            elif job.pause.held and (self.game or self.clear(now)):
                job.pause.go()
                log("Going on with the analysis.")
            return
        if not self.clear(now):
            return
        if not self.owed:
            if not self.on or now < self.next_look:
                return
            self.next_look = now + LOOK_EVERY
            if not self.something_new(cfg):
                return
        try:
            self.start()
            self.owed = False
        except self.refused:       # an update, say: at the next look
            pass

    def keep(self, over):
        """Ticks until over()."""
        while not over():
            try:
                self.tick(time.monotonic())
                self.trouble = ""
            except (Exception, SystemExit) as e:      # a drive that is away, config.yaml half edited: try again
                if str(e) != self.trouble:
                    self.trouble = str(e)
                    log(f"Could not look for new recordings: {e}")
            time.sleep(GAME_EVERY)
