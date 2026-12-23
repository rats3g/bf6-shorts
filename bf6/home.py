"""The home page: what double-clicking bf6-shorts opens.

One local server (standard library only) for every page:
  /                home: analysis progress, the shorts, starting a short, updating
  /short/<name>/   reviewing a short's moments and building it (web/review.html, bf6/review.py)
  /kills/          naming and checking kills (web/kills.html, bf6/kill_review.py)
  /weapons/        renaming and merging weapons (web/weapons.html, bf6/rename.py)
  /presets/        making and editing recipes and styles (web/presets.html, bf6/presets.py)
  /disk/           what work/ and the videos take, and cleaning up (web/disk.html, bf6/disk.py)

Analysis starts when the home page does. It and builds run in background threads, one of each
at a time (more builds wait in line, and exports, bf6/export.py, wait in the same one); everything they log still goes to the console, for whoever doesn't open the page,
and the page shows it too. kill_review's decisions and the analysis take turns on the data
files (util.DATA_LOCK).
"""
from __future__ import annotations

import itertools
import json
import mimetypes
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

# Imported up front, not when first used: after an update has swapped the program files, this
# process can't import anything (see bf6/update.py) before it hands over to the new version.
from . import backup as BK
from . import build as B
from . import disk as D
from . import export as EX
from . import kill_review as KR
from . import kills as K
from . import looks as L
from . import pipeline as P
from . import presets as PR
from . import rename as RN
from . import review as RV
from . import shorts as R
from . import stats as ST
from . import update as U
from . import upload as UP
from .moments import NOT_KILLS, load as load_moments
from .util import (CLIPS_JSON, CMD, CONFIG, CONFIG_EXAMPLE, FROZEN, ICONS, KILLS_CSV, LOG_SINKS, MOMENTS_CSV,
                   PROGRESS_SINKS, ROOT, SHORTS, WORK, atomic_write_json, atomic_write_text, load_config, log,
                   read_csv, read_json)

WEB = RV.WEB
PORT = 8765
APP_ID = "bf6-shorts"
LANES = ("analyse", "build", "update")
STATE_JSON = WORK / "home.json"      # when analysis last finished
STAGE_RE = re.compile(r"Stage (\d): ([^(]+?)\s*(?:\(|$)")
MODES = {"new": "Analyzing new clips", "redetect": "Re-detecting every kill", "weapons": "Re-identifying weapons"}
RANGE_RE = re.compile(r"\d+[hdw]")


class Refused(Exception):
    """A request that can't be done now (shown on the page as it is)."""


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
        self.kind = kind            # in the build lane: build, or an export (one of export.KINDS)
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

    def view(self) -> dict:
        return {"id": self.id, "lane": self.lane, "kind": self.kind, "title": self.title, "short": self.short, "state": self.state,
                "position": self.position,
                "error": self.error, "details": self.details, "cut": self.cut, "result": self.result, "phase": self.phase,
                "progress": round(self.done / self.total, 3) if self.total else None, "left": self.left,
                "last": self.lines[-1] if self.lines else "", "lines": list(self.lines)[-12:],
                "started": self.started, "ended": self.ended,
                "seconds": round((self.ended or time.time()) - self.started, 1)}


class Jobs:
    """Background work, one job per lane at a time: analysis and a build may run together; an
    update runs alone. Builds and exports can wait in line: each starts the moment the one before it
    ends, so while any waits, one is running."""

    def __init__(self):
        self.lock = threading.Lock()
        self.current: dict[str, Job] = {}         # lane -> its latest job (running or finished)
        self.builds: dict[str, Job] = {}          # short -> its latest build (perhaps waiting)
        self.exports: dict[str, dict[str, Job]] = {}      # short -> its latest export of each kind
        self.waiting: list[tuple] = []            # in line: (job, fn, the short's one of that kind before)
        self.by_thread: dict[int, Job] = {}
        self.blocked = ""                         # set once an update is installed

    def running(self, lane: str | None = None) -> bool:
        return any(j.state == "running" for l, j in self.current.items() if lane in (None, l))

    def _latest(self, short: str, kind: str) -> tuple[dict, str]:
        """Where the short's latest job of that kind is kept: a dict and its key there."""
        return (self.builds, short) if kind == "build" else (self.exports.setdefault(short, {}), kind)

    def exporting(self, short: str) -> Job | None:
        """An export of the short that runs or waits."""
        return next((j for j in self.exports.get(short, {}).values() if j.state in ("running", "waiting")), None)

    def start(self, lane: str, title: str, fn, short: str | None = None, line: bool = False, kind: str = "build") -> Job:
        """line: a build or export that waits its turn while another runs (one that waits already
        keeps its place)."""
        with self.lock:
            if self.blocked:
                raise Refused(self.blocked)
            book, key = self._latest(short, kind) if short else ({}, "")
            before = book.get(key)
            if before and before.state == "waiting":
                return before
            cur = self.current.get(lane)
            busy = cur and cur.state == "running"
            if busy and not (line and (cur.short, cur.kind) != (short, kind)):
                raise Refused(f"{cur.title} is still running")
            if lane == "update" and self.running():
                raise Refused("Wait until analysis and builds have finished")
            if lane != "update" and self.running("update"):
                raise Refused("Updating; wait until it's done")
            job = Job(lane, title, short, kind)
            book[key] = job
            if busy:
                job.state = "waiting"
                self.waiting.append((job, fn, before))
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
        """Takes a short's build (or export) out of the line; the one before that is its latest again."""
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
            if got[2]:
                book[key] = got[2]
            else:
                book.pop(key, None)

    def _run(self, job: Job, fn):
        self.by_thread[threading.get_ident()] = job
        state = "failed"
        try:
            job.result = fn(job)
            state = "done"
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
                if job.lane == "build" and self.waiting:
                    nxt, nxt_fn, _ = self.waiting.pop(0)
                    self._number()
                    self._begin(nxt, nxt_fn)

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
    threading.Thread(target=check_update, daemon=True).start()
    if analyse:
        try:
            start_analysis("new")
        except Refused as e:
            log(f"Not analyzing: {e}")
    if open_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        if JOBS.running():
            log("\nStopped. Analysis picks up where it left off next time.")
            os._exit(0)   # don't wait for the clip being decoded
    finally:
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
        return (f"Set player_name (your name as the kill feed shows it) and clip_sources (your clip folders) "
                f"in {CONFIG}, then press Check for new clips.")
    return ""


def start_analysis(mode: str = "new") -> Job:
    if mode not in MODES:
        raise Refused(f"unknown analysis {mode!r}")
    problem = config_problem()
    if problem:
        raise Refused(problem)
    return JOBS.start("analyse", MODES[mode], lambda job: analyse(mode))


def analyse(mode: str) -> dict:
    cfg = load_config()
    hint = base_url() + "kills/"
    if mode == "weapons":   # stage 3 for every clip, then moments, review list and previews
        P.run_all(cfg, stage=3, redo="all", hint=hint)
    writing = P.run_all(cfg, redo="all" if mode == "redetect" else None, hint=hint)
    unnamed = P.unnamed_kills()
    atomic_write_json(STATE_JSON, {"finished": datetime.now().isoformat(timespec="seconds"), "mode": mode})
    log(f"Done. Home page: {base_url()}\n")
    return {"unnamed": unnamed, "writing": writing}


_counts: dict = {"key": None, "value": {}}


def counts() -> dict:
    """Numbers for the home page, recomputed only when a data file or the previews changed."""
    try:
        low = float(load_config().get("low_confidence", 0.7))
    except Exception:
        low = 0.7
    files = (KILLS_CSV, MOMENTS_CSV, CLIPS_JSON, KR.W.GROUPS_JSON, ROOT / "work" / "previews")
    key = tuple(p.stat().st_mtime_ns if p.exists() else 0 for p in files) + (low,)
    if key == _counts["key"]:
        return _counts["value"]
    rows = read_csv(KILLS_CSV)   # written atomically: always a whole file
    name = lambda r: (r.get("weapon") or "").strip()
    unnamed = {K.key(r) for r in rows if not name(r) and not K.is_true(r.get("manual"))}
    lowconf = sum(1 for r in rows if name(r) and not K.is_true(r.get("manual")) and name(r).lower() not in NOT_KILLS
                  and float(r.get("confidence") or 0) < low)
    groups = [g for g in (read_json(KR.W.GROUPS_JSON, []) or []) if unnamed & set(g.get("members", []))]
    moments = load_moments()
    clips = read_json(CLIPS_JSON, {}) or {}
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


def used_weapons() -> list[str]:
    seen: dict[str, int] = {}
    for r in read_csv(KILLS_CSV):
        w = (r.get("weapon") or "").strip()
        if w and w.lower() not in NOT_KILLS and w != "unknown":
            seen[w] = seen.get(w, 0) + 1
    return sorted(seen, key=lambda w: (-seen[w], w.lower()))


# ---------------------------------------------------------------- updates
_latest: dict = {}


def check_update():
    """Asks GitHub for the newest release (at most once a day, see update.cached_latest)."""
    if not FROZEN or U.parse(U.current()) is None or not U._checks_enabled():
        return
    info = U.cached_latest()
    if info:
        _latest.clear()
        _latest.update(info)


def update_status() -> dict:
    cur = U.current()
    if not FROZEN:
        return {"current": cur, "available": None, "note": "Running from source: update with git pull."}
    tag = _latest.get("tag")
    avail = tag if tag and U.newer(tag, cur) else None
    return {"current": cur, "available": avail, "page": _latest.get("page", "") if avail else "", "note": ""}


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


def build_status(name: str) -> dict:
    job, exports, made = JOBS.builds.get(name), JOBS.exports.get(name, {}), EX.made(name)
    return {"job": job.view() if job else None, "built": R.built(name), "video": video_url(name),
            "exports": {k: {"job": exports[k].view() if k in exports else None, "made": made[k]} for k in EX.KINDS}}


def start_build(name: str) -> Job:
    """Builds a short, after the builds asked for before it. It is built as it is when its turn
    comes."""
    def run(job):
        f = B.build_short(name)
        return {"file": str(f)}

    return JOBS.start("build", f"Building {name}", run, short=name, line=True)


def export_kind(data: dict) -> str:
    if data.get("kind") not in EX.KINDS:
        raise Refused(f"unknown export {data.get('kind')!r}")
    return data["kind"]


def start_export(name: str, kind: str) -> Job:
    """Exports a short for a video editor, in line with the builds, and as it is when its turn comes."""
    return JOBS.start("build", f"Exporting {name}", lambda job: EX.export(name, kind), short=name, line=True, kind=kind)


def not_building(name: str) -> Job | None:
    """Refuses while a short builds or is exported, or waits for that (holding JOBS.lock); returns its
    last build."""
    ex = JOBS.exporting(name)
    if ex and ex.state == "running":
        raise Refused(f"{name} is being exported; wait until it's done")
    if ex:
        raise Refused(f"{name} is waiting to be exported; press Don't export first")
    job = JOBS.builds.get(name)
    if job and job.state == "running":
        raise Refused(f"{name} is building; wait until it's done")
    if job and job.state == "waiting":
        raise Refused(f"{name} is waiting to be built; press Don't build first")
    return job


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
        where = R.trash(folder)
        JOBS.builds.pop(name, None)    # a new short of this name hasn't been built
        JOBS.exports.pop(name, None)
    log(f"Deleted short {name} (in {where})")
    return {"ok": True, "name": name, "where": where}


def rename_short(name, new) -> dict:
    """Renames a short (shorts.rename), not while it builds or waits to. Its last build stays its own."""
    if not isinstance(name, str) or name not in {s["name"] for s in R.list_shorts()}:
        raise LookupError(f"no short {name!r}")
    with JOBS.lock:    # a build can't start meanwhile
        job = not_building(name)
        new = RV.rename(name, new if isinstance(new, str) else "")
        if new != name:
            for jobs in (JOBS.builds, JOBS.exports):       # (what an export said is of files that moved)
                jobs.pop(name, None)
                jobs.pop(new, None)
            if job:
                job.short = new
                JOBS.builds[new] = job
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
        if JOBS.running():
            raise Refused("Wait until analysis and builds have finished")
        return D.clean()


def delete_video(name) -> dict:
    """Deletes a short's built video when it can be built again (disk.delete_video)."""
    if not isinstance(name, str) or not short_known(name):
        raise LookupError(f"no short {name!r}")
    with JOBS.lock:
        job = JOBS.builds.get(name)
        if job and job.state == "running":
            raise Refused(f"{name} is building; wait until it's done")
        try:
            return D.delete_video(name)
        except ValueError as e:
            raise Refused(str(e))


def restore_backup(name) -> dict:
    """Goes back to a backup (backup.restore). Not while analysis or a build runs: they read and
    write the same files."""
    with JOBS.lock:
        if JOBS.running():
            raise Refused("Wait until analysis and builds have finished")
        try:
            got = BK.restore(name if isinstance(name, str) else "")
        except BK.Unreadable as e:
            raise Refused(str(e))
        _kill_states.clear()      # the kill page's lists are of the kills as they were
        RN.forget()
        return got


def change_weapon(do) -> dict:
    """Renames a weapon or takes that back (`do`, of bf6/rename.py). Not while analysis or a build
    runs: they read and write the same files."""
    with JOBS.lock:
        if JOBS.running():
            raise Refused("Wait until analysis and builds have finished")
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
    return {"moments": len(R.select(recipe)), "style": recipe.get("style", R.DEFAULT_STYLE)}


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
    info = (read_json(CLIPS_JSON, {}) or {}).get(cid) if isinstance(cid, str) else None
    f = Path((info or {}).get("path") or "")
    if not info or not f.parent.is_dir():
        raise LookupError("The clip's folder is gone")
    open_folder(f.parent, f)
    return {"ok": True}


def library() -> dict:
    (shorts, bad_shorts), (recipes, bad_recipes), (styles, bad_styles) = R.read_shorts(), R.read_recipes(), R.read_styles()
    return {"shorts": [{**s, "video": video_url(s["name"])} for s in shorts], "recipes": recipes, "styles": styles,
            "unreadable": {"shorts": bad_shorts, "recipes": bad_recipes, "styles": bad_styles},
            "weapons": used_weapons(), "deletes_to": R.deletes_to()}


def status(since: int = 0) -> dict:
    return {"app": APP_ID, "version": U.current(), "frozen": FROZEN, "cmd": CMD, "root": str(ROOT),
            "url": base_url(), "update": update_status(), "config": {"problem": config_problem(), "path": str(CONFIG)},
            "jobs": {lane: JOBS.view(lane) for lane in LANES},
            "builds": {name: j.view() for name, j in list(JOBS.builds.items())},
            "exporting": {name: j.view() for name in list(JOBS.exports) if (j := JOBS.exporting(name))}, "last_analysis": read_json(STATE_JSON, None),
            "counts": counts(), "log": LOGBOOK.since(since), "log_seq": LOGBOOK.seq}


# ---------------------------------------------------------------- HTTP
_kill_states: dict[tuple, KR.State] = {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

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
        if method == "GET" and path in ("/style.js", "/recipe.js", "/keys.js"):   # the forms of the presets and review pages, every page's keys
            return self._file(WEB / path[1:], "text/javascript; charset=utf-8")
        if method == "GET" and path == "/fonts.css":
            return self._file(WEB / "fonts.css", "text/css; charset=utf-8")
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
            return self._disk(method, path[len("/disk"):], data)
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
            if path in ("/", "/index.html"):
                return self._file(WEB / "home.html")
            if path == "/api/ping":
                return self._json({"app": APP_ID, "root": str(ROOT), "version": U.current()})
            if path == "/api/home":
                return self._json(status(int(q.get("log", 0) or 0)))
            if path == "/api/library":
                return self._json(library())
            if path == "/api/match":
                return self._json(match_count(q))
        else:
            if path == "/api/analyse":
                return self._json(start_analysis(data.get("mode", "new")).view())
            if path == "/api/new":
                return self._json(new_short(data))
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
        if method == "GET":
            if rest in ("/", "/index.html"):
                return self._file(WEB / "review.html")
            if rest == "/api/state":
                return self._json({**RV.state(name, q.get("order")), **build_status(name)})
            if rest == "/api/build":
                return self._json(build_status(name))
            if rest == "/api/picks":
                return self._json({**RV.picks(name), "weapons": used_weapons()})
            if rest == "/api/upload":
                return self._json(UP.for_short(name))
            if rest == "/api/thumbnail.jpg":
                got = UP.thumbnail(name)
                return self._file(got[0]) if got else self._json({"error": "No frame to take a thumbnail from"}, 404)
            if rest == "/api/mix":
                picked = [int(n) for n in (q.get("tracks") or "1").split(",") if n.strip().isdigit()]
                try:
                    f = RV.mix_audio(q.get("id", ""), picked)
                except KeyError:
                    return self._json({"error": "unknown moment"}, 404)
                return self._json({"url": "/media/" + f.relative_to(ROOT).as_posix()})
        else:
            if rest == "/api/build":
                start_build(name)
                return self._json(build_status(name))
            if rest == "/api/build-cancel":
                JOBS.leave_line(name)
                return self._json(build_status(name))
            if rest == "/api/export":
                start_export(name, export_kind(data))
                return self._json(build_status(name))
            if rest == "/api/export-cancel":
                JOBS.leave_line(name, export_kind(data))
                return self._json(build_status(name))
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
            if rest == "/api/open":
                d = R.short_dir(name)
                if data.get("export") == "cuts":
                    open_folder(d / "cuts" if (d / "cuts").is_dir() else d)
                else:
                    open_folder(d, d / f"{name}.xml" if data.get("export") else R.video(name))
                return self._json({"ok": True})
            if rest.startswith("/api/"):
                res = RV.post(name, rest[len("/api/"):], data)
                return self._json(res, 404 if "error" in res else 200)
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
    def _disk(self, method, rest, data):
        if method == "GET":
            if rest in ("/", "/index.html"):
                return self._file(WEB / "disk.html")
            if rest == "/api/usage":
                got = D.scan()
                got["busy"] = JOBS.running()
                got["backups"] = [{k: v for k, v in b.items() if k != "content"} for b in BK.listing()]
                return self._json(got)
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

    def _json(self, obj, code=200):
        self._bytes(json.dumps(obj).encode(), "application/json", code)

    def _bytes(self, body: bytes, ctype: str, code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, to: str):
        self.send_response(302)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _file(self, f: Path, ctype: str | None = None):
        if not f.is_file():
            return self.send_error(404)
        was = f.stat()
        size = was.st_size
        ctype = ctype or mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)", rng or "")
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(max(0, end - start + 1)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        # Opened for each piece, not while the browser takes its time (it leaves a paused video
        # half read): Windows can't replace, rename or delete a file that is open.
        while start <= end:
            try:
                with open(f, "rb") as fh:
                    st = os.fstat(fh.fileno())
                    if (st.st_size, st.st_mtime_ns) != (was.st_size, was.st_mtime_ns):
                        raise OSError("another file by now")
                    fh.seek(start)
                    chunk = fh.read(min(1 << 18, end - start + 1))
            except OSError:         # built again or deleted since: the browser asks again if it wants the rest
                self.close_connection = True
                return
            self.wfile.write(chunk)
            start += len(chunk)
