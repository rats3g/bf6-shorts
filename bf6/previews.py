"""Stage 6: a thumbnail and a low-res preview clip per moment.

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
from .util import ROOT, Progress, find_tool, log, run

PREVIEW_HEIGHT = 360


def make_preview(src: str, a: float, b: float, out, hwaccel: str = "auto", tracks: list[int] | None = None):
    """`tracks`: audio tracks (1-based) to mix, for a recording with several; default: the first."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".part.mp4")
    base = [find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin"]
    amap = ["-filter_complex", A.mix_filter(tracks), "-map", "0:v:0", "-map", "[a]"] if tracks and tracks != [1] else []
    tail = ["-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", src, *amap,
            "-vf", f"scale=-2:{PREVIEW_HEIGHT}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "30",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-ac", "2", "-movflags", "+faststart", tmp]
    modes = ["cuda", None] if hwaccel in ("auto", "cuda") else [None]
    last = None
    for mode in modes:
        try:
            run(base + (["-hwaccel", mode] if mode else []) + tail)
            tmp.replace(out)
            return
        except RuntimeError as e:
            last = e
    raise last


def run_previews(cfg: dict, workers: int = 3):
    moments = load_moments()
    clips = load_clips()
    want_audio = cfg.get("audio_tracks")
    jobs = []
    for m in moments:
        info = clips.get(m["clip"], {})
        if info.get("missing") or not info.get("path"):
            continue
        thumb, prev = ROOT / m["thumbnail"], ROOT / m["preview"]
        meta = prev.with_suffix(".json")
        rng = {"a": float(m["preview_start"]), "b": float(m["preview_end"]), "src": m["clip"]}
        if want_audio:
            # Previews play the default audio_tracks mix (only checked when it's set; a
            # recording with one track always uses it).
            picked = A.resolve(info["path"], want_audio)[0]
            if picked and picked != [1]:
                rng["audio"] = picked
        need_prev = not prev.exists() or not meta.exists() or json.loads(meta.read_text()) != rng
        need_thumb = not thumb.exists()
        if need_prev or need_thumb:
            jobs.append((m, info["path"], thumb, prev, meta, rng, need_prev, need_thumb))
    log(f"Stage 6: previews ({len(jobs)} of {len(moments)} moments need media)")
    # Moments merge or split when kills or moment_gap change; drop media nobody refers to.
    keep = {m["id"] for m in moments}
    stale = 0
    for folder, pattern in (("work/previews", "*.*"), ("work/thumbs", "*.jpg")):
        for f in (ROOT / folder).glob(pattern):
            mid = f.name.split(".")[0]
            if mid not in keep:
                f.unlink(missing_ok=True)
                stale += 1
    if stale:
        log(f"  removed {stale} file(s) of moments that no longer exist")

    def work(job):
        m, src, thumb, prev, meta, rng, need_prev, need_thumb = job
        if need_thumb:
            first = float(m["kill_times"].split(";")[0])
            snapshot(src, first + 0.4, thumb, width=480)
        if need_prev:
            make_preview(src, rng["a"], rng["b"], prev, cfg.get("hwaccel", "auto"), rng.get("audio"))
            meta.write_text(json.dumps(rng))
        return m["id"]

    done = failed = 0
    prog = Progress(len(jobs))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(work, j) for j in jobs]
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
