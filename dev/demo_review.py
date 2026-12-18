"""Try the review page in a sandbox, without touching your real shorts or data.

    python dev/demo_review.py                      # synthetic clips (works anywhere, ~5 s)
    python dev/demo_review.py --library            # a copy of your analysed library
    python dev/demo_review.py --clips D:/Clips/X   # analyse clips from scratch (folders, files or globs)
    options: --recipe NAME  --since 30d  --player NAME  --port 8780  --no-browser  --keep

The sandbox lives in build/demo/<mode>/ and the tool runs there with BF6_ROOT, so accepting,
trimming and building only change the sandbox. Ctrl+C stops the server; the sandbox stays
for the next run with --keep (or to build the short:  BF6_ROOT=build/demo/<mode> python run.py build demo).
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dev.synthetic import REPO, SHORT, sandbox, tool  # noqa: E402

DEMO = REPO / "build" / "demo"


def from_library(root: Path, recipe: str, since: str | None):
    """A copy of your analysed data, with the previews of the moments the recipe picks."""
    for f in ("config.yaml", "clips.json", "kills.csv", "moments.csv"):
        if not (REPO / f).exists():
            sys.exit(f"No {f} next to run.py: analyse your clips first (python run.py), or use the synthetic demo.")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    for f in ("config.yaml", "clips.json", "kills.csv", "moments.csv"):
        shutil.copy2(REPO / f, root / f)
    for d in ("recipes", "styles", "icons", "assets"):
        shutil.copytree(REPO / d, root / d)
    new_short(root, recipe, since)
    # Only the media of moments the short can show (the real work/ folder can be gigabytes).
    sys.path.insert(0, str(REPO))
    env_root(root)
    from bf6 import shorts as R
    wanted = R.select(R.load_short(SHORT)["recipe"])
    for m in wanted:
        for rel in (m["thumbnail"], m["preview"], str(Path(m["preview"]).with_suffix(".json"))):
            src = REPO / rel
            if src.exists():
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, root / rel)
    print(f"{len(wanted)} moment(s) from your library match recipe {recipe!r}")


def from_clips(root: Path, sources: list[str], recipe: str, since: str | None, player: str | None):
    """A full analysis of some clips (folders, files or globs) in the sandbox."""
    import yaml

    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    cfg = yaml.safe_load((REPO / "config.yaml").read_text(encoding="utf-8")) if (REPO / "config.yaml").exists() else {}
    cfg = cfg or {}
    cfg["clip_sources"] = sources
    cfg.pop("exclude", None)
    if player:
        cfg["player_name"] = player
    if not cfg.get("player_name"):
        sys.exit("Give --player NAME (no player_name in config.yaml).")
    (root / "config.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    for d in ("recipes", "styles", "icons", "assets"):
        shutil.copytree(REPO / d, root / d)
    print(f"Analysing {', '.join(sources)} as {cfg['player_name']} (about half a minute per clip) ...")
    p = subprocess.run([sys.executable, str(REPO / "run.py"), "--no-input"], env={**os.environ, "BF6_ROOT": str(root)})
    if p.returncode:
        sys.exit(p.returncode)
    new_short(root, recipe, since)


def new_short(root: Path, recipe: str, since: str | None):
    args = ["new", SHORT, "--from", recipe] + (["--since", since] if since else [])
    print(tool(root, *args).stdout.strip())


def env_root(root: Path):
    os.environ["BF6_ROOT"] = str(root)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--library", action="store_true", help="copy your analysed library (kills, moments, previews)")
    src.add_argument("--clips", nargs="+", help="analyse these clips from scratch: folders, files or globs")
    ap.add_argument("--recipe", help="recipe for the demo short (default: all, or triples-plus with your clips)")
    ap.add_argument("--since", help="only moments from the last e.g. 30d")
    ap.add_argument("--player", help="player_name for --clips (default: the one in config.yaml)")
    ap.add_argument("--port", type=int, default=8780)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--keep", action="store_true", help="reuse the sandbox from the last run as it is")
    a = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True)

    mode = "library" if a.library else "clips" if a.clips else "synthetic"
    root = DEMO / mode
    recipe = a.recipe or ("all" if mode == "synthetic" else "triples-plus")
    if a.keep and (root / "shorts" / SHORT).exists():
        print(f"Reusing {root}")
    elif mode == "synthetic":
        sandbox(root, recipe=recipe)
    elif mode == "library":
        from_library(root, recipe, a.since)
    else:
        from_clips(root, [str(Path(c).resolve()) if not set("*?[") & set(c) else c for c in a.clips],
                   recipe, a.since, a.player)

    print(f"\nSandbox: {root}\nReview page: http://127.0.0.1:{a.port}/short/{SHORT}/"
          f"   (home page: http://127.0.0.1:{a.port}/; Ctrl+C to stop)\n")
    args = [sys.executable, str(REPO / "run.py"), "review", SHORT, "--port", str(a.port)]
    try:
        subprocess.run(args + (["--no-browser"] if a.no_browser else []), env={**os.environ, "BF6_ROOT": str(root)})
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
