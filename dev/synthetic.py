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
import time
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


def make_clip(path: Path, seconds: float, labels: list[str | None], crf: int = 35):
    """A test-pattern video with one sine-tone audio track per label (None: no title)."""
    cmd = [ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration={seconds}"]
    for i, _ in enumerate(labels):
        cmd += ["-f", "lavfi", "-i", f"sine=frequency={330 + 110 * i}:sample_rate=48000:duration={seconds}"]
    cmd += ["-map", "0:v"] + [x for i in range(len(labels)) for x in ("-map", f"{i + 1}:a")]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "64k"]
    for i, label in enumerate(labels):
        if label:
            cmd += [f"-metadata:s:a:{i}", f"title={label}"]
    subprocess.run(cmd + [str(path)], check=True)
    os.utime(path, (time.time() - 3600,) * 2)      # a file changed just now counts as still being written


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


# The kills unnamed_kills() leaves without a name: the shipped icon each shows, by weapon.
UNNAMED = {"B36A4": ["B36A4 (3).png", "B36A4 (2).png", "B36A4 (4).png"], "M4A1": ["M4A1.png", "M4A1 (2).png", "M4A1 (3).png"],
           "M67": ["Grenade.png"], "SCW-10": ["SCW-10 (2).png"]}


def unnamed_kills(root: Path):
    """For the kill page: every kill of the sandbox without a weapon name, showing a real icon, in
    groups of look-alikes. The other shipped icons are saved ones, but none that would name a kill
    already (B36A4's and SCW-10's)."""
    sys.path.insert(0, str(REPO))
    from bf6.kills import FIELDS, key
    with open(root / "kills.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    clips = json.loads((root / "clips.json").read_text(encoding="utf-8"))
    used = {i for icons in UNNAMED.values() for i in icons}
    (root / "icons").mkdir(exist_ok=True)
    for p in (REPO / "icons").glob("*.png"):
        if p.name not in used and not p.name.startswith(("B36A4", "SCW-10")):
            shutil.copy2(p, root / "icons" / p.name)
    groups = []
    for n, (weapon, icons) in enumerate(UNNAMED.items(), 1):
        mine = [r for r in rows if r["weapon"] == weapon]
        for r, icon in zip(mine, icons, strict=True):
            name = f"{float(r['timestamp']):08.2f}"
            for kind in ("crops", "lines"):
                (root / "work" / kind / r["clip"]).mkdir(parents=True, exist_ok=True)
                shutil.copy2(REPO / "icons" / icon, root / "work" / kind / r["clip"] / f"{name}.png")
            snap = root / "work" / "snaps" / r["clip"] / f"{name}.jpg"
            snap.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run([ffmpeg(), "-v", "error", "-y", "-ss", r["timestamp"], "-i", str(root / "clips" / clips[r["clip"]]["name"]),
                            "-frames:v", "1", str(snap)], check=True)
        keys = [key(r) for r in mine]
        groups.append({"id": f"group_{n:02d}", "size": len(keys), "members": keys, "rep": keys[0], "proposal": "", "why": ""})
    for r in rows:
        r.update(weapon="", method="")
    with open(root / "kills.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    (root / "work" / "kills_auto.json").unlink(missing_ok=True)      # not hand edits
    (root / "work" / "groups").mkdir(parents=True, exist_ok=True)
    (root / "work" / "groups" / "groups.json").write_text(json.dumps(groups), encoding="utf-8")


def two_spellings(root: Path):
    """For the weapons page: B36A4 under two names. Two of its three kills (one named by hand) and
    three of its icons are "B36", which a recipe and a short pick; the other shipped icons are there."""
    sys.path.insert(0, str(REPO))
    from bf6.kills import FIELDS
    (root / "icons").mkdir(exist_ok=True)
    for p in (REPO / "icons").glob("*.png"):
        shutil.copy2(p, root / "icons" / p.name)
    for n, k in enumerate((2, 3, 4), 1):
        (root / "icons" / f"B36A4 ({k}).png").rename(root / "icons" / ("B36.png" if n == 1 else f"B36 ({n}).png"))
    with open(root / "kills.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    mine = [r for r in rows if r["weapon"] == "B36A4"]
    mine[0].update(weapon="B36", method="manual", manual="true", confidence="1.00")
    mine[1].update(weapon="B36")
    with open(root / "kills.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    (root / "work" / "kills_auto.json").unlink(missing_ok=True)      # not hand edits
    text = (root / "recipes" / "all.yaml").read_text(encoding="utf-8")
    (root / "recipes" / "rifles.yaml").write_text(text.replace("weapons: any ", "weapons: [B36, M4A1] "), encoding="utf-8")
    tool(root, "--stage", "4")
    tool(root, "new", "b36-only", "--from", "all", "--weapon", "B36")


if __name__ == "__main__":
    out = sandbox(Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "build" / "demo" / "synthetic")
    print(f"Synthetic sandbox ready: {out}")
