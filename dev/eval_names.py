"""Checks the name the first-run setup suggests (bf6/names.py suggest) on the regression clips.

    python dev/eval_names.py            # downloads the clips once (~140 MB), about half a minute

For each player: what is suggested from all their clips together, then from each clip alone (a new user may
have only one). Exit code 1 when the first suggestion for a player isn't their name, or when any clip alone
gives another name first that isn't marked as unsure. A clip where nothing is suggested is no failure: the
name can be typed.
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bf6.inventory import probe_info  # noqa: E402
from bf6.names import suggest  # noqa: E402
from dev.eval_detection import fetch  # noqa: E402


def main() -> int:
    data, bad = fetch(), 0
    say = lambda got: ", ".join(f"{n['name']} ({n['reads']} reads, {n['clips']} clips, {n['weight']:.1f}{'' if n['sure'] else ', unsure'})" for n in got) or "nothing"  # noqa: E731
    with ThreadPoolExecutor(max_workers=4) as ex:
        for player in sorted(p.name for p in data.iterdir() if (p / "clips").is_dir()):
            files = sorted((data / player / "clips").glob("*.mp4"))
            clips = [(str(f), {**probe_info(f), "name": f.name}) for f in files]
            together = ex.submit(suggest, clips, "none")
            alone = list(ex.map(lambda c: suggest([c], "none"), clips))
            got = together.result()
            print(f"\n{player}, from all clips: {say(got)}")
            bad += not got or got[0]["name"] != player
            for (_, e), names in zip(clips, alone):
                wrong = bool(names) and names[0]["name"] != player and names[0]["sure"]
                bad += wrong
                print(f"  {'WRONG ' if wrong else ''}{e['name']}: {say(names)}")
    print(f"\n{bad} wrong" if bad else "\nAll right")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
