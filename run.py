"""BF6 highlight tool.

  python run.py home [--port 8765] [--no-analyze]   (the Windows release opens it on double-click)
  python run.py [--stage N] [--redo <clip|all>] [--source <folder-or-glob> ...]
  python run.py find-name [--rebuild]
  python run.py name [--list | <group> "<weapon>"]
  python run.py rename "<old weapon>" "<new weapon>"
  python run.py fix <clip> <time> (--weapon NAME | --not-a-kill)
  python run.py new <short> --from <recipe> [--since 18h | --from-date D --to-date D] [--style NAME] [--weapon NAME ...]
  python run.py review <short> [--port 8765]
  python run.py build <short>
  python run.py disk [--clean]
  python run.py review-kills [--weapon NAME | --clip PART] [--port 8765]
  bf6-shorts update [--check | --force]     (Windows release; also: bf6-shorts --version)
"""
from __future__ import annotations

import argparse
import sys
import traceback   # imported up front: after an update has swapped the program, nothing can be imported

from bf6.util import CMD, FROZEN, load_config, log


def cmd_analyse(argv, ask: bool = False):
    ap = argparse.ArgumentParser(prog=CMD, description="Run analysis stages 1-6.")
    ap.add_argument("--stage", type=int, choices=range(1, 7), help="run only this stage")
    ap.add_argument("--redo", help="clip (id, file name or part of it) or 'all' to reprocess")
    ap.add_argument("--source", action="append", help="folder or glob replacing config.yaml's sources (repeatable)")
    ap.add_argument("--workers", type=int, default=2, help="clips decoded in parallel (default 2)")
    ap.add_argument("--no-input", action="store_true", help="never prompt")
    a = ap.parse_args(argv)
    from bf6.pipeline import run_all, unnamed_kills
    if a.stage == 1:
        from bf6.inventory import run_inventory
        run_inventory(load_config(), a.source)
        return
    run_all(load_config(), a.source, a.stage, a.redo, workers=a.workers)
    if ask and not a.no_input and unnamed_kills() and sys.stdin.isatty():
        # Started by double-click: offer the page instead of leaving the user to find the command.
        try:
            yes = input("Open the kill check page to name them now? [Y/n] ").strip().lower() in ("", "y", "yes")
        except EOFError:
            yes = False
        if yes:
            from bf6.kill_review import serve
            serve()
    elif not a.no_input and sys.stdin.isatty():
        log(f"Home page (analysis, shorts, building): {CMD} home")


def _port(text: str) -> int:
    if not text.isdecimal() or int(text) > 65535:
        raise argparse.ArgumentTypeError(f"{text!r} is no port: use a number from 1 to 65535")
    return int(text)


def cmd_home(argv):
    ap = argparse.ArgumentParser(prog=f"{CMD} home",
                                 description="Open the home page: analyzes new clips, then lets you name kills, "
                                             "start, review and build shorts, and update.")
    ap.add_argument("--port", type=_port, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="don't open the page in the browser")
    ap.add_argument("--no-analyze", action="store_true", help="don't analyze new clips on start")
    ap.add_argument("--no-analyse", dest="no_analyze", action="store_true", help=argparse.SUPPRESS)  # old spelling
    a = ap.parse_args(argv)
    from bf6.home import serve
    code = serve(a.port, open_browser=not a.no_browser, analyse=not a.no_analyze)
    if code:
        sys.exit(code)


def cmd_find_name(argv):
    ap = argparse.ArgumentParser(prog=f"{CMD} find-name",
                                 description="Find player_name in the kill feed and save it as the detection template "
                                             "(done automatically before the first detection).")
    ap.add_argument("--rebuild", action="store_true", help="build again even if a template exists")
    ap.add_argument("--source", action="append", help="folder or glob replacing config.yaml's sources (repeatable)")
    a = ap.parse_args(argv)
    from bf6.inventory import run_inventory
    from bf6.names import available, ensure, not_found
    cfg = load_config()
    inv = run_inventory(cfg, a.source)
    if not ensure(cfg, inv["clips"], inv["active"], rebuild=a.rebuild):
        sys.exit(not_found(cfg["player_name"]))
    for h, p in sorted(available(cfg["player_name"]).items()):
        log(f"{h}p: {p}")


def update_moments():
    """After a change to kills.csv on the command line: moments.csv follows, as on the kill page."""
    from bf6.moments import run_moments
    run_moments(load_config())


def cmd_name(argv):
    ap = argparse.ArgumentParser(prog=f"{CMD} name", description="Name icon groups as weapons.",
                                 epilog='e.g.  run.py name group_02=M250 group_04=P90 "group_09=not a kill"')
    ap.add_argument("pairs", nargs="*", help='group=weapon pairs (or: <group> "<weapon>")')
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    from bf6 import weapons as W
    from bf6.util import read_json
    groups = read_json(W.GROUPS_JSON, []) or []
    if a.list or not a.pairs:
        if not groups:
            log("No unnamed icon groups.")
        for g in groups:
            prop = f"  proposed: {g['proposal']} ({g['why']})" if g.get("proposal") else ""
            log(f"{g['id']}: {g['size']} kill(s){prop}")
        if groups:
            log(f"Sample images: {W.GROUPS_JSON.parent / 'overview.png'}")
        return
    pairs = [p.split("=", 1) for p in a.pairs if "=" in p]
    if not pairs:
        if len(a.pairs) != 2:
            sys.exit('usage: python run.py name group_02=M250 [group_03=...]  or  name <group> "<weapon>"')
        pairs = [a.pairs]
    for gid, weapon in pairs:
        n = W.apply_group_name(gid.strip(), weapon.strip())
        log(f"{gid}: labeled {n} kill(s) as {weapon.strip()}")
    added = W.enrich_templates()
    if added:
        log(f"Added {added} more example icon(s) to icons/")
    W.rematch_pending()
    update_moments()


def cmd_rename(argv):
    ap = argparse.ArgumentParser(prog=f"{CMD} rename",
                                 description="Rename a weapon, or merge it into another: its kills, icons, and the "
                                             "recipes and shorts that pick it. Makes a backup first; Undo is on the "
                                             "Weapons page.")
    ap.add_argument("old")
    ap.add_argument("new")
    a = ap.parse_args(argv)
    from bf6.rename import rename
    rename(a.old, a.new)


def cmd_fix(argv):
    ap = argparse.ArgumentParser(prog=f"{CMD} fix", description="Correct one kill (sets manual=true).")
    ap.add_argument("clip")
    ap.add_argument("time", type=float)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--weapon")
    g.add_argument("--not-a-kill", action="store_true")
    a = ap.parse_args(argv)
    from bf6.lowconf import fix_kill
    fix_kill(a.clip, a.time, a.weapon, a.not_a_kill)
    update_moments()


def cmd_new(argv):
    ap = argparse.ArgumentParser(prog=f"{CMD} new", description="Create a short folder from a recipe.")
    ap.add_argument("name")
    ap.add_argument("--from", dest="template", required=True, help="recipe name in recipes/")
    ap.add_argument("--since", help="only moments recorded in the last e.g. 18h, 3d")
    ap.add_argument("--from-date", help="only moments recorded from this day (or time) on, e.g. 2026-12-01")
    ap.add_argument("--to-date", help="... and up to this day (all of it) or time")
    ap.add_argument("--style", help="style in styles/ to use instead of the recipe's")
    ap.add_argument("--weapon", action="append",
                    help="only moments with this weapon, instead of the recipe's (repeatable; 'any' for every weapon)")
    a = ap.parse_args(argv)
    from bf6.shorts import new_short
    new_short(a.name, a.template, a.since, a.from_date, a.to_date, a.style, weapons=a.weapon)


def cmd_review(argv):
    ap = argparse.ArgumentParser(prog=f"{CMD} review", description="Review a short's moments in the browser.")
    ap.add_argument("name")
    ap.add_argument("--port", type=_port, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)
    from bf6.review import serve
    serve(a.name, a.port, open_browser=not a.no_browser)


def cmd_review_kills(argv):
    ap = argparse.ArgumentParser(prog=f"{CMD} review-kills",
                                 description="Check kills one by one in the browser (default: unnamed and low-confidence ones).")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--weapon", help="check every kill labeled with this weapon instead")
    g.add_argument("--clip", help="check every kill in clips whose name contains this (or a clip id)")
    ap.add_argument("--port", type=_port, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)
    from bf6.kill_review import serve
    serve(a.port, a.weapon, a.clip, open_browser=not a.no_browser)


def cmd_build(argv):
    ap = argparse.ArgumentParser(prog=f"{CMD} build", description="Render a short's cut list.")
    ap.add_argument("name")
    a = ap.parse_args(argv)
    from bf6.build import build_short
    build_short(a.name)


def cmd_disk(argv):
    ap = argparse.ArgumentParser(prog=f"{CMD} disk",
                                 description="Show what work/ and the short videos take on disk; --clean deletes "
                                             "cache files nothing needs any more (they come back when needed).")
    ap.add_argument("--clean", action="store_true", help="delete unused cache files")
    a = ap.parse_args(argv)
    from bf6 import disk
    log(disk.report())
    if a.clean:
        disk.clean()


def cmd_update(argv):
    ap = argparse.ArgumentParser(prog=f"{CMD} update",
                                 description="Install the newest release from GitHub. Your config, kills, shorts "
                                             "and the icons, recipes and styles you added or edited are kept.")
    ap.add_argument("--check", action="store_true", help="only say whether a newer release is out")
    ap.add_argument("--force", action="store_true", help="install the newest release even if it isn't newer")
    a = ap.parse_args(argv)
    from bf6.update import command
    command(check_only=a.check, force=a.force)


COMMANDS = {"home": cmd_home, "find-name": cmd_find_name, "name": cmd_name, "rename": cmd_rename, "fix": cmd_fix,
            "review-kills": cmd_review_kills, "new": cmd_new, "review": cmd_review, "build": cmd_build,
            "disk": cmd_disk, "update": cmd_update}


def main(ask: bool = False):
    """ask: started by double-click. With no arguments that opens the home page; with arguments a newer
    release is offered with a prompt. Not for the home page, which offers it itself: started with Windows
    (bf6/autostart.py) its window is minimized, and nobody would see the question it waits for."""
    args = sys.argv[1:]
    if args in (["--version"], ["version"]):
        from bf6.update import current
        print(f"bf6-shorts {current()}")
        return
    if args[:1] == ["hear"]:         # speech to text, started by the tool itself (bf6/speech.py)
        from bf6.speech import hear
        hear(args[1])
        return
    if args[:1] == ["unvoice"]:      # voices taken out of a sound, started by the tool itself (bf6/voices.py)
        from bf6.voices import unvoice
        unvoice(args[1])
        return
    home = ask and not args
    if FROZEN and args[:1] != ["update"] and not {"-h", "--help"} & set(args):
        from bf6.update import startup
        code = startup(args, ask and not home and args[:1] != ["home"])
        if code is not None:   # updated, and the new version has run
            sys.exit(code)
    if home:
        cmd_home([])
    elif args and args[0] in COMMANDS:
        COMMANDS[args[0]](args[1:])
    else:
        cmd_analyse(args, ask=ask)


def own_console() -> bool:
    """True when the Windows release was started by double-click, so its console window
    closes as soon as it exits. Not for what the tool starts itself without a window (speech.py, voices.py): that is alone
    in a console too, but one that nobody sees."""
    if not FROZEN or sys.platform != "win32" or sys.argv[1:2] in (["hear"], ["unvoice"]):
        return False
    try:
        import ctypes
        return ctypes.windll.kernel32.GetConsoleProcessList((ctypes.c_uint * 2)(), 2) == 1
    except Exception:
        return False


def double_clicked() -> int:
    """main() in a window that closes with it: it stays until you have read it. Not after the home page: that ended
    because you wanted it to, or it was open already and is in your browser now. Returns the exit code."""
    code, read = 0, sys.argv[1:2] not in ([], ["home"])
    try:
        main(ask=True)
    except SystemExit as e:
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr)
            code = 1
        else:
            code = e.code or 0
    except BaseException:
        traceback.print_exc()
        code = 1
    if read or code:
        try:
            input("\nPress Enter to close ...")
        except (EOFError, KeyboardInterrupt):
            pass
    return code


if __name__ == "__main__":
    if own_console():
        sys.exit(double_clicked())
    main()
