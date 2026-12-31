"""`run.py build <short>`: render the cut list to shorts/<name>/<name>.mp4.

1. Each cut is rendered to work/cuts/<hash>.mp4 with identical resolution, fps and audio
   format, overlays burned in. The hash covers source, in/out, style and overlay text, so
   unchanged cuts are reused.
2. Cuts are joined in order: stream copy when every transition is a hard cut, otherwise
   xfade/acrossfade a few clips at a time. Intro/outro are added as extra segments.
3. Music (with the game audio lowered under it) and loudness normalisation are applied
   in a final pass.

A quick draft (draft_short) goes the same way in a small size, all of it in work/drafts/.
The processor makes the picture, or the graphics card when config.yaml says so (bf6/encode.py). Cuts of both can be
joined by a stream copy: tests/test_encode.py.
"""
from __future__ import annotations

import errno
import hashlib
import json
import math
import os
import re
import shutil
from contextlib import contextmanager
from pathlib import Path

from . import audio as A
from . import encode as E
from . import looks as L
from . import shorts as R
from . import speech as SP
from . import voices as V
from .inventory import load_clips
from .moments import load as load_moments
from .moments import goes_on, whole, with_streaks
from .shorts import parse_transition, timeline
from .util import (CMD, ROOT, WORK, CommandFailed, Progress, atomic_imwrite, atomic_write_bytes, atomic_write_json, delete_file, find_tool,
                   finishing, fmt_time, load_config, log, making, part_file, read_made, replace_file, run)

CUTS = WORK / "cuts"
DRAFT_CUTS = R.DRAFTS / "cuts"
DRAFT_SIDE = 540            # a draft's short side in pixels
RENDER_VERSION = 4          # bump to invalidate cached cuts when rendering changes
AUDIO_BITRATE = "256k"
PEAK_MAX = -1.0             # dBTP of the final AAC audio (YouTube's recommended maximum)
LOUDNESS_TOL = 0.3          # LU from target_lufs that counts as on target
LOUDNESS_TRIES = 6
BATCH = 4                   # segments joined per xfade pass
SHORTS_MAX = 180            # YouTube Shorts length limit (seconds)
FONT_CANDIDATES = [r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\arial.ttf",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/System/Library/Fonts/Helvetica.ttc"]


# ---------------------------------------------------------------- what went wrong, in plain words
class NotBuilt(SystemExit):
    """Why a short couldn't be built, for the player (`code`, as with any SystemExit here).
    details: what ffmpeg said. cut: the cut it's about, {"n" (its card's place in the cut list, from 1),
    "moment_id", "in", "out"}, or None."""

    def __init__(self, message: str, details: str = "", cut: dict | None = None):
        super().__init__(message)
        self.details, self.cut = details, cut


DISK_FULL = "The disk is full. Free some space, then build again."
NO_PICTURE = "no picture came out"        # render_segment: ffmpeg can end well and have made nothing


def said(e: CommandFailed) -> str:
    """The details of a failure: ffmpeg's messages, then how it was called."""
    err = e.stderr.strip()
    if len(err) > 4000:                  # a line per damaged frame, say: the first and the last tell most
        err = f"{err[:2000]}\n…\n{err[-2000:]}"
    return f"{err}\n\nExit code {e.code}: {' '.join(e.cmd)}".strip()


def ffmpeg_reason(e: CommandFailed) -> str:
    """The first thing ffmpeg complained about, without the part of it that did."""
    lines = [re.sub(r"^(\[[^\]]*\]\s*)+", "", line).strip() for line in e.stderr.splitlines()]
    first = next((line for line in lines if line and not line.startswith("Last message repeated")), "")
    return f"ffmpeg says \"{first.rstrip('.')}\"" if first else f"ffmpeg stopped without saying why (code {e.code})"


def picture_end(src) -> float:
    """Where the picture in a video file really ends: a file cut short can still claim its full length."""
    p = run([find_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
             "-of", "csv=p=0", src], check=False)
    return max((float(t) for t in re.findall(rb"^\d+(?:\.\d+)?", p.stdout, re.M)), default=0.0)


def source_problem(src, start: float, e: CommandFailed) -> tuple[str, str]:
    """What is wrong with the recording a cut comes from, and what to do; '' when it isn't the recording."""
    if "Error opening input" in e.stderr:
        if "Permission denied" in e.stderr:
            return "its recording can't be opened", "Close any other program that uses it, then build again."
        why = ("is gone" if "No such file" in e.stderr else
               "is cut off, it never finished" if "moov atom not found" in e.stderr else "is damaged")
        return f"its recording {why}", "Remove that cut to build the rest."
    if NO_PICTURE not in e.stderr and "Invalid data found" not in e.stderr:
        return "", ""
    end = picture_end(src)
    if end <= start:  # nothing of the cut is there: trimming it can't help
        return f"its recording is cut off at {fmt_time(end)}", "Remove that cut to build the rest."
    return "its recording is damaged there", "Remove that cut or trim it."


@contextmanager
def explained(what: str, seg: dict | None = None):
    """Around a step of the build: when it fails, NotBuilt with `what` ("The cuts couldn't be joined")
    and the cause. seg: the cut it makes ("advice": what to do, when its recording can't be read)."""
    try:
        yield
    except CommandFailed as e:
        details = said(e)
        log(details)
        if re.search("No space left on device|not enough space on the disk", e.stderr):
            raise NotBuilt(DISK_FULL, details) from e
        if re.search("Cannot allocate memory|malloc of size", e.stderr):
            raise NotBuilt("The PC ran out of memory. Close other programs, then build again.", details) from e
        why, fix = source_problem(seg["src"], seg["in"], e) if seg else ("", "")
        if why:
            raise NotBuilt(f"{what}: {why}. {seg.get('advice') or fix}", details, seg.get("cut")) from e
        raise NotBuilt(f"{what}: {ffmpeg_reason(e)}.", details, seg.get("cut") if seg else None) from e
    except OSError as e:
        if e.errno == errno.ENOSPC or getattr(e, "winerror", None) == 112:
            raise NotBuilt(DISK_FULL, str(e)) from e
        raise


def cut_named(seg: dict) -> dict:
    """A cut as `explained` tells about it."""
    names = " · ".join(x for x in (seg.get("label"), seg.get("weapons")) if x)
    cut = {"n": seg.get("n"), "moment_id": seg["id"], "in": seg["in"], "out": seg["out"]}
    return {"src": seg["src"], "in": seg["in"], "cut": cut, "name": f"Cut {seg.get('n')}" + (f" ({names})" if names else "")}


# ---------------------------------------------------------------- helpers
def font_path() -> str:
    f = next((p for p in FONT_CANDIDATES if Path(p).exists()), None)
    if not f:
        raise SystemExit("No font found for title cards/overlays; disable them in the style.")
    # drawtext option escaping: forward slashes, and escape the drive colon.
    return f.replace("\\", "/").replace(":", r"\:")


def probe_duration(path: Path) -> float:
    p = run([find_tool("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of",
             "default=nw=1:nk=1", path])
    try:
        return float(p.stdout.decode().strip() or 0)
    except ValueError:          # "N/A": nothing in it, or a picture
        return 0.0


def has_picture(path) -> bool:
    """There is a video in the file, and it isn't empty."""
    p = run([find_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration",
             "-of", "csv=p=0", path], check=False)
    try:
        return float(p.stdout.decode().strip() or 0) > 0
    except ValueError:
        return False


def picture_length(path) -> float:
    """How long a rendered file's picture is: its sound can end a little before or after."""
    p = run([find_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration",
             "-of", "csv=p=0", path])
    return float(p.stdout.decode().strip())


def has_audio(path) -> bool:
    p = run([find_tool("ffprobe"), "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
             "-of", "csv=p=0", path], check=False)
    return bool(p.stdout.strip())


def pos_xy(pos: str, mx: int, my: int, W: str = "w", H: str = "h", w: str = "text_w", h: str = "text_h") -> tuple[str, str]:
    """Where drawtext puts a text; W, H, w, h: the names another filter has for the sizes."""
    pos = (pos or "top-left").lower()
    x = {"left": f"{mx}", "right": f"{W}-{w}-{mx}"}.get(pos.split("-")[-1], f"({W}-{w})/2")
    if pos in ("top", "center", "bottom"):
        x = f"({W}-{w})/2"
    y = f"{my}" if pos.startswith("top") else (f"{H}-{h}-{my}" if pos.startswith("bottom") else f"({H}-{h})/2")
    return x, y


def text_file(text: str) -> str:
    """drawtext reads text from a file, so no quoting of user text is needed (with
    expansion=none: else % and \\ in it are codes)."""
    d = CUTS / "text"
    d.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]
    p = d / f"{h}.txt"
    if not p.exists():
        p.write_text(text, encoding="utf-8")
    return p.relative_to(ROOT).as_posix()          # relative: no drive colon to escape


def font_file(font: str) -> str:
    """A font's file, for drawtext: the shipped ones from a copy by the texts, found from ROOT, as the
    program's own folder can have a name that ffmpeg's options (') or font reader (é, on Windows) can't take."""
    if font == L.STANDARD:
        return font_path()
    src = L.font_file(font)
    p = CUTS / "text" / src.name
    if not p.is_file() or p.stat().st_size != src.stat().st_size:
        p.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(p, src.read_bytes())
    return p.relative_to(ROOT).as_posix()


def drawn_in(cfg: dict, text: str) -> str:
    """The start of a drawtext: the text, and its font and color."""
    return (f"drawtext=fontfile='{font_file(L.font_for(cfg, text))}':expansion=none:textfile='{text_file(text)}'"
            f":fontcolor=0x{L.color(cfg)[1:]}")


@contextmanager
def watermark_picture():
    try:
        yield
    except L.NoPicture as e:
        raise SystemExit(f"The watermark's picture can't be used: {e}. Pick another one in the style.") from None


def picture_file(path: str, height: int, opacity: float) -> str:
    """The watermark's picture as it goes on the video."""
    with watermark_picture():
        p = CUTS / "text" / f"{L.picture_hash(path)[:12]}-{height}-{round(opacity * 100)}.png"
        if not p.is_file():
            p.parent.mkdir(parents=True, exist_ok=True)
            atomic_imwrite(p, L.picture_scaled(path, height, opacity))
    return p.relative_to(ROOT).as_posix()


def color_tags(src) -> tuple[str, str]:
    """For a recording that doesn't say how it codes colors, the filters around its colored texts: ffmpeg
    would mix those by the rules for old TV, but HD video is shown by those of bt709. The second takes the
    tags off again: joined with a cut or intro without them, ffmpeg would change the colors of one."""
    p = run([find_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_space,color_range",
             "-of", "default=nw=1", src], check=False)
    said = dict(line.split("=", 1) for line in p.stdout.decode("utf-8", "replace").split() if "=" in line)
    tags = {k: v for k, key, v in (("colorspace", "color_space", "bt709"), ("range", "color_range", "tv"))
            if said.get(key, "unknown") == "unknown"}
    if not tags:
        return "", ""
    return "setparams=" + ":".join(f"{k}={v}" for k, v in tags.items()), "setparams=" + ":".join(f"{k}=unknown" for k in tags)


# ---------------------------------------------------------------- step 1: cuts
# Kill feed area of a 16:9 source frame (x0, y0, x1, y1), for framing: crop-feed.
FEED_BOX = (0.72, 0.035, 0.995, 0.19)
# The same of what the game shows left of the middle at each kill, for framing: crop-medals: the medal ("TRIPLE KILL", "MARAUDER 5"),
# the skulls with the points, the victim and what else the kill was. And when it's there, in seconds from the kill's time: several
# medals come one after another. Measured on 107 kills of 2025-12 to 2026-12 (the same all along) and a player with a swaying HUD.
MEDAL_BOX = (0.235, 0.572, 0.45, 0.742)
MEDAL_TIME = (0.2, 3.6)
FRAMINGS = ("fit", "crop", "blur", "crop-feed", "crop-medals")


def framing_filters(out: dict, W: int, H: int, kills: list[float] = ()) -> str:
    """Fit the source into a W x H frame. kills: a cut's kill times, from its start.

    fit        whole frame, letterboxed (black bars)
    crop       fill the frame, cutting the sides (a centre crop for vertical output)
    blur       whole frame centred over a blurred, zoomed copy of itself
    crop-feed  centre crop with the kill feed pasted back in near the top
    crop-medals  the same with the medals, while the game shows them: a centre crop cuts through their names
    """
    mode = str(out.get("framing", "crop")).lower()
    cover = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    if mode == "crop":
        return cover
    if mode == "blur":
        return (f"split[bg][fg];[bg]{cover},boxblur={pixels(24, out, W, H)}:2,eq=brightness=-0.10[bgb];"
                f"[fg]scale={W}:{H}:force_original_aspect_ratio=decrease[fgs];[bgb][fgs]overlay=(W-w)/2:(H-h)/2")
    if mode in ("crop-feed", "crop-medals"):
        medals = mode == "crop-medals"
        times = medal_times(kills) if medals else []
        if medals and not times:
            return cover
        (x0, y0, x1, y1), name = (MEDAL_BOX, "medals") if medals else (FEED_BOX, "feed")
        fw = int(W * float(out.get(f"{name}_width", 0.9))) // 2 * 2
        fy = int(H * float(out.get(f"{name}_top", 0.09)))
        when = "+".join(f"gte(t,{a:.3f})*lt(t,{b:.3f})" for a, b in times)
        return (f"split[m][f];[m]{cover}[mc];[f]crop=iw*{x1 - x0:.3f}:ih*{y1 - y0:.3f}:iw*{x0:.3f}:ih*{y0:.3f},"
                f"scale={fw}:-2[fd];[mc][fd]overlay=(W-w)/2:{fy}" + (f":enable='{when}'" if when else ""))
    if mode != "fit":
        raise SystemExit(f"Unknown output.framing {mode!r}; use one of {', '.join(FRAMINGS)}")
    return f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black"


def medal_times(kills: list[float]) -> list[tuple[float, float]]:
    """When the medals show in a cut with these kills, both from its start."""
    out = []
    for t in sorted(kills):
        a, b = t + MEDAL_TIME[0], t + MEDAL_TIME[1]
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], b)
        elif b > 0:                 # else gone before the cut starts
            out.append((max(0.0, a), b))
    return out


def draft_style(style: dict) -> dict:
    """The style of a short's quick draft: the same in a small size, and quicker to encode. "draft_of", the short side of the
    real video, marks it: cut_file keeps such cuts apart, and what is a number of pixels in any size is made smaller too."""
    out = style.get("output") or {}
    W, H = int(out.get("width", 1080)), int(out.get("height", 1920))
    k = min(1, DRAFT_SIDE / min(W, H))
    return {**style, "output": {**out, "width": round(W * k / 2) * 2, "height": round(H * k / 2) * 2,
                                "preset": "veryfast", "crf": 23, "draft_of": min(W, H)}}


def pixels(n: float, out: dict, W: int, H: int) -> int:
    """A width that is n pixels in a video of any size: in a draft as much smaller as the draft is."""
    return max(1, round(n * min(W, H) / out["draft_of"])) if out.get("draft_of") else n


def margins(cfg: dict, default: int, s: float) -> tuple[int, int]:
    """Overlay margin: a number, or {x: .., y: ..} (1080p-reference pixels)."""
    m = cfg.get("margin", default)
    if isinstance(m, dict):
        return int(float(m.get("x", default)) * s), int(float(m.get("y", default)) * s)
    return int(float(m) * s), int(float(m) * s)


def punch_kills(style: dict, seg: dict) -> list[float]:
    """The kills a cut zooms in on (style: punch_in), from its start. Also one just before it that is
    still easing back: a cut split right after a kill plays on as it did."""
    pi = style.get("punch_in") or {}
    if not pi.get("enabled"):
        return []
    first = seg["in"] - float(pi.get("duration", 0.35))
    return [t - seg["in"] for t in sorted(seg.get("kill_times") or []) if first < t < seg["out"]]


def punch_filters(style: dict, seg: dict, W: int, H: int) -> list[str]:
    """The zoom on each kill, on the framed picture (texts go on top, unzoomed): at once to its
    full size, then back, slower and slower. A next kill meanwhile starts it again."""
    kills = punch_kills(style, seg)
    if not kills:
        return []
    pi = style["punch_in"]
    d = float(pi.get("duration", 0.35))
    ends = [min(t + d, n) for t, n in zip(kills, kills[1:] + [math.inf])]
    z = "+".join(f"gte(t,{t:.3f})*lt(t,{e:.3f})*pow(1-(t-{t:.3f})/{d:.3f},2)" for t, e in zip(kills, ends))
    z = f"(1+{float(pi.get('zoom', 12)) / 100:.4f}*({z}))"
    return [f"scale=w='{W}*{z}':h='{H}*{z}':eval=frame", f"crop={W}:{H}", "setsar=1"]


SUBTITLE_ROW, SUBTITLE_BASE = 1.2, 0.95         # a row's height, and where in it the letters stand, in its text sizes


def subtitle_filters(style: dict, seg: dict, W: int, H: int) -> list[str]:
    """What is said in a cut, on the picture: a drawtext per row, so that each stands exactly where the preview has it
    (web/style.js, subtitles), whatever letters are in it."""
    if not seg.get("subtitles"):
        return []
    look, s, vf = L.subtitles(style), min(W, H) / 1080, []
    size, out = max(1, int(int(look["size"]) * s)), style.get("output") or {}
    row, border = int(size * SUBTITLE_ROW + 0.5), pixels(max(2, int(4 * out.get("draft_of", min(W, H)) / 1080)), out, W, H)
    for x in seg["subtitles"]:
        voice = {**look[x["voice"]], "font": look["font"]}
        mx, my = margins(voice, 0, s)
        font = L.font_for(voice, x["text"])
        wide = L.advances(font_path().replace(r"\:", ":") if font == L.STANDARD else L.font_file(font))
        rows = L.wrap(x["text"], wide, int((W - 2 * mx) * 1000 / size))
        pos, high = voice["position"], row * len(rows)
        top = my if pos.startswith("top") else H - my - high if pos.startswith("bottom") else (H - high) // 2
        at = f"gte(t,{x['start'] - seg['in']:.3f})*lt(t,{x['end'] - seg['in']:.3f})"
        for i, text in enumerate(rows):
            vf.append(f"{drawn_in({**voice, 'font': font}, text)}:fontsize={size}:borderw={border}:bordercolor=black@0.85"
                      f":x={pos_xy(pos, mx, 0)[0]}:y={top + i * row + int(size * SUBTITLE_BASE + 0.5)}:y_align=baseline:enable='{at}'")
    return vf


def cut_filters(style: dict, seg: dict, fps: int, W: int, H: int, overlays: bool,
                tags: tuple[str, str] = ("", "")) -> str:
    """tags: color_tags of the recording, when the texts have colors."""
    s = min(W, H) / 1080          # text scales with the short side, so vertical output isn't oversized
    out = style.get("output") or {}
    vf = [framing_filters(out, W, H, [t - seg["in"] for t in seg.get("kill_times") or [] if t < seg["out"]]), "setsar=1", f"fps={fps}", "format=yuv420p"]
    vf += punch_filters(style, seg, W, H)
    picture = ""
    if overlays:
        if tags[0]:
            vf.append(tags[0])
        dur = seg["out"] - seg["in"]
        tc = style.get("title_cards") or {}
        text = seg.get("text") or ""        # the cut's own, as typed; also with title cards off
        if not text and tc.get("enabled") and not seg.get("continues"):
            try:
                text = str(tc.get("text", "{label}")).format(label=seg["label"].capitalize(), kills=seg["kills"],
                                                             weapons=seg["weapons"].replace(";", ","))
            except (KeyError, IndexError, ValueError, AttributeError):
                raise SystemExit(f"The title card text {tc['text']!r} has a mistake in it: only {{label}}, {{kills}} "
                                 f"and {{weapons}} can be in braces.") from None
        if text:
            td = min(float(tc.get("duration", 2.0)), dur)
            x, y = pos_xy(tc.get("position", "top-left"), *margins(tc, 48, s))
            size = int(int(tc.get("size", 48)) * s)
            fade = f"if(lt(t,{td - 0.3:.2f}),1,max(0,({td:.2f}-t)/0.3))"
            vf.append(f"{drawn_in(tc, text)}:fontsize={size}"
                      f":box=1:boxcolor=black@0.55:boxborderw={int(14 * s)}:x={x}:y={y}"
                      f":alpha='{fade}':enable='lt(t,{td:.2f})'")
        kc = (style.get("overlays") or {}).get("kill_counter") or {}
        if kc.get("enabled"):
            x, y = pos_xy(kc.get("position", "top-right"), *margins(kc, 48, s))
            size = int(int(kc.get("size", 64)) * s)
            border = pixels(max(2, int(3 * out.get("draft_of", min(W, H)) / 1080)), out, W, H)
            rel = [t - seg["in"] for t in seg["kill_times"] if t >= seg["in"]]   # those the cut shows
            base = seg.get("counter_offset", 0)
            if seg.get("counted"):          # on from the part before, over the quiet part left out
                rel, base = [0.0, *rel], base - 1
            for k, t0 in enumerate(rel):
                if t0 >= dur:
                    break
                t1 = rel[k + 1] if k + 1 < len(rel) else dur + 1
                vf.append(f"{drawn_in(kc, f'x{base + k + 1}')}:fontsize={size}"
                          f":borderw={border}:bordercolor=black@0.8:x={x}:y={y}"
                          f":enable='between(t,{max(0, t0):.2f},{t1:.2f})'")
        vf += subtitle_filters(style, seg, W, H)
        wm = (style.get("overlays") or {}).get("watermark") or None
        if wm and wm.get("picture"):        # in place of the text
            f = picture_file(wm["picture"], int(int(wm.get("picture_size", L.PICTURE_SIZE)) * s), float(wm.get("opacity", 0.6)))
            x, y = pos_xy(wm.get("position", "bottom-right"), *margins(wm, 36, s), "W", "H", "w", "h")
            picture = f"[video];movie='{f}'[mark];[video][mark]overlay=x={x}:y={y}"
        elif wm and wm.get("text"):
            x, y = pos_xy(wm.get("position", "bottom-right"), *margins(wm, 36, s))
            vf.append(f"{drawn_in(wm, str(wm['text']))}@{float(wm.get('opacity', 0.6)):.2f}"
                      f":fontsize={int(int(wm.get('size', 32)) * s)}:borderw={pixels(2, out, W, H)}:bordercolor=black@0.4:x={x}:y={y}")
    return ",".join(vf) + picture + (f",{tags[1]}" if overlays and tags[1] else "")


def cut_file(seg: dict, style: dict, overlays: bool = True, before_v012: bool = False, card: bool = False) -> Path:
    """work/cuts/<hash>.mp4 for a segment: the hash covers everything that changes the picture
    or the sound, so a cut rendered once is reused, also by other shorts. before_v012: the name
    versions up to v0.11 gave it (see `trimmed`). card: the name of one that the graphics card made (cut_to_use has both).
    A draft's cuts are in work/drafts/cuts/, where no build looks."""
    out = style.get("output") or {}
    audio = style.get("audio") or {}
    ov = style.get("overlays")
    before = {k: L.as_before(v) for k, v in ov.items()} if isinstance(ov, dict) else ov
    # (without the medals' settings where they do nothing: as styles from before those)
    framed = out if str(out.get("framing")).lower() == "crop-medals" else {k: v for k, v in out.items() if not k.startswith("medals_")}
    key = {"v": RENDER_VERSION, "src": seg["src_id"], "in": round(seg["in"], 2), "out": round(seg["out"], 2),
           "output": framed, "title": L.as_before(style.get("title_cards")) if overlays else None,
           "overlays": before if overlays else None, "gain": audio.get("game_volume", 1.0),
           "label": seg.get("label"), "weapons": seg.get("weapons"), "kills": seg.get("kill_times"),
           "counter_offset": seg.get("counter_offset", 0)}
    wm = (key["overlays"] or {}).get("watermark")
    if wm and wm.pop("picture", None):      # by what is in it, wherever it is
        with watermark_picture():
            key["picture"] = L.picture_hash(ov["watermark"]["picture"])
    picked = seg.get("audio") or [1]
    if picked != [1]:
        key["audio"] = picked           # (first track only: same key as before tracks were selectable)
    if seg.get("no_voices"):
        key["voices"] = V.MADE_BY       # taken out, by this model
    counter = overlays and ((style.get("overlays") or {}).get("kill_counter") or {}).get("enabled")
    trimmed = any(t < seg["in"] for t in seg.get("kill_times") or [])
    if counter and trimmed and not before_v012:
        key["counts"] = "shown"         # v0.11 counted kills trimmed off the start too
    if counter and seg.get("counted"):
        key["counted"] = True           # the number so far, from its start
    if punch_kills(style, seg):
        key["punch_in"] = [float(style["punch_in"].get(k, v)) for k, v in (("zoom", 12), ("duration", 0.35))]
    if seg.get("text") and overlays:
        key["text"] = seg["text"]       # in place of the title card, also on a split cut's next part
    elif seg.get("continues") and overlays and (style.get("title_cards") or {}).get("enabled"):
        key["continues"] = True         # no title card
    if seg.get("subtitles") and overlays:
        look = L.subtitles(style)
        key["subtitles"] = {**{k: look[k] for k in ("size", "font", *sorted({x["voice"] for x in seg["subtitles"]}))},
                            "lines": [[x["voice"], round(x["start"] - seg["in"], 2), round(x["end"] - seg["in"], 2), x["text"]] for x in seg["subtitles"]]}
    if card:
        key["made_by"] = "card"
    top = DRAFT_CUTS if out.get("draft_of") else CUTS
    return top / f"{hashlib.sha1(json.dumps(key, sort_keys=True, default=str).encode()).hexdigest()[:16]}.mp4"


def cut_to_use(seg: dict, style: dict, overlays: bool = True, card: bool = False) -> Path:
    """The rendered file for a segment: the processor's when it's there, as it is the best there is; then, when `card`
    says that one will do, the graphics card's. The processor's name when there is neither."""
    f = cut_file(seg, style, overlays)
    if card and not f.exists() and (made := cut_file(seg, style, overlays, card=True)).exists():
        return made
    return f


def encoded(out: dict, crf: int, make):
    """Runs make(options, encoder), ffmpeg's options for the picture, with the graphics card's encoder when that is to be
    used now, or else (and when that fails) with the processor's, whose encoder is "". A draft is small: always that one."""
    card = "" if out.get("draft_of") else E.card_now()
    if card:
        try:
            return make(E.card_args(card, crf), card)
        except CommandFailed as e:          # (a wrong recording fails again below, and is told as ever)
            log(f"  the graphics card couldn't make this ({ffmpeg_reason(e)}); trying with the processor")
    return make(E.x264(crf, out.get("preset", "medium")), "")


def render_segment(seg: dict, style: dict, overlays: bool = True) -> Path:
    out = style.get("output") or {}
    W, H = int(out.get("width", 1080)), int(out.get("height", 1920))
    fps = int(out.get("fps", 60))
    audio = style.get("audio") or {}
    dst = cut_file(seg, style, overlays)
    for f in [dst] + ([cut_file(seg, style, overlays, card=True)] if E.wanted() and not out.get("draft_of") else []):
        if f.exists() and has_picture(f):      # earlier versions kept empty ones too
            return f
    dst.parent.mkdir(parents=True, exist_ok=True)
    dur = seg["out"] - seg["in"]
    tags = color_tags(seg["src"]) if overlays and (L.colored(style) or seg.get("subtitles")) else ("", "")
    vf = cut_filters(style, seg, fps, W, H, overlays, tags)
    af = f"aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,volume={float(audio.get('game_volume', 1.0))}"
    cmd = [find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin", "-ss", f"{seg['in']:.3f}", "-t", f"{dur:.3f}",
           "-i", seg["src"]]
    if has_audio(seg["src"]) and seg.get("no_voices"):
        # The chosen tracks, mixed and without voices: a file for all of the moment (see voices.py).
        a, b = seg["around"]
        cmd += ["-ss", f"{seg['in'] - a:.3f}", "-t", f"{dur:.3f}", "-i", V.cleaned(seg["id"], seg["src_id"], seg["src"], seg.get("audio") or [1], a, b)]
        amap = ["-filter_complex", f"[1:a:0]{af}[aout]", "-map", "[aout]"]
    elif has_audio(seg["src"]):
        # The chosen tracks, mixed (see audio.py), then the usual level and format.
        amap = ["-filter_complex", f"{A.mix_filter(seg.get('audio') or [1])};[a]{af}[aout]", "-map", "[aout]"]
    else:
        cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        amap = ["-map", "1:a:0"]
    cmd += ["-map", "0:v:0", "-vf", vf, *amap, "-t", f"{dur:.3f}"]
    end = ["-pix_fmt", "yuv420p", "-r", str(fps), "-video_track_timescale", str(fps * 1000),
           "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart"]

    def make(options: list[str], card: str) -> Path:
        to = cut_file(seg, style, overlays, card=True) if card else dst
        with making(to, by_content=True) as tmp:
            whole = [*cmd, *options, *end, tmp]
            p = run(whole, cwd=str(ROOT))
            if not has_picture(tmp):        # the recording has nothing there: no error for ffmpeg
                raise CommandFailed([str(c) for c in whole], p.returncode, p.stderr.decode("utf-8", "replace") + NO_PICTURE)
        return to
    return encoded(out, int(out.get("crf", 18)), make)


def small_cut(f: Path, style: dict) -> Path:
    """A rendered cut in the draft's size, for one whose recording is gone. Named after that cut, whose name says what is in it."""
    out = style["output"]
    W, H, fps = int(out["width"]), int(out["height"]), int(out.get("fps", 60))
    dst = DRAFT_CUTS / f"{f.stem}-{W}x{H}.mp4"
    if dst.exists() and has_picture(dst):
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    with making(dst, by_content=True) as tmp:
        run([find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin", "-i", f, "-map", "0:v:0", "-map", "0:a:0", "-vf", f"scale={W}:{H},setsar=1",
             "-c:v", "libx264", "-preset", out["preset"], "-crf", str(out["crf"]), "-pix_fmt", "yuv420p", "-r", str(fps),
             "-video_track_timescale", str(fps * 1000), "-c:a", "copy", "-movflags", "+faststart", tmp])
    return dst


# ---------------------------------------------------------------- step 2: join
def concat_copy(files: list[Path], dst: Path):
    lst = dst.with_suffix(".txt")
    # Quoted, a ' is written '\'': the folder's name can have one.
    lst.write_text("".join("file '{}'\n".format(f.as_posix().replace("'", r"'\''")) for f in files), encoding="utf-8")
    run([find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin", "-f", "concat", "-safe", "0", "-i", lst,
         "-c", "copy", "-movflags", "+faststart", dst])
    delete_file(lst)


def join_batch(files: list[Path], durs: list[float], trans: list[tuple[str, float]], dst: Path, style: dict):
    """Join files[0..n] where trans[i] is the transition from files[i] into files[i+1]. durs: how long
    their pictures are. The sound of each is held to that, and a transition to whole frames: a few ms
    more or less at every cut would add up, and the sound run ahead of the picture."""
    out = style.get("output") or {}
    fps = int(out.get("fps", 60))
    parts = []
    for i in range(len(files)):
        parts.append(f"[{i}:v]settb=AVTB,setpts=PTS-STARTPTS,fps={fps}[v{i}];"
                     f"[{i}:a]asetpts=PTS-STARTPTS,apad,atrim=0:{durs[i]:.6f}[a{i}]")
    v, a, acc = "v0", "a0", durs[0]
    for i, (typ, d) in enumerate(trans, start=1):
        nv, na = f"vx{i}", f"ax{i}"
        if typ == "cut" or d <= 0:
            parts.append(f"[{v}][{a}][v{i}][a{i}]concat=n=2:v=1:a=1[{nv}c][{na}]")
            parts.append(f"[{nv}c]settb=AVTB,fps={fps}[{nv}]")      # xfade needs a matching timebase
            acc += durs[i]
        else:
            d = max(1, round(min(d, acc - 0.05, durs[i] - 0.05) * fps)) / fps
            parts.append(f"[{v}][v{i}]xfade=transition={typ}:duration={d:.6f}:offset={acc - d:.6f},settb=AVTB,fps={fps}[{nv}]")
            parts.append(f"[{a}][a{i}]acrossfade=d={d:.6f}[{na}]")
            acc += durs[i] - d
        v, a = nv, na
    cmd = [find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin"]
    for f in files:
        cmd += ["-i", f]
    cmd += ["-filter_complex", ";".join(parts), "-map", f"[{v}]", "-map", f"[{a}]"]
    end = ["-pix_fmt", "yuv420p", "-r", str(fps), "-video_track_timescale", str(fps * 1000),
           "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2", dst]
    encoded(out, max(10, int(out.get("crf", 18)) - 4), lambda options, _: run([*cmd, *options, *end]))


def join_all(files: list[Path], trans: list[tuple[str, float]], dst: Path, style: dict, tmpdir: Path):
    if all(t == "cut" or d <= 0 for t, d in trans):
        concat_copy(files, dst)
        return
    durs = [picture_length(f) for f in files]
    cur, cur_d = files[0], durs[0]
    i, n = 1, 0
    while i < len(files):
        chunk = files[i:i + BATCH - 1]
        cd = durs[i:i + BATCH - 1]
        tr = trans[i - 1:i - 1 + len(chunk)]
        n += 1
        last = i + len(chunk) >= len(files)
        out = dst if last else tmpdir / f"join_{n:03d}.mp4"
        log(f"  joining segments {i + 1}-{i + len(chunk)} of {len(files)}")
        join_batch([cur] + chunk, [cur_d] + cd, tr, out, style)
        cur, cur_d = out, picture_length(out)
        i += len(chunk)
    if len(files) == 1:
        shutil.copyfile(files[0], dst)


# What a cut was rendered with that a correction on the kill page can change (cut_file covers them).
AS_RENDERED = ("label", "weapons", "kill_times", "subtitles")


def write_timeline(name: str, cuts: list[dict], starts: list[float], made_from: dict | None = None):
    """shorts/<name>/timeline.json: which moment plays when in the built video (upload help's
    thumbnail frame and suggestions), tied to that video by its size and time. made_from: the
    short's files as the build read them (shorts.fingerprint; shorts.built compares)."""
    st = R.video(name).stat()
    atomic_write_json(R.short_dir(name) / "timeline.json", {
        "video": {"size": st.st_size, "mtime": st.st_mtime}, "made_from": made_from,
        "cuts": [{"moment_id": c["moment_id"], "in": float(c["in"]), "out": float(c["out"]), "start": t,
                  "audio": c.get("audio") or [], **({"no_voices": True} if c.get("no_voices") else {}), **{k: c[k] for k in AS_RENDERED if k in c}}
                 for c, t in zip(cuts, starts)]})


def last_build(name: str) -> dict:
    """What each cut of the short's last build was rendered with (audio tracks, AS_RENDERED), by
    (moment, in, out): a cut whose clip is gone since is found in work/cuts by them (plan_short)."""
    tl = read_made(R.short_dir(name) / "timeline.json", {}) or {}
    return {(c.get("moment_id"), round(float(c.get("in", 0)), 2), round(float(c.get("out", 0)), 2)): c
            for c in tl.get("cuts", []) if isinstance(c, dict)}


# ---------------------------------------------------------------- step 3: audio
def finish_audio(src: Path, dst: Path, style: dict):
    """Mix music under the game audio (if any) and normalise loudness.

    Loudness: measure the whole mix (EBU R128), apply one gain and a true-peak limiter, encode,
    and measure the encoded audio; repeat with adjusted gain and limiter ceiling until it is
    within LOUDNESS_TOL of the target with true peaks at or under PEAK_MAX. Single-pass
    loudnorm undershoots on short clips and pumps the volume."""
    audio = style.get("audio") or {}
    music = audio.get("music")
    loud = audio.get("loudnorm", True)
    if not music and not loud:
        shutil.copyfile(src, dst)
        return
    dur = probe_duration(src)
    inputs = ["-i", src]
    if music:
        mp = Path(music)
        mp = mp if mp.is_absolute() else ROOT / mp
        if not mp.exists():
            raise SystemExit(f"Music file not found: {mp}")
        if not has_audio(mp):
            raise SystemExit(f"The music file can't be read, or has no sound in it: {mp}")
        inputs += ["-stream_loop", "-1", "-i", mp]
        fade = min(3.0, dur / 4)
        pre = (f"[0:a]volume={float(audio.get('duck', 0.35))}[g];"
               f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume={float(audio.get('music_volume', 0.8))},"
               f"atrim=0:{dur:.3f},afade=t=in:d=1,afade=t=out:st={dur - fade:.3f}:d={fade:.3f}[m];"
               f"[g][m]amix=inputs=2:duration=first:normalize=0")
    else:
        pre = "[0:a]anull"
    ff = [find_tool("ffmpeg"), "-hide_banner", "-y", "-nostdin"]
    if not loud:
        run(ff + ["-v", "error"] + inputs + ["-filter_complex", f"{pre},aresample=48000[out]", "-map", "0:v:0",
                 "-map", "[out]", "-c:v", "copy", "-c:a", "aac", "-b:a", AUDIO_BITRATE, "-ar", "48000",
                 "-t", f"{dur:.3f}", "-movflags", "+faststart", dst])
        return

    want = float(audio.get("target_lufs", -14))

    def chain(gain: float, ceiling: float) -> str:
        # Gain, then a true-peak limiter (oversampled). A gentle attack matters: a 1 ms
        # attack flattens gunshot peaks so hard that AAC encoding overshoots them by ~3 dB.
        return (f"volume={gain:.2f}dB,aresample=192000,alimiter=limit={10 ** (ceiling / 20):.4f}"
                f":attack=5:release=100:level=disabled,aresample=48000")

    def measure(args: list) -> tuple[float, float]:
        """(integrated loudness LUFS, true peak dBTP) of the audio `args` produce."""
        p = run(ff + args + ["-af", "loudnorm=print_format=json", "-f", "null", "-"])
        err = p.stderr.decode("utf-8", "replace")
        js = json.loads(err[err.rindex("{"):err.rindex("}") + 1])
        return float(js["input_i"]), float(js["input_tp"])

    # Loudness and peaks are measured on the encoded AAC, which is what gets uploaded (AAC
    # adds its own peaks), then gain and limiter ceiling are adjusted together. The best
    # encode with true peak at or under PEAK_MAX goes into the file as it is.
    p0 = run(ff + inputs + ["-filter_complex", f"{pre},loudnorm=print_format=json[out]", "-map", "[out]",
                            "-t", f"{dur:.3f}", "-f", "null", "-"])
    err = p0.stderr.decode("utf-8", "replace")
    level = float(json.loads(err[err.rindex("{"):err.rindex("}") + 1])["input_i"])
    if not math.isfinite(level):        # silence (recordings without sound): no gain gets that on target
        log("  note: the short has no sound; loudness left as it is")
        finish_audio(src, dst, {**style, "audio": {**audio, "loudnorm": False}})
        return
    gain = want - level
    ceiling = -1.5
    tries = []                          # (path, loudness, true peak)
    for i in range(LOUDNESS_TRIES):
        enc = dst.with_name(f"{dst.stem}.audio{i}.m4a")
        run(ff + ["-v", "error"] + inputs + ["-filter_complex", f"{pre},{chain(gain, ceiling)}[out]", "-map", "[out]",
                 "-vn", "-c:a", "aac", "-b:a", AUDIO_BITRATE, "-ar", "48000", "-t", f"{dur:.3f}", enc])
        got, peak = measure(["-i", enc])
        tries.append((enc, got, peak))
        if peak <= PEAK_MAX and abs(want - got) < LOUDNESS_TOL:
            break
        gain += want - got
        ceiling = max(-6.0, min(-1.5, ceiling - (peak - (PEAK_MAX - 0.2))))
    ok = [t for t in tries if t[2] <= PEAK_MAX]
    enc, got, peak = min(ok, key=lambda t: abs(want - t[1])) if ok else min(tries, key=lambda t: t[2])
    if not ok:
        log(f"  warning: true peak {peak:+.1f} dBTP is over {PEAK_MAX:+.1f} after encoding")
    elif abs(want - got) >= LOUDNESS_TOL:
        log(f"  note: loudness {got:.1f} LUFS (target {want:.1f}) to keep peaks under {PEAK_MAX:+.1f} dBTP")
    run(ff + ["-v", "error", "-i", src, "-i", enc, "-map", "0:v:0", "-map", "1:a:0", "-c", "copy",
             "-t", f"{dur:.3f}", "-movflags", "+faststart", dst])
    for t in tries:
        delete_file(t[0])


# ---------------------------------------------------------------- main
CLIP_MISSING = "its clip is missing"      # why plan_short skips a cut


def plan_short(name: str, quiet: bool = False) -> dict:
    """What `build` renders for the short, without rendering: {"style", "segs" (the cuts, in
    order), "extras" (intro and outro), "skipped": [(moment id, why)]}. Each segment's "file"
    is its work/cuts/ file. A cut whose clip is gone is built from that file if it's there
    (kept by disk clean-up for this reason), and skipped if not."""
    short = R.load_short(name)
    recipe, cut = short["recipe"], short["cutlist"]
    style = R.short_style(name, recipe)
    moments = with_streaks(load_moments())   # a whole streak can be one cut
    clips = load_clips()
    counter = (style.get("overlays") or {}).get("kill_counter") or {}
    short_mode = counter.get("mode", "cut") in ("short", "reel")
    cfg = load_config()
    default_audio, no_voices = cfg.get("audio_tracks"), V.by_default(cfg)
    card = E.wanted()
    before = None
    said = SP.load(name)["clips"] if L.subtitles(style)["enabled"] else {}

    segs, skipped, total_kills = [], [], 0
    left_out: set[int] = set()

    def skip(n: int, mid: str, why: str):       # once for a cut whose quiet parts are left out
        if n not in left_out:
            left_out.add(n)
            skipped.append((mid, why))
    titles = (style.get("title_cards") or {}).get("enabled")

    def played_on(m: dict, i: int) -> list[dict]:
        """The moment of row i and the parts of its multi-kill in the next recordings that play right after it."""
        out = [m]
        for r in cut[i + 1:]:
            then = moments.get(r["moment_id"])
            if goes_on(out[-1], then):
                out.append(then)
            elif then is not out[-1]:
                break
        return out
    for i, (n, r) in enumerate(R.numbered(cut)):
        m = moments.get(r["moment_id"])
        if not m:
            skip(n, r["moment_id"], "the moment no longer exists")
            continue
        info = clips.get(m["clip"], {})
        gone = bool(info.get("missing")) or not Path(info.get("path") or "").is_file()     # "" is this folder
        kt = [float(t) for t in m["kill_times"].split(";")]
        a, b = float(r["in"]), float(r["out"])
        if gone:
            before = last_build(name) if before is None else before
            was = before.get((r["moment_id"], round(a, 2), round(b, 2)), {})
            picked, notes = was.get("audio") or [], []
            silent = V.off(r, was.get("no_voices") is True)        # (another default since then loses no cut)
        else:
            picked, notes = A.resolve(info["path"], r.get("audio") or default_audio)
            silent = bool(picked) and V.off(r, no_voices)
        if notes and not quiet:
            log(f"  {r['moment_id']}: {'; '.join(notes)} (tracks: {A.describe(info['path'])})")
        # The next part of a split cut goes on where the one before it stopped: no second title
        # card (a text of its own does show), and the counter counts on. So does a multi-kill in the next recording.
        prev = segs[-1] if segs and (segs[-1]["id"] == m["id"] or goes_on(moments.get(segs[-1]["id"]), m)) else None
        offset = total_kills if short_mode else 0
        if prev and counter.get("enabled") and not short_mode:
            offset = prev["counter_offset"] + sum(1 for t in (kt if prev["id"] == m["id"] else prev["kill_times"]) if prev["in"] <= t <= prev["out"])
        seg = {"n": n, "src": info.get("path", ""), "src_id": m["clip"], "in": a, "out": b, "label": m["label"],
               "audio": picked, "kills": int(m["kills"]), "weapons": m["weapons"], "kill_times": kt, "id": m["id"],
               "transition": r.get("transition") or "", "text": r.get("text") or "", "counter_offset": offset, "continues": prev is not None,
               "clip_gone": gone}
        if silent:
            seg.update(no_voices=True, around=V.around(m, a, b))
        if prev and prev["n"] == n and (prev.get("counted") or any(prev["in"] <= t <= prev["out"] for t in kt)):
            seg["counted"] = True           # quiet time left out: the counter stays, as in the whole cut
        alone = {k: seg[k] for k in ("label", "kills", "weapons", "counter_offset", "continues")}
        if titles and not prev and len(parts := played_on(m, i)) > 1:       # its title card is of the whole multi-kill
            title = whole(parts)
            seg.update(label=title["label"], kills=int(title["kills"]), weapons=title["weapons"])
        if lines := SP.shown((said.get(m["clip"]) or {}).get("lines") or [], a, b):
            seg["subtitles"] = lines
        seg["file"] = cut_to_use(seg, style, card=card or gone)
        if gone and not seg["file"].exists():       # what an older version rendered is all there is,
            seg["file"] = cut_file(seg, style, before_v012=True)
        if gone and not seg["file"].exists() and m.get("multi_id"):       # or from before it went on in the next recording
            first = not prev or prev["id"] != m["id"]
            as_was = {**seg, **alone, **({"counter_offset": total_kills if short_mode else 0, "continues": False} if first else {})}
            if (f := cut_to_use(as_was, style, card=True)).exists():
                seg = {**as_was, "file": f}
        if gone and not seg["file"].exists():       # or what was rendered before a kill was corrected
            seg.pop("subtitles", None)
            seg.update({k: was[k] for k in AS_RENDERED if k in was})      # (kept so by the next build)
            seg["file"] = cut_to_use(seg, style, card=True)
        if gone and not seg["file"].exists():
            skip(n, r["moment_id"], CLIP_MISSING)
            continue
        segs.append(seg)
        total_kills += sum(1 for t in kt if a <= t <= b)

    extras = []
    for key in ("intro", "outro"):
        p = style.get(key)
        if not p:
            continue
        pp = Path(p) if Path(p).is_absolute() else ROOT / p
        if not pp.exists():
            raise SystemExit(f"{key} clip not found: {pp}")
        try:
            d = probe_duration(pp)
        except CommandFailed:
            d = 0.0
        if not d:
            raise SystemExit(f"The {key} can't be read, or isn't a video: {pp}")
        seg = {"src": str(pp), "src_id": f"{key}:{pp}:{pp.stat().st_mtime}", "in": 0.0, "out": d,
               "label": "", "kills": 0, "weapons": "", "kill_times": []}
        seg["file"] = cut_to_use(seg, style, overlays=False, card=card)
        extras.append({"key": key, "seg": seg, "dur": d})
    return {"recipe": recipe, "style": style, "segs": segs, "extras": extras, "skipped": skipped,
            "cutlist": cut}


def clear_unfinished(name: str):
    """Deletes what a build that was stopped had made of the short (not the cuts it finished: the next
    build uses them)."""
    shutil.rmtree(WORK / "build" / name, ignore_errors=True)
    for f in R.short_dir(name).glob("*.part.*"):
        if f.name.startswith(f"{name}.part."):
            try:
                f.unlink(missing_ok=True)
            except OSError:         # (Windows) a program that was left behind still writes it: next time
                pass


def _planned(name: str) -> tuple[dict, list[tuple[str, float]]]:
    """plan_short for a build that starts now, saying what is wrong with it, and the transitions into each cut after
    the first."""
    plan = plan_short(name)
    style, segs = plan["style"], plan["segs"]
    if not plan["cutlist"]:
        raise SystemExit(f"Cut list of {name!r} is empty. Accept moments with: {CMD} review {name}")
    for mid, why in plan["skipped"]:
        log(f"  warning: {mid}: {why}; skipped")
    for seg in segs:
        if seg["clip_gone"]:
            log(f"  {seg['id']}: its clip is missing; using the cut rendered before")
    if not segs:
        raise SystemExit("Nothing to render.")

    # Transitions into each segment after the first, with the lead-in warning.
    trans = []
    for prev, seg in zip(segs, segs[1:]):
        typ, d = parse_transition(seg["transition"], style)
        lead = min((t for t in seg["kill_times"] if t >= seg["in"]), default=math.inf) - seg["in"]
        if typ != "cut" and d > lead:
            log(f"  warning: {typ} transition ({d:.2f}s) into {seg['id']} is longer than its lead-in "
                f"before the first kill ({lead:.2f}s); the kill will happen mid-transition")
        trans.append((typ, d))

    out = style.get("output") or {}
    est = sum(sg["out"] - sg["in"] for sg in segs) - sum(d for t, d in trans if t != "cut")
    if _vertical(out) and est > SHORTS_MAX:
        log(f"  warning: about {est:.0f} s long; YouTube Shorts must be {SHORTS_MAX} s or less "
            f"(it would be posted as a regular video)")
    return plan, trans


def _vertical(out: dict) -> bool:
    return int(out.get("height", 1920)) > int(out.get("width", 1080))


def _render(plan: dict, style: dict, trans: list[tuple[str, float]], prog: Progress) -> tuple[list[Path], list[float]]:
    """Every cut, the intro and the outro, in `style` (the plan's, or draft_style of it): their files and lengths, in order.
    The transitions of an intro and outro are put into `trans`."""
    segs, files = plan["segs"], []
    for i, seg in enumerate(segs, 1):
        cut = cut_named(seg)
        if seg["clip_gone"]:
            f = seg["file"]
            if not has_picture(f):
                raise NotBuilt(f"{cut['name']} couldn't be read: its clip is missing, and what was rendered of it before "
                               f"is damaged. Remove that cut.", str(f), cut["cut"])
            if (style.get("output") or {}).get("draft_of"):
                with explained(f"{cut['name']} couldn't be made"):
                    f = small_cut(f, style)
        else:
            with explained(f"{cut['name']} couldn't be made", cut):
                f = render_segment(seg, style)
        left = prog.step()
        log(f"  cut {i}/{len(segs)}: {seg['id']} {seg['in']:.1f}-{seg['out']:.1f}s -> {f.name}"
            + (f", {left}" if left else ""))
        files.append(f)

    dtr = parse_transition("", style)
    durs = [sg["out"] - sg["in"] for sg in segs]
    for ex in plan["extras"]:
        with explained(f"The {ex['key']} couldn't be made", {**ex["seg"], "advice": "Pick another one in the style."}):
            f = render_segment(ex["seg"], style, overlays=False)
        prog.step()
        if ex["key"] == "intro":
            files.insert(0, f)
            trans.insert(0, dtr)
            durs.insert(0, ex["dur"])
        else:
            files.append(f)
            trans.append(dtr)
            durs.append(ex["dur"])
    return files, durs


def _join(files: list[Path], trans: list[tuple[str, float]], dst: Path, style: dict, tmpdir: Path, prog: Progress):
    """The files joined, with the sound as it should be. tmpdir: made for it (a folder of its own, as part_file says)."""
    tmpdir.mkdir(parents=True, exist_ok=True)
    joined = tmpdir / "joined.mp4"
    with explained("The cuts couldn't be joined"):
        join_all(files, trans, joined, style, tmpdir)
    prog.step()
    log("  mixing audio" + (" with music" if (style.get("audio") or {}).get("music") else "") + " and normalizing loudness")
    with explained("The sound couldn't be mixed"):
        finish_audio(joined, dst, style)
    prog.step()


def _steps(plan: dict) -> Progress:
    """Each cut, intro and outro, then joining and the audio (each about as long as a cut)."""
    return Progress(len(plan["segs"]) + len(plan["extras"]) + 2)


def build_short(name: str) -> Path:
    """Renders the short; returns the finished file."""
    SP.fill(name, cpu=SP.busy_card())
    made_from = R.fingerprint(name)     # before reading them: a change from here on isn't in the video
    plan, trans = _planned(name)
    style, segs = plan["style"], plan["segs"]
    log(f"Building {name}: {len(segs)} cuts, style {plan['recipe'].get('style', R.DEFAULT_STYLE)}"
        + (" with this short's changes" if R.style_changes(name) else ""))
    prog = _steps(plan)
    files, durs = _render(plan, style, trans, prog)
    d = R.short_dir(name)
    clear_unfinished(name)
    final_tmp = part_file(d / f"{name}.mp4")
    _join(files, trans, final_tmp, style, part_file(WORK / "build" / name / "join"), prog)
    final = d / f"{name}.mp4"
    finishing()
    try:
        replace_file(final_tmp, final)
    except PermissionError as e:
        raise NotBuilt(f"{final.name} is open in another program. Close it there, then build again.", str(e)) from e
    first = sum(ex["key"] == "intro" for ex in plan["extras"])          # files before the first cut
    write_timeline(name, [{**sg, "moment_id": sg["id"]} for sg in segs],
                   timeline(durs, trans)[first:first + len(segs)], made_from)
    clear_unfinished(name)
    total = probe_duration(final)
    log(f"Wrote {final} ({total:.1f} s)")
    if _vertical(style.get("output") or {}) and total > SHORTS_MAX:
        log(f"  warning: {total:.0f} s is over the {SHORTS_MAX} s YouTube Shorts limit")
    return final


def draft_short(name: str) -> Path:
    """A quick draft of the short: what build_short would make, small. It writes in work/drafts/ only (and the texts to
    draw, in work/cuts/text/), and never says that the short is built. A cut whose recording is gone comes from its
    rendered cut, as in the build. Returns the file."""
    SP.fill(name, cpu=SP.busy_card())
    made_from = R.fingerprint(name)
    plan, trans = _planned(name)
    style = draft_style(plan["style"])
    out = style["output"]
    log(f"Making a quick draft of {name}: {len(plan['segs'])} cuts, {out['width']} x {out['height']}")
    prog = _steps(plan)
    making_it = R.DRAFTS / "making" / name
    shutil.rmtree(making_it, ignore_errors=True)          # what one that was stopped left
    try:
        files, _ = _render(plan, style, trans, prog)
        tmpdir = part_file(making_it / "join")
        _join(files, trans, tmpdir / "draft.mp4", style, tmpdir, prog)
        finishing()
        final = R.draft_video(name)
        try:
            replace_file(tmpdir / "draft.mp4", final)
        except PermissionError as e:
            raise NotBuilt(f"The draft {final.name} is open in another program. Close it there, then try again.", str(e)) from e
        st = final.stat()
        atomic_write_json(R.draft_file(name), {"video": {"size": st.st_size, "mtime": st.st_mtime}, "made_from": made_from,
                                               "width": out["width"], "height": out["height"]})
    finally:
        shutil.rmtree(making_it, ignore_errors=True)
    log(f"Made the draft {final}")
    return final
