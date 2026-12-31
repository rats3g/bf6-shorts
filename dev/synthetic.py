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
game_process: bf6-test-game.exe      # not the real one: a test may run while its owner plays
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


def fake_speech(home: Path) -> Path:
    """A stand-in for the speech model and its program (bf6/speech.py): for BF6_SPEECH, so that nothing is downloaded. It
    "hears" the pitch of a track's tone, so what a line says tells which track was listened to: at 1 s and every 5 s from there."""
    from bf6 import speech as SP
    pkg = home / f"engine-{SP.VERSION}" / "transcribe_cpp"
    pkg.mkdir(parents=True)
    (home / SP.MODEL).write_text("no model", encoding="utf-8")
    (pkg / "__init__.py").write_text('''import types
import numpy as np


class Model:
    def __init__(self, path, backend="auto"):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def supports(self, what):
        return what == "vocabulary"

    def session(self, n_threads=0):
        return Session()


class Session(Model):
    def __init__(self):
        pass

    def run(self, pcm, vocabulary=()):
        x = pcm[:16000]
        hz = int(np.abs(np.fft.rfft(x)).argmax() * 16000 / len(x) + 0.5)
        words = []
        for at in range(1, int(len(pcm) / 16000) - 1, 5):
            for i, w in enumerate(["Tone", "of", str(hz), "hertz."]):
                words.append(types.SimpleNamespace(t0_ms=at * 1000 + i * 300, t1_ms=at * 1000 + i * 300 + 250, text=w))
        return types.SimpleNamespace(words=words, text=" ".join(w.text for w in words))
''', encoding="utf-8")
    return home


def fake_voices(home: Path) -> Path:
    """A stand-in for the model that hears voices and its program (bf6/voices.py): for BF6_VOICES, so that nothing is downloaded.
    To it, everything from 500 to 600 Hz is a voice: the tone of make_clip's third track (550 Hz, Discord). Files beside it: "fails"
    makes it fail, "slow" has the seconds it takes, and runs.txt gets a line each time."""
    from bf6 import voices as V
    pkg = home / f"engine-{V.VERSION}" / "onnxruntime"
    pkg.mkdir(parents=True)
    (home / V.MODEL).write_text("no model", encoding="utf-8")
    (pkg / "__init__.py").write_text('''import time, types
from pathlib import Path
import numpy as np
here = Path(__file__).parent


class SessionOptions:
    pass


def disable_telemetry_events():
    pass


def get_available_providers():
    return ["DmlExecutionProvider", "CPUExecutionProvider"]


class InferenceSession:
    def __init__(self, path, options, providers):
        with open(here / "runs.txt", "a") as f:
            f.write(("card" if len(providers) > 1 else "processor") + "\\n")
        if (here / "fails").exists() and (len(providers) > 1 or (here / "fails").read_text() == "always"):
            raise RuntimeError("no memory for that")
        time.sleep(float((here / "slow").read_text()) if (here / "slow").exists() else 0)

    def get_inputs(self):
        return [types.SimpleNamespace(name="spec")]

    def run(self, names, given):
        s = given["spec"].copy()                    # (channels, frames, bins, 2)
        hz = np.arange(s.shape[2]) * 48000 / 2048
        s[:, :, (hz < 500) | (hz > 600)] = 0
        return [s.transpose(0, 2, 1, 3)]
''', encoding="utf-8")
    return home


def fake_titles(home: Path) -> Path:
    """A stand-in for the language model and its program (bf6/titles.py): for BF6_TITLES, so that nothing is downloaded. It
    answers the last title first ("Idea B of Batch Kxq"), and one that isn't true. The question is kept in asked.txt beside it."""
    from bf6 import titles as TI
    d = home / f"engine-{TI.VERSION}"
    d.mkdir(parents=True)
    (home / TI.MODEL).write_text("no model", encoding="utf-8")
    (d / "llama-completion.py").write_text('''import random, re, sys, time
from pathlib import Path
here = Path(__file__).parent
if (here / "fails").exists():
    sys.exit("no memory")
ask = Path(sys.argv[sys.argv.index("-f") + 1]).read_text(encoding="utf-8")
(here / "asked.txt").write_text(ask, encoding="utf-8")
(here / "how.txt").write_text(" ".join(sys.argv[1:]), encoding="utf-8")
time.sleep(float((here / "slow").read_text()) if (here / "slow").exists() else 0)
batch = "".join(random.choices("bcdfghjklmnpqrstvwxz", k=6)).capitalize()
print("1. **99 Kills With the AK-47**\\n2. \\"Idea A of Batch %s\\"\\n3. Idea B of Batch %s. #shorts\\n4. Idea C of Batch %s [end of text]\\n" % (batch, batch, batch))
''', encoding="utf-8")
    return home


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


# Kills in the two clips, and in the sessions before theirs: a day, and its clips' kills as (how many, seconds between), or
# a list of (when, how many, seconds between) for a streak with quiet time in it.
BIG = {CLIPS[0][0]: [(10.0, 5, 2.5), (40.0, 3, 2.0)], CLIPS[1][0]: [(12.0, 7, 3.0)]}
BEFORE = [("2026-12-01", [(5, 3)]), ("2026-12-04", [(5, 3), (6, 3), (7, 2)]), ("2026-12-06", [(3, 2), [(8, 4, 2), (28, 3, 2), (46, 4, 2)]]),
          ("2026-12-08", [(6, 4), (5, 2), (5, 4), (9, 4)]), ("2026-12-09", [(5, 5), (3, 1)]), ("2026-12-12", [(5, 3), (5, 2)]),
          ("2026-12-13", [(8, 3), (2, 2), (6, 2)])]


def play_sessions(root: Path):
    """For the automatic shorts: Marauders (5 kills and more) in the two clips, and seven sessions before theirs. Those
    have kills only: there are no files, so nothing of them can be built, and an analysis would find them gone."""
    sys.path.insert(0, str(REPO))
    from bf6.kills import FIELDS
    clips = json.loads((root / "clips.json").read_text(encoding="utf-8"))
    rows = []

    def kill(cid: str, t: float, weapon: str):
        rows.append({"clip": cid, "timestamp": f"{t:.2f}", "recorded_at": clips[cid]["recorded_at"], "weapon": weapon, "method": "template",
                     "confidence": "0.90", "manual": "false", "victim": "", "detect_conf": "0.90", "weapon_text": ""})

    def save():
        with open(root / "kills.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        (root / "work" / "kills_auto.json").unlink(missing_ok=True)
        tool(root, "--stage", "4")
    for cid, c in clips.items():
        for t, n, gap in BIG[c["name"]]:
            for i in range(n):
                kill(cid, t + i * gap, "M4A1" if n > 4 else "SCW-10")
    save()
    tool(root, "--stage", "6")
    for day, bursts in BEFORE:
        for i, burst in enumerate(bursts):
            cid = f"{day}-{i}"
            clips[cid] = {**next(iter(clips.values())), "name": f"Replay {day} 21-{i}0-00.mp4", "path": str(root / "clips" / f"{cid}.mp4"),
                          "recorded_at": f"{day}T21:{i}0:00", "duration": 60, "mtime": 2_000_000_000}
            for t, n, gap in burst if isinstance(burst, list) else [(10, *burst)]:
                for k in range(n):
                    kill(cid, t + k * gap, "M4A1" if i % 2 else "B36A4")
    text = json.dumps(clips, indent=2)
    (root / "clips.json").write_text(text, encoding="utf-8")
    save()
    (root / "clips.json").write_text(text, encoding="utf-8")       # again: the tool has marked them as gone


def slow_kills(root: Path):
    """For leaving out the quiet parts of a cut: five kills 5 s apart and one later in that life in the first clip; the
    second has its four, 2 s apart."""
    sys.path.insert(0, str(REPO))
    from bf6.kills import FIELDS
    with open(root / "kills.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    first = rows[0]["clip"]
    rows = [{**rows[0], "timestamp": f"{t:.2f}", "weapon": w} for t, w in [*((10 + 5 * i, "M4A1") for i in range(5)), (45, "SCW-10")]] \
        + [r for r in rows if r["clip"] != first]
    with open(root / "kills.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    (root / "work" / "kills_auto.json").unlink(missing_ok=True)      # not hand edits
    tool(root, "--stage", "4")
    tool(root, "--stage", "6")


def saved_twice(root: Path):
    """A multi-kill that goes on in the next recording: the second clip is a replay saved 45 s (its length) after the first. Three
    kills at the end of the one, two at the start of the other, and a single later on."""
    from datetime import datetime
    sys.path.insert(0, str(REPO))
    from bf6.kills import FIELDS
    clips = json.loads((root / "clips.json").read_text(encoding="utf-8"))
    ids = {c["name"]: cid for cid, c in clips.items()}
    rows = []
    for (name, *_), saved, kills in zip(CLIPS, ("2026-12-15T21:46:58", "2026-12-15T21:47:43"),
                                        ([(50, "M4A1"), (54, "M4A1"), (57, "M67")], [(2, "M4A1"), (5, "SCW-10"), (30, "B36A4")])):
        cid = ids[name]
        at = int(datetime.fromisoformat(saved).timestamp())
        os.utime(root / "clips" / name, (at, at))
        clips[cid].update(recorded_at=saved, recorded_at_source="filename", mtime=at)
        rows += [{"clip": cid, "timestamp": f"{t:.2f}", "recorded_at": saved, "weapon": w, "method": "template", "confidence": "0.90",
                  "manual": "false", "victim": "", "detect_conf": "0.90", "weapon_text": ""} for t, w in kills]
    (root / "clips.json").write_text(json.dumps(clips, indent=2), encoding="utf-8")
    with open(root / "kills.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    (root / "work" / "kills_auto.json").unlink(missing_ok=True)      # not hand edits
    tool(root, "--stage", "4")
    tool(root, "--stage", "6")


# ---------------------------------------------------------------- a kill feed that detection reads
WHITE, RED, BLUE = (245, 245, 245), (60, 80, 240), (235, 170, 60)      # BGR: my name, enemies, teammates
FEED_LIFE = 9.5         # s a line stays; a new one enters at the bottom and pushes the others up


def feed_clip(path: Path, seconds: float, lines: list[tuple], player: str = "Tester", dark: list[float] = (),
              height: int = 1080, fps: int = 3, sway: float = 0):
    """A video with a kill feed as the game draws it, over a moving background. `lines`: (time, kind,
    what, who), kind "kill" (what: the weapon, drawn as its shipped icon, or "[M67]" as text; who: the
    victim), "death" (who: the killer), "team" (a teammate's kill) or "say" (what: text after my name).
    `dark`: when the screen is black for half a second, as at a spawn. `sway`: px the HUD moves about."""
    import math

    import cv2
    import numpy as np

    def text(img, s, x, y, color):
        cv2.putText(img, s, (x, y + 15), cv2.FONT_HERSHEY_DUPLEX, 0.55, color, 1, cv2.LINE_AA)
        return x + cv2.getTextSize(s, cv2.FONT_HERSHEY_DUPLEX, 0.55, 1)[0][0]

    def me(img, x, y):
        cv2.fillConvexPoly(img, np.array([(x, y + 4), (x, y + 14), (x + 8, y + 9)]), WHITE, cv2.LINE_AA)
        return text(img, player, x + 19, y, WHITE) + 3

    def weapon(img, name, x, y):       # returns where the victim's name starts
        if name.startswith("["):
            return text(img, name, x + 8, y, WHITE) + 12
        icon = cv2.imread(str(REPO / "icons" / f"{name}.png"))
        n = 28 if name == "Grenade" else 60          # what follows in it is another victim's name
        shape = cv2.morphologyEx(cv2.cvtColor(icon, cv2.COLOR_BGR2GRAY), cv2.MORPH_TOPHAT, np.ones((25, 25), np.uint8))
        alpha = np.clip(shape[:, :n, None] / 90 - 0.3, 0, 1)            # without the picture behind it
        at = img[y - 5:y + 25, x:x + n]
        at[:] = at * (1 - alpha) + np.array((205, 250, 220)) * alpha
        return x + n + 12

    def draw(img, line, y):
        _, kind, what, who = line
        if kind == "death":
            end = 1896 - 19 - cv2.getTextSize(player, cv2.FONT_HERSHEY_DUPLEX, 0.55, 1)[0][0]      # ends at the edge
            me(img, end, y)
            wide = cv2.getTextSize(who, cv2.FONT_HERSHEY_DUPLEX, 0.55, 1)[0][0]
            weapon(img, what, end - 80, y)
            text(img, who, end - 92 - wide, y, RED)
        elif kind == "say":
            text(img, what, me(img, 1500, y) + 8, y, WHITE)
        else:
            x = me(img, 1500, y) if kind == "kill" else text(img, who, 1500, y, BLUE) + 3
            text(img, who if kind == "kill" else "Another1", weapon(img, what, x, y), y, RED)

    noise = cv2.resize(np.random.default_rng(1).integers(40, 100, (30, 60, 1), np.uint8), (2400, 1200),
                       interpolation=cv2.INTER_CUBIC)[..., None].repeat(3, 2)
    out_w = height * 16 // 9
    p = subprocess.Popen([ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{out_w}x{height}",
                          "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12",
                          "-pix_fmt", "yuv420p", str(path)], stdin=subprocess.PIPE)
    for i in range(int(seconds * fps)):
        t = i / fps
        x = int(t * 8) % 400
        img = noise[60:1140, x:x + 1920].copy()
        shown = [n for n in lines if n[0] <= t < n[0] + FEED_LIFE]
        hud = img.copy() if sway else img
        for k, line in enumerate(reversed(shown)):
            draw(hud, line, 240 - 30 * k)
        if sway:            # the lines are drawn apart, then moved by parts of a pixel
            dx, dy = sway * math.sin(t * 2.1), sway / 2 * math.sin(t * 1.3)
            img = cv2.warpAffine(hud, np.float32([[1, 0, dx], [0, 1, dy]]), (1920, 1080), borderMode=cv2.BORDER_REPLICATE)
        if any(d <= t < d + 0.5 for d in dark):
            img[:] = 0
        p.stdin.write((img if height == 1080 else cv2.resize(img, (out_w, height), interpolation=cv2.INTER_AREA)).tobytes())
    p.stdin.close()
    if p.wait():
        raise RuntimeError("ffmpeg could not write the clip")
    os.utime(path, (time.time() - 3600,) * 2)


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
