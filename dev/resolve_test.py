"""A zip to check the DaVinci Resolve export (bf6/export.py) by hand, in Resolve: no test can.

    python dev/resolve_test.py          -> build/bf6-resolve-test.zip

The timeline is exported by the tool itself from two made clips that show whether it came in right:
the time and frame are on the picture, KILL n shows from the frame of each kill, and audio track N
has N beeps a second. One clip is 60 fps with four audio tracks, the other 30 fps with one. The
paths in it are of C:\\bf6-resolve-test, where the zip is to be unpacked. "B" is the same timeline
with what Resolve might want otherwise done Premiere's way.
"""
from __future__ import annotations

import copy
import csv
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import synthetic as S

REPO = S.REPO
HOME = "C:/bf6-resolve-test"
CLIPS = [("Replay A 60 fps.mp4", 30, ["Full Mix", "Battlefield", "Discord", "Mic"], [(6.0, "M4A1"), (8.5, "M4A1"), (11.0, "M67"), (24.0, "SCW-10")]),
         ("Replay B 30 fps.mp4", 20, [None], [(8.0, "B36A4"), (10.0, "B36A4")])]
# clip, in, out: not in the order they were recorded, and not from round seconds
CUTS = [(1, 5.5, 11.5), (0, 4.25, 12.75), (0, 22.0, 26.0)]
README = """bf6-shorts: does the timeline open right in DaVinci Resolve?

1. Unpack this zip in C:\\ so that you have C:\\bf6-resolve-test\\resolve-test.xml
   (The timeline looks for its clips there. Elsewhere Resolve asks for the folder: pick "clips".)
2. In Resolve, in a new project: File > Import > Timeline, pick resolve-test.xml, OK.
3. Compare with this:

   PICTURE  Three cuts without gaps, 18.5 seconds in all, 1280x720 at 60 fps.
{table}
   MARKERS  Six on the timeline. Go to one (Shift+Down): "KILL n" is on the picture from that frame,
            and not one frame before.

   AUDIO    Four audio tracks. The beeps show in the waveform: track 1 has 1 beep a second, track 2
            has 2, track 3 has 3, track 4 has 4. (Cut 1's recording has one track, with 1 beep.)
            In cuts 2 and 3 only track 2 is on, the one the short uses. The others are gray: select
            one and press D to switch it on, then it sounds as well.

4. All of that right: done. Something not: say what, and import "resolve-test B.xml" the same way.
   There the audio is one channel per track (8 tracks), the markers are on the clips, and the 30 fps
   cut is counted in 60ths. Say which of the three came in right there.

"cuts" holds the other export, one video per cut: they start and end as in the table, and the
last two have the four audio tracks.
"""


def make_clip(path: Path, seconds: float, labels: list):
    sys.path.insert(0, str(REPO))
    from bf6.build import font_path
    n = next(i for i, c in enumerate(CLIPS) if c[0] == path.name)
    fps, kills = (60, 30)[n], CLIPS[n][3]
    order = [(c, t) for c, a, b in CUTS for t, _ in CLIPS[c][3] if a <= t < b]        # numbered as the markers are
    text = lambda t, size, y, more="": (f"drawtext=fontfile='{font_path()}':fontcolor=white:fontsize={size}:x=(w-text_w)/2:y={y}:text='{t}'{more}")  # noqa: E731
    vf = [text(path.stem, 48, 60), text(r"%{pts\:hms}   frame %{n}", 60, 560)]
    for t, weapon in kills:
        vf.append(text(f"KILL {order.index((n, t)) + 1}  {weapon}", 130, "(h-text_h)/2", f":box=1:boxcolor=red:boxborderw=30:enable='between(t,{t - .001:.3f},{t + .75:.3f})'"))
    cmd = [S.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={('0x20304a', '0x3a2a45')[n]}:size=1280x720:rate={fps}:duration={seconds}"]
    for i, _ in enumerate(labels, 1):    # i beeps a second, higher on each track
        cmd += ["-f", "lavfi", "-i", f"aevalsrc='0.4*sin(2*PI*{300 * i}*t)*lt(mod(t*{i},1),{0.12 * i:.2f})':s=48000:d={seconds},pan=stereo|c0=c0|c1=c0"]
    cmd += ["-map", "0:v"] + [x for i in range(len(labels)) for x in ("-map", f"{i + 1}:a")]
    cmd += ["-vf", ",".join(vf), "-c:v", "libx264", "-preset", "medium", "-crf", "24", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k"]
    cmd += [x for i, label in enumerate(labels) if label for x in (f"-metadata:s:a:{i}", f"title={label}")]
    subprocess.run(cmd + [str(path)], check=True)
    os.utime(path, (time.time() - 3600,) * 2)


def other_way(xml: Path, out: Path):
    """resolve-test B.xml: audio tracks by channel, markers on the clips, and every clip counted at the timeline's rate."""
    root = ET.parse(xml).getroot()
    seq = root.find("sequence")
    seq.find("name").text += " B"
    base = int(seq.find("rate/timebase").text)
    video, audio = seq.find("media/video/track"), seq.find("media/audio")
    for it in seq.iter("clipitem"):
        k = base / int(it.find("rate/timebase").text)
        it.find("rate/timebase").text = str(base)
        for tag in ("duration", "in", "out"):
            it.find(tag).text = str(round(int(it.find(tag).text) * k))
    for mk in seq.findall("marker"):
        at = int(mk.find("in").text)
        it = next(i for i in video if int(i.find("start").text) <= at < int(i.find("end").text))
        mk.find("in").text = str(at - int(it.find("start").text) + int(it.find("in").text))
        seq.remove(mk)
        it.append(mk)
    for it in seq.iter("clipitem"):
        for ln in it.findall("link"):
            if ln.find("mediatype").text == "audio":
                right = copy.deepcopy(ln)
                n = int(ln.find("trackindex").text)
                ln.find("trackindex").text, right.find("trackindex").text = str(2 * n - 1), str(2 * n)
                right.find("linkclipref").text += "-right"
                it.append(right)
    for n, track in enumerate(audio.findall("track"), 1):
        right = copy.deepcopy(track)
        for t, ch in ((track, 2 * n - 1), (right, 2 * n)):
            for it in t:
                it.find("sourcetrack/trackindex").text = str(ch)
        for it in right:
            it.set("id", it.get("id") + "-right")
            f = it.find("file")
            for x in list(f):
                f.remove(x)
        audio.insert(list(audio).index(track) + 1, right)
    ET.indent(root)
    out.write_bytes(b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + ET.tostring(root, encoding="utf-8"))


def main():
    root, name = REPO / "build" / "demo" / "resolve-test", "resolve-test"
    S.CLIPS, S.make_clip = CLIPS, make_clip
    S.sandbox(root, short=name)
    with open(root / "moments.csv", newline="", encoding="utf-8") as f:
        moments = list(csv.DictReader(f))
    rows, table, at, n = [], [], 0.0, 0
    for i, (c, a, b) in enumerate(CUTS, 1):
        inside = lambda m: any(a <= float(t) < b for t in m["kill_times"].split(";"))  # noqa: E731
        m = next(m for m in moments if m["clip_name"] == CLIPS[c][0] and inside(m))
        rows.append({"order": i, "moment_id": m["id"], "in": a, "out": b})
        kills = [t for t, _ in CLIPS[c][3] if a <= t < b]
        table.append(f"            Cut {i}: from {at:.2f} s, \"{Path(CLIPS[c][0]).stem}\", its picture starts at 0:{a:05.2f} and ends just before 0:{b:05.2f}; "
                     f"kills at {', '.join(f'{at + t - a:.2f}' for t in kills)} s")
        at, n = at + b - a, n + len(kills)
    with open(root / "shorts" / name / "cutlist.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["order", "moment_id", "in", "out", "transition", "audio", "text"], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    subprocess.run([sys.executable, "-c", f"from bf6 import export as E; E.export('{name}', 'resolve'); E.export('{name}', 'cuts')"],
                   cwd=REPO, env={**os.environ, "BF6_ROOT": str(root)}, check=True)
    top = root / "zip" / "bf6-resolve-test"
    shutil.copytree(root / "clips", top / "clips")
    shutil.copytree(root / "shorts" / name / "cuts", top / "cuts")
    xml = (root / "shorts" / name / f"{name}.xml").read_text(encoding="utf-8")
    here = str(root / "clips").replace("\\", "/").lstrip("/").replace(" ", "%20")
    xml, moved = re.subn(re.escape(f"file://localhost/{here}/"), f"file://localhost/{HOME}/clips/", xml)
    assert moved == len(CLIPS), "the clips' paths weren't found in the timeline"
    (top / f"{name}.xml").write_text(xml, encoding="utf-8", newline="\n")
    other_way(top / f"{name}.xml", top / f"{name} B.xml")
    (top / "READ ME.txt").write_text(README.format(table="\n".join(table)), encoding="utf-8", newline="\r\n")
    out = REPO / "build" / "bf6-resolve-test.zip"
    out.unlink(missing_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(top.rglob("*")):
            z.write(p, p.relative_to(top.parent))
    print(f"{out} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
