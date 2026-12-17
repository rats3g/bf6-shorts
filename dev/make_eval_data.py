"""Builds the detection regression data (maintainers only; others download it, see
dev/eval_detection.py).

    python dev/make_eval_data.py [--find D:/Clips ...] [--version 1]

For each clip in tests/eval/clips.csv it writes a "feed-only" copy: the original frame size
with everything but the kill-feed corner blacked out, 3 frames per second (what detection
samples), no audio. That keeps what detection sees and shrinks a 2.4 GB recording to ~8 MB.
With each player's name templates it is zipped to build/eval-data/bf6-eval-v<N>.zip; the
script prints its SHA-256 for tests/eval/data.json.

Clips are looked up by file name in the --find folders, the clip_sources of config.yaml and
the paths in clips.json.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from bf6.detect import feed_rect, iter_feed  # noqa: E402
from bf6.util import find_tool  # noqa: E402

CLIPS = REPO / "tests" / "eval" / "clips.csv"
OUT = REPO / "build" / "eval-data"
CRF = 18   # CRF 23 is 40% smaller but costs icon/text match confidence


def feed_only(src: Path, dst: Path, w: int, h: int):
    """Encodes exactly the samples detection reads (bf6/detect.py iter_feed: 3 per second,
    the feed corner), back in place on a black frame of the original size."""
    x0, y0, cw, ch = feed_rect(w, h)
    dst.parent.mkdir(parents=True, exist_ok=True)
    enc = subprocess.Popen([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
                            "-s", f"{cw}x{ch}", "-r", "3", "-i", "-", "-vf", f"pad={w}:{h}:{x0}:{y0}:black",
                            "-c:v", "libx264", "-preset", "slow", "-crf", str(CRF), "-pix_fmt", "yuv420p",
                            "-movflags", "+faststart", str(dst)], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    n = 0
    for _, crop in iter_feed(str(src), w, h, 3):
        enc.stdin.write(crop.tobytes())
        n += 1
    enc.stdin.close()
    err = enc.stderr.read().decode(errors="replace")
    if enc.wait() or not n:
        raise RuntimeError(f"encoding {src} failed:\n{err[-1500:]}")


def probe(p: Path) -> tuple[int, int]:
    out = subprocess.run([find_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height", "-of", "csv=p=0", str(p)], capture_output=True, text=True).stdout
    w, h = out.strip().split(",")[:2]
    return int(w), int(h)


def locate(names: set[str], finds: list[Path]) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for e in (json.loads((REPO / "clips.json").read_text(encoding="utf-8")) if (REPO / "clips.json").exists() else {}).values():
        if e.get("name") in names and Path(e.get("path", "")).exists():
            found.setdefault(e["name"], Path(e["path"]))
    for d in finds:
        for p in d.rglob("*"):
            if p.name in names:
                found.setdefault(p.name, p)
    return found


def name_templates(player: str) -> list[Path]:
    from bf6 import names
    return [Path(p) for p in names.available(player).values()]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--find", type=Path, action="append", default=[], help="folder to look for the clips in")
    ap.add_argument("--names", type=Path, action="append", default=[],
                    help="extra folder with <player>_<height>.png name templates")
    ap.add_argument("--version", type=int, default=1)
    a = ap.parse_args()

    with open(CLIPS, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    root = OUT / f"bf6-eval-v{a.version}"
    if root.exists():
        shutil.rmtree(root)
    src = locate({r["clip"] for r in rows}, a.find)
    missing = sorted({r["clip"] for r in rows} - set(src))
    if missing:
        sys.exit("Not found (use --find): " + ", ".join(missing))
    manifest = {"version": a.version, "players": {}}
    for r in rows:
        p = src[r["clip"]]
        w, h = probe(p)
        dst = root / r["player"] / "clips" / (Path(r["clip"]).stem + ".mp4")
        print(f"{r['player']}: {r['clip']} ({w}x{h})", flush=True)
        feed_only(p, dst, w, h)
        manifest["players"].setdefault(r["player"], {"clips": [], "names": []})["clips"].append(dst.name)
    for player, info in manifest["players"].items():
        tpls = [t for t in name_templates(player)]
        for d in a.names:
            tpls += [p for p in d.glob(f"{player}_*.png") if not p.stem.endswith("_check")]
        if not tpls:
            sys.exit(f"No name templates for {player}: run  run.py find-name  or pass --names")
        for t in tpls:
            (root / player / "names").mkdir(parents=True, exist_ok=True)
            shutil.copy2(t, root / player / "names" / t.name)
            info["names"].append(t.name)
        info["names"] = sorted(set(info["names"]))
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    z = Path(shutil.make_archive(str(root), "zip", OUT, root.name))
    sha = hashlib.sha256(z.read_bytes()).hexdigest()
    print(f"\n{z} ({z.stat().st_size / 2**20:.0f} MB)\nsha256 {sha}")


if __name__ == "__main__":
    main()
