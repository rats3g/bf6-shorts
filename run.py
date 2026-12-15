"""BF6 highlight tool.

  python run.py [--stage N] [--redo <clip|all>] [--source <folder-or-glob> ...]
  python run.py name [--list | <group> "<weapon>"]
  python run.py fix <clip> <time> (--weapon NAME | --not-a-kill)
  python run.py new <reel> --from <recipe> [--since 18h | --from-date D --to-date D]
  python run.py review <reel> [--port 8765]
  python run.py build <reel>
"""
from __future__ import annotations

import argparse
import sys

from bf6.util import load_config, log


def cmd_analyse(argv):
    ap = argparse.ArgumentParser(prog="run.py", description="Run analysis stages 1-6.")
    ap.add_argument("--stage", type=int, choices=range(1, 7), help="run only this stage")
    ap.add_argument("--redo", help="clip (id, file name or part of it) or 'all' to reprocess")
    ap.add_argument("--source", action="append", help="folder or glob replacing config.yaml's sources (repeatable)")
    ap.add_argument("--workers", type=int, default=2, help="clips decoded in parallel (default 2)")
    ap.add_argument("--no-input", action="store_true", help="never prompt; leave unnamed icon groups for later")
    a = ap.parse_args(argv)
    from bf6.pipeline import run_all
    if a.stage == 1:
        from bf6.inventory import run_inventory
        run_inventory(load_config(), a.source)
        return
    run_all(load_config(), a.source, a.stage, a.redo, interactive=not a.no_input, workers=a.workers)


def cmd_name(argv):
    ap = argparse.ArgumentParser(prog="run.py name", description="Name an icon group as a weapon.")
    ap.add_argument("group", nargs="?")
    ap.add_argument("weapon", nargs="?")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    from bf6 import weapons as W
    from bf6.inventory import load_clips
    from bf6.util import read_json
    groups = read_json(W.GROUPS_JSON, []) or []
    if a.list or not a.group:
        if not groups:
            log("No unnamed icon groups.")
        for g in groups:
            prop = f"  proposed: {g['proposal']} ({g['why']})" if g.get("proposal") else ""
            log(f"{g['id']}: {g['size']} kill(s)  {g['image']}{prop}")
        return
    if not a.weapon:
        sys.exit("usage: python run.py name <group> \"<weapon>\"")
    n = W.apply_group_name(a.group, a.weapon)
    log(f"Labelled {n} kill(s) in {a.group} as {W.normalise_name(a.weapon)}")
    # Re-match what is still pending against the enlarged icon library.
    clips = load_clips()
    pending_clips = sorted({k.split("@")[0] for g in read_json(W.GROUPS_JSON, []) or [] for k in g["members"]})
    W.run_weapons(clips, sorted(set(pending_clips) | {c for c in clips if not clips[c].get("stages", {}).get("weapons")
                                                       and clips[c].get("stages", {}).get("detect")}),
                  interactive=False)


def cmd_fix(argv):
    ap = argparse.ArgumentParser(prog="run.py fix", description="Correct one kill (sets manual=true).")
    ap.add_argument("clip")
    ap.add_argument("time", type=float)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--weapon")
    g.add_argument("--not-a-kill", action="store_true")
    a = ap.parse_args(argv)
    from bf6.lowconf import fix_kill
    fix_kill(a.clip, a.time, a.weapon, a.not_a_kill)


def cmd_new(argv):
    ap = argparse.ArgumentParser(prog="run.py new", description="Create a reel folder from a recipe.")
    ap.add_argument("name")
    ap.add_argument("--from", dest="template", required=True, help="recipe name in recipes/")
    ap.add_argument("--since", help="only moments recorded in the last e.g. 18h, 3d")
    ap.add_argument("--from-date")
    ap.add_argument("--to-date")
    a = ap.parse_args(argv)
    from bf6.reels import new_reel
    new_reel(a.name, a.template, a.since, a.from_date, a.to_date)


def cmd_review(argv):
    ap = argparse.ArgumentParser(prog="run.py review", description="Review a reel's moments in the browser.")
    ap.add_argument("name")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)
    from bf6.review import serve
    serve(a.name, a.port, open_browser=not a.no_browser)


def cmd_build(argv):
    ap = argparse.ArgumentParser(prog="run.py build", description="Render a reel's cut list.")
    ap.add_argument("name")
    a = ap.parse_args(argv)
    from bf6.build import build_reel
    build_reel(a.name)


COMMANDS = {"name": cmd_name, "fix": cmd_fix, "new": cmd_new, "review": cmd_review, "build": cmd_build}

if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] in COMMANDS:
        COMMANDS[args[0]](args[1:])
    else:
        cmd_analyse(args)
