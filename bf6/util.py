"""Shared helpers: project paths, tool discovery, atomic file writes, config."""
from __future__ import annotations

import csv
import ctypes
import glob
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import yaml

# In the Windows release (PyInstaller, see packaging/) everything lives next to bf6-shorts.exe.
# APP is where the program is; ROOT where its data is: the same folder, unless BF6_ROOT points
# the data at another one (tests and dev/demo_review.py use a sandbox).
FROZEN = bool(getattr(sys, "frozen", False))
APP = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent
ROOT = Path(os.environ["BF6_ROOT"]).resolve() if os.environ.get("BF6_ROOT") else APP
CMD = "bf6-shorts" if FROZEN else "python run.py"   # how the user runs this tool, for hints
TOOLS = APP / "tools"   # ffmpeg and Tesseract bundled with the Windows release
WORK = ROOT / "work"
CLIPS_JSON = ROOT / "clips.json"
KILLS_CSV = ROOT / "kills.csv"
DEATHS_CSV = ROOT / "deaths.csv"
MOMENTS_CSV = ROOT / "moments.csv"
MEND = "Correct it, or go back to a backup on the Disk use page."      # what to do about a damaged one of these
STARS_TXT = ROOT / "stars.txt"
TITLES_TXT = ROOT / "titles.txt"               # titles you posted before (bf6/titles.py)
AUTOMATIONS_JSON = ROOT / "automations.json"
VOICE_TRACKS_JSON = ROOT / "voice-tracks.json"      # which track is really which (bf6/speech.py)
ICONS = ROOT / "icons"
ASSETS = ROOT / "assets"
RECIPES = ROOT / "recipes"
STYLES = ROOT / "styles"
SHORTS = ROOT / "shorts"
CONFIG = ROOT / "config.yaml"
CONFIG_EXAMPLE = ROOT / "config.example.yaml"

DEFAULTS = {
    "clip_sources": ["clips/"],
    "exclude": [],
    "extensions": ["mp4", "mkv", "mov"],
    "player_name": "",
    "moment_gap": 8.0,
    "pad_before": 3.0,
    "pad_after": 2.0,
    "preview_margin": 10.0,
    "sample_fps": 3,
    "low_confidence": 0.7,
    "hwaccel": "auto",
    "auto_analyze": True,
    "game_process": "bf6.exe",
    "notify": True,
    "build_on_card": False,
}


# Held while reading, changing and writing kills.csv, moments.csv or clips.json, so the home
# page's analysis and the kill review (separate threads of one process) don't lose each
# other's changes.
DATA_LOCK = threading.RLock()
# Called with every logged line, and with (done, total, time left) by Progress: the home page
# shows them (bf6/home.py). The console gets every line either way.
LOG_SINKS: list = []
PROGRESS_SINKS: list = []


def locked(fn):
    """Runs fn holding DATA_LOCK."""
    import functools

    @functools.wraps(fn)
    def wrapper(*a, **kw):
        with DATA_LOCK:
            return fn(*a, **kw)
    return wrapper


def log(*a):
    try:
        print(*a, flush=True)
    except UnicodeEncodeError:   # a console code page without the character (e.g. a player name)
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        print(*(str(x).encode(enc, "replace").decode(enc) for x in a), flush=True)
    if LOG_SINKS:
        line = " ".join(str(x) for x in a)
        for sink in list(LOG_SINKS):
            sink(line)


# ---------------------------------------------------------------- config
def load_config() -> dict:
    if not CONFIG.exists():
        if CONFIG_EXAMPLE.exists():
            atomic_write_text(CONFIG, CONFIG_EXAMPLE.read_text(encoding="utf-8"))
            log(f"Created {CONFIG}.\nRun `{CMD} home`: the page asks for your clip folders and your name. Or open the file,"
                f" set clip_sources and player_name (your name as the kill feed shows it), then run {CMD} again.")
            sys.exit(0)
        else:
            atomic_write_text(CONFIG, "clip_sources: [clips/]\n")
            log(f"Created {CONFIG.name} with clip_sources: [clips/]")
    text = CONFIG.read_text(encoding="utf-8")
    data = yaml.safe_load(text) or {}
    if not isinstance(data, dict):
        raise ValueError("not a list of settings")
    cfg = dict(DEFAULTS)
    cfg.update({k: v for k, v in data.items() if v is not None})
    if not isinstance(cfg["player_name"], str):     # 12345 is a number to YAML, 007 is 7 and No is false
        cfg["player_name"] = yaml.load(text, Loader=yaml.BaseLoader)["player_name"]     # as it is written
    for k in ("clip_sources", "exclude", "extensions"):     # one, written without a list
        if isinstance(cfg.get(k), str):
            cfg[k] = [cfg[k]]
    return cfg


def low_confidence(cfg: dict) -> float:
    """Below this a weapon name is worth a look; the usual one when config.yaml has no number there."""
    try:
        return float(cfg.get("low_confidence", DEFAULTS["low_confidence"]))
    except (TypeError, ValueError):
        return DEFAULTS["low_confidence"]


# ---------------------------------------------------------------- atomic IO
def replace_file(src: Path, dst: Path, wait: float = 3.0):
    """os.replace, trying for a moment: Windows refuses while dst is open, such as in a page that
    is loading, a virus scanner or OneDrive."""
    end = time.monotonic() + wait
    while True:
        try:
            return os.replace(src, dst)
        except PermissionError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.05)


def delete_file(path: Path, wait: float = 3.0):
    """Deletes a file, if it's there, trying for a moment: Windows refuses here too while it is open (replace_file)."""
    end = time.monotonic() + wait
    while True:
        try:
            return path.unlink(missing_ok=True)
        except PermissionError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.05)


def part_file(path: Path) -> Path:
    """What a program writes that is `path` once it's done. Each time another name: ffmpeg goes on when the tool was
    stopped dead (or `build` runs next to the home page), and two of them in one file leave a damaged one."""
    return path.with_name(f"{path.stem}.part.{secrets.token_hex(4)}{path.suffix}")


@contextmanager
def making(path: Path, by_content: bool = False):
    """The part_file to write `path` to (`with`): it becomes `path` at the end, or is deleted after an error.
    by_content: the name says what's in it, so one that someone else made meanwhile, and has open, will do."""
    tmp = part_file(path)
    try:
        yield tmp
        try:
            replace_file(tmp, path)
        except PermissionError:
            if not (by_content and path.exists()):
                raise
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:                  # (Windows: still open) Disk use offers to clean it up
            pass


def atomic_write_bytes(path: Path, data: bytes):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")      # each time another: two may save it at once
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        replace_file(tmp, path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_write_text(path: Path, text: str):
    atomic_write_bytes(path, text.encode("utf-8"))


def atomic_write_json(path: Path, obj):
    atomic_write_text(path, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def read_file(path: Path, encoding: str = "utf-8", wait: float = 2.0) -> str:
    """A text file, trying for a moment: Windows refuses to open one just while it is replaced (replace_file)."""
    return _read_bytes(path, wait).decode(encoding)


def _read_bytes(path: Path, wait: float = 2.0) -> bytes:
    end = time.monotonic() + wait
    while True:
        try:
            with open(path, "rb") as f:
                return f.read()
        except PermissionError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.02)


def read_json(path: Path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(read_file(path, "utf-8-sig"))         # (Notepad may have put a mark in front)


def read_made(path: Path, default=None):
    """read_json for a file that the tool made and can do without: a damaged one counts as none, and is made again."""
    try:
        return read_json(path, default)
    except ValueError:         # (no JSON, no UTF-8)
        return default


def text_of(path: Path) -> str:
    """A text file that another program may have saved: with a mark in front, as "Unicode text" (UTF-16) or in
    Windows' own code page."""
    data = _read_bytes(path)
    try:
        return data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("mbcs" if sys.platform == "win32" else "cp1252", errors="replace")


def read_ids(path: Path) -> list[str]:
    """The moment ids in a text file of the tool, one a line (stars.txt, a short's skipped.txt and used.txt); none
    when it isn't there. Lines that begin with # aren't any."""
    lines = text_of(Path(path)).splitlines() if Path(path).exists() else []
    return [s.strip() for s in lines if s.strip() and not s.startswith("#")]


def read_csv(path: Path, needs: str = "") -> list[dict]:
    """The rows of a CSV file, also as Excel saves one: with ; or tabs, as "Unicode text" (UTF-16) or in
    Windows' own code page, and with empty rows (left out). A ValueError when it has no column `needs`: a
    damaged file isn't an empty one."""
    path = Path(path)
    if not path.exists():
        return []
    text = text_of(path)
    head = text.partition("\n")[0]
    sep = next((c for c in ",;\t" if c in head), ",")
    rows = csv.DictReader(io.StringIO(text, newline=""), delimiter=sep)
    if needs and needs not in (rows.fieldnames or []):
        raise ValueError(f"it has no {needs} column")
    return [r for r in rows if any(any(v) if isinstance(v, list) else v for v in r.values())]      # (a list: cells beyond the header)


def write_csv(path: Path, rows: list[dict], fields: list[str]):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    atomic_write_text(path, buf.getvalue())


def atomic_imwrite(path: Path, img, params=None):
    import cv2

    ext = Path(path).suffix or ".png"
    ok, enc = cv2.imencode(ext, img, params or [])
    if not ok:
        raise RuntimeError(f"could not encode {path}")
    atomic_write_bytes(path, enc.tobytes())


def imread(path: Path, flags=None):
    """cv2.imread that handles non-ASCII Windows paths."""
    import cv2
    import numpy as np

    if not Path(path).exists():
        return None
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR if flags is None else flags)


# ---------------------------------------------------------------- tools
_TOOL_CACHE: dict[str, str] = {}


def find_tool(name: str) -> str:
    if name in _TOOL_CACHE:
        return _TOOL_CACHE[name]
    bundled = TOOLS / ("tesseract" if name == "tesseract" else "ffmpeg") / f"{name}.exe"
    exe = str(bundled) if bundled.exists() else shutil.which(name)
    if not exe:
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        candidates = []
        if name in ("ffmpeg", "ffprobe"):
            candidates += glob.glob(str(local / "Microsoft/WinGet/Packages/Gyan.FFmpeg*/*/bin" / f"{name}.exe"))
            candidates += glob.glob(str(local / "Microsoft/WinGet/Links" / f"{name}.exe"))
            candidates += [rf"C:\ffmpeg\bin\{name}.exe"]
        if name == "tesseract":
            candidates += [str(local / "Programs/Tesseract-OCR/tesseract.exe"),
                           r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                           r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"]
        exe = next((c for c in sorted(candidates, reverse=True) if Path(c).exists()), None)
    if not exe:
        sys.exit(f"Could not find {name}. Install it (e.g. winget) or add it to PATH.")
    _TOOL_CACHE[name] = exe
    return exe


class CommandFailed(RuntimeError):
    """A program `run` started that ended with an error: its command, exit code and all it said."""

    def __init__(self, cmd: list[str], code: int, stderr: str):
        super().__init__(f"command failed ({code}): {' '.join(cmd[:6])} ...\n{stderr[-2000:]}")
        self.cmd, self.code, self.stderr = cmd, code, stderr


class Stopped(Exception):
    """The work this thread did was stopped (Stop)."""


class Stop:
    """Lets another thread stop the work of the one that set `working.stop` to this: ends the program
    `run` waits for, and no other starts."""

    def __init__(self):
        self.asked, self.too_late, self.program = False, False, None
        self.lock = threading.Lock()

    def ask(self) -> bool:
        """False when it's too late: the work is as good as done (`finishing`)."""
        with self.lock:
            if self.too_late:
                return False
            self.asked = True
            if self.program:
                self.program.kill()
        return True


class Pause:
    """Lets another thread hold the work of those that have `working.pause` set to this: they wait where they
    call `wait_while_paused`, or stop what they do when they see `paused`."""

    def __init__(self):
        self.going = threading.Event()
        self.going.set()
        self.since, self.before = 0.0, 0.0       # when it was held, and the seconds of the times before

    @property
    def held(self) -> bool:
        return not self.going.is_set()

    def hold(self):
        if not self.held:
            self.since = time.monotonic()
            self.going.clear()

    def go(self):
        if self.held:
            self.before += time.monotonic() - self.since
            self.going.set()

    def seconds(self) -> float:
        """How long it was held, all together."""
        return self.before + (time.monotonic() - self.since if self.held else 0)


# Of what this thread does: .stop, the Stop when it can be stopped; .pause, the Pause when it can wait; .low, True
# when it gives way to other programs (give_way).
working = threading.local()


def paused() -> bool:
    pause = getattr(working, "pause", None)
    return pause is not None and pause.held


def wait_while_paused():
    pause = getattr(working, "pause", None)
    if pause is not None:
        pause.going.wait()


def busy_clock() -> float:
    """time.monotonic, standing still while the thread's work is paused."""
    pause = getattr(working, "pause", None)
    return time.monotonic() - (pause.seconds() if pause else 0)


def give_way():
    """From here on this thread, and the programs it starts, give way to other programs."""
    working.low = True
    try:
        if sys.platform == "win32":        # (the programs: program_flags)
            k32 = ctypes.WinDLL("kernel32")
            k32.GetCurrentThread.restype = ctypes.c_void_p
            k32.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
            k32.SetThreadPriority(k32.GetCurrentThread(), -1)      # THREAD_PRIORITY_BELOW_NORMAL
        elif sys.platform == "linux":      # of this thread only; what it starts has the same
            me = threading.get_native_id()
            os.setpriority(os.PRIO_PROCESS, me, max(5, os.getpriority(os.PRIO_PROCESS, me)))
    except OSError:
        pass        # it only runs at the usual priority


def program_flags(window: bool = False) -> int:
    """subprocess's creationflags (Windows; 0 elsewhere): no console window, and below normal priority for a
    thread that gives way."""
    low = getattr(working, "low", False)
    return (0 if window else getattr(subprocess, "CREATE_NO_WINDOW", 0)) \
        | (getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) if low else 0)


def as_here():
    """An initializer for a thread pool: its threads can be paused, and give way, as the one that makes it."""
    pause, low = getattr(working, "pause", None), getattr(working, "low", False)

    def begin():
        working.pause = pause
        if low:
            give_way()
    return begin


def finishing():
    """From here on the thread's work can't be stopped; Stopped if it was before."""
    stop = getattr(working, "stop", None)
    if stop:
        with stop.lock:
            if stop.asked:
                raise Stopped
            stop.too_late = True


def _run_stoppable(stop: Stop, cmd: list[str], capture: bool, kw: dict) -> subprocess.CompletedProcess:
    pipe = subprocess.PIPE if capture else None
    with stop.lock:
        if stop.asked:
            raise Stopped
        p = stop.program = subprocess.Popen(cmd, stdout=pipe, stderr=pipe, **kw)
    try:
        out, err = p.communicate()
    finally:
        with stop.lock:
            stop.program = None
    if stop.asked:
        raise Stopped
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def run(cmd: list, check=True, capture=True, **kw) -> subprocess.CompletedProcess:
    cmd = [str(c) for c in cmd]
    stop = getattr(working, "stop", None)
    kw.setdefault("creationflags", program_flags(window=True))
    p = _run_stoppable(stop, cmd, capture, kw) if stop else subprocess.run(cmd, capture_output=capture, **kw)
    if check and p.returncode != 0:
        raise CommandFailed(cmd, p.returncode, p.stderr.decode("utf-8", "replace") if capture and p.stderr else "")
    return p


# ---------------------------------------------------------------- time
def parse_since(s: str) -> timedelta:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smhdw])\s*", str(s))
    if not m:
        raise ValueError(f"bad duration {s!r}; use e.g. 18h, 3d, 90m")
    n, u = float(m.group(1)), m.group(2)
    try:
        t = timedelta(seconds=n * {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[u])
        datetime.now() - t
    except OverflowError:
        raise ValueError(f"{s!r} is from before there were dates") from None
    return t


def parse_dt(s) -> datetime:
    if isinstance(s, datetime):
        return _local(s)
    s = str(s).strip().replace("/", "-")
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    return _local(datetime.fromisoformat(s))


def parse_end(s) -> datetime:
    """parse_dt for the end of a range: a day without a time is all of that day."""
    t = parse_dt(s)
    return t.replace(hour=23, minute=59, second=59) if re.fullmatch(r"\d+[-/]\d+[-/]\d+", str(s).strip()) else t


def _local(t: datetime) -> datetime:
    """t in local time without a zone, as the clips' times are: Python compares no others with those."""
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


class Progress:
    """Estimates time left from the work done so far (weights, e.g. clip durations, or 1 per
    item). Works with parallel workers: it goes by elapsed wall-clock time (less any pauses)."""

    def __init__(self, total: float, clock=busy_clock):
        self.total, self.done, self.clock, self.t0 = float(total), 0.0, clock, clock()

    def step(self, weight: float = 1.0) -> str:
        """Counts one finished item; returns e.g. "about 12 min left" ('' when finished or
        too early to tell)."""
        self.done += float(weight)
        left = self.total - self.done
        elapsed = self.clock() - self.t0
        text = "" if left <= 0 or self.done <= 0 or elapsed < 1 else \
            "about " + fmt_duration(elapsed / self.done * left) + " left"
        for sink in list(PROGRESS_SINKS):
            sink(self.done, self.total, text)
        return text


def fmt_duration(s: float) -> str:
    s = max(0, int(round(s)))
    if s < 60:
        return f"{max(s, 1)} s"
    if s < 3570:            # from here on it rounds to an hour
        return f"{round(s / 60)} min"
    h, m = divmod(round(s / 60), 60)
    return f"{h} h {m} min" if m else f"{h} h"


def fmt_time(t: float) -> str:
    m, s = divmod(round(max(0.0, float(t)), 1), 60)
    return f"{int(m)}:{s:04.1f}"
