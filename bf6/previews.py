"""Stage 6: a thumbnail and a low-res preview clip per moment, and per whole streak taken
into a cut list as one cut (moments.with_streaks).

Previews cover preview_margin seconds beyond the default moment on each side (capped at
the clip's edges) so trims in the review page can extend past the default padding.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

from . import audio as A
from .detect import snapshot
from .inventory import load_clips
from .moments import load as load_moments
from .moments import with_streaks
from .util import ROOT, SHORTS, Progress, as_here, atomic_write_text, delete_file, find_tool, log, making, read_csv, run, wait_while_paused

PREVIEW_HEIGHT = 360


def make_preview(src: str, a: float, b: float, out, hwaccel: str = "auto", tracks: list[int] | None = None):
    """`tracks`: audio tracks (1-based) to mix, for a recording with several; default: the first."""
    out.parent.mkdir(parents=True, exist_ok=True)
    base = [find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin"]
    amap = ["-filter_complex", A.mix_filter(tracks), "-map", "0:v:0", "-map", "[a]"] if tracks and tracks != [1] else []
    tail = ["-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", src, *amap,
            "-vf", f"scale=-2:{PREVIEW_HEIGHT}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "30",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-ac", "2", "-movflags", "+faststart"]
    modes = ["cuda", None] if hwaccel in ("auto", "cuda") else [None]
    last = None
    for mode in modes:
        try:
            with making(out) as tmp:
                run([*base, *(["-hwaccel", mode] if mode else []), *tail, tmp])
            return
        except RuntimeError as e:
            last = e
    raise last


def _made(meta) -> dict | None:
    """What the preview beside this file was made from; None when there is no telling (no file,
    or one cut short)."""
    try:
        return json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def job(m: dict, info: dict, want_audio) -> tuple | None:
    """What a moment still needs (thumbnail, preview), or None."""
    if info.get("missing") or not info.get("path"):
        return None
    thumb, prev = ROOT / m["thumbnail"], ROOT / m["preview"]
    meta = prev.with_suffix(".json")
    rng = {"a": float(m["preview_start"]), "b": float(m["preview_end"]), "src": m["clip"]}
    if want_audio:
        # Previews play the default audio_tracks mix (only checked when it's set; a
        # recording with one track always uses it).
        picked = A.resolve(info["path"], want_audio)[0]
        if picked and picked != [1]:
            rng["audio"] = picked
    need_prev = not prev.exists() or _made(meta) != rng
    need_thumb = not thumb.exists()
    if need_prev or need_thumb:
        return (m, info["path"], thumb, prev, meta, rng, need_prev, need_thumb)
    return None


def work(j: tuple, hwaccel: str = "auto") -> str:
    m, src, thumb, prev, meta, rng, need_prev, need_thumb = j
    if need_thumb:
        first = float(m["kill_times"].split(";")[0])
        snapshot(src, first + 0.4, thumb, width=480)
    if need_prev:
        make_preview(src, rng["a"], rng["b"], prev, hwaccel, rng.get("audio"))
        atomic_write_text(meta, json.dumps(rng))
    return m["id"]


def ensure(m: dict, cfg: dict, clips: dict | None = None):
    """Makes one moment's thumbnail and preview now if they are missing or out of date."""
    clips = load_clips() if clips is None else clips
    j = job(m, clips.get(m["clip"], {}), cfg.get("audio_tracks"))
    if j:
        work(j, cfg.get("hwaccel", "auto"))


def in_cut_lists() -> set[str]:
    """Moment ids that some short's cut list uses (those that can be read)."""
    out: set[str] = set()
    for f in SHORTS.glob("*/cutlist.csv") if SHORTS.exists() else []:
        try:
            out |= {r["moment_id"] for r in read_csv(f, "moment_id")}
        except (OSError, ValueError) as e:
            log(f"  {f.parent.name}'s cut list can't be read: {e}")
    return out


def run_previews(cfg: dict, workers: int = 3):
    moments = load_moments()
    clips = load_clips()
    want_audio = cfg.get("audio_tracks")
    # Whole streaks only get media while a cut list uses them.
    every = with_streaks(moments)
    used = in_cut_lists()
    todo = moments + [m for mid, m in every.items() if "moments" in m and mid in used]
    jobs = [j for j in (job(m, clips.get(m["clip"], {}), want_audio) for m in todo) if j]
    log(f"Stage 6: previews ({len(jobs)} of {len(todo)} moments need media)")
    # Moments merge or split when kills or moment_gap change; drop media nobody refers to.
    keep = set(every)
    stale = 0
    for folder, pattern in (("work/previews", "*.*"), ("work/thumbs", "*.jpg")):
        for f in (ROOT / folder).glob(pattern):
            mid = f.name.split(".")[0]
            if mid not in keep:
                delete_file(f)
                stale += 1
    if stale:
        log(f"  removed {stale} file(s) of moments that no longer exist")

    def make(j: tuple):
        wait_while_paused()        # one that has begun is done in seconds
        work(j, cfg.get("hwaccel", "auto"))

    done = failed = 0
    prog = Progress(len(jobs))
    with ThreadPoolExecutor(max_workers=workers, initializer=as_here()) as ex:
        futs = [ex.submit(make, j) for j in jobs]
        for f in futs:
            try:
                f.result()
                done += 1
            except Exception as e:
                failed += 1
                log(f"  preview failed: {e}")
            left = prog.step()
            if (done + failed) % 25 == 0 and left:
                log(f"  {done + failed}/{len(jobs)} done, {left}")
    if jobs:
        log(f"  {done} made, {failed} failed")
