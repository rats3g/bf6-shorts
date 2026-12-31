"""The home page: what double-clicking bf6-shorts opens.

One local server (standard library only) for every page:
  /                home: analysis progress, the shorts, starting a short, updating
  /short/<name>/   reviewing a short's moments and building it (web/review.html, bf6/review.py)
  /kills/          naming and checking kills (web/kills.html, bf6/kill_review.py)
  /weapons/        renaming and merging weapons (web/weapons.html, bf6/rename.py)
  /presets/        making and editing recipes and styles (web/presets.html, bf6/presets.py)
  /auto/           automations, which make shorts by themselves (web/auto.html, bf6/auto.py)
  /disk/           what work/ and the videos take, and cleaning up (web/disk.html, bf6/disk.py); recordings
                   you're done with (bf6/recordings.py)
  (uploading a short to YouTube, from its review page: bf6/youtube.py, hidden unless a Google client file is there)
The home page also asks for the clip folders and the player's name (bf6/settings.py), and can start the tool with
Windows (bf6/autostart.py).
The phone page is another server (bf6/phone.py), which this one switches on and off.

Analysis starts when the home page does, and by itself when there are new recordings; it waits while the
game runs (bf6/watch.py). It and builds run in background threads, one of each
at a time (more builds wait in line; exports, bf6/export.py, and quick drafts wait in the same one); everything they log still goes to the console, for whoever doesn't open the page,
and the page shows it too. kill_review's decisions and the analysis take turns on the data
files (util.DATA_LOCK).
"""
from __future__ import annotations

import itertools
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from collections import deque
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

# Imported up front, not when first used: after an update has swapped the program files, this
# process can't import anything (see bf6/update.py) before it hands over to the new version.
from . import auto as AU
from . import autostart as AS
from . import backup as BK
from . import build as B
from . import disk as D
from . import encode as E
from . import export as EX
from . import kill_review as KR
from . import kills as K
from . import looks as L
from . import notify as N
from . import phone as PH
from . import pipeline as P
from . import presets as PR
from . import recordings as RC
from . import rename as RN
from . import review as RV
from . import settings as SE
from . import shorts as R
from . import speech as SP
from . import voices as V
from . import titles as TI
from . import stats as ST
from . import update as U
from . import upload as UP
from . import watch as WA
from . import youtube as YT
from .inventory import load_clips
from .moments import NOT_KILLS, load as load_moments, tally, used_weapons, wholes
from .serving import Refused, Replies
from .util import (CLIPS_JSON, CMD, CONFIG, CONFIG_EXAMPLE, FROZEN, ICONS, KILLS_CSV, LOG_SINKS, MOMENTS_CSV,
                   PROGRESS_SINKS, ROOT, SHORTS, WORK, Pause, Stop, Stopped, atomic_write_json, atomic_write_text, give_way,
                   load_config, log, low_confidence, read_made, working)

WEB = RV.WEB
PORT = 8765
APP_ID = "bf6-shorts"
LANES = ("analyse", "build", "update", "upload", "speech", "titles", "voices")
STATE_JSON = WORK / "home.json"      # when analysis last finished, and what it last found in new clips
STAGE_RE = re.compile(r"Stage (\d): ([^(]+?)\s*(?:\(|$)")
MODES = {"new": "Analyzing new clips", "redetect": "Re-detecting every kill", "weapons": "Re-identifying weapons"}
RANGE_RE = re.compile(r"\d+[hdw]")


# ---------------------------------------------------------------- log and jobs
class LogBook:
    """The last lines logged, numbered, for the page's log view."""

    def __init__(self, size: int = 400):
        self.lines: deque = deque(maxlen=size)
        self.seq = 0
        self.lock = threading.Lock()

    def add(self, text: str):
        with self.lock:
            for line in str(text).splitlines() or [""]:
                self.seq += 1
                self.lines.append((self.seq, time.strftime("%H:%M:%S"), line))

    def since(self, seq: int) -> list[dict]:
        with self.lock:
            return [{"n": n, "t": t, "text": x} for n, t, x in self.lines if n > seq]


class Job:
    _ids = itertools.count(1)

    def __init__(self, lane: str, title: str, short: str | None = None, kind: str = "build"):
        self.id, self.lane, self.title, self.short = next(Job._ids), lane, title, short
        self.stop, self.over = Stop(), threading.Event()      # (only builds and uploads are asked to stop)
        self.pause, self.anyway = Pause(), False      # (only analysis is); anyway: not for a game that runs
        self.before: Job | None = None     # the short's one of that kind before
        self.kind = kind            # in the build lane: build, draft, or an export (one of export.KINDS); in the upload lane: upload; in the speech lane: subtitles; in the titles lane: titles
        self.state, self.error, self.result = "running", "", None    # or waiting, done, failed
        self.details = ""           # of the error: what ffmpeg said, or where the tool stopped
        self.cut: dict | None = None        # the cut a build failed on (build.NotBuilt)
        self.position = 0           # in line: 1 is next
        self.phase, self.done, self.total, self.left = "", 0.0, 0.0, ""
        self.lines: deque = deque(maxlen=80)
        self.started, self.ended = time.time(), None

    def on_log(self, line: str):
        line = line.strip("\n")
        if not line.strip():
            return
        self.lines.append(line)
        m = STAGE_RE.match(line.strip())
        if m:   # the pipeline's stage headings ("Stage 2: kill detection (3 clips to process)")
            self.phase = f"Stage {m.group(1)} of 6: {m.group(2)}"
            self.done, self.total, self.left = 0.0, 0.0, ""

    def on_progress(self, done: float, total: float, left: str):
        self.done, self.total, self.left = done, total, left

    def on_clip(self, done: int, total: int):
        self.on_progress(done, total, f"clip {done + 1} of {total}")

    def view(self) -> dict:
        return {"id": self.id, "lane": self.lane, "kind": self.kind, "title": self.title, "short": self.short, "state": self.state,
                "position": self.position, "paused": self.state == "running" and self.pause.held,
                "error": self.error, "details": self.details, "cut": self.cut, "result": self.result, "phase": self.phase,
                "progress": round(self.done / self.total, 3) if self.total else None, "left": self.left,
                "last": self.lines[-1] if self.lines else "", "lines": list(self.lines)[-12:],
                "started": self.started, "ended": self.ended,
                "seconds": round((self.ended or time.time()) - self.started, 1)}


class Jobs:
    """Background work, one job per lane at a time: analysis, a build and an upload may run together; an
    update runs alone. Builds, quick drafts and exports can wait in line: each starts the moment the one before it
    ends, so while any waits, one is running."""

    def __init__(self):
        self.lock = threading.Lock()
        self.current: dict[str, Job] = {}         # lane -> its latest job (running or finished)
        self.builds: dict[str, Job] = {}          # short -> its latest build (perhaps waiting)
        self.drafts: dict[str, Job] = {}          # the same of its quick drafts: apart, so that none is taken for a build
        self.exports: dict[str, dict[str, Job]] = {}      # short -> its latest export of each kind
        self.uploads: dict[str, Job] = {}         # short -> its latest upload to YouTube
        self.subtitles: dict[str, Job] = {}       # short -> the latest time its subtitles were made
        self.titles: dict[str, Job] = {}          # short -> the latest time ideas for its title were written
        self.waiting: list[tuple] = []            # in line: (job, fn)
        self.by_thread: dict[int, Job] = {}
        self.blocked = ""                         # set once an update is installed

    def running(self, lane: str | None = None) -> bool:
        return any(j.state == "running" for l, j in self.current.items() if lane in (None, l))

    def _latest(self, short: str, kind: str) -> tuple[dict, str]:
        """Where the short's latest job of that kind is kept: a dict and its key there."""
        own = {"build": self.builds, "draft": self.drafts, "upload": self.uploads, "subtitles": self.subtitles, "titles": self.titles}.get(kind)
        if own is not None:
            return own, short
        return self.exports.setdefault(short, {}), kind

    def exporting(self, short: str) -> Job | None:
        """An export of the short that runs or waits."""
        return next((j for j in self.exports.get(short, {}).values() if j.state in ("running", "waiting")), None)

    def uploading(self, short: str) -> bool:
        job = self.uploads.get(short)
        return job is not None and job.state == "running"

    def quiet(self):
        """Refuses while anything runs."""
        if self.running("upload"):
            raise Refused("Wait until the upload to YouTube has finished")
        if self.running():
            raise Refused("Wait until analysis and builds have finished")

    def start(self, lane: str, title: str, fn, short: str | None = None, line: bool = False, kind: str = "build", check=None) -> Job:
        """line: a build or export that waits its turn while another runs (one that waits already
        keeps its place). check: may still refuse, with nothing able to start meanwhile."""
        with self.lock:
            if self.blocked:
                raise Refused(self.blocked)
            if check:
                check()
            book, key = self._latest(short, kind) if short else ({}, "")
            before = book.get(key)
            if before and before.state == "waiting":
                return before
            cur = self.current.get(lane)
            busy = cur and cur.state == "running"
            if busy and not (line and (cur.short, cur.kind) != (short, kind)):
                raise Refused(f"{cur.title} is still running")
            if lane == "update":
                self.quiet()
            if lane != "update" and self.running("update"):
                raise Refused("Updating; wait until it's done")
            if kind == "build" and short and self.uploading(short):      # it would replace the video that is being sent
                raise Refused(f"{short} is being uploaded to YouTube; wait until that's done, or cancel it")
            job = Job(lane, title, short, kind)
            job.before = before
            book[key] = job
            if busy:
                job.state = "waiting"
                self.waiting.append((job, fn))
                self._number()
            else:
                self._begin(job, fn)
        return job

    def _begin(self, job: Job, fn):        # holding the lock
        job.state, job.position, job.started = "running", 0, time.time()
        self.current[job.lane] = job
        threading.Thread(target=self._run, args=(job, fn), name=f"job-{job.id}", daemon=True).start()

    def _number(self):
        for i, (job, *_) in enumerate(self.waiting):
            job.position = i + 1

    def leave_line(self, short: str, kind: str = "build"):
        """Takes a short's build (or draft, or export) out of the line; the one before that is its latest again."""
        with self.lock:
            book, key = self._latest(short, kind)
            got = next((w for w in self.waiting if (w[0].short, w[0].kind) == (short, kind)), None)
            if got is None:
                job = book.get(key)
                if job and job.state == "running":
                    raise Refused(f"{short} is being {'built' if kind == 'build' else 'exported'} already")
                return
            self.waiting.remove(got)
            self._number()
            self._never_was(got[0], book, key)

    @staticmethod
    def _never_was(job: Job, book: dict, key: str):
        """The one before a cancelled job is the short's latest again."""
        if job.before:
            book[key] = job.before
        elif book.get(key) is job:
            del book[key]

    def stop_build(self, short: str, kind: str = "build"):
        """Stops a short's build (or draft), or takes it out of the line; the one before that is its latest again.
        Returns once it has stopped, so the short is as it was before."""
        with self.lock:
            book, key = self._latest(short, kind)
            job = book.get(key)
            running = job is not None and job.state == "running"
        if not running:
            return self.leave_line(short, kind)
        if not job.stop.ask():
            raise Refused(f"{short} is as good as built: too late to cancel" if kind == "build" else
                          f"The draft of {short} is as good as done: too late to cancel")
        job.over.wait(10)

    def stop_upload(self, short: str):
        with self.lock:
            job = self.uploads.get(short)
        if job and job.state == "running":
            if not job.stop.ask():
                raise Refused("All of the video has been sent: too late to cancel. Delete it in YouTube Studio if you don't want it")
            job.over.wait(10)

    def stop_lane(self, lane: str):
        """Stops what runs there: making subtitles or titles, or the download for it."""
        with self.lock:
            job = self.current.get(lane)
        if job and job.state == "running":
            if not job.stop.ask():
                raise Refused("As good as done: too late to cancel")
            job.over.wait(10)

    def _run(self, job: Job, fn):
        self.by_thread[threading.get_ident()] = job
        state = "failed"
        try:
            working.stop = job.stop
            if job.lane == "analyse":
                working.pause = job.pause
            if job.lane in ("analyse", "names"):
                give_way()
            job.result = fn(job)
            state = "done"
        except Stopped:
            state = "stopped"
            log(f"Stopped: {job.title}")
        except SystemExit as e:   # the tool's own "can't do that" (the reason is logged or in e.code)
            job.error = e.code if isinstance(e.code, str) else "Stopped: see the log"
            job.details, job.cut = getattr(e, "details", ""), getattr(e, "cut", None)
            if isinstance(e.code, str):
                log(e.code)
        except Exception as e:
            job.error = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
            job.details = traceback.format_exc().rstrip()
            log(job.details)
        finally:
            self.by_thread.pop(threading.get_ident(), None)
            with self.lock:      # in one go: nothing else can start between two builds
                job.ended = time.time()
                job.state = state
                if state == "stopped":     # as if it had never started
                    book, key = self._latest(job.short, job.kind) if job.short else ({}, "")
                    self._never_was(job, book, key)
                job.before = None
                if job.lane == "build" and self.waiting:
                    nxt, nxt_fn = self.waiting.pop(0)
                    self._number()
                    self._begin(nxt, nxt_fn)
            job.over.set()

    def mine(self) -> Job | None:
        """The job the calling thread runs, if any."""
        return self.by_thread.get(threading.get_ident())

    def view(self, lane: str) -> dict | None:
        j = self.current.get(lane)
        return j.view() if j else None


LOGBOOK = LogBook()
JOBS = Jobs()


def _on_log(line: str):
    LOGBOOK.add(line)
    job = JOBS.mine()
    if job:
        job.on_log(line)


def _on_progress(done: float, total: float, left: str):
    job = JOBS.mine()
    if job:
        job.on_progress(done, total, left)


# ---------------------------------------------------------------- the server
class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second program bind a port that is in use: a second copy
    # must find the first instead.
    allow_reuse_address = sys.platform != "win32"
    # Connections that may wait to be taken. With the default 5, Windows refuses some of a page with
    # many images, and a refused script leaves the page dead.
    request_queue_size = 128
    restart = False

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/"


SERVER: Server | None = None


def base_url() -> str:
    return SERVER.url if SERVER else f"http://127.0.0.1:{PORT}/"


def running_at(port: int) -> bool:
    """Is this tool's page (for this data folder) already served on port?"""
    if not port:
        return False
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=2) as r:
            got = json.load(r)
    except Exception:
        return False
    return got.get("app") == APP_ID and got.get("root") == str(ROOT)


def bind(port: int) -> Server | None:
    """A server on port, or the next free one after it; None when this tool already runs there."""
    if running_at(port):
        return None
    for p in [port] if port == 0 else range(port, port + 20):
        try:
            return Server(("127.0.0.1", p), Handler)
        except OSError:
            continue
    raise SystemExit(f"No free port from {port} to {port + 19}: close other programs using them, or use --port.")


def serve(port: int = PORT, path: str = "/", open_browser: bool = True, analyse: bool = True) -> int:
    """Serves the pages until Ctrl+C (or an update hands over to the new version). analyse:
    analyse new clips right away. Returns the exit code."""
    global SERVER
    srv = bind(port)
    if srv is None:
        url = f"http://127.0.0.1:{port}/{path.lstrip('/')}"
        log(f"bf6-shorts is already open at {url}" + (" (opened it in your browser)" if open_browser else ""))
        if open_browser:
            webbrowser.open(url)
        return 0
    SERVER = srv
    LOG_SINKS.append(_on_log)
    PROGRESS_SINKS.append(_on_progress)
    url = srv.url + path.lstrip("/")
    log(f"bf6-shorts is open at {url}" + ("  (opened in your browser)" if open_browser else ""))
    log("Keep this window open while you use the page. Close it, or press Ctrl+C, to stop.\n")
    threading.Thread(target=keep_checking, daemon=True).start()
    WATCH.auto = analyse
    if not config_problem():
        try:
            WATCH.look_for_game(load_config(), time.monotonic())
        except OSError as e:
            log(f"Could not see whether a game runs: {e}")
    if analyse and WATCH.game:
        WATCH.owed = True
        log(f"{WATCH.game} is running: new clips are analyzed after you close it.")
    elif analyse:
        try:
            start_analysis("new")
        except Refused as e:
            log(f"Not analyzing: {e}")
    AUTO.auto, closed = analyse, threading.Event()
    for w in (WATCH, AUTO, YOUTUBE):
        threading.Thread(target=w.keep, args=(lambda: bool(JOBS.blocked) or closed.is_set(),), daemon=True).start()
    if open_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        if JOBS.running():
            log("\nStopped. Analysis picks up where it left off next time.")
            os._exit(0)   # don't wait for the clip being decoded
    finally:
        closed.set()
        PHONE.off()
        srv.server_close()
        for sinks, f in ((LOG_SINKS, _on_log), (PROGRESS_SINKS, _on_progress)):
            if f in sinks:
                sinks.remove(f)
    if srv.restart:   # an update was installed: nothing may be imported from here on
        return U.run_new(["home", "--no-browser", "--port", str(srv.server_address[1])])
    return 0


# ---------------------------------------------------------------- analysis
def config_problem() -> str:
    """Why analysis can't run yet ('' when it can). Makes config.yaml from the example first."""
    if not CONFIG.exists() and CONFIG_EXAMPLE.exists():
        atomic_write_text(CONFIG, CONFIG_EXAMPLE.read_text(encoding="utf-8"))
        log(f"Created {CONFIG}")
    try:
        cfg = load_config()
    except Exception as e:
        return f"config.yaml can't be read: {e}"
    if not str(cfg.get("player_name") or "").strip():
        return "Set your clip folders and your name on the home page."
    return ""


def config_status() -> dict:
    """What the page shows of config.yaml. "setup": the name (and perhaps the folders) must be given first."""
    problem = config_problem()
    out = {"problem": problem, "path": str(CONFIG), "setup": False, "name": "", "folders": [], "card": {"on": False, "name": ""}}
    try:
        cfg = load_config()
    except Exception:        # the problem says what's wrong with it
        return out
    return {**out, "setup": not SE.is_set(cfg), "name": cfg["player_name"].strip(), "folders": [str(s) for s in cfg["clip_sources"]],
            "card": {"on": cfg["build_on_card"] is True, "name": E.known()}}


def stop_finding():
    """Ends a search for the name that runs."""
    with JOBS.lock:
        job = JOBS.current.get("names")
    if job and job.state == "running":
        job.stop.ask()
        job.over.wait(10)


_found: dict = {}       # the last search for the name: {"job", "folders"}


def find_names(folders) -> dict:
    """Looks for the player's name in the clips of these folders (the form's: nothing is saved yet). A
    search that runs is of other folders: it stops."""
    if not isinstance(folders, list) or not all(isinstance(f, str) for f in folders):
        raise Refused("Send a list of folders")
    stop_finding()
    job = JOBS.start("names", "Looking for your name", lambda job: SE.find_names(folders, job.on_clip))
    _found.update(job=job, folders=folders)
    return found_names()


def found_names() -> dict:
    """The last search for the name, for the page to follow: {"state", "error", "clip", "progress",
    "folders", "looked", "names"}; state '' when there was none."""
    job = _found.get("job")
    if not job:
        return {"state": "", "folders": [], "looked": 0, "names": []}
    v, got = job.view(), job.result or {}
    return {**{k: v[k] for k in ("state", "error", "progress")}, "clip": v["left"], "folders": _found["folders"],
            "looked": got.get("looked", 0), "names": got.get("names", [])}


def save_settings(data: dict) -> dict:
    """Saves the name and the clip folders, and analyzes. Not while analysis runs: it began with others."""
    if JOBS.running("analyse"):
        raise Refused("Wait until the analysis has finished")
    got = SE.save(data.get("name"), data.get("folders"), data.get("audio"), data.get("voices"))
    stop_finding()
    if data.get("voices") and V.PARTS and not V.installed() and not JOBS.running("voices"):
        try:
            get_voice_remover()
            got["downloading"] = True
        except Refused:          # updating: a build says that it's missing
            pass
    try:
        start_analysis("new").anyway = True      # asked for, also while a game runs
    except Refused as e:     # saved all the same
        if not analysis_running():               # (WATCH can have been first, with these settings)
            return {**got, "analyzing": False, "why": str(e)}
    return {**got, "analyzing": True}


def start_analysis(mode: str = "new") -> Job:
    if mode not in MODES:
        raise Refused(f"unknown analysis {mode!r}")
    problem = config_problem()
    if problem:
        raise Refused(problem)
    return JOBS.start("analyse", MODES[mode], lambda job: analyse(mode))


def analyse_anyway() -> dict:
    """The page's Continue now: the analysis goes on while the game runs."""
    job = analysis_running()
    if job:
        job.anyway = True
        job.pause.go()
    return status()


def analysis_running() -> Job | None:
    job = JOBS.current.get("analyse")
    return job if job and job.state == "running" else None


WATCH = WA.Watch(start=lambda: start_analysis("new"), job=lambda: analysis_running(), refused=Refused,
                 ready=lambda: not (JOBS.blocked or JOBS.running("update") or config_problem()))


def analyzed() -> dict[str, str]:
    """The clips searched for kills, and when."""
    return {cid: c["stages"]["detect"].get("done", "") for cid, c in load_clips().items()
            if (c.get("stages") or {}).get("detect")}


def what_was_found(clips: set[str], unnamed: int) -> dict:
    """What there is in newly analyzed clips, for the page and the notification."""
    ms = [m for m in load_moments() if m["clip"] in clips]
    kills = sum(int(m["kills"]) for m in ms)
    title = (f"{kills or 'No'} kill{'s' if kills != 1 else ''} in {len(clips)} new clip{'s' if len(clips) != 1 else ''}")
    naming = f"{unnamed} kill{'s need' if unnamed != 1 else ' needs'} a weapon name" if unnamed else ""
    return {"at": datetime.now().isoformat(timespec="seconds"), "clips": len(clips), "kills": kills, "title": title,
            "text": tally(wholes(ms)), "naming": naming}


def tell(cfg: dict, found: dict):
    if found["kills"] and cfg.get("notify") is not False:
        N.notify(found["title"], ". ".join(filter(None, (found["text"], found["naming"]))) or "Ready to pick from.")


def analyse(mode: str) -> dict:
    cfg = load_config()
    WATCH.note(cfg)
    before = analyzed()
    hint = base_url() + "kills/"
    if mode == "weapons":   # stage 3 for every clip, then moments, review list and previews
        P.run_all(cfg, stage=3, redo="all", hint=hint)
    writing = P.run_all(cfg, redo="all" if mode == "redetect" else None, hint=hint)
    unnamed = P.unnamed_kills()
    new = {cid for cid, done in analyzed().items() if before.get(cid) != done} if mode == "new" else set()
    found = what_was_found(new, unnamed) if new else (read_made(STATE_JSON, None) or {}).get("found")
    atomic_write_json(STATE_JSON, {"finished": datetime.now().isoformat(timespec="seconds"), "mode": mode, "found": found})
    if new:
        log(f"{found['title']}{': ' if found['text'] else ''}{found['text']}")
        tell(cfg, found)
    log(f"Done. Home page: {base_url()}\n")
    return {"unnamed": unnamed, "writing": writing}


_counts: dict = {"key": None, "value": {}}


def counts() -> dict:
    """Numbers for the home page, recomputed only when a data file or the previews changed."""
    try:
        low = low_confidence(load_config())
    except Exception:
        low = low_confidence({})
    files = (KILLS_CSV, MOMENTS_CSV, CLIPS_JSON, KR.W.GROUPS_JSON, ROOT / "work" / "previews")
    key = tuple(p.stat().st_mtime_ns if p.exists() else 0 for p in files) + (low,)
    if key == _counts["key"]:
        return _counts["value"]
    rows = K.read()
    name = lambda r: (r.get("weapon") or "").strip()
    unnamed = {K.key(r) for r in rows if not name(r) and not K.is_true(r.get("manual"))}
    lowconf = sum(1 for r in rows if name(r) and not K.is_true(r.get("manual")) and name(r).lower() not in NOT_KILLS
                  and float(r.get("confidence") or 0) < low)
    groups = [g for g in (read_made(KR.W.GROUPS_JSON, []) or []) if unnamed & set(g.get("members", []))]
    moments = load_moments()
    clips = load_clips()
    unreadable = [{"id": cid, "name": c.get("name", ""), "why": c["unreadable"]}
                  for cid, c in clips.items() if c.get("unreadable")]
    clips = {cid: c for cid, c in clips.items() if not c.get("unreadable")}
    value = {"clips": sum(1 for c in clips.values() if not c.get("missing")), "unreadable": unreadable,
             "missing": sum(1 for c in clips.values() if c.get("missing")),
             "kills": sum(1 for r in rows if name(r).lower() not in NOT_KILLS), "moments": len(moments),
             "unnamed": len(unnamed), "groups": len(groups), "lowconf": lowconf,
             "no_preview": sum(1 for m in moments if not (m.get("preview") and (ROOT / m["preview"]).is_file()))}
    _counts.update(key=key, value=value)
    return value


# ---------------------------------------------------------------- updates
_latest: dict = {}
LOOK_EVERY = 3600       # seconds; how often an open home page looks whether the day's check is due


def check_update():
    """Asks GitHub for the newest release (at most once a day, see update.cached_latest)."""
    if not FROZEN or U.parse(U.current()) is None or not U._checks_enabled():
        return
    info = U.cached_latest()
    if info:
        _latest.update(info)


def keep_checking():
    """check_update at the start, and again each day the tool stays open. Not from the moment an
    update installs: the old process may not import anything then."""
    while not JOBS.blocked:
        if not JOBS.running("update"):
            try:
                check_update()
            except OSError as e:   # work/ can't be written: try again later
                log(f"Could not check for updates: {e}")
        time.sleep(LOOK_EVERY)


def check_update_now() -> dict:
    """The page's Check for updates: asks GitHub right away, also with update_check: false."""
    st = update_status()
    if not st["can_check"]:
        raise Refused(st["note"] or f"This build has no version number ({st['current']}), so it can't tell what is newer.")
    if JOBS.blocked or JOBS.running("update"):
        raise Refused(JOBS.blocked or "Updating; wait until it's done")
    try:
        _latest.update(U.check_now())
    except U.UpdateError as e:
        raise Refused(f"Could not check for updates: {e}")
    except Exception as e:
        raise Refused(f"Could not reach GitHub to check for updates: {e}")
    return update_status()


def update_status() -> dict:
    cur = U.current()
    if not FROZEN:
        return {"current": cur, "available": None, "can_check": False,
                "note": "Running from source: update with git pull."}
    tag = _latest.get("tag")
    avail = tag if tag and U.newer(tag, cur) else None
    return {"current": cur, "available": avail, "can_check": U.parse(cur) is not None,
            "page": _latest.get("page", "") if avail else "", "note": ""}


_notes: dict = {}       # the release notes last read: {"at", "releases"}
NOTES_KEEP = 600        # seconds before opening them asks GitHub again


def release_notes() -> dict:
    """Every release's notes, newest first; those read before when GitHub can't be reached now."""
    if time.time() - _notes.get("at", 0) >= NOTES_KEEP:
        if JOBS.blocked:
            raise Refused(JOBS.blocked)
        try:
            _notes.update(releases=U.releases(), at=time.time())
        except Exception as e:
            if not _notes.get("releases"):
                raise Refused(f"Could not get the release notes from GitHub: {e}")
    return {"current": U.current(), "releases": _notes["releases"]}


def start_update() -> Job:
    st = update_status()
    if not st["available"]:
        raise Refused(st["note"] or "You have the latest version.")
    info = dict(_latest)

    def run(job):
        U.install(info)   # UpdateError: nothing changed, the job fails with its message
        # Installed: this process may not import anything now. Hand over to the new version.
        JOBS.blocked = "Restarting with the new version ..."
        SERVER.restart = True
        threading.Thread(target=SERVER.shutdown, daemon=True).start()
        return {"installed": info["tag"]}

    return JOBS.start("update", f"Updating to {info['tag']}", run)


# ---------------------------------------------------------------- shorts
def short_known(name: str) -> bool:
    d = R.short_dir(name).resolve()
    return d.parent == SHORTS.resolve() and (d / "recipe.yaml").is_file()


def video_url(name: str) -> str | None:
    b = R.built(name)
    return f"/media/shorts/{quote(name)}/{quote(R.video(name).name)}?v={int(b['mtime'])}" if b else None


def draft_status(name: str) -> dict:
    """Of a short's quick draft: "job", and "made" (shorts.draft), with the "video" to play."""
    job, d = JOBS.drafts.get(name), R.draft(name)
    if d:
        d["video"] = f"/media/work/drafts/{quote(name)}.mp4?v={int(d['mtime'] * 1000)}"
    return {"job": job.view() if job else None, "made": d}


def build_status(name: str, page: str = "") -> dict:
    """Of a short's build, quick draft and exports, for its review page (`page`: the id that one gave itself), and whether it
    was changed by anyone else."""
    job, exports, made = JOBS.builds.get(name), JOBS.exports.get(name, {}), EX.made(name)
    yt, up = YOUTUBE.view(name), JOBS.uploads.get(name)
    return {"job": job.view() if job else None, "built": R.built(name), "video": video_url(name), **dict(zip(("changed", "changed_how"), RV.changes(name, page))),
            "phone_stars": RV.phone_stars(), "phone_texts": RV.phone_texts(name), "draft": draft_status(name),
            "youtube": yt and {**yt, "job": up.view() if up else None},
            "exports": {k: {"job": exports[k].view() if k in exports else None, "made": made[k]} for k in EX.KINDS}}


def start_build(name: str) -> Job:
    """Builds a short, after the builds asked for before it. It is built as it is when its turn
    comes."""
    def run(job):
        try:
            f = B.build_short(name)
        except Stopped:
            B.clear_unfinished(name)
            raise
        return {"file": str(f)}

    return JOBS.start("build", f"Building {name}", run, short=name, line=True)


def start_draft(name: str) -> Job:
    """Makes a quick draft of a short (build.draft_short), in line with the builds, of how it is when its turn comes."""
    return JOBS.start("build", f"Making a draft of {name}", lambda job: {"file": str(B.draft_short(name))}, short=name, line=True, kind="draft")


# ---------------------------------------------------------------- subtitles
SP.busy_card = lambda: bool(WATCH.game)


def subtitles_status(name: str) -> dict:
    """The review page's subtitle panel: speech.view, and "job": what runs, the download or a short's subtitles."""
    job = JOBS.current.get("speech")
    return {**SP.view(name), "job": job.view() if job and job.short in (None, name) else None}


def subtitles_action(name: str, do: str, data: dict) -> dict:
    """What that panel does: everything but the changes to single lines asks for the short's state again."""
    if do == "enable":
        JOBS.start("speech", "Downloading the speech model", lambda job: SP.install(job.on_progress))
    elif do == "make":
        only = data.get("moments")
        if only is not None and not (isinstance(only, list) and all(isinstance(x, str) for x in only)):
            raise Refused("Send a list of moments")
        voices = tuple(v for v in L.VOICES if v == data["voice"]) if data.get("voice") else L.VOICES
        JOBS.start("speech", f"Making the subtitles of {name}", lambda job: SP.make(name, only, bool(data.get("redo")), voices, cpu=SP.busy_card()),
                   short=name, kind="subtitles", check=lambda: _not_rendering(name))
    elif do == "cancel":
        JOBS.stop_lane("speech")
    elif do in ("line", "track"):
        try:
            (SP.edit if do == "line" else SP.pick_track)(name, data)
        except SP.Wrong as e:
            raise PR.Invalid(str(e)) from None
    else:
        raise LookupError("not found")
    return {"ok": True} if do == "line" else subtitles_status(name)


def get_voice_remover() -> Job:
    return JOBS.start("voices", "Downloading the voice remover", lambda job: V.install(job.on_progress))


def voices_status() -> dict:
    """Beside the review page's Remove voices: voices.view, and "job": its download."""
    return {**V.view(), "job": JOBS.view("voices")}


def voices_action(do: str) -> dict:
    if do == "enable":
        get_voice_remover()
    elif do == "cancel":
        JOBS.stop_lane("voices")
    else:
        raise LookupError("not found")
    return voices_status()


def _not_rendering(name: str):
    """A build makes missing subtitles itself (speech.fill)."""
    for job in (JOBS.builds.get(name), JOBS.drafts.get(name)):
        if job and job.state == "running":
            raise Refused(f"{name} is {'building' if job.kind == 'build' else 'being made into a draft'}; wait until that's done")


# ---------------------------------------------------------------- ideas for a title
def titles_status(name: str) -> dict:
    """What the review page shows beside the title: titles.view, and "job": what runs, the download or a short's titles."""
    job = JOBS.current.get("titles")
    return {**TI.view(name), "job": job.view() if job and job.short in (None, name) else None}


def titles_action(name: str, do: str, data: dict) -> dict:
    if do == "enable":
        JOBS.start("titles", "Downloading the language model", lambda job: TI.install(job.on_progress))
    elif do == "cancel":
        JOBS.stop_lane("titles")
    elif do == "back":
        with RV.changing():
            TI.step(name, -1)
    elif do == "roll":           # another one: the next of those there are, else the model writes new ones
        # by itself: when a short is shown that has none yet, but not while a game runs, nor in a queue behind another short's
        if not data.get("auto") or not SP.busy_card() and not JOBS.running("titles") and TI.view(name)["wanted"]:
            _next_title(name)
    elif do == "pasted":
        if not isinstance(data.get("text"), str):
            raise Refused("Send a text")
        TI.save_pasted(data["text"])
    else:
        raise LookupError("not found")
    return titles_status(name)


def titles_by_phone(name: str, do: str = "") -> dict:
    """The dice and the arrow back on the phone (do: roll, back; "": only how it is). An open review page shows the title too."""
    if do == "back":
        with RV.changing():
            if TI.step(name, -1):
                RV.text_by_phone(name)
    elif do == "roll":
        _next_title(name, by_phone=True)
    job, now = JOBS.titles.get(name), TI.view(name)
    return {"there": now["installed"], "back": now["back"], "job": {"id": job.id, "state": job.state, "error": job.error} if job else None}


def _next_title(name: str, by_phone: bool = False):
    def step() -> bool:
        stepped = TI.step(name)
        if stepped and by_phone:
            RV.text_by_phone(name)
        return stepped

    with RV.changing():
        if step():
            return
    if by_phone and not TI.installed():
        raise Refused("Title ideas aren't switched on yet: press the dice beside a short's title on the PC")

    def run(job):
        new = TI.write(name, cpu=SP.busy_card())
        with RV.changing():
            TI.add(name, new)
            step()
    JOBS.start("titles", f"Writing titles for {name}", run, short=name, kind="titles")


# ---------------------------------------------------------------- uploading to YouTube
YOUTUBE = YT.Account()


def youtube_action(do) -> dict:
    """Signing in and out, on the review page."""
    if not YT.there():
        raise LookupError("not found")
    if do == "sign-in":
        return {"url": YOUTUBE.sign_in(base_url())}
    if do == "not-now":
        YOUTUBE.not_now()
        return {"ok": True}
    if do == "sign-out":
        if JOBS.running("upload"):
            raise Refused("Wait until the upload to YouTube has finished, or cancel it")
        return {"ok": True, "said": YOUTUBE.sign_out()}
    raise Refused(f"unknown {do!r}")


def start_upload(name: str, data: dict) -> Job:
    """Uploads a short's video: only from here, and only as the review page's dialog was confirmed (`data`)."""
    if not YT.there():
        raise LookupError("not found")
    if JOBS.uploading(name):
        raise Refused(f"{name} is being uploaded already")
    what, jpeg = YOUTUBE.confirm(name, data), YT.picture(data.get("thumbnail"))

    def run(job):
        def tell(phase):
            job.phase = phase
        try:
            got = YOUTUBE.upload(name, what, tell, job.on_progress)
        except YT.Trouble as e:
            raise SystemExit(str(e)) from None       # said as it is; no place in the program to look at
        YOUTUBE.follow(got["id"], jpeg)
        return {k: got[k] for k in ("link", "visibility")}

    return JOBS.start("upload", f"Uploading {name} to YouTube", run, short=name, kind="upload", check=lambda: not_building(name, drafts=False))


def tell_built(title: str, text: str):
    if load_config().get("notify") is not False:
        N.notify(title, text)


def replace_short(name: str):
    """Deletes a short that an automation makes again, with more to pick from; its build stops."""
    if short_known(name):
        JOBS.stop_build(name)
        try:
            JOBS.stop_build(name, "draft")
        except Refused:                      # as good as done
            JOBS.drafts[name].over.wait(10)
        delete_short(name)


AUTO = AU.Runner(WATCH, busy=lambda: bool(analysis_running()), ready=lambda: WATCH.ready(), build=start_build,
                 job=lambda name: JOBS.builds.get(name), stop=lambda name: JOBS.stop_build(name), remove=replace_short,
                 tell=tell_built, refused=Refused)


def run_automation(data: dict) -> dict:
    """Runs one automation on a session (default: the last), and builds what it made right away."""
    if JOBS.running("update") or JOBS.blocked:       # before it is made
        raise Refused(JOBS.blocked or "Updating; wait until it's done")
    got = AU.run_by_hand(data.get("id"), data.get("session"), replace_short, data.get("from"))
    for r in (got, *got["more"]):
        if r["new"]:
            start_build(r["short"])
        r["url"] = f"/short/{quote(r['short'])}/" if r["short"] else None
    return got


def run_automation_on_all(data: dict) -> dict:
    """Runs one automation on every session it has made nothing of yet. "count": only says what that would make. Its
    builds can take hours: they wait for the game, and go on at the next start, as those after a session."""
    if data.get("count"):
        return AU.count_all(data)
    if JOBS.running("update") or JOBS.blocked:
        raise Refused(JOBS.blocked or "Updating; wait until it's done")
    got = AU.run_all(data.get("id"), queue=AUTO.auto)
    if not AUTO.auto:
        for name in got["shorts"]:
            start_build(name)
    return got


def export_kind(data: dict) -> str:
    if data.get("kind") not in EX.KINDS:
        raise Refused(f"unknown export {data.get('kind')!r}")
    return data["kind"]


def start_export(name: str, kind: str) -> Job:
    """Exports a short for a video editor, in line with the builds, and as it is when its turn comes."""
    return JOBS.start("build", f"Exporting {name}", lambda job: EX.export(name, kind), short=name, line=True, kind=kind)


def not_building(name: str, drafts: bool = True) -> Job | None:
    """Refuses while a short builds, is exported or is uploaded, or a draft of it is made, or it waits for that (holding
    JOBS.lock); returns its last build. drafts=False: a draft may be made meanwhile, which leaves the built video alone."""
    ex = JOBS.exporting(name)
    if ex and ex.state == "running":
        raise Refused(f"{name} is being exported; wait until it's done")
    if ex:
        raise Refused(f"{name} is waiting to be exported; press Don't export first")
    if JOBS.uploading(name):
        raise Refused(f"{name} is being uploaded to YouTube; wait until that's done, or cancel it")
    said = JOBS.subtitles.get(name)
    if said and said.state == "running":
        raise Refused(f"The subtitles of {name} are being made; wait until that's done")
    draft = JOBS.drafts.get(name)
    if drafts and draft and draft.state in ("running", "waiting"):
        raise Refused(f"A draft of {name} is being made; wait until it's done, or cancel it" if draft.state == "running" else
                      f"{name} is waiting for a draft; cancel that first")
    job = JOBS.builds.get(name)
    if job and job.state == "running":
        raise Refused(f"{name} is building; wait until it's done")
    if job and job.state == "waiting":
        raise Refused(f"{name} is waiting to be built; press Don't build first")
    return job


def another_short(name: str):
    """A short's name is free: a review page still open for it may not save its cuts over those of the next short of that name."""
    with RV.changing():
        RV.changed(name, "new")


def _no_titles_now(name: str):
    """Before a short is deleted or renamed: the page that is open for it then asks for its titles again (holding JOBS.lock)."""
    job = JOBS.titles.get(name)
    if job and job.state == "running":
        job.stop.ask()


def delete_short(name) -> dict:
    """Moves a short's folder to the Recycle Bin (shorts.trash). Its clips, kills and moments
    stay: a new short can pick the moments again. Only a short the home page lists, by its
    exact folder name, and not while it builds or waits to."""
    names = {s["name"] for s in R.list_shorts()}
    if not isinstance(name, str) or name not in names or name in (".", "..") or re.search(r"[\\/:]", name):
        raise LookupError(f"no short {name!r}")
    folder = R.short_dir(name).resolve()
    if folder.parent != SHORTS.resolve() or folder.name != name:
        raise LookupError(f"no short {name!r}")
    with JOBS.lock:    # a build can't start meanwhile
        not_building(name)
        _no_titles_now(name)
        where = R.trash(folder)
        R.drop_draft(name)
        for jobs in (JOBS.builds, JOBS.drafts, JOBS.exports, JOBS.uploads, JOBS.subtitles, JOBS.titles):      # a new short of this name hasn't been built
            jobs.pop(name, None)
        another_short(name)
    log(f"Deleted short {name} (in {where})")
    return {"ok": True, "name": name, "where": where}


def rename_short(name, new) -> dict:
    """Renames a short (shorts.rename), not while it builds or waits to. Its last build stays its own."""
    if not isinstance(name, str) or name not in {s["name"] for s in R.list_shorts()}:
        raise LookupError(f"no short {name!r}")
    with JOBS.lock:    # a build can't start meanwhile
        job = not_building(name)
        _no_titles_now(name)
        new = RV.rename(name, new if isinstance(new, str) else "")
        if new != name:
            for jobs in (JOBS.builds, JOBS.drafts, JOBS.exports, JOBS.uploads, JOBS.subtitles, JOBS.titles):       # (what an export said is of files that moved)
                jobs.pop(name, None)
                jobs.pop(new, None)
            if job:
                job.short = new
                JOBS.builds[new] = job
            another_short(name)
            log(f"Renamed short {name} to {new}")
    return {"ok": True, "name": new, "url": f"/short/{quote(new)}/"}


def post_short(data: dict) -> dict:
    """Marks a short as posted, with a date (default: today) and a link if there is one; with
    "posted": false takes that back."""
    name = data.get("short")
    if not isinstance(name, str) or not short_known(name):
        raise LookupError(f"no short {name!r}")
    if data.get("posted") is False:
        RV.not_posted(name)
        return {"ok": True, "name": name, "posted": None}
    return {"ok": True, "name": name, "posted": RV.set_posted(name, data.get("date") or "", data.get("link") or "")}


def sequel_short(name) -> dict:
    """A new short from the moments this one left over (shorts.sequel)."""
    if not isinstance(name, str) or name not in {s["name"] for s in R.list_shorts()}:
        raise LookupError(f"no short {name!r}")
    new, n = RV.sequel(name)
    return {"ok": True, "name": new, "moments": n, "url": f"/short/{quote(new)}/"}


def clean_disk() -> dict:
    """Deletes unused cache files (disk.clean). Not while analysis or a build runs: they make
    and use those files. Holding the jobs' lock, so none starts meanwhile."""
    with JOBS.lock:
        JOBS.quiet()
        return D.clean()


def remove_speech() -> dict:
    """Deletes the speech model and its program again (speech.remove)."""
    with JOBS.lock:
        JOBS.quiet()
        return {"ok": True, "freed": SP.remove()}


def remove_titles() -> dict:
    """The same for title ideas (titles.remove)."""
    with JOBS.lock:
        JOBS.quiet()
        return {"ok": True, "freed": TI.remove()}


def remove_voice_remover() -> dict:
    """The same for what removes voices (voices.remove)."""
    with JOBS.lock:
        JOBS.quiet()
        return {"ok": True, "freed": V.remove()}


def recycle_recordings(clips) -> dict:
    """Moves recordings to the Recycle Bin, by their clip ids (recordings.move). Not while analysis or a build runs,
    and with the shorts, automations and data files held: nothing can start to need one meanwhile."""
    if not isinstance(clips, list) or not clips or not all(isinstance(c, str) for c in clips):
        raise Refused("Send a list of clips")
    with AU.resting(), JOBS.lock:
        JOBS.quiet()
        with RV.changing():
            got = RC.move(clips)
    for m in got["moved"]:
        WATCH.seen.pop(m["path"], None)      # put back from the bin, it's looked at like a new one
    return got


def delete_video(name) -> dict:
    """Deletes a short's built video when it can be built again (disk.delete_video)."""
    if not isinstance(name, str) or not short_known(name):
        raise LookupError(f"no short {name!r}")
    with JOBS.lock:
        job = JOBS.builds.get(name)
        if job and job.state == "running":
            raise Refused(f"{name} is building; wait until it's done")
        if JOBS.uploading(name):
            raise Refused(f"{name} is being uploaded to YouTube; wait until that's done, or cancel it")
        try:
            return D.delete_video(name)
        except ValueError as e:
            raise Refused(str(e))


def restore_backup(name) -> dict:
    """Goes back to a backup (backup.restore). Not while analysis or a build runs: they read and
    write the same files. An automation does too, and has no job: it is waited for."""
    with AU.resting(), JOBS.lock:
        JOBS.quiet()
        with RV.changing():       # the shorts' files
            try:
                got = BK.restore(name if isinstance(name, str) else "")
            except BK.Unreadable as e:
                raise Refused(str(e))
            finally:
                for d in SHORTS.iterdir() if SHORTS.exists() else []:
                    RV.changed(d.name, "backup")
        _kill_states.clear()      # the kill page's lists are of the kills as they were
        RN.forget()
        return got


def change_weapon(do) -> dict:
    """Renames a weapon or takes that back (`do`, of bf6/rename.py). Not while analysis, a build or
    an automation runs: they read and write the same files."""
    with AU.resting(), JOBS.lock:
        JOBS.quiet()
        with RV.changing():       # the shorts' recipes
            try:
                got = do()
            finally:
                _kill_states.clear()
        return {"done": got, **RN.listing()}


def range_args(rng: str, frm: str = "", to: str = "") -> tuple:
    """The new-short form's time range as (since, from_date, to_date)."""
    rng = (rng or "all").strip()
    if rng == "all":
        return None, None, None
    if rng == "custom":
        return None, frm or None, to or None
    if RANGE_RE.fullmatch(rng):
        return rng, None, None
    raise Refused(f"unknown time range {rng!r}")


def weapons_param(v) -> str | list | None:
    """The new-short form's weapons: missing or "" for the recipe's, "any", or weapon names
    (a list, or one string separated by ';' as moments.csv separates them)."""
    if v is None or v == "":
        return None
    if v == "any":
        return v
    return v.split(";") if isinstance(v, str) else list(v)


def match_count(q: dict) -> dict:
    since, frm, to = range_args(q.get("range", "all"), q.get("from", ""), q.get("to", ""))
    _, _, recipe = R.make_recipe(q.get("recipe", ""), since, frm, to, q.get("style") or None,
                                 weapons_param(q.get("weapons")))
    return {"moments": len(R.select(recipe)), "style": recipe.get("style") or R.DEFAULT_STYLE}


def new_short(data: dict) -> dict:
    name = R.check_name(data.get("name", ""))
    if (R.short_dir(name) / "recipe.yaml").exists():
        raise Refused(f"There is already a short called {name!r}")
    since, frm, to = range_args(data.get("range", "all"), data.get("from", ""), data.get("to", ""))
    n = R.new_short(name, data.get("recipe", ""), since, frm, to, data.get("style") or None, hint=False,
                    weapons=weapons_param(data.get("weapons")))
    return {"ok": True, "name": name, "moments": n, "url": f"/short/{quote(name)}/"}


def open_folder(folder: Path, select: Path | None = None):
    """Shows a folder (with a file selected) in the file manager."""
    if sys.platform == "win32":
        if select and select.exists():
            subprocess.Popen(["explorer", f"/select,{select}"])
        else:
            os.startfile(folder)   # noqa: S606 - a local folder of this tool
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])


def show_clip(cid) -> dict:
    """Shows a clip's file in its folder (the home page's list of clips that can't be read)."""
    info = load_clips().get(cid) if isinstance(cid, str) else None
    f = Path((info or {}).get("path") or "")
    if not info or not f.parent.is_dir():
        raise LookupError("The clip's folder is gone")
    open_folder(f.parent, f)
    return {"ok": True}


def library() -> dict:
    (shorts, bad_shorts), (recipes, bad_recipes), (styles, bad_styles) = R.read_shorts(), R.read_recipes(), R.read_styles()
    made = AU.made_shorts()
    auto = lambda name: {k: made[name].get(k) for k in ("name", "first")} if name in made else None  # noqa: E731
    return {"shorts": [{**s, "video": video_url(s["name"]), "auto": auto(s["name"]), "youtube": YT.last_link(s["name"])} for s in shorts], "recipes": recipes, "styles": styles,
            "unreadable": {"shorts": bad_shorts, "recipes": bad_recipes, "styles": bad_styles},
            "weapons": used_weapons(), "deletes_to": R.deletes_to()}


NOTHING = {"clips": 0, "unreadable": [], "missing": 0, "kills": 0, "moments": 0, "unnamed": 0, "groups": 0, "lowconf": 0, "no_preview": 0}


def status(since: int = 0) -> dict:
    config = config_status()
    try:
        numbers = counts()
    except SystemExit as e:        # a damaged data file: said where config.yaml's mistakes are
        numbers = NOTHING
        config["problem"] = config["problem"] or str(e.code)
    return {"app": APP_ID, "version": U.current(), "frozen": FROZEN, "cmd": CMD, "root": str(ROOT),
            "url": base_url(), "update": update_status(), "config": config,
            "jobs": {lane: JOBS.view(lane) for lane in LANES}, "watch": {"on": WATCH.on, "game": WATCH.game}, "auto": AUTO.view(),      # (jobs: not "names": the form follows that one)
            "builds": {name: j.view() for name, j in list(JOBS.builds.items())},
            "drafting": {name: j.view() for name, j in list(JOBS.drafts.items()) if j.state in ("running", "waiting")},
            "exporting": {name: j.view() for name in list(JOBS.exports) if (j := JOBS.exporting(name))}, "last_analysis": read_made(STATE_JSON, None),
            "counts": numbers, "autostart": AS.status(), "phone": {"on": bool(PHONE.server), "phones": len(PHONE.signed_in)}, "phone_changes": RV.all_phone_changes(), "log": LOGBOOK.since(since), "log_seq": LOGBOOK.seq}


_old_page_asks = itertools.count(1)


def reload_old_page(st: dict) -> dict:
    """status() for a page of v0.12.0 or earlier that was open while the tool was updated. Such a page only
    loads again when it saw the update end, which it mostly missed (the tool stops at once), and then
    another version. So it's told that an update ended, each time by a version that looks a little
    different (spaces, which don't show): it loads again, as this version's page, the second time it asks."""
    n = next(_old_page_asks)
    done = {"id": f"reload-{n}", "lane": "update", "title": "", "state": "done", "last": "", "error": "", "progress": None}
    return {**st, "version": st["version"] + " " * (n % 100), "jobs": {**st["jobs"], "update": done}}


# ---------------------------------------------------------------- the phone page
def _build_of(name: str) -> dict | None:
    job = JOBS.builds.get(name)
    return job.view() if job else None


# Its server gets these five and nothing else of this module.
PHONE = PH.Phone(build=start_build, cancel=lambda name: JOBS.stop_build(name), job=_build_of, rename=rename_short, titles=titles_by_phone)


def phone_action(do: str, data: dict) -> dict:
    """"Use my phone" on the home page."""
    if do == "on":
        PHONE.on(data.get("address") or None)
    elif do == "off":
        PHONE.off()
    elif do == "code":
        return {**PHONE.new_code(), **PHONE.status()}
    elif do == "no-code":        # the dialog was closed
        PHONE.cancel_code()
    elif do == "sign-out":
        PHONE.sign_out(data.get("id"))
    else:
        raise Refused(f"unknown {do!r}")
    return PHONE.status()


# ---------------------------------------------------------------- HTTP
_kill_states: dict[tuple, KR.State] = {}


class Handler(Replies):
    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def _handle(self, method: str):
        try:
            # Only this computer's browser: a web page elsewhere can't use the tool through it
            # (a Host of another name is DNS rebinding; a cross-site POST can't be JSON without
            # a CORS preflight, which this server never allows).
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if host not in ("127.0.0.1", "localhost"):
                return self.send_error(403)
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            data = {}
            if method == "POST":
                # Read what was sent before refusing it: closing a connection with unread data resets
                # it on Windows, and the browser may not get the answer.
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
                    return self._json({"error": "send JSON"}, 415)
                try:
                    data = json.loads(body or b"{}")
                except ValueError:
                    data = None
                if not isinstance(data, dict):
                    return self._json({"error": "send a JSON object"}, 400)
            try:
                self._route(method, u, q, data)
            except Refused as e:
                self._json({"error": str(e)}, 409)
            except PR.Invalid as e:
                self._json({"error": str(e)}, 400)
            except SystemExit as e:
                self._json({"error": e.code if isinstance(e.code, str) else "failed"}, 400)
            except (ConnectionError, BrokenPipeError):
                raise
            except Exception as e:
                try:
                    load_config()
                except Exception as c:         # nearly every page reads it: that's what to correct
                    return self._json({"error": f"config.yaml can't be read: {R.why_unreadable(c)}"}, 500)
                log(traceback.format_exc().rstrip())
                self._json({"error": str(e) or type(e).__name__}, 500)
        except (ConnectionError, BrokenPipeError):
            pass

    def _route(self, method: str, u, q: dict, data: dict):
        path = u.path
        if method == "GET" and path in ("/favicon.svg", "/favicon.ico"):   # browsers ask for .ico unprompted
            return self._file(WEB / "favicon.svg", "image/svg+xml")
        if method == "GET" and re.fullmatch(r"/fonts/[a-z-]+\.woff2", path):
            return self._file(WEB / "fonts" / path[len("/fonts/"):], "font/woff2")
        if method == "GET" and path in ("/common.js", "/style.js", "/recipe.js", "/thumb.js", "/keys.js", "/settings.js", "/quiet.js", "/youtube.js", "/subtitles.js", "/titles.js", "/voices.js"):   # forms, the thumbnail, every page's keys
            return self._file(WEB / path[1:], "text/javascript; charset=utf-8")
        if method == "GET" and path == "/youtube-logo.png":
            return self._file(WEB / "youtube-logo.png", "image/png")
        if method == "GET" and path in ("/fonts.css", "/base.css", "/icons.css"):
            return self._file(WEB / path[1:], "text/css; charset=utf-8")
        if method == "GET" and path == "/api/picture":     # a watermark's, by its path in the style
            # Any picture on this PC: only for the tool's own pages, not one elsewhere that names a path.
            if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
                return self.send_error(403)
            try:
                return self._bytes(L.picture_png(q.get("path", "").strip().strip('"')), "image/png")
            except L.NoPicture as e:
                return self._json({"error": str(e)}, 404)
        if method == "GET" and path.startswith("/media/"):
            return self._media(unquote(path[len("/media/"):]))
        m = re.fullmatch(r"/short/([^/]+)(/.*)?", path)
        if m:
            name = unquote(m.group(1))
            if m.group(2) is None:
                return self._redirect(path + "/")
            if not short_known(name):
                if method == "GET" and m.group(2) in ("/", "/index.html") and not re.search(r"[\\/:]|^\.\.?$", name):
                    return self._file(WEB / "review.html")   # deleted, perhaps: the page says so
                return self._json({"error": f"no short {name!r}", "no_short": True}, 404)
            return self._short(method, name, m.group(2), q, data)
        if path == "/kills":
            return self._redirect("/kills/" + (f"?{u.query}" if u.query else ""))
        if path.startswith("/kills/"):
            return self._kills(method, path[len("/kills"):], q, data)
        if path == "/stats":
            return self._redirect("/stats/" + (f"?{u.query}" if u.query else ""))
        if method == "GET" and path.startswith("/stats/"):
            return self._stats(path[len("/stats"):], q)
        if path == "/disk":
            return self._redirect("/disk/")
        if path.startswith("/disk/"):
            return self._disk(method, path[len("/disk"):], q, data)
        if path == "/auto":
            return self._redirect("/auto/")
        if path.startswith("/auto/"):
            return self._auto(method, path[len("/auto"):], q, data)
        if path == "/weapons":
            return self._redirect("/weapons/")
        if path.startswith("/weapons/"):
            return self._weapons(method, path[len("/weapons"):], q, data)
        if path == "/presets":
            return self._redirect("/presets/" + (f"?{u.query}" if u.query else ""))
        if path.startswith("/presets/"):
            return self._presets(method, path[len("/presets"):], q, data)
        return self._home(method, path, q, data)

    # -- home
    def _home(self, method, path, q, data):
        if method == "GET":
            if path == "/" and "state" in q and ("code" in q or "error" in q) and YT.there():       # Google's page sends you here
                YOUTUBE.answered(q)
                return self._redirect("/youtube")         # an address without the code
            if path == "/youtube" and YT.there():
                return self._bytes(YT.page(*YOUTUBE.said), "text/html; charset=utf-8")
            if path in ("/", "/index.html"):
                return self._file(WEB / "home.html")
            if path == "/api/ping":
                return self._json({"app": APP_ID, "root": str(ROOT), "version": U.current()})
            if path == "/api/home":
                since = int(q.get("log", 0) or 0)
                st = status(since)
                # This version's page says it loads again by itself; one that doesn't, and has asked before, is older.
                return self._json(reload_old_page(st) if since and "reloads" not in q else st)
            if path == "/api/library":
                return self._json(library())
            if path == "/api/match":
                return self._json(match_count(q))
            if path == "/api/phone":
                return self._json(PHONE.status())
            if path == "/api/release-notes":
                return self._json(release_notes())
        else:
            if path == "/api/analyse":
                job = start_analysis(data.get("mode", "new"))
                job.anyway = bool(WATCH.game)       # asked for while it runs
                return self._json(job.view())
            if path == "/api/analyse-anyway":
                return self._json(analyse_anyway())
            if path == "/api/phone":
                return self._json(phone_action(data.get("do"), data))
            if path == "/api/youtube":
                try:
                    return self._json(youtube_action(data.get("do")))
                except LookupError as e:
                    return self._json({"error": str(e)}, 404)
            # What a folder on this PC holds: asked with POST, which no page elsewhere can.
            if path == "/api/settings":
                return self._json(SE.look())
            if path == "/api/settings/browse":
                return self._json(SE.browse(data.get("path")))
            if path == "/api/settings/folder":
                return self._json(SE.folder_info(str(data.get("path") or ""), load_config()))
            if path == "/api/settings/find-name":
                return self._json(find_names(data.get("folders")))
            if path == "/api/settings/found":
                return self._json(found_names())
            if path == "/api/settings/save":
                return self._json(save_settings(data))
            if path == "/api/build-on-card":
                return self._json(SE.build_on_card(data.get("on")))
            if path == "/api/autostart":
                return self._json(AS.switch(data.get("on")))
            if path == "/api/new":
                return self._json(new_short(data))
            if path == "/api/check-update":
                return self._json(check_update_now())
            if path == "/api/update":
                return self._json(start_update().view())
            if path == "/api/delete-short":
                try:
                    return self._json(delete_short(data.get("short")))
                except LookupError as e:
                    return self._json({"error": str(e)}, 404)
            if path == "/api/rename-short":
                try:
                    return self._json(rename_short(data.get("short"), data.get("name")))
                except LookupError as e:
                    return self._json({"error": str(e)}, 404)
            if path == "/api/posted":
                try:
                    return self._json(post_short(data))
                except LookupError as e:
                    return self._json({"error": str(e)}, 404)
            if path == "/api/sequel":
                try:
                    return self._json(sequel_short(data.get("short")))
                except LookupError as e:
                    return self._json({"error": str(e)}, 404)
            if path == "/api/open-clip":
                try:
                    return self._json(show_clip(data.get("clip")))
                except LookupError as e:
                    return self._json({"error": str(e)}, 404)
            if path == "/api/open":
                name = data.get("short", "")
                if not short_known(name):
                    return self._json({"error": f"no short {name!r}"}, 404)
                open_folder(R.short_dir(name), R.video(name))
                return self._json({"ok": True})
        self._json({"error": "not found"}, 404)

    # -- one short: review and build
    def _short(self, method, name, rest, q, data):
        page = self.headers.get("X-Page") or ""
        if method == "GET":
            if rest in ("/", "/index.html"):
                return self._file(WEB / "review.html")
            if rest == "/api/state":
                return self._json({**RV.state(name, q.get("order")), **build_status(name, page)})
            if rest == "/api/build":
                return self._json(build_status(name, page))
            if rest == "/api/picks":
                return self._json({**RV.picks(name), "weapons": used_weapons()})
            if rest == "/api/upload":
                return self._json({"phone_texts": RV.phone_texts(name), **UP.for_short(name)})
            if rest == "/api/thumbnail.jpg":
                got = UP.thumbnail(name)
                return self._file(got[0]) if got else self._json({"error": "No frame to take a thumbnail from"}, 404)
            if rest == "/api/strip.jpg":
                f = UP.strip(name)
                return self._file(f) if f else self._json({"error": "No frames to show"}, 404)
            if rest == "/api/subtitles":
                return self._json(subtitles_status(name))
            if rest == "/api/titles":
                return self._json(titles_status(name))
            if rest == "/api/voices":
                return self._json(voices_status())
            if rest == "/api/mix":
                picked = [int(n) for n in (q.get("tracks") or "1").split(",") if n.strip().isdigit()]
                try:
                    f = RV.mix_audio(q.get("id", ""), picked, q.get("voices") == "remove")
                except KeyError:
                    return self._json({"error": "unknown moment"}, 404)
                return self._json({"url": "/media/" + f.relative_to(ROOT).as_posix()})
        else:
            if rest == "/api/build":
                start_build(name)
                return self._json(build_status(name, page))
            if rest == "/api/build-cancel":         # one that runs, or waits in line
                JOBS.stop_build(name)
                return self._json(build_status(name, page))
            if rest == "/api/draft":
                start_draft(name)
                return self._json(build_status(name, page))
            if rest == "/api/draft-cancel":
                JOBS.stop_build(name, "draft")
                return self._json(build_status(name, page))
            if rest.startswith("/api/subtitles-"):
                return self._json(subtitles_action(name, rest[len("/api/subtitles-"):], data))
            if rest.startswith("/api/voices-"):
                return self._json(voices_action(rest[len("/api/voices-"):]))
            if rest.startswith("/api/titles-"):
                return self._json(titles_action(name, rest[len("/api/titles-"):], data))
            if rest.startswith("/api/youtube-"):
                if not YT.there():
                    return self._json({"error": "not found"}, 404)
                if rest == "/api/youtube-look":
                    return self._json(YOUTUBE.look(name))
                if rest == "/api/youtube-upload":
                    try:
                        start_upload(name, data)
                    except YT.Again as e:
                        return self._json({"error": str(e), "again": True}, 409)
                    return self._json(build_status(name, page))
                if rest == "/api/youtube-cancel":
                    JOBS.stop_upload(name)
                    return self._json(build_status(name, page))
            if rest == "/api/export":
                start_export(name, export_kind(data))
                return self._json(build_status(name, page))
            if rest == "/api/export-cancel":
                JOBS.leave_line(name, export_kind(data))
                return self._json(build_status(name, page))
            if rest == "/api/rename":
                return self._json(rename_short(name, data.get("name")))
            if rest == "/api/sequel":
                return self._json(sequel_short(name))
            if rest == "/api/match":
                return self._json(RV.match(name, data.get("data")))
            if rest in ("/api/style", "/api/style_changes", "/api/style_save_as"):
                job = JOBS.builds.get(name)
                if job and job.state == "running":   # it read the old style; the video would look current
                    raise Refused("Wait until the build has finished")
            if rest == "/api/thumbnail-file":      # the picture as the page drew it
                jpeg = YT.picture(data.get("jpeg"))
                if not jpeg:
                    return self._json({"error": "That's no JPEG picture"}, 400)
                with RV.changing():
                    R.load_short(name)             # not renamed or deleted meanwhile
                    return self._json({"ok": True, "file": UP.save_thumbnail_file(name, jpeg).name})
            if rest == "/api/open":
                d = R.short_dir(name)
                if data.get("export") == "cuts":
                    open_folder(d / "cuts" if (d / "cuts").is_dir() else d)
                elif data.get("thumbnail"):
                    open_folder(d, R.thumbnail_file(name))
                else:
                    open_folder(d, d / f"{name}.xml" if data.get("export") else R.video(name))
                return self._json({"ok": True})
            if rest.startswith("/api/"):
                res = RV.post(name, rest[len("/api/"):], {**data, "page": page})
                return self._json(res, 409 if res.get("changed") else 404 if "error" in res else 200)
        self._json({"error": "not found"}, 404)

    # -- kill review
    def _kills(self, method, rest, q, data):
        key = (q.get("weapon") or None, q.get("clip") or None)
        if method == "GET":
            if rest in ("/", "/index.html"):
                return self._file(WEB / "kills.html")
            if rest == "/api/kills":   # the page (re)loaded: a fresh list
                st = _kill_states[key] = KR.State(load_config(), *key)
                return self._json(KR.payload(st))
            if rest == "/api/candidates":   # one kill's weapons to offer, when the page shows it
                st = _kill_states.get(key) or _kill_states.setdefault(key, KR.State(load_config(), *key))
                cands = KR.candidates(st, q.get("key", ""))
                if cands is None:
                    return self._json({"error": "unknown kill"}, 404)
                return self._json({"key": q.get("key", ""), "candidates": cands})
        elif rest == "/api/decide":
            st = _kill_states.get(key) or _kill_states.setdefault(key, KR.State(load_config(), *key))
            res = KR.decide_locked(st, data.get("key", ""), data.get("weapon"), bool(data.get("not_a_kill")))
            return self._json(res, 400 if "error" in res else 200)
        elif rest == "/api/undo":      # takes back the last decision
            st = _kill_states.get(key) or _kill_states.setdefault(key, KR.State(load_config(), *key))
            res = KR.undo_locked(st, data.get("key", ""))
            return self._json(res, 409 if "error" in res else 200)
        self._json({"error": "not found"}, 404)

    # -- stats
    def _stats(self, rest, q):
        if rest in ("/", "/index.html"):
            return self._file(WEB / "stats.html")
        if rest == "/api/stats":
            days = int(q.get("days") or 0) or None
            return self._json(ST.compute(days=days))
        self._json({"error": "not found"}, 404)

    # -- disk use
    def _disk(self, method, rest, q, data):
        if method == "GET":
            if rest in ("/", "/index.html"):
                return self._file(WEB / "disk.html")
            if rest == "/api/usage":
                try:
                    got = D.scan()
                except SystemExit as e:       # a damaged data file: the backups are what's needed then
                    got = {"problem": str(e.code)}
                got["busy"] = JOBS.running()
                got["backups"] = [{k: v for k, v in b.items() if k != "content"} for b in BK.listing()]
                return self._json(got)
            if rest == "/api/busy":
                return self._json({"busy": JOBS.running()})
            if rest == "/api/recordings":
                try:
                    got = RC.listing()
                except SystemExit as e:
                    got = {"problem": str(e.code)}
                return self._json({**got, "busy": JOBS.running()})
            if rest == "/api/recording":       # to watch it: only one of the clip list
                f = RC.file_of(q.get("clip"))
                return self._file(f) if f else self._json({"error": "That recording is gone"}, 404)
        elif rest == "/api/recycle":
            return self._json(recycle_recordings(data.get("clips")))
        elif rest == "/api/remove-speech":
            return self._json(remove_speech())
        elif rest == "/api/remove-titles":
            return self._json(remove_titles())
        elif rest == "/api/remove-voices":
            return self._json(remove_voice_remover())
        elif rest == "/api/clean":
            return self._json(clean_disk())
        elif rest == "/api/restore":
            try:
                return self._json(restore_backup(data.get("backup")))
            except LookupError as e:
                return self._json({"error": str(e)}, 404)
        elif rest == "/api/delete-video":
            try:
                return self._json(delete_video(data.get("short")))
            except LookupError as e:
                return self._json({"error": str(e)}, 404)
        self._json({"error": "not found"}, 404)

    # -- weapons: renaming and merging
    def _weapons(self, method, rest, q, data):
        if method == "GET":
            if rest in ("/", "/index.html"):
                return self._file(WEB / "weapons.html")
            if rest == "/api/list":
                return self._json({**RN.listing(), "busy": JOBS.running()})
            if rest == "/api/preview":
                return self._json(RN.preview(q.get("old", ""), q.get("new", "")))
        elif rest == "/api/rename":
            old, new, kills = data.get("old"), data.get("new"), data.get("kills")
            if not isinstance(old, str) or not isinstance(new, str) or not isinstance(kills, int):
                return self._json({"error": "send old, new and kills (how many you confirmed)"}, 400)
            return self._json(change_weapon(lambda: RN.rename(old, new, kills)))
        elif rest == "/api/undo":
            return self._json(change_weapon(RN.undo))
        self._json({"error": "not found"}, 404)

    # -- automatic shorts
    def _auto(self, method, rest, q, data):
        if method == "GET":
            if rest in ("/", "/index.html"):
                return self._file(WEB / "auto.html")
            if rest == "/api/list":
                return self._json(AU.listing())
        elif rest == "/api/save":
            return self._json({"id": AU.save(data)["id"], **AU.listing()})
        elif rest == "/api/move":
            AU.move(data.get("id"), -1 if data.get("up") else 1)
            return self._json(AU.listing())
        elif rest == "/api/delete":
            AU.delete(data.get("id"))
            return self._json(AU.listing())
        elif rest == "/api/preview":
            return self._json({"sessions": AU.preview(data)})
        elif rest == "/api/run":
            return self._json(run_automation(data))
        elif rest == "/api/run_all":
            return self._json(run_automation_on_all(data))
        self._json({"error": "not found"}, 404)

    # -- recipes and styles
    def _presets(self, method, rest, q, data):
        if method == "GET":
            if rest in ("/", "/index.html"):
                return self._file(WEB / "presets.html")
            if rest == "/api/list":
                return self._json({**PR.listing(), "weapons": used_weapons()})
            if rest == "/api/item":
                return self._json(PR.read(q.get("kind", ""), q.get("name", "")))
        elif rest == "/api/save":
            return self._json(PR.save(data.get("kind", ""), data.get("name", ""), data.get("data"), data.get("about", ""),
                                      new=bool(data.get("new")), base=data.get("base") or None))
        elif rest == "/api/delete":
            return self._json(PR.delete(data.get("kind", ""), data.get("name", "")))
        self._json({"error": "not found"}, 404)

    # -- responses
    def _media(self, rel: str):
        """Files the pages show: work/ (previews, crops), icons/ and shorts/ (built videos)."""
        f = (ROOT / rel).resolve()
        for top in (WORK, ICONS, SHORTS):
            if f.is_relative_to(top.resolve()):
                return self._file(f)
        self.send_error(403)
