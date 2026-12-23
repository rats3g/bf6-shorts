"""Detection regression check: runs detection on the regression clips and compares the kills
with tests/eval/expected.csv, and my deaths and spawns with tests/eval/lives.csv.

    python dev/eval_detection.py                 # download the clips once (~140 MB), run, compare
    python dev/eval_detection.py --player rats3g --clip KORD
    python dev/eval_detection.py --update        # after checking that a difference is right

The clips are "feed-only" copies of real recordings (only the kill-feed corner kept; see
dev/make_eval_data.py), published as a GitHub pre-release; tests/eval/data.json says where.
Detection runs in build/eval-run/<player>/ with BF6_ROOT, with this checkout's code, icons/
and assets/ and the player's name templates from the data.

expected.csv, one row per kill-feed line detection should report:
  kind      kill, or not-a-kill (a line it reports that isn't a kill: known, not a failure)
  weapon    the true weapon ('' when not known)
  detected  the weapon detection gave when the row was last accepted
  checked   yes: a person checked the kill (and weapon) in the video; no: accepted output
A kill matches a reported line within 1 s. Missed kills, extra lines and weapons changed to anything but the true one fail
the check (exit code 1); `--update` accepts the current results.

lives.csv, one row per death (a feed line ending in my name) and per spawn (the screen goes
black; it starts a new life, and tells a respawn from a revive):
  kind      death or spawn
  checked   yes: a person checked it in the video
Matched within 1 s like kills; a missed or extra death or spawn fails the check.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EVAL = REPO / "tests" / "eval"
EXPECTED = EVAL / "expected.csv"
FIELDS = ["player", "clip", "time", "kind", "weapon", "detected", "checked", "note"]
LIVES = EVAL / "lives.csv"
LIFE_FIELDS = ["player", "clip", "time", "kind", "checked", "note"]
CACHE = REPO / "build" / "eval-data"
RUN = REPO / "build" / "eval-run"
TOL = 1.0


# ---------------------------------------------------------------- data
def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def fetch() -> Path:
    """The unpacked data folder, downloaded and checked the first time."""
    info = json.loads((EVAL / "data.json").read_text(encoding="utf-8"))
    root = CACHE / info["name"]
    if (root / "manifest.json").exists():
        return root
    z = CACHE / (info["name"] + ".zip")
    CACHE.mkdir(parents=True, exist_ok=True)
    if not z.exists() or sha256(z) != info["sha256"]:
        print(f"Downloading {info['url']} ...", flush=True)
        req = urllib.request.Request(info["url"], headers={"User-Agent": "bf6-shorts-eval"})
        with urllib.request.urlopen(req, timeout=60) as r, open(z, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
        if sha256(z) != info["sha256"]:
            sys.exit(f"{z.name}: SHA-256 doesn't match tests/eval/data.json")
    with zipfile.ZipFile(z) as zf:
        zf.extractall(CACHE)
    for clip in root.glob("*/clips/*"):      # changed just now, they'd count as still being written
        os.utime(clip, (time.time() - 3600,) * 2)
    return root


# ---------------------------------------------------------------- run
def run_player(data: Path, player: str, info: dict, only: str | None, workers: int) -> tuple[list[dict], list[dict]]:
    """Runs stages 1-3 on the player's clips in a sandbox; returns the reported lines, and the
    deaths and spawns."""
    import yaml

    sb = RUN / player
    if sb.exists():
        shutil.rmtree(sb)
    (sb / "work" / "names").mkdir(parents=True)
    for d in ("assets", "icons"):
        shutil.copytree(REPO / d, sb / d)
    for n in info["names"]:
        shutil.copy2(data / player / "names" / n, sb / "work" / "names" / n)
    clips = sorted((data / player / "clips").glob("*.mp4"))
    if only:
        clips = [c for c in clips if only.lower() in c.name.lower()]
    if not clips:
        return [], []
    cfg = {"clip_sources": [str(c) for c in clips], "player_name": player}
    (sb / "config.yaml").write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    print(f"{player}: {len(clips)} clip(s)", flush=True)
    env = {**os.environ, "BF6_ROOT": str(sb), "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([sys.executable, str(REPO / "run.py"), "--stage", "2", "--no-input", "--workers", str(workers)],
                       env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in p.stdout.splitlines():
        if " kill(s)" in line or "FAILED" in line:
            print(line, flush=True)
    if p.returncode:
        sys.exit(f"detection failed for {player}:\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}")
    entries = json.loads((sb / "clips.json").read_text(encoding="utf-8"))
    names = {cid: e["name"] for cid, e in entries.items()}
    lives = [{"player": player, "clip": e["name"], "time": float(t), "kind": "spawn"}
             for e in entries.values() for t in e["stages"]["detect"].get("spawns", [])]
    if (sb / "deaths.csv").exists():
        with open(sb / "deaths.csv", newline="", encoding="utf-8") as f:
            lives += [{"player": player, "clip": names[r["clip"]], "time": float(r["timestamp"]), "kind": "death"}
                      for r in csv.DictReader(f)]
    with open(sb / "kills.csv", newline="", encoding="utf-8") as f:
        kills = [{"player": player, "clip": names[r["clip"]], "time": float(r["timestamp"]), "weapon": r["weapon"]}
                 for r in csv.DictReader(f)]
    return kills, lives


# ---------------------------------------------------------------- compare
def load_expected() -> list[dict]:
    if not EXPECTED.exists():
        return []
    with open(EXPECTED, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["time"] = float(r["time"])
    return rows


def match(exp: list[dict], got: list[dict]) -> tuple[list[tuple[dict, dict]], list[dict], list[dict]]:
    """Pairs expected rows with reported lines (same clip, within TOL s, closest first).
    Returns (pairs, unmatched expected, unmatched reported)."""
    cand = sorted((abs(e["time"] - g["time"]), i, j) for i, e in enumerate(exp) for j, g in enumerate(got)
                  if e["player"] == g["player"] and e["clip"] == g["clip"] and abs(e["time"] - g["time"]) <= TOL)
    ue, ug, pairs = set(range(len(exp))), set(range(len(got))), []
    for _, i, j in cand:
        if i in ue and j in ug:
            ue.discard(i)
            ug.discard(j)
            pairs.append((exp[i], got[j]))
    return pairs, [exp[i] for i in sorted(ue)], [got[j] for j in sorted(ug)]


def report(exp: list[dict], got: list[dict]) -> bool:
    pairs, missed, extra = match(exp, got)
    missed_kills = [e for e in missed if e["kind"] == "kill"]
    fixed_fp = [e for e in missed if e["kind"] != "kill"]
    known_fp = [(e, g) for e, g in pairs if e["kind"] != "kill"]
    kills = [(e, g) for e, g in pairs if e["kind"] == "kill"]
    # A weapon that changed to the true one is better (borderline icon matches can tip either
    # way on another CPU); any other change fails.
    changed = [(e, g) for e, g in kills if g["weapon"] != e["detected"]]
    better = [(e, g) for e, g in changed if e["weapon"] and g["weapon"] == e["weapon"]]
    changed = [c for c in changed if c not in better]
    with_truth = [(e, g) for e, g in kills if e["weapon"]]
    right = sum(g["weapon"] == e["weapon"] for e, g in with_truth)
    base = sum(e["detected"] == e["weapon"] for e, g in with_truth)

    def line(tag, r, extra_text=""):
        print(f"  {tag:8} {r['player']}: {r['clip']} @ {r['time']:.2f}  {extra_text}")

    for e in missed_kills:
        line("MISSED", e, f"{e['weapon'] or '?'} ({'checked' if e['checked'] == 'yes' else 'unchecked'}) {e['note']}")
    for g in extra:
        line("EXTRA", g, g["weapon"] or "(unnamed icon)")
    for e, g in changed:
        line("WEAPON", g, f"{e['detected'] or '(unnamed)'} -> {g['weapon'] or '(unnamed)'} (true: {e['weapon'] or '?'})")
    for e, g in better:
        line("BETTER", g, f"{e['detected'] or '(unnamed)'} -> {g['weapon']} (the true weapon)")
    for e in fixed_fp:
        line("FIXED", e, "a known non-kill line is no longer reported")
    n_exp = sum(e["kind"] == "kill" for e in exp)
    print(f"\nKills: {len(kills)} of {n_exp} found, {len(missed_kills)} missed, {len(extra)} extra lines"
          f" ({len(known_fp)} known non-kill line(s) still reported)")
    print(f"Weapons: {right} of {len(with_truth)} right (expected: {base}); {len(changed)} changed for the worse")
    ok = not (missed_kills or extra or changed)
    print("OK: no differences" if ok else "DIFFERENCES: check them in the video, fix, or accept with --update")
    return ok


def load_lives() -> list[dict]:
    if not LIVES.exists():
        return []
    with open(LIVES, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["time"] = float(r["time"])
    return rows


def match_lives(exp: list[dict], got: list[dict]):
    """match() per kind: (pairs, missed, extra)."""
    out = ([], [], [])
    for kind in ("death", "spawn"):
        res = match([e for e in exp if e["kind"] == kind], [g for g in got if g["kind"] == kind])
        for acc, part in zip(out, res):
            acc += part
    return out


def report_lives(exp: list[dict], got: list[dict]) -> bool:
    pairs, missed, extra = match_lives(exp, got)
    for e in missed:
        print(f"  MISSED   {e['player']}: {e['clip']} @ {e['time']:.2f}  {e['kind']}"
              f" ({'checked' if e['checked'] == 'yes' else 'unchecked'}) {e['note']}")
    for g in extra:
        print(f"  EXTRA    {g['player']}: {g['clip']} @ {g['time']:.2f}  {g['kind']}")
    found = [e for e, _ in pairs]
    n = lambda rows, k: sum(r["kind"] == k for r in rows)
    print(f"Deaths: {n(found, 'death')} of {n(exp, 'death')} found; spawns: {n(found, 'spawn')} of "
          f"{n(exp, 'spawn')} found; {len(missed)} missed, {len(extra)} extra")
    ok = not (missed or extra)
    print("OK: no differences" if ok else "DIFFERENCES: check them in the video, fix, or accept with --update")
    return ok


def update_lives(exp: list[dict], got: list[dict], players: set[str], only: str | None):
    ran = lambda r: r["player"] in players and (not only or only.lower() in r["clip"].lower())
    keep = [e for e in exp if not ran(e)]
    pairs, missed, extra = match_lives([e for e in exp if ran(e)], got)
    rows = keep + [{**e, "time": g["time"]} for e, g in pairs]
    rows += [e for e in missed if e["checked"] == "yes"]          # stays a failure
    rows += [{**g, "checked": "no", "note": "accepted with --update"} for g in extra]
    rows.sort(key=lambda r: (r["player"], r["clip"], r["time"], r["kind"]))
    with open(LIVES, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LIFE_FIELDS, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "time": f"{r['time']:.2f}"})
    print(f"Updated {LIVES.relative_to(REPO)}: {len(extra)} added, "
          f"{sum(e['checked'] != 'yes' for e in missed)} removed. Review the diff.")


def update(exp: list[dict], got: list[dict], players: set[str], only: str | None):
    """Accepts the current results for the players (and clips) that were run."""
    ran = lambda r: r["player"] in players and (not only or only.lower() in r["clip"].lower())
    keep = [e for e in exp if not ran(e)]
    pairs, missed, extra = match([e for e in exp if ran(e)], got)
    rows = keep + [{**e, "time": g["time"], "detected": g["weapon"]} for e, g in pairs]
    rows += [e for e in missed if e["kind"] == "kill" and e["checked"] == "yes"]   # stays a failure
    rows += [{"player": g["player"], "clip": g["clip"], "time": g["time"], "kind": "kill", "weapon": "",
              "detected": g["weapon"], "checked": "no", "note": "accepted with --update"} for g in extra]
    rows.sort(key=lambda r: (r["player"], r["clip"], r["time"]))
    with open(EXPECTED, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "time": f"{r['time']:.2f}"})
    dropped = [e for e in missed if not (e["kind"] == "kill" and e["checked"] == "yes")]
    print(f"\nUpdated {EXPECTED.relative_to(REPO)}: {len(extra)} added, {len(dropped)} removed. Review the diff.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", type=Path, help="an unpacked data folder (default: download per tests/eval/data.json)")
    ap.add_argument("--player", help="only this player")
    ap.add_argument("--clip", help="only clips whose name contains this")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--update", action="store_true", help="accept the current results into expected.csv")
    a = ap.parse_args()

    data = a.data.resolve() if a.data else fetch()
    manifest = json.loads((data / "manifest.json").read_text(encoding="utf-8"))
    players = {p: i for p, i in manifest["players"].items() if not a.player or p == a.player}
    got, got_lives = [], []
    for player, info in players.items():
        kills, lives = run_player(data, player, info, a.clip, a.workers)
        got += kills
        got_lives += lives
    sel = lambda r: r["player"] in players and (not a.clip or a.clip.lower() in r["clip"].lower())
    exp = load_expected()
    print()
    ok = report([e for e in exp if sel(e)], got)
    lives = load_lives()
    print()
    ok = report_lives([e for e in lives if sel(e)], got_lives) and ok
    if a.update:
        update(exp, got, set(players), a.clip)
        update_lives(lives, got_lives, set(players), a.clip)
        return
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
