"""Subtitles from what is said: speech to text for the voice tracks of a recording, all on this PC.

Off until someone switches it on (the review page's Enable subtitles): only then are the model and the program that runs it
downloaded, to work/speech/ (PARTS, each checked by its SHA-256), so the tool itself stays small. The model is Parakeet
Ultra (Moondream, CC BY 4.0), the program transcribe.cpp (MIT). It runs in a process of its own (`run.py hear`, `hear`
below): a graphics driver that fails takes only that with it, and it's done again on the processor.

Two voices (looks.VOICES), each a track of the recording by its name, as the style says (Mic and Discord). What a recorder
wrote there can be wrong: Fluffalufugas' older recordings call the game "Discord", Discord "Mic" and the microphone
"Track4". So on the review page a voice can be given another track; that's kept for every recording with the same track
names (voice-tracks.json).

A short's lines are in its subtitles.json, by clip, with times in the recording: trimming, splitting or moving a cut
leaves them where they were said.
  {"clips": {clip id: {"lines": [{"id", "voice", "start", "end", "text", "hand": true once you changed it}],
                       "made": {voice: {"called": the track's name in the style, "track": number, "ranges": [[from, to], ...]}},
                       "tracks": {voice: {"called", "track"}} (picked by hand; track 0: none)}}}
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import numpy as np

from . import audio as A
from . import looks as L
from . import shorts as R
from . import weapons as W
from .inventory import load_clips
from .moments import load as load_moments
from .moments import used_weapons, with_streaks
from .util import (APP, FROZEN, ICONS, VOICE_TRACKS_JSON as TRACKS_JSON, WORK, CommandFailed, Stopped, atomic_write_json, find_tool, log, read_json, replace_file,
                   run, working)

HOME = Path(os.environ["BF6_SPEECH"]).resolve() if os.environ.get("BF6_SPEECH") else WORK / "speech"      # (dev: one download for all sandboxes)
NOW = WORK / "speech-now"               # the sound of a cut while it's listened to
AGENT = "bf6-shorts"
VERSION = "0.6.0"
MODEL = "parakeet-ultra-Q8_0.gguf"
_PYPI, _HF = "https://files.pythonhosted.org/packages", "https://huggingface.co/handy-computer/parakeet-ultra-gguf/resolve"
_NATIVE = {
    "win32": ("c1/f5/ec28c26e2b922bf108620beff7526b222820f6ed9608ab3216de38f7cb8f", "win_amd64", 18283895,
              "962831b15077339d2b2fbf3a70d8ade163e67941577f5ffbee3797e5a7d20d4f"),
    "linux": ("dd/91/ef1aaf3a0c59aab00cee9c0c7fc86491684b0d2a8f290a9a9fb9b34eed43", "manylinux_2_27_x86_64.manylinux_2_28_x86_64",
              22884839, "3e3bad2ba39de3ba6ebd3e9bee2a7a8bc50cf90e016394ba5be4d9703af90fbb")}


def _parts() -> list[dict]:
    """What is downloaded: {"url", "name", "size", "sha256"}, the model last; [] where the program doesn't run."""
    if sys.platform not in _NATIVE:
        return []
    where, system, size, sha = _NATIVE[sys.platform]
    return [{"url": f"{_PYPI}/a0/92/2350316ca99dde116d9e596161ad06df46899e982db027a5da379b22cb34/transcribe_cpp-{VERSION}-py3-none-any.whl",
             "name": f"transcribe_cpp-{VERSION}.whl", "size": 53215,
             "sha256": "332a5bd73a62b6d63d6b2f06e4b52d9b3c2322de3674ba34609e75947cfae6b1"},
            {"url": f"{_PYPI}/{where}/transcribe_cpp_native-{VERSION}-py3-none-{system}.whl",
             "name": f"transcribe_cpp_native-{VERSION}.whl", "size": size, "sha256": sha},
            {"url": f"{_HF}/a1539be1b849ea7463b88343e5277b373d0c4ea9/{MODEL}", "name": MODEL, "size": 740363168,
             "sha256": "007a59761e9258779f189df396b50d12b83bb5b79e66df4b955c230d2f2a0a59"}]


PARTS = _parts()
busy_card = lambda: False  # noqa: E731  (the home page's program: whether the game runs, which gets the graphics card to itself)
_lock = threading.RLock()               # around each change to a subtitles.json


# ---------------------------------------------------------------- the download
def engine() -> Path:
    return HOME / f"engine-{VERSION}"


def installed() -> bool:
    return bool(PARTS) and (engine() / "transcribe_cpp").exists() and (HOME / MODEL).is_file()       # (each is there once all of it is)


def install(tell=lambda done, total, left: None):
    """Downloads what is missing. One that was stopped goes on where it was. tell: (bytes, of how many, "")."""
    if not PARTS:
        raise SystemExit("Subtitles can't be made on this system: there is no speech program for it")
    HOME.mkdir(parents=True, exist_ok=True)
    total = sum(p["size"] for p in PARTS)
    free = shutil.disk_usage(HOME).free
    if free < total + 300 * 2**20:
        raise SystemExit(f"Subtitles need {math.ceil((total + 300 * 2**20) / 2**20)} MB on the drive of {HOME}, and {free // 2**20} MB is free")
    log(f"Downloading the speech model and its program ({total / 2**20:.0f} MB) ...")
    done = 0
    for p in PARTS:
        dst = HOME / p["name"]
        if not (dst.is_file() and dst.stat().st_size == p["size"]) and not (p["name"].endswith(".whl") and engine().exists()):
            _fetch(p, dst, lambda n, d=done: tell(d + n, total, ""))
        done += p["size"]
        tell(done, total, "")
    if not engine().exists():
        _unpack([HOME / p["name"] for p in PARTS if p["name"].endswith(".whl")])
    for p in PARTS:
        if p["name"].endswith(".whl"):
            (HOME / p["name"]).unlink(missing_ok=True)
    log("Subtitles can be made now")


def _fetch(part: dict, dst: Path, tell):
    tmp, h, got = dst.with_name(dst.name + ".part"), hashlib.sha256(), 0
    if tmp.is_file() and tmp.stat().st_size < part["size"]:
        with open(tmp, "rb") as f:
            while chunk := f.read(1 << 20):
                h.update(chunk)
                got += len(chunk)
    stop = getattr(working, "stop", None)
    try:
        req = urllib.request.Request(part["url"], headers={"User-Agent": AGENT, **({"Range": f"bytes={got}-"} if got else {})})
        with urllib.request.urlopen(req, timeout=60) as r:
            if got and r.status != 206:             # from the start after all
                h, got = hashlib.sha256(), 0
            with open(tmp, "ab" if got else "wb") as f:
                while chunk := r.read(1 << 20):
                    if stop and stop.asked:
                        raise Stopped
                    f.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
                    tell(got)
    except (urllib.error.URLError, OSError) as e:
        raise SystemExit(f"The download stopped: {getattr(e, 'reason', None) or e}. Try again: it goes on where it was") from None
    if got < part["size"]:
        raise SystemExit("The download stopped early. Try again: it goes on where it was")
    if h.hexdigest() != part["sha256"]:
        tmp.unlink(missing_ok=True)
        raise SystemExit("The download is damaged (its SHA-256 isn't the one expected). Try again")
    replace_file(tmp, dst)


def _unpack(wheels: list[Path]):
    tmp = engine().with_name(f"{engine().name}.part.{secrets.token_hex(4)}")
    try:
        for f in wheels:
            with zipfile.ZipFile(f) as z:
                for n in z.namelist():
                    if not (tmp / n).resolve().is_relative_to(tmp.resolve()):
                        raise SystemExit(f"Unexpected path in {f.name}: {n}")
                z.extractall(tmp)
        os.rename(tmp, engine())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def remove() -> int:
    """Deletes the download again (the subtitles of shorts stay); returns how much that was."""
    if not HOME.is_dir():
        return 0
    size = sum(f.stat().st_size for f in HOME.rglob("*") if f.is_file())
    shutil.rmtree(HOME)
    log("Deleted the speech model and its program")
    return size


# ---------------------------------------------------------------- listening, in a process of its own
RATE = 16000


def hear(job_file: str):
    """`run.py hear <job.json>`: what is said in each piece, with the time of every word. Not for people."""
    import collections  # noqa: F401  (what the downloaded program imports: they have to be in the Windows release)
    import ctypes  # noqa: F401
    import enum  # noqa: F401
    import importlib.metadata  # noqa: F401
    import numbers  # noqa: F401
    import weakref  # noqa: F401
    job = json.loads(Path(job_file).read_text(encoding="utf-8"))
    sys.path.insert(0, job["engine"])
    import transcribe_cpp as T
    with T.Model(job["model"], backend="cpu" if job["cpu"] else "auto") as model:
        # Four threads: with one per core they wait for each other for seconds when anything else is running.
        with model.session(n_threads=4) as session:
            words = {"vocabulary": job["words"]} if job["words"] and model.supports("vocabulary") else {}
            for p in job["pieces"]:
                pcm = np.fromfile(p["sound"], dtype="<i2").astype(np.float32) / 32768
                got = session.run(pcm, **words) if len(pcm) >= RATE // 4 and np.abs(pcm).max() > 0.001 else None
                Path(p["said"]).write_text(json.dumps([[w.t0_ms / 1000, w.t1_ms / 1000, w.text] for w in got.words] if got else []),
                                           encoding="utf-8")


def _listen(pieces: list[dict], words: list[str], cpu: bool) -> list[list]:
    """The words of each piece ({"path", "track", "from", "to"}), and how loud it is: [(words, levels), ...]."""
    here = NOW / secrets.token_hex(4)
    here.mkdir(parents=True)
    try:
        for i, p in enumerate(pieces):
            run([find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin", "-ss", f"{p['from']:.3f}", "-to", f"{p['to']:.3f}", "-i", p["path"],
                 "-map", f"0:a:{p['track'] - 1}", "-ac", "1", "-ar", str(RATE), "-f", "s16le", here / f"{i}.pcm"])
        program = [sys.executable] if FROZEN else [sys.executable, str(APP / "run.py")]
        for on_cpu in ([True] if cpu else [False, True]):
            atomic_write_json(here / "job.json", {"engine": str(engine()), "model": str(HOME / MODEL), "cpu": on_cpu, "words": words,
                                                  "pieces": [{"sound": str(here / f"{i}.pcm"), "said": str(here / f"{i}.json")} for i in range(len(pieces))]})
            try:
                run([*program, "hear", here / "job.json"],
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | (getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) if cpu else 0))
                break
            except CommandFailed as e:
                if on_cpu:
                    why = next((x.strip() for x in reversed(e.stderr.splitlines()) if x.strip()), f"it stopped with code {e.code}")
                    raise SystemExit(f"The speech program failed: {why}") from e
                log("  the graphics card couldn't be used for it; again on the processor")
        return [(read_json(here / f"{i}.json", []), levels(np.fromfile(here / f"{i}.pcm", dtype="<i2"))) for i in range(len(pieces))]
    finally:
        shutil.rmtree(here, ignore_errors=True)


def vocabulary() -> list[str]:
    """Weapon names, for the model to expect: it writes "SOR-556", not "SOR five five six"."""
    try:
        names = {W.icon_name(p.stem)[0] for p in ICONS.glob("*.png")} | set(used_weapons())
    except (Exception, SystemExit):
        return []
    return sorted(n for n in names if re.search(r"\d", n) or len(n) > 3)[:200]


# ---------------------------------------------------------------- from words to lines
STEP = 0.02                 # seconds per level
PAUSE = 0.6                 # a line ends where nothing is said for longer
LINE_MAX = 42               # characters: two short rows on a vertical video
HOLD = 0.35                 # a line stays this long after its last word, unless the next one is there
SHORTEST = 0.8


def levels(pcm) -> np.ndarray:
    """How loud it is every STEP seconds, in dB."""
    n = int(RATE * STEP)
    x = np.asarray(pcm[:len(pcm) // n * n], dtype=np.float64).reshape(-1, n) / 32768
    return 20 * np.log10(np.sqrt((x ** 2).mean(axis=1)) + 1e-6) if len(x) else np.zeros(0)


def spoken(words: list, level: np.ndarray) -> list[tuple[float, float, str]]:
    """The words when they are really heard. The model begins one after a pause 0.1 to 0.5 s early, and lets the last one
    before a pause run on for as much as that lasts (19 s, once). So a word starts where the sound does, and ends where
    that stops. With music on the track there is always sound: then its start stays, and only its length is held in."""
    heard = level[level > -70]
    loud = max(-55.0, float(np.percentile(heard, 95)) - 28) if len(heard) else 0.0
    on = level > loud
    out = []
    for a, b, text in words:
        text = str(text).strip()
        if not text:
            continue
        i, end = int(a / STEP), max(int(a / STEP) + 1, math.ceil(b / STEP))
        first = next((k for k in range(i, min(end, len(on))) if on[k:k + 5].sum() >= 3), None)
        start = a if first is None or first == i else first * STEP
        most = start + 0.6 + 0.07 * len(text)
        stop = min(b, most)
        if first is not None:
            quiet = 0
            for k in range(first, min(math.ceil(stop / STEP), len(on))):
                quiet = 0 if on[k] else quiet + 1
                if quiet * STEP >= 0.3:
                    stop = (k - quiet + 1) * STEP
                    break
        out.append((start, max(stop, start + 0.1), text))
    return out


def lines_of(words: list[tuple[float, float, str]]) -> list[dict]:
    """The words as lines to read: a new one after a pause, else at the end of a sentence, and a long one divided into
    about equal parts, where it has a comma if that's near."""
    phrases: list[list] = []
    for w in words:
        last = phrases[-1] if phrases else None
        length = sum(len(x[2]) + 1 for x in last) - 1 if last else 0
        if not last or w[0] - last[-1][1] > PAUSE or last[-1][2][-1] in ".?!…" and (length >= 14 or w[0] - last[-1][1] > 0.25):
            phrases.append([w])
        else:
            last.append(w)
    parts = [p for phrase in phrases for p in _divided(phrase)]
    out = []
    for i, p in enumerate(parts):
        end = max(p[-1][1] + HOLD, p[0][0] + SHORTEST)
        if i + 1 < len(parts):
            end = min(end, parts[i + 1][0][0])
        out.append({"start": round(p[0][0], 2), "end": round(max(end, p[0][0] + 0.1), 2), "text": " ".join(w[2] for w in p)})
    return out


def _divided(phrase: list) -> list[list]:
    total = sum(len(w[2]) + 1 for w in phrase) - 1
    n = math.ceil(total / LINE_MAX)
    if n < 2:
        return [phrase]
    want, best = total / n, [(0.0, 0)] + [(math.inf, 0)] * len(phrase)       # to word i: (how bad, where the last part begins)
    for i in range(1, len(phrase) + 1):
        for j in range(i - 1, -1, -1):
            length = sum(len(w[2]) + 1 for w in phrase[j:i]) - 1
            if length > LINE_MAX and i - j > 1:
                break
            bad = best[j][0] + (length - want) ** 2 - (60 if i == len(phrase) or phrase[i - 1][2][-1] in ",;:.?!" else 0)
            if bad < best[i][0]:
                best[i] = (bad, j)
    out, i = [], len(phrase)
    while i:
        j = best[i][1]
        out.insert(0, phrase[j:i])
        i = j
    return out


def shown(lines: list[dict], a: float, b: float) -> list[dict]:
    """The lines that a piece of the recording from a to b shows. One of the same voice that starts takes the place of the one
    before; what would only flash up is left out. (web/style.js subtitleAt is the same.)"""
    out = []
    for v in L.VOICES:
        mine = sorted((x for x in lines if x["voice"] == v), key=lambda x: x["start"])
        for x, then in zip(mine, [*mine[1:], None]):
            s, e = max(x["start"], a), min(x["end"], b, then["start"] if then else math.inf)
            if e - s >= FLASH:
                out.append({"voice": v, "start": s, "end": e, "text": x["text"]})
    return sorted(out, key=lambda x: (x["start"], x["voice"]))


FLASH = 0.15


# ---------------------------------------------------------------- a short's lines
def load(name: str) -> dict:
    """A short's subtitles.json (see the module's notes)."""
    f = R.subtitles_file(name)
    try:
        got = read_json(f, {}) or {}
        clips = got.get("clips") or {}
        for c in clips.values():
            for x in c.setdefault("lines", []):
                x["start"], x["end"], x["text"], x["voice"] = float(x["start"]), float(x["end"]), str(x["text"]), str(x["voice"])
        return {**got, "clips": clips}
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise SystemExit(f"{f} can't be read: {R.why_unreadable(e)}") from None


def _save(name: str, data: dict):
    if not (R.short_dir(name) / "recipe.yaml").is_file():       # deleted meanwhile
        raise SystemExit(f"No short {name!r}")
    for c in data["clips"].values():
        c["lines"].sort(key=lambda x: (x["start"], x["voice"]))
    atomic_write_json(R.subtitles_file(name), data)


def _layout(path) -> str:
    return "|".join(t["label"] for t in A.tracks(str(path)))


def _remembered() -> dict:
    try:
        return read_json(TRACKS_JSON, {}) or {}
    except ValueError:
        return {}


def track_of(entry: dict, path, voice: str, called: str) -> int | None:
    """The number of the track that a voice is on in a recording: the one picked for it, the one its lines are from, the one
    picked for another recording with the same track names, or the one of that name. None: it has none."""
    called = str(called or "").strip()
    if not called:
        return None
    have = A.tracks(str(path))
    for got in ((entry.get("tracks") or {}).get(voice), (entry.get("made") or {}).get(voice)):
        if got and got.get("called") == called:
            return got.get("track") or None
    n = (_remembered().get(_layout(path)) or {}).get(called.lower())
    if n is not None:
        return n if any(t["n"] == n for t in have) else None
    return next((t["n"] for t in have if t["label"].lower() == called.lower()), None)


def _merged(ranges: list) -> list[list[float]]:
    out: list[list[float]] = []
    for a, b in sorted(ranges):
        if out and a <= out[-1][1] + 0.05:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _todo(name: str, only=None, redo: bool = False, voices=L.VOICES) -> tuple[list[dict], list[str]]:
    """What to listen to for a short's cuts: [{"clip", "voice", "called", "path", "track", "from", "to"}], and the names of
    clips that have none of the voices' tracks. As much as a cut can be trimmed to: longer than it is now."""
    short = R.load_short(name)
    look, data = L.subtitles(R.short_style(name, short["recipe"])), load(name)
    moments, clips = with_streaks(load_moments()), load_clips()
    want: dict[tuple, list] = {}
    without = []
    for c in R.cards(short["cutlist"]):
        m = moments.get(c["moment_id"])
        if not m or only is not None and m["id"] not in only:
            continue
        path = clips.get(m["clip"], {}).get("path") or ""
        if not Path(path).is_file():
            continue
        entry = data["clips"].get(m["clip"]) or {}
        a, b = round(min(float(m["preview_start"]), float(c["in"])), 2), round(max(float(m["preview_end"]), float(c["out"])), 2)
        found = False
        for v in voices:
            called = str(look[v]["track"] or "").strip()
            n = track_of(entry, path, v, called)
            if not n:
                continue
            found = True
            made = (entry.get("made") or {}).get(v) or {}
            if not redo and made.get("track") == n and any(x <= a + 0.05 and y >= b - 0.05 for x, y in made.get("ranges") or []):
                continue
            want.setdefault((m["clip"], v, called, path, n), []).append((a, b))
        if not found and voices == L.VOICES:
            without.append(Path(path).name)
    return [{"clip": cid, "voice": v, "called": called, "path": path, "track": n, "from": a, "to": b}
            for (cid, v, called, path, n), ranges in want.items() for a, b in _merged(ranges)], sorted(set(without))


def make(name: str, only=None, redo: bool = False, voices=L.VOICES, cpu: bool = False) -> dict:
    """Makes the subtitles of a short's cuts that have none yet, or (redo) again, in place of what is there. only: just the
    cuts of these moments. Returns {"lines": how many are new, "cuts": pieces listened to, "without": clips without the
    voices' tracks}."""
    todo, without = _todo(name, only, redo, voices)
    if not todo:
        return {"lines": 0, "pieces": 0, "without": without}
    if not installed():
        raise SystemExit("Subtitles aren't enabled yet: the speech model has to be downloaded first (on a short's review page)")
    log(f"Making subtitles of {name}: {sum(p['to'] - p['from'] for p in todo):.0f} s of sound" + (", on the processor" if cpu else ""))
    heard, new = _listen(todo, vocabulary(), cpu), 0
    with _lock:
        data = load(name)
        for p, (words, level) in zip(todo, heard):
            entry = data["clips"].setdefault(p["clip"], {"lines": []})
            made = entry.setdefault("made", {}).get(p["voice"]) or {}
            mine = lambda x: x["voice"] == p["voice"]  # noqa: E731, B023
            if made.get("track") != p["track"]:       # another track than before: nothing of that stays
                if made:
                    entry["lines"] = [x for x in entry["lines"] if not mine(x)]
                made = {}
            had = [] if redo else made.get("ranges") or []
            if redo:
                entry["lines"] = [x for x in entry["lines"] if not (mine(x) and p["from"] <= (x["start"] + x["end"]) / 2 < p["to"])]
            for x in lines_of(spoken(words, level)):
                x = {**x, "start": round(x["start"] + p["from"], 2), "end": round(min(x["end"] + p["from"], p["to"]), 2)}
                if x["end"] - x["start"] >= FLASH and not any(a <= (x["start"] + x["end"]) / 2 < b for a, b in had):
                    entry["lines"].append({"id": secrets.token_hex(4), "voice": p["voice"], **x})
                    new += 1
            entry["made"][p["voice"]] = {"called": p["called"], "track": p["track"],
                                         "ranges": _merged([*(made.get("ranges") or []), [p["from"], p["to"]]])}
        _save(name, data)
    log(f"  {new} line{'' if new == 1 else 's'}")
    return {"lines": new, "pieces": len(todo), "without": without}


def fill(name: str, cpu: bool = False):
    """Before a build: the subtitles that its style asks for and that aren't there yet. A build goes on without them when they
    can't be made. A short of an automation counts as untouched afterwards when it did before (auto.untouched)."""
    from . import auto                   # (loaded already in the home page's program)
    if not L.subtitles(R.short_style(name, R.load_short(name)["recipe"]))["enabled"]:
        return
    try:
        if not _todo(name)[0]:
            return
        if not installed():
            log("  warning: the style has subtitles, but they aren't enabled on this PC (on a short's review page); built without new ones")
            return
        was = auto.untouched(name)
        make(name, cpu=cpu)
        if was:
            auto.as_made(name)
    except SystemExit as e:
        log(f"  warning: no subtitles were made: {e.code}")


# ---------------------------------------------------------------- the review page
TEXT_MAX = 200


def view(name: str) -> dict:
    """What the review page's subtitle panel shows, of the clips in the cut list: their lines, and of each voice its track (None:
    it has none) and what has been listened to."""
    short = R.load_short(name)
    look, data = L.subtitles(R.short_style(name, short["recipe"])), load(name)
    moments, clips = with_streaks(load_moments()), load_clips()
    out = {}
    for cid in {moments[c["moment_id"]]["clip"] for c in short["cutlist"] if c["moment_id"] in moments}:
        entry, path = data["clips"].get(cid) or {}, clips.get(cid, {}).get("path") or ""
        there = Path(path).is_file()
        out[cid] = {"lines": [x for x in entry.get("lines", []) if x["voice"] in L.VOICES],
                    "voices": {v: {"track": track_of(entry, path, v, look[v]["track"]) if there else None,
                                   "made": ((entry.get("made") or {}).get(v) or {}).get("ranges") or []} for v in L.VOICES}}
    return {"able": bool(PARTS), "installed": installed(), "size": sum(p["size"] for p in PARTS), "clips": out}


class Wrong(ValueError):
    """A line that can't be kept; the message says why."""


def _line(d) -> dict:
    try:
        x = {"id": str(d["id"]), "voice": str(d["voice"]), "start": round(float(d["start"]), 2), "end": round(float(d["end"]), 2),
             "text": " ".join(str(d["text"]).split())[:TEXT_MAX]}
    except (KeyError, TypeError, ValueError, OverflowError):
        raise Wrong("That line isn't complete") from None
    if not re.fullmatch(r"[0-9a-z]{4,16}", x["id"]) or x["voice"] not in L.VOICES:
        raise Wrong("That line isn't complete")
    if not x["text"]:
        raise Wrong("A line needs a text")
    if not (0 <= x["start"] < x["end"] < 1e6):          # (also: no NaN)
        raise Wrong("A line has to end after it starts")
    return x


def edit(name: str, data: dict) -> dict:
    """A change by hand to the lines of a clip. "put": lines as they are to be (new, or in place of those with their id),
    "remove": ids of lines. Each says all of its line, so sending one twice does no harm. "hand": false when an undo puts
    back what the tool made."""
    cid = data.get("clip")
    if not isinstance(cid, str) or cid not in load_clips():
        raise Wrong("Unknown recording")
    put, gone = data.get("put") or [], data.get("remove") or []
    if not isinstance(put, list) or not isinstance(gone, list):
        raise Wrong("Send lists of lines")
    put = [{**_line(d), **({} if d.get("hand") is False else {"hand": True})} for d in put]
    with _lock:
        got = load(name)
        entry = got["clips"].setdefault(cid, {"lines": []})
        out = {*(x["id"] for x in put), *(str(g) for g in gone)}
        entry["lines"] = [x for x in entry["lines"] if x["id"] not in out] + put
        _save(name, got)
    return {"ok": True}


def pick_track(name: str, data: dict) -> dict:
    """Says which track a voice is on in a recording (0: on none), because its tracks have the wrong names, or none. That
    goes for every recording with the same track names, so also for this short's others, but not where you picked one or
    corrected a line already. What they said before is dropped; `make` then listens to the other track."""
    cid, voice, n = data.get("clip"), data.get("voice"), data.get("track")
    path = (load_clips().get(cid) or {}).get("path") if isinstance(cid, str) else None
    if voice not in L.VOICES or not path or not isinstance(n, int) or n and n not in {t["n"] for t in A.tracks(path)}:
        raise Wrong("Unknown track")
    short = R.load_short(name)
    called = str(L.subtitles(R.short_style(name, short["recipe"]))[voice]["track"] or "").strip()
    if not called:
        raise Wrong("Give this voice a track name in the Style tab first")
    layout, clips = _layout(path), load_clips()
    with _lock:
        got = load(name)
        for c, entry in [(cid, got["clips"].setdefault(cid, {"lines": []})), *((c, e) for c, e in got["clips"].items() if c != cid)]:
            theirs = [x for x in entry["lines"] if x["voice"] == voice]
            if c != cid and (voice in (entry.get("tracks") or {}) or any(x.get("hand") for x in theirs)
                             or _layout(clips.get(c, {}).get("path") or "") != layout):
                continue
            if c == cid:
                entry.setdefault("tracks", {})[voice] = {"called": called, "track": n}
            if ((entry.get("made") or {}).get(voice) or {}).get("track") != n:
                entry["lines"] = [x for x in entry["lines"] if x["voice"] != voice]
                (entry.get("made") or {}).pop(voice, None)
        _save(name, got)
        known = _remembered()
        known.setdefault(layout, {})[called.lower()] = n
        atomic_write_json(TRACKS_JSON, known)
    return {"ok": True}
