"""Stage 1: find clips from the configured sources and build clips.json."""
from __future__ import annotations

import fnmatch
import glob
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from .util import CLIPS_JSON, ROOT, atomic_write_json, find_tool, locked, log, read_json, run

FINGERPRINT_BYTES = 4 * 1024 * 1024
GLOB_CHARS = set("*?[")


def _expand(entry: str) -> str:
    return os.path.expandvars(os.path.expanduser(str(entry)))


def discover(sources: list[str], exclude: list[str], extensions: list[str]) -> list[tuple[Path, str]]:
    """Return (path, source) pairs in source order. Warn on empty or missing sources."""
    exts = {"." + e.lower().lstrip(".") for e in extensions}
    out: list[tuple[Path, str]] = []
    for src in sources:
        raw = _expand(src)
        found: list[Path] = []
        if GLOB_CHARS & set(raw):
            pattern = raw if Path(raw).is_absolute() else str(ROOT / raw)
            found = [Path(p) for p in glob.glob(pattern, recursive=True) if Path(p).is_file()]
        else:
            p = Path(raw)
            if not p.is_absolute():
                p = ROOT / p
            if p.is_dir():
                found = [c for c in p.iterdir() if c.is_file() and c.suffix.lower() in exts]
            elif p.is_file():
                found = [p]
            else:
                log(f"  warning: source {src!r} does not exist")
                continue
        found = [f for f in found if not _excluded(f, exclude)]
        if not found:
            log(f"  warning: source {src!r} matched no clips")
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
        if fnmatch.fnmatch(full, pat) or (rel and fnmatch.fnmatch(rel, pat)) or fnmatch.fnmatch(path.name.lower(), pat):
            return True
    return False


def fingerprint(path: Path) -> str:
    size = path.stat().st_size
    h = hashlib.sha1(str(size).encode())
    with open(path, "rb") as f:
        h.update(f.read(FINGERPRINT_BYTES))
    return h.hexdigest()[:12]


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


def ffprobe(path: Path) -> dict:
    p = run([find_tool("ffprobe"), "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", path],
            check=False)
    try:
        return json.loads(p.stdout.decode("utf-8", "replace") or "{}")
    except json.JSONDecodeError:
        return {}


def probe_info(path: Path) -> dict:
    pr = ffprobe(path)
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
    }


def load_clips() -> dict:
    return read_json(CLIPS_JSON, {}) or {}


def save_clips(clips: dict):
    atomic_write_json(CLIPS_JSON, dict(sorted(clips.items(), key=lambda kv: kv[1].get("recorded_at", ""))))


@locked
def run_inventory(cfg: dict, sources: list[str] | None = None) -> dict:
    """Stage 1. Returns {"clips": dict, "active": [ids found this run], "new": [ids]}."""
    srcs = sources or cfg["clip_sources"]
    log(f"Stage 1: inventory ({len(srcs)} source{'s' if len(srcs) != 1 else ''})")
    clips = load_clips()
    by_path = {v.get("path"): k for k, v in clips.items()}
    found = discover(srcs, cfg.get("exclude", []), cfg.get("extensions", []))
    active, new, dupes = [], [], 0
    seen: set[str] = set()
    for path, src in found:
        st = path.stat()
        known = by_path.get(str(path))
        # Re-hash unless the cached entry for this path has the same size and mtime.
        if known and clips[known].get("size") == st.st_size and clips[known].get("mtime") == int(st.st_mtime):
            cid = known
        else:
            cid = fingerprint(path)
        if cid in seen:
            dupes += 1
            continue
        seen.add(cid)
        entry = clips.get(cid)
        if entry is None:
            entry = {"name": path.name, "size": st.st_size, "mtime": int(st.st_mtime)}
            entry.update(probe_info(path))
            entry["stages"] = {}
            new.append(cid)
        entry.update({"path": str(path), "name": path.name, "source": src, "missing": False,
                      "size": st.st_size, "mtime": int(st.st_mtime)})
        clips[cid] = entry
        active.append(cid)
    if sources is None:
        # Only a full-config run can say a clip has gone missing.
        for cid, e in clips.items():
            if cid not in seen:
                e["missing"] = True
    save_clips(clips)
    log(f"  {len(active)} clips found ({len(new)} new, {dupes} duplicate paths ignored, "
        f"{sum(1 for e in clips.values() if e.get('missing'))} missing)")
    return {"clips": clips, "active": active, "new": new}
