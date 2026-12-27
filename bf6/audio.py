"""Audio tracks of a recording and which of them go into a short.

A recording can hold several audio tracks, each a full stereo mix of one source. OBS, for
example, writes up to six and labels them ("Full Mix", "Battlefield", "Discord", "Mic").
Which tracks to use is a list of labels or numbers (1 = first track):

  config.yaml   audio_tracks: [Battlefield, Mic]     the default for every cut
  cutlist.csv   audio column "Battlefield+Mic"        one cut (set on the review page)

Labels are matched case-insensitively, so they keep working when a recorder numbers its
tracks differently from one recording to the next. A label a recording doesn't have is
ignored; if nothing matches, the first track is used.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache

from .util import find_tool, run

SEP = "+"
GENERIC_LABELS = {"", "soundhandler", "system sounds", "audio", "stereo"}   # recorder defaults, not real labels


def tracks(path: str) -> list[dict]:
    """[{"n": 1-based track number, "label": str or ""}] for the recording's audio tracks."""
    try:
        st = os.stat(path)
    except OSError:
        return []
    return _tracks(str(path), st.st_size, int(st.st_mtime))


@lru_cache(maxsize=512)
def _tracks(path: str, size: int, mtime: int) -> list[dict]:
    p = run([find_tool("ffprobe"), "-v", "error", "-select_streams", "a", "-show_entries",
             "stream=index:stream_tags=name,title,handler_name", "-of", "json", path], check=False)
    try:
        streams = json.loads(p.stdout or b"{}").get("streams", [])
    except ValueError:
        streams = []
    out = []
    for i, s in enumerate(streams, 1):
        tags = {k.lower(): v for k, v in (s.get("tags") or {}).items()}
        label = (tags.get("name") or tags.get("title") or tags.get("handler_name") or "").strip()
        out.append({"n": i, "label": "" if label.lower() in GENERIC_LABELS else label})
    return out


def names(paths) -> list[str]:
    """What the audio tracks of these recordings are called, each name once."""
    out: dict[str, str] = {}
    for p in paths:
        for t in tracks(p):
            if t["label"]:
                out.setdefault(t["label"].lower(), t["label"])
    return list(out.values())


def parse(sel) -> list:
    """A selection from config or the cut list: a list, a number, or "a+b" text. Numbers
    become ints, labels stay text; empty means 'not set'."""
    if sel is None:
        return []
    if isinstance(sel, (int, float)):
        return [int(sel)]
    if isinstance(sel, str):
        sel = [p for p in sel.split(SEP)]
    out = []
    for p in sel:
        p = str(p).strip()
        if p:
            out.append(int(p) if p.isdigit() else p)
    return out


def text(sel) -> str:
    """The cut-list form of a selection: "Battlefield+Mic", "" when not set."""
    return SEP.join(str(p) for p in parse(sel))


def resolve(path: str, sel) -> tuple[list[int], list[str]]:
    """Track numbers (1-based) of `path` that `sel` picks, and notes on what didn't match.
    Falls back to the first track when nothing matches; [] if there is no audio."""
    avail = tracks(path)
    if not avail:
        return [], []
    if len(avail) == 1:
        return [1], []              # nothing to choose from
    want, notes, picked = parse(sel), [], []
    for w in want:
        if isinstance(w, int):
            hit = next((t["n"] for t in avail if t["n"] == w), None)
        else:
            hit = next((t["n"] for t in avail if t["label"].lower() == w.lower()), None)
        if hit is None:
            notes.append(f"no audio track {w!r}")
        elif hit not in picked:
            picked.append(hit)
    if not picked:
        if want:
            notes.append("using the first track")
        picked = [1]
    return picked, notes


def describe(path: str) -> str:
    """'1 Full Mix, 2 Battlefield, ...' for messages."""
    return ", ".join(f"{t['n']}{' ' + t['label'] if t['label'] else ''}" for t in tracks(path)) or "none"


def mix_filter(picked: list[int], input_no: int = 0, out: str = "a") -> str:
    """filter_complex text mixing the picked tracks (1-based) of input `input_no` into [out],
    at their own levels (the short's loudness is set later)."""
    ins = "".join(f"[{input_no}:a:{n - 1}]" for n in picked)
    if len(picked) == 1:
        return f"{ins}anull[{out}]"
    return f"{ins}amix=inputs={len(picked)}:duration=longest:normalize=0[{out}]"
