"""Stage 1: find clips from the configured sources and build clips.json.

A clip's id is the fingerprint of its file when it was first seen. A recording found again after it
grew (it was still being written) stays the same clip: it keeps its id, so also its kills, corrections
and place in cut lists, gets "fingerprint" (the file as it is now), and is analyzed again.
"""
from __future__ import annotations

import ctypes
import fnmatch
import glob
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .util import CLIPS_JSON, MEND, ROOT, atomic_write_json, find_tool, locked, log, read_json, run

FINGERPRINT_BYTES = 4 * 1024 * 1024
HEADER_BYTES = 64 * 1024     # a finished recording's header is filled in; what follows stays as it was
SETTLED = 60                 # seconds without a change before a file counts as finished
GLOB_CHARS = set("*?[")


def _expand(entry: str) -> str:
    return os.path.expandvars(os.path.expanduser(str(entry)))


def in_source(src: str, exclude: list[str], extensions: list[str]) -> list[Path] | None:
    """The clips of one source (a folder, file or glob); None when it doesn't exist."""
    exts = {"." + e.lower().lstrip(".") for e in extensions}
    raw = _expand(src)
    p = Path(raw)
    if not p.is_absolute():
        p = ROOT / p
    if GLOB_CHARS & set(raw) and not ("[" in raw and os.path.exists(p)):   # a real "Clips [BF6]" is no pattern
        found = [Path(f) for f in glob.glob(str(p), recursive=True) if Path(f).is_file()]
    elif p.is_dir():
        found = [c for c in p.iterdir() if c.is_file() and c.suffix.lower() in exts]
    elif p.is_file():
        found = [p]
    else:
        return None
    return [f for f in found if not _excluded(f, exclude)]


def discover(sources: list[str], exclude: list[str], extensions: list[str], quiet: bool = False) -> list[tuple[Path, str]]:
    """Return (path, source) pairs in source order. Warn on empty or missing sources, unless `quiet`."""
    warn = (lambda text: None) if quiet else log
    out: list[tuple[Path, str]] = []
    for src in sources:
        found = in_source(src, exclude, extensions)
        if found is None:
            warn(f"  warning: source {src!r} does not exist")
            continue
        if not found:
            warn(f"  warning: source {src!r} matched no clips")
        out += [(f.resolve(), src) for f in sorted(found)]
    return out


def _excluded(path: Path, patterns: list[str]) -> bool:
    full = path.resolve().as_posix().lower()
    try:
        rel = path.resolve().relative_to(ROOT).as_posix().lower()
    except ValueError:
        rel = None
    for pat in patterns or []:
        pat = _expand(pat).replace("\\", "/").lower()
        # A path as it is counts too: a real "Clips [BF6]" is no pattern (nor is it for clip_sources).
        if pat in (full, rel, path.name.lower()) or fnmatch.fnmatch(full, pat) or (rel and fnmatch.fnmatch(rel, pat)) \
                or fnmatch.fnmatch(path.name.lower(), pat):
            return True
    return False


def fingerprint(path: Path) -> str:
    size = path.stat().st_size
    h = hashlib.sha1(str(size).encode())
    if not size:       # empty files are not copies of each other
        h.update(str(path).encode("utf-8", "surrogatepass"))
    with open(path, "rb") as f:
        h.update(f.read(FINGERPRINT_BYTES))
    return h.hexdigest()[:12]


def sample(path: Path, size: int) -> str:
    """Hash of what the first 4 MB of a file of `size` bytes hold after its header, which a recording
    keeps while it grows and once it's finished; '' when it has no more than a header."""
    with open(path, "rb") as f:
        f.seek(HEADER_BYTES)
        got = f.read(max(0, min(size, FINGERPRINT_BYTES) - HEADER_BYTES))
    return hashlib.sha1(got).hexdigest()[:12] if got else ""


def grown(path: Path, size: int, entry: dict, info: dict) -> bool:
    """Is the file at a clip's path (its size and probe_info) the recording it was, now longer? If not,
    another took its place."""
    if size < (entry.get("size") or 0) or entry.get("unreadable"):
        return False
    if entry.get("sample"):
        return sample(path, entry["size"]) == entry["sample"]
    # Seen before samples were kept: a name with the time to the second belongs to one recording.
    return info["recorded_at_source"] == "filename" and info["duration"] > (entry.get("duration") or 0)


def being_written(path: Path, mtime: float) -> bool:
    """Changed in the last minute, or open for writing in another program (Windows only: there the
    time of a file isn't kept up to date while it's written)."""
    # Either way: a file's time can be a little ahead of this clock (Windows, another PC's drive).
    return abs(time.time() - mtime) < SETTLED or _open_for_writing(path)


def _open_for_writing(path: Path) -> bool:
    if sys.platform != "win32":
        return False
    GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING, SHARING_VIOLATION = 0x80000000, 1, 3, 32
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32,
                                ctypes.c_uint32, ctypes.c_void_p]
    k32.CreateFileW.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    # Refused while anyone has the file open for writing, as this doesn't share that.
    h = k32.CreateFileW(str(path), GENERIC_READ, FILE_SHARE_READ, None, OPEN_EXISTING, 0, None)
    if h == ctypes.c_void_p(-1).value:
        return ctypes.get_last_error() == SHARING_VIOLATION
    k32.CloseHandle(h)
    return False


# Matches e.g. "Battlefield 6 2026.01.07 - 20.30.11.07.DVR" or "2026-01-07_20-30-11"
_NAME_TS = re.compile(r"(20\d\d)[.\-_](\d\d)[.\-_](\d\d)[ _\-T.]+(?:-\s*)?(\d\d)[.\-_:](\d\d)[.\-_:](\d\d)")


def recorded_at(path: Path, probe: dict) -> tuple[str, str]:
    m = _NAME_TS.search(path.stem)
    if m:
        try:
            return datetime(*map(int, m.groups())).isoformat(), "filename"
        except ValueError:
            pass
    ct = (probe.get("format", {}).get("tags", {}) or {}).get("creation_time")
    if ct:
        try:
            dt = datetime.fromisoformat(ct.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt.year > 1980:
                return dt.astimezone().replace(tzinfo=None, microsecond=0).isoformat(), "creation_time"
        except ValueError:
            pass
    return datetime.fromtimestamp(path.stat().st_mtime).replace(microsecond=0).isoformat(), "mtime"


NAME_WITHIN = 3.0       # seconds between the time in a recording's name and the file's own, at most


def recorded_span(entry: dict) -> tuple[float, float] | None:
    """When a clip's recording began and ended (seconds since 1970, to about a second). The time in its name is when
    it began, or, for a replay, when it was saved: the file's own time, written at the end, says which. None when that
    can't be told: a name without a time, or a file that was changed since."""
    length = float(entry.get("duration") or 0)
    if entry.get("recorded_at_source") != "filename" or not entry.get("mtime") or not length:
        return None
    try:
        named = datetime.fromisoformat(entry["recorded_at"]).timestamp()
    except (KeyError, TypeError, ValueError, OSError):
        return None
    saved, began = abs(entry["mtime"] - named), abs(entry["mtime"] - named - length)
    if min(saved, began) > NAME_WITHIN:
        return None
    return (named - length, named) if saved <= began else (named, named + length)


def ffprobe(path: Path) -> dict:
    """ffprobe's streams and format, and what it complained about ("error")."""
    p = run([find_tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
            check=False)
    try:
        got = json.loads(p.stdout.decode("utf-8", "replace") or "{}")
    except json.JSONDecodeError:
        got = {}
    return {**got, "error": p.stderr.decode("utf-8", "replace")}


def why_unreadable(path: Path, probe: dict) -> str:
    """Why a clip will never be readable as it is; '' when it is, or when that can't be told from
    the file (a drive that went away, a file another program locks): those are tried again."""
    if not path.stat().st_size:
        return "empty file"
    streams = probe.get("streams") or []
    if any(s.get("codec_type") == "video" and s.get("codec_name") for s in streams):
        return ""
    if streams:
        return "no picture in it that ffmpeg can read"
    err = probe.get("error", "")
    if "moov atom not found" in err:     # an mp4's index, written when a recording ends
        return "cut off: the recording didn't finish"
    if any(s in err for s in ("Invalid data found", "End of file")):
        return "damaged, or not a video"
    return ""


def probe_info(path: Path) -> dict:
    """What clips.json says of a clip's file. "unreadable" (why) only when it can't be read."""
    pr = ffprobe(path)
    why = why_unreadable(path, pr)
    v = next((s for s in pr.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in pr.get("streams", []) if s.get("codec_type") == "audio"), None)
    num, _, den = (v.get("avg_frame_rate") or v.get("r_frame_rate") or "0/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0.0
    rec, rec_src = recorded_at(path, pr)
    return {
        "duration": round(float(pr.get("format", {}).get("duration", 0) or 0), 3),
        "width": int(v.get("width", 0) or 0),
        "height": int(v.get("height", 0) or 0),
        "fps": round(fps, 3),
        "codec": v.get("codec_name"),
        "has_audio": a is not None,
        "recorded_at": rec,
        "recorded_at_source": rec_src,
        **({"unreadable": why} if why else {}),
    }


def load_clips() -> dict:
    try:
        return read_json(CLIPS_JSON, {}) or {}
    except ValueError as e:
        raise SystemExit(f"clips.json can't be read: {e}. {MEND}") from None


def matching(clips: dict, what: str) -> list[str]:
    """The clips `what` (as typed on the command line) means: the one with that id, file name or path, and
    only when none has it, every clip whose id starts with it or whose name has it as a part."""
    low = what.lower()
    return [c for c, e in clips.items() if what in (c, e["path"]) or low == e["name"].lower()] \
        or [c for c, e in clips.items() if c.startswith(what) or low in e["name"].lower()]


def save_clips(clips: dict):
    atomic_write_json(CLIPS_JSON, dict(sorted(clips.items(), key=lambda kv: kv[1].get("recorded_at", ""))))


@locked
def run_inventory(cfg: dict, sources: list[str] | None = None) -> dict:
    """Stage 1. Returns {"clips": dict, "active": [ids found this run], "new": [ids],
    "unreadable": [ids], "writing": [names]}. Clips that can't be read are only in "unreadable":
    they're left alone until their file's size or time changes. Files still being written, or in use by
    another program, are only in "writing": they're left for the next run, and what an earlier one found
    in them stays."""
    srcs = sources or cfg["clip_sources"]
    log(f"Stage 1: inventory ({len(srcs)} source{'s' if len(srcs) != 1 else ''})")
    clips = load_clips()
    by_path: dict[str, str] = {}
    for k, v in clips.items():
        if v.get("path") not in by_path or not v.get("missing"):
            by_path[v.get("path")] = k
    by_print = {v.get("fingerprint") or k: k for k, v in clips.items()}
    found = discover(srcs, cfg.get("exclude", []), cfg.get("extensions", []))
    active, new, unreadable, writing, longer, dupes = [], [], [], [], [], 0
    seen: set[str] = set()

    def look(path: Path, src: str):
        nonlocal dupes
        st = path.stat()
        known, info = by_path.get(str(path)), None
        # Re-hash unless the cached entry for this path has the same size and mtime.
        if known and clips[known].get("size") == st.st_size and clips[known].get("mtime") == int(st.st_mtime):
            cid = known
        elif being_written(path, st.st_mtime):
            writing.append(path.name)
            if known:
                seen.add(known)
            return
        else:
            now = fingerprint(path)
            cid = by_print.get(now, now)
            if cid == now and clips.get(cid, {}).get("fingerprint", cid) != cid:
                dupes += 1             # a copy of a clip from before it grew
                return
            if cid not in clips and known and known not in seen:
                info = probe_info(path)
                if grown(path, st.st_size, clips[known], info):
                    if not info["codec"]:
                        log(f"  {path.name} has grown but can't be read now: left for the next run")
                        seen.add(known)
                        return
                    cid = known
                    clips[cid].update({**info, "fingerprint": now, "sample": sample(path, st.st_size), "stages": {}})
                    longer.append(path.name)
        if cid in seen:
            dupes += 1
            return
        seen.add(cid)
        if known and known not in seen and clips[known].get("unreadable"):
            del clips[known]       # what the file was before the recording was finished, say
        entry = clips.get(cid)
        if entry is None:
            entry = {"name": path.name, "size": st.st_size, "mtime": int(st.st_mtime)}
            entry.update(info or probe_info(path))
            entry.update(sample=sample(path, st.st_size), stages={})
            if not entry.get("unreadable"):
                new.append(cid)
        elif not entry.get("codec") and not (entry.get("stages") or {}).get("detect") \
                and (not entry.get("unreadable")
                     or (entry.get("size"), entry.get("mtime")) != (st.st_size, int(st.st_mtime))):
            # Changed since it couldn't be read, or the reason isn't known (earlier versions didn't keep it).
            entry.pop("unreadable", None)
            entry.update(probe_info(path), sample=sample(path, st.st_size))
        entry.update({"path": str(path), "name": path.name, "source": src, "missing": False,
                      "size": st.st_size, "mtime": int(st.st_mtime)})
        clips[cid] = entry
        (unreadable if entry.get("unreadable") else active).append(cid)

    for path, src in found:
        try:
            look(path, src)
        except OSError as e:           # not what the other clips have to wait for
            if not path.exists():      # deleted or moved since the folder was listed
                log(f"  {path.name} is gone meanwhile")
                continue
            log(f"  {path.name} can't be opened now ({e.strerror or e}): left for the next run")
            writing.append(path.name)
            if str(path) in by_path:
                seen.add(by_path[str(path)])
    if sources is None:
        # Only a full-config run can say a clip has gone missing.
        for cid, e in list(clips.items()):
            if cid not in seen:
                e["missing"] = True
                if e.get("unreadable"):      # nothing was found in it: nothing to keep
                    del clips[cid]
    save_clips(clips)
    log(f"  {len(active)} clips found ({len(new)} new, {dupes} duplicate paths ignored, "
        f"{sum(1 for e in clips.values() if e.get('missing'))} missing)")
    if longer:
        log(f"  longer than when they were analyzed, so analyzed again: {', '.join(longer)}")
    if writing:
        log(f"  still being written (or changed less than a minute ago), left for the next run: {', '.join(writing)}")
    if unreadable:
        log(f"  {len(unreadable)} clip{'s' if len(unreadable) != 1 else ''} can't be read, left alone until the file changes:")
        for cid in unreadable:
            log(f"    {clips[cid]['name']}: {clips[cid]['unreadable']}")
    return {"clips": clips, "active": active, "new": new, "unreadable": unreadable, "writing": writing}
