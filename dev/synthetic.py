"""A small synthetic library for tests and demos: no real clips needed.

    sandbox(root) -> root/ with config.yaml, recipes/, styles/, clips/ (test-pattern videos
    with named audio tracks), clips.json, kills.csv, moments.csv, previews and a short.

Detection can't find kills in a test pattern, so kills.csv is written directly; everything
else (inventory, moments, previews, the short) is made by the tool itself, run with
BF6_ROOT=root so it never touches the real data next to run.py.
"""
from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# name, seconds, audio track labels (one sine tone each), kills as (time, weapon)
CLIPS = [
    ("Replay 2026-12-15 21-46-58.mp4", 60, ["Full Mix", "Battlefield", "Discord", "Mic"],
     [(10.0, "M4A1"), (12.5, "M4A1"), (15.0, "M67"), (40.0, "SCW-10")]),
    ("Replay 2026-12-15 22-07-53.mp4", 45, [None],
     [(20.0, "B36A4"), (22.0, "B36A4"), (24.0, "B36A4"), (26.0, "M4A1")]),
]
SHORT = "demo"
CONFIG = """# Synthetic sandbox (dev/synthetic.py)
clip_sources: [clips/]
player_name: Tester
audio_tracks: [Battlefield]
"""


def ffmpeg() -> str:
    sys.path.insert(0, str(REPO))
    from bf6.util import find_tool
    return find_tool("ffmpeg")


def make_clip(path: Path, seconds: float, labels: list[str | None]):
    """A test-pattern video with one sine-tone audio track per label (None: no title)."""
    cmd = [ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration={seconds}"]
    for i, _ in enumerate(labels):
        cmd += ["-f", "lavfi", "-i", f"sine=frequency={330 + 110 * i}:sample_rate=48000:duration={seconds}"]
    cmd += ["-map", "0:v"] + [x for i in range(len(labels)) for x in ("-map", f"{i + 1}:a")]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "35", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "64k"]
    for i, label in enumerate(labels):
        if label:
            cmd += [f"-metadata:s:a:{i}", f"title={label}"]
    subprocess.run(cmd + [str(path)], check=True)


def tool(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    """Runs run.py with BF6_ROOT=root."""
    env = {**os.environ, "BF6_ROOT": str(root), "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([sys.executable, str(REPO / "run.py"), *args], env=env, capture_output=True,
                       text=True, encoding="utf-8")
    if check and p.returncode:
        raise RuntimeError(f"run.py {' '.join(args)} failed:\n{p.stdout}\n{p.stderr}")
    return p


def sandbox(root: Path, short: str = SHORT, recipe: str = "all") -> Path:
    root = Path(root)
    if root.exists():
        shutil.rmtree(root)
    (root / "clips").mkdir(parents=True)
    (root / "config.yaml").write_text(CONFIG, encoding="utf-8")
    for d in ("recipes", "styles"):
        shutil.copytree(REPO / d, root / d)
    for name, secs, labels, _ in CLIPS:
        make_clip(root / "clips" / name, secs, labels)
    tool(root, "--stage", "1")

    clips = json.loads((root / "clips.json").read_text(encoding="utf-8"))
    by_name = {e["name"]: cid for cid, e in clips.items()}
    sys.path.insert(0, str(REPO))
    from bf6.kills import FIELDS
    rows = []
    for name, _, _, kills in CLIPS:
        cid = by_name[name]
        for t, weapon in kills:
            rows.append({"clip": cid, "timestamp": f"{t:.2f}", "recorded_at": clips[cid]["recorded_at"],
                         "weapon": weapon, "method": "template", "confidence": "0.90", "manual": "false",
                         "victim": "", "detect_conf": "0.90", "weapon_text": ""})
        # Mark the clip analysed, so a full run doesn't try to detect kills (or deaths: none,
        # so each clip is one life) in a test pattern.
        clips[cid]["stages"] = {"detect": {"done": "synthetic", "kills": len(kills), "deaths": 0, "spawns": []},
                                "weapons": {"done": "synthetic"}}
    with open(root / "kills.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    (root / "clips.json").write_text(json.dumps(clips, indent=2), encoding="utf-8")
    tool(root, "--stage", "4")
    tool(root, "--stage", "6")
    tool(root, "new", short, "--from", recipe)
    return root


if __name__ == "__main__":
    out = sandbox(Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "build" / "demo" / "synthetic")
    print(f"Synthetic sandbox ready: {out}")
