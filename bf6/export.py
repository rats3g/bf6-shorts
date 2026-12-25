"""Going on with a short in a video editor (the review page's Export button, bf6/home.py).

resolve  shorts/<name>/<name>.xml: a timeline for DaVinci Resolve. The cuts in order and trimmed,
         linked to the original recordings, every audio track of them, and a marker at each kill.
cuts     shorts/<name>/cuts/01 triple M4A1.mp4, ...: one video per cut, the recording's full picture
         and every audio track, no texts or transitions.
A cut without its quiet parts is one video, and as many clips on the timeline as it has parts.

The timeline is Final Cut Pro 7 XML ("xmeml"), one of the formats Resolve's manual names for File >
Import > Timeline. Not FCPXML: Resolve puts its audio on tracks by role, and can merge ours. Not EDL:
one video track, and no file paths. Two things no manual says, from what others report of Resolve
(dev/resolve_test.py makes a zip to check them there by hand):
  - an audio clip's sourcetrack/trackindex is the recording's audio track (1 = the first), whatever
    its channels: so one audio clip per track, not one per channel as Premiere has it;
  - in and out count frames of the recording at its own rate, start and end those of the timeline.

export.json in the short's folder: what was exported last, so that a next export takes away videos
of cuts that are gone (only files still as they were written). The video of a cut that can't be made any
more (its recording was deleted) stays: it may be the only one there is.
"""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from urllib.parse import quote

from . import audio as A
from . import build as B
from . import kills as K
from . import shorts as R
from .inventory import ffprobe, load_clips
from .moments import load as load_moments
from .moments import with_streaks
from .util import (WORK, CommandFailed, Progress, atomic_write_bytes, atomic_write_json, find_tool, load_config, log,
                   part_file, read_json, replace_file, run)

KINDS = ("resolve", "cuts")
CRF = "16"          # finer than a short's own cuts (18): these are rendered again by the editor
RATES = [Fraction(n * 1000, 1001) for n in (24, 30, 60, 120)] + [Fraction(n) for n in (24, 25, 30, 48, 50, 60, 100, 120, 144, 240)]
NAME_MAX = 100      # of a video's name: a whole streak can have many weapons


# ---------------------------------------------------------------- the cuts
def frame_rate(stream: dict) -> Fraction:
    """A recording's frame rate. Recorders write 59.98 for 60, and one that skips frames averages
    less than it aims for (r_frame_rate): editors want the rate that was meant."""
    def read(key):
        try:
            return Fraction(stream.get(key) or 0)
        except (ValueError, ZeroDivisionError):
            return Fraction(0)
    def near(got, off, rates=RATES):
        r = min(rates, key=lambda r: abs(r - got))
        return r if abs(r - got) <= r * off else None
    avg, aim = read("avg_frame_rate"), read("r_frame_rate")
    exact = Fraction(4, 10000)            # 59.94 and 60 are 0.1% apart
    if near(aim, exact) and abs(avg - aim) <= aim / 50:
        return near(aim, exact)
    whole = [r for r in RATES if r.denominator == 1]
    return near(avg, exact) or near(avg, Fraction(1, 100), whole) or near(aim, exact) or Fraction(max(1, round(avg or aim or 30)))


def recording(path: Path) -> dict:
    """What an editor has to know of a recording."""
    pr = ffprobe(path)
    streams = pr.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    tags = [s.get("tags") or {} for s in streams] + [(pr.get("format") or {}).get("tags") or {}]
    return {"path": path, "width": int(v.get("width") or 1920), "height": int(v.get("height") or 1080), "rate": frame_rate(v),
            "duration": float((pr.get("format") or {}).get("duration") or 0), "deep": "10" in (v.get("pix_fmt") or ""),
            "timecode": next((t["timecode"] for t in tags if t.get("timecode")), "00:00:00:00"),
            "audio": [{"channels": int(s.get("channels") or 2), "rate": int(s.get("sample_rate") or 48000)}
                      for s in streams if s.get("codec_type") == "audio"],
            "labels": [t["label"] for t in A.tracks(str(path))]}


def _weapons(m: dict) -> list[str]:
    return [w for w in re.split(r"; ?", m["weapons"]) if w and w != "unknown"]


def cuts_of(name: str) -> tuple[list[dict], list[dict]]:
    """(the short's cuts that can be exported, in order; those left out: [{"n", "why", "id" (the moment)}]). "n" is a
    cut's place in the cut list, from 1: the parts of a cut without its quiet parts have the same. Unlike
    a build, a cut of a missing recording can't be made from what was rendered of it before: that isn't
    the full picture."""
    cutlist = R.load_short(name)["cutlist"]
    if not cutlist:
        raise SystemExit(f"The cut list of {name!r} is empty: accept some moments first.")
    moments, clips, default_audio = with_streaks(load_moments()), load_clips(), load_config().get("audio_tracks")
    weapons = {K.key(r): (r.get("weapon") or "").strip() for r in K.load()}
    files: dict[str, dict] = {}
    cuts, out = [], {}
    rows = R.numbered(cutlist)
    for n, r in rows:
        m = moments.get(r["moment_id"])
        if not m:
            out[n] = ("its moment no longer exists", r["moment_id"])
            continue
        info = clips.get(m["clip"], {})
        path = Path(os.path.abspath(info.get("path") or "."))       # (not resolve: it makes a mapped drive's a network path)
        if info.get("missing") or not path.is_file():
            out[n] = ("its recording is missing", r["moment_id"])
            continue
        if m["clip"] not in files:
            files[m["clip"]] = recording(path)
        a, b = float(r["in"]), float(r["out"])
        kills = [(t, weapons.get(f"{m['clip']}@{t:.2f}", "")) for t in map(float, m["kill_times"].split(";")) if a <= t < b]
        cuts.append({"n": n, "of": rows[-1][0], "id": m["id"], "label": m["label"],
                     "weapons": _weapons(m), "in": a, "out": b, "kills": kills,
                     "file": files[m["clip"]], "audio": A.resolve(str(path), r.get("audio") or default_audio)[0]})
    if not cuts:
        whys = {why for why, _ in out.values()}
        raise SystemExit("Nothing to export: " + ("the recordings of all cuts are missing." if whys == {"its recording is missing"}
                                                  else "none of the cuts can be made."))
    return cuts, [{"n": n, "why": why, "id": id_} for n, (why, id_) in out.items()]


@contextmanager
def explained(what: str, seg: dict | None = None):
    """build.explained, with its advice for an export."""
    try:
        with B.explained(what, seg):
            yield
    except B.NotBuilt as e:
        text = str(e.code).replace("then build again", "then export again").replace("to build the rest", "to export the rest")
        raise B.NotBuilt(text, e.details, e.cut) from e


def put(tmp: Path, dst: Path):
    try:
        replace_file(tmp, dst)
    except PermissionError as e:
        raise B.NotBuilt(f"{dst.name} is open in another program. Close it there, then export again.", str(e)) from e


# ---------------------------------------------------------------- the timeline
def _add(parent, tag: str, text=None, **attrs):
    e = ET.SubElement(parent, tag, {k: str(v) for k, v in attrs.items()})
    if text is not None:
        e.text = str(text)
    return e


def _rate(parent, rate: Fraction):
    r = _add(parent, "rate")
    _add(r, "timebase", round(rate))
    _add(r, "ntsc", "TRUE" if rate.denominator == 1001 else "FALSE")


def _timecode(parent, text: str, rate: Fraction):
    t = _add(parent, "timecode")
    _rate(t, rate)
    _add(t, "string", text)
    if text == "00:00:00:00":
        _add(t, "frame", 0)
    _add(t, "displayformat", "DF" if ";" in text else "NDF")


def path_url(path) -> str:
    """file://localhost/C:/Videos/My%20clip.mp4; file://server/share/... for a network path."""
    p = str(path).replace("\\", "/")
    return (f"file:{quote(p, safe='/')}" if p.startswith("//") else f"file://localhost/{quote(p.lstrip('/'), safe='/:')}")


def _file(parent, f: dict, fid: str, told: set):
    """A recording: all about it the first time, then only its id."""
    e = _add(parent, "file", id=fid)
    if fid in told:
        return
    told.add(fid)
    _add(e, "name", f["path"].name)
    _add(e, "pathurl", path_url(f["path"]))
    _rate(e, f["rate"])
    _add(e, "duration", int(f["duration"] * f["rate"]))
    _timecode(e, f["timecode"], f["rate"])
    media = _add(e, "media")
    sc = _add(_add(media, "video"), "samplecharacteristics")
    _rate(sc, f["rate"])
    _add(sc, "width", f["width"])
    _add(sc, "height", f["height"])
    _add(sc, "pixelaspectratio", "square")
    for s in f["audio"]:
        a = _add(media, "audio")
        sc = _add(a, "samplecharacteristics")
        _add(sc, "depth", 16)
        _add(sc, "samplerate", s["rate"])
        _add(a, "channelcount", s["channels"])


def timeline_xml(title: str, cuts: list[dict]) -> bytes:
    """The timeline. Its size and rate are those of most of the footage. An audio track the short
    doesn't use (its Discord, say) is there too, but off."""
    secs: Counter = Counter()
    for c in cuts:
        secs[c["file"]["width"], c["file"]["height"], c["file"]["rate"]] += c["out"] - c["in"]
    W, H, rate = secs.most_common(1)[0][0]

    root = ET.Element("xmeml", version="5")
    seq = _add(root, "sequence", id="sequence-1")
    _add(seq, "name", title)
    length = _add(seq, "duration")
    _rate(seq, rate)
    _timecode(seq, "00:00:00:00", rate)
    media = _add(seq, "media")
    video = _add(media, "video")
    sc = _add(_add(video, "format"), "samplecharacteristics")
    _rate(sc, rate)
    _add(sc, "width", W)
    _add(sc, "height", H)
    _add(sc, "pixelaspectratio", "square")
    vtrack = _add(video, "track")
    audio = _add(media, "audio")
    _add(audio, "numOutputChannels", 2)
    sc = _add(_add(audio, "format"), "samplecharacteristics")
    _add(sc, "depth", 16)
    _add(sc, "samplerate", 48000)
    atracks = [_add(audio, "track") for _ in range(max(len(c["file"]["audio"]) for c in cuts))]

    ids: dict[Path, str] = {}
    told: set[str] = set()
    counts = [0] * len(atracks)
    pos = kill_no = 0
    for i, c in enumerate(cuts, 1):
        f = c["file"]
        fid = ids.setdefault(f["path"], f"file-{len(ids) + 1}")
        n = max(1, round((c["out"] - c["in"]) * rate))                 # frames on the timeline
        first = round(c["in"] * f["rate"])                             # frames in the recording
        last = first + (n if f["rate"] == rate else max(1, round((c["out"] - c["in"]) * f["rate"])))
        parts = [("video", 1, vtrack, i)]
        for k in range(len(f["audio"])):
            counts[k] += 1
            parts.append(("audio", k + 1, atracks[k], counts[k]))
        item_id = lambda kind, k: f"cut-{i}-{kind}-{k}"  # noqa: E731
        for kind, k, track, _ in parts:
            it = _add(track, "clipitem", id=item_id(kind, k))
            _add(it, "name", f["path"].name)
            _add(it, "enabled", "TRUE" if kind == "video" or k in c["audio"] else "FALSE")
            _add(it, "duration", int(f["duration"] * f["rate"]))
            _rate(it, f["rate"])
            _add(it, "start", pos)
            _add(it, "end", pos + n)
            _add(it, "in", first)
            _add(it, "out", last)
            _file(it, f, fid, told)
            if kind == "audio":
                src = _add(it, "sourcetrack")
                _add(src, "mediatype", "audio")
                _add(src, "trackindex", k)
            for lkind, lk, _, clipindex in parts:
                ln = _add(it, "link")
                _add(ln, "linkclipref", item_id(lkind, lk))
                _add(ln, "mediatype", lkind)
                _add(ln, "trackindex", lk)
                _add(ln, "clipindex", clipindex)
        for t, weapon in c["kills"]:
            kill_no += 1
            mk = _add(seq, "marker")
            _add(mk, "name", f"Kill {kill_no}" + (f": {weapon}" if weapon else ""))
            _add(mk, "comment", f"Cut {c['n']}, {c['label']}")
            _add(mk, "in", min(pos + n - 1, pos + max(0, round((Fraction(t) - first / f["rate"]) * rate))))
            _add(mk, "out", -1)
        pos += n
    length.text = str(pos)
    ET.indent(root)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + ET.tostring(root, encoding="utf-8") + b"\n"


def track_names(cuts: list[dict]) -> str:
    """"1 Full Mix, 2 Battlefield": what is on the audio tracks, when all recordings that name theirs agree."""
    named = {tuple(c["file"]["labels"]) for c in cuts if any(c["file"]["labels"])}
    if len(named) != 1:
        return ""
    return ", ".join(f"{i} {x}" if x else str(i) for i, x in enumerate(named.pop(), 1))


# ---------------------------------------------------------------- one video per cut
def video_name(c: dict) -> str:
    """"01 triple M4A1.mp4": the cut's place in the cut list, its moment and weapons."""
    text = " ".join(x for x in (c["label"], ", ".join(c["weapons"])) if x)
    text = re.sub(r'[\\/:*?"<>|~\x00-\x1f]', "_", text)[:NAME_MAX].rstrip(" .,")
    return f"{c['n']:0{max(2, len(str(c['of'])))}d} {text}.mp4"


def whole_cuts(cuts: list[dict]) -> list[dict]:
    """cuts_of's cuts, with those of one number (a cut without its quiet parts) as one: "parts" has the (in, out) of each."""
    out: dict[int, dict] = {}
    for c in cuts:
        was = out.get(c["n"], {**c, "parts": []})
        out[c["n"]] = {**was, "out": c["out"], "parts": [*was["parts"], (c["in"], c["out"])]}
    return list(out.values())


def seconds(c: dict) -> float:
    return sum(b - a for a, b in c["parts"])


def render_cut(c: dict, dst: Path):
    """The cut as recorded: size, frame rate (made even) and audio tracks with their names, its parts one after
    the other. Encoded again, as a copy could only start at a keyframe; 10-bit (HDR) recordings stay that."""
    f, parts = c["file"], c["parts"]
    codec = (["-c:v", "libx265", "-pix_fmt", "yuv420p10le", "-tag:v", "hvc1", "-x265-params", "log-level=error"] if f["deep"]
             else ["-c:v", "libx264", "-pix_fmt", "yuv420p"])
    cmd = [find_tool("ffmpeg"), "-v", "error", "-y", "-nostdin"]
    for a, b in parts:
        cmd += ["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", f["path"]]
    if len(parts) == 1:
        cmd += ["-map", "0:v:0", "-map", "0:a?"]
    else:
        tracks = range(len(f["audio"]))
        cmd += ["-filter_complex", "".join(f"[{i}:v:0]" + "".join(f"[{i}:a:{k}]" for k in tracks) for i in range(len(parts)))
                + f"concat=n={len(parts)}:v=1:a={len(tracks)}[v]" + "".join(f"[a{k}]" for k in tracks),
                "-map", "[v]", *(x for k in tracks for x in ("-map", f"[a{k}]"))]
    cmd += ["-map_chapters", "-1", "-t", f"{seconds(c):.3f}", "-r", str(f["rate"]), *codec,
            "-preset", "medium", "-crf", CRF, "-c:a", "aac", "-b:a", "256k"]
    for i, label in enumerate(f["labels"]):       # ffmpeg reads an mp4's track names, but doesn't write them again
        if label:
            cmd += [f"-metadata:s:a:{i}", f"title={label}"]
    cmd += ["-movflags", "+faststart", dst]
    p = run(cmd)
    if not B.has_picture(dst):       # the recording has nothing there: no error for ffmpeg
        raise CommandFailed([str(x) for x in cmd], p.returncode, p.stderr.decode("utf-8", "replace") + B.NO_PICTURE)


# ---------------------------------------------------------------- exporting
def record_file(name: str) -> Path:
    return R.short_dir(name) / "export.json"


def last(name: str) -> dict:
    """{kind: {"made" (time), "files": [{"file" (in the short's folder), "size", "mtime", "moment" (of a cut's video)}]}}"""
    try:
        got = read_json(record_file(name), {})
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


def _as_written(d: Path, x: dict) -> bool:
    try:
        st = (d / x["file"]).stat()
    except OSError:
        return False
    return (st.st_size, st.st_mtime) == (x["size"], x["mtime"])


def made(name: str) -> dict:
    """When each kind was last exported, if any of it is still there."""
    d, was = R.short_dir(name), last(name)
    return {k: was[k]["made"] if k in was and any((d / x["file"]).is_file() for x in was[k]["files"]) else None for k in KINDS}


def _written(d: Path, f: Path, moment: str = "") -> dict:
    st = f.stat()
    return {"file": f.relative_to(d).as_posix(), "size": st.st_size, "mtime": st.st_mtime, **({"moment": moment} if moment else {})}


def _stays(name: str, left_out: list[dict], new: set[str]) -> list[dict]:
    """The videos that the export before made of the cuts that are left out now, as `last` has them. One whose name the
    new export needs (`new`) gets another first."""
    d, of = R.short_dir(name), {x["id"]: x["n"] for x in reversed(left_out)}
    called = {video_name({"n": 0, "of": 0, "label": m["label"], "weapons": _weapons(m)})[3:] for m in load_moments() if m["id"] in of}
    out = []
    for x in (last(name).get("cuts") or {}).get("files", []):
        f = d / x["file"]
        # Releases up to v0.15 didn't note whose video it is: there its name tells, unless another gets that now.
        mine = x["moment"] in of if x.get("moment") else f.name not in new and f.name.partition(" ")[2] in called
        if not mine or not _as_written(d, x):
            continue
        if f.name in new:
            stem = re.sub(r"^\d+", lambda m: str(of[x["moment"]]).zfill(len(m[0])), f.stem)
            to = next(g for i in range(1, 1000) if not (g := f.with_name(f"{stem}{f' ({i})' if i > 1 else ''}.mp4")).exists() and g.name not in new)
            put(f, to)
            f = to
        out.append({**x, "file": f.relative_to(d).as_posix()})
    return out


def _record(name: str, kind: str, files: list[dict]):
    """Notes what there is of an export now, and takes away what the export before had made and isn't in it,
    unless it was changed since."""
    d, was, now = R.short_dir(name), last(name), list(files)
    for x in (was.get(kind) or {}).get("files", []):
        if x["file"] not in {y["file"] for y in now} and _as_written(d, x):
            try:
                (d / x["file"]).unlink()
            except OSError:         # open somewhere: next time
                now.append(x)
    atomic_write_json(record_file(name), {**was, kind: {"made": datetime.now().isoformat(timespec="seconds"), "files": now}})


def export(name: str, kind: str) -> dict:
    """Exports the short as it is now; returns {"file" (what to show, in the short's folder), "files"
    (how many), "left_out", "tracks"}."""
    if kind not in KINDS:
        raise SystemExit(f"Unknown export {kind!r}")
    cuts, left_out = cuts_of(name)
    for x in left_out:
        log(f"  warning: cut {x['n']} left out: {x['why']}")
    d = R.short_dir(name)
    if kind == "resolve":
        dst = d / f"{name}.xml"
        with explained("The timeline couldn't be written"):
            try:
                atomic_write_bytes(dst, timeline_xml(name, cuts))
            except PermissionError as e:
                raise B.NotBuilt(f"{dst.name} is open in another program. Close it there, then export again.", str(e)) from e
        files, there = [_written(d, dst)], []
    else:
        files, there = _videos(name, cuts, left_out)
    _record(name, kind, [*files, *there])
    if there:
        still = {x.get("moment") for x in there}
        left_out = [{**x, "why": x["why"] + (", but its video from before stays" if x["id"] in still else "")} for x in left_out]
    show = files[0]["file"] if kind == "resolve" else "cuts"
    log(f"Exported {d / show} ({len(whole_cuts(cuts))} cuts)")
    return {"file": show, "files": len(files), "left_out": [{"n": x["n"], "why": x["why"]} for x in left_out],
            "tracks": track_names(cuts) if kind == "resolve" else ""}


def _videos(name: str, cuts: list[dict], left_out: list[dict]) -> tuple[list[dict], list[dict]]:
    """Renders them all, then puts them in place: one that fails leaves the export before as it was. Returns
    (these, those of `left_out` that are still there), as `last` has them."""
    cuts = whole_cuts(cuts)
    log(f"Exporting {name}: {len(cuts)} cuts")
    prog = Progress(sum(map(seconds, cuts)))
    B.clear_unfinished(name)                    # in the build's folder: they take turns, and disk clean-up knows it
    tmpdir = part_file(WORK / "build" / name / "cuts")
    tmpdir.mkdir(parents=True, exist_ok=True)
    try:
        done = []
        for i, c in enumerate(cuts, 1):
            file = video_name(c)
            cut = B.cut_named({"n": c["n"], "src": c["file"]["path"], "id": c["id"], "in": c["in"], "out": c["out"],
                               "label": c["label"], "weapons": ", ".join(c["weapons"])})
            with explained(f"{cut['name']} couldn't be made", cut):
                render_cut(c, tmpdir / file)
            left = prog.step(seconds(c))
            log(f"  cut {i}/{len(cuts)}: {file}" + (f", {left}" if left else ""))
            done.append((file, c["id"]))
        folder = R.short_dir(name) / "cuts"
        folder.mkdir(exist_ok=True)
        there = _stays(name, left_out, {file for file, _ in done})
        for file, _ in done:
            put(tmpdir / file, folder / file)
        return [_written(folder.parent, folder / file, moment) for file, moment in done], there
    finally:
        B.clear_unfinished(name)
