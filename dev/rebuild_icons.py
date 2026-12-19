"""Start icons/ over from the weapon check's examples (tests/eval/weapons, kills with a known
weapon): every icon in icons/ is replaced by the ones bf6.weapons.pick_icons keeps. A weapon
without examples keeps its clear icons (you named it in a group, or it shipped that way).

    python dev/rebuild_icons.py            # show what it would keep
    python dev/rebuild_icons.py --write    # replace icons/ (back it up first)

Afterwards re-identify weapons (home page, or `run.py --redo all --stage 3`): kills the new
icons don't clearly match are left for the kill check page, look-alikes grouped.
"""
from __future__ import annotations

import argparse
import collections
import csv
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from bf6 import weapons as W        # noqa: E402
from bf6.util import ICONS, imread  # noqa: E402

EVAL = REPO / "tests" / "eval"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--write", action="store_true", help="replace the icons in icons/")
    a = ap.parse_args()
    ex = list(csv.DictReader(open(EVAL / "weapons.csv", encoding="utf-8")))
    imgs = [imread(EVAL / "weapons" / e["file"]) for e in ex]
    keep = W.pick_icons([(e["weapon"], W.feature(i), W.icon_quality(i), e["clip"]) for e, i in zip(ex, imgs)])
    new = [(ex[i]["weapon"], imgs[i]) for i in sorted(keep, key=lambda i: (ex[i]["weapon"].lower(), ex[i]["file"]))]
    known = {e["weapon"] for e in ex}
    old = sorted(ICONS.glob("*.png"))
    for p in old:
        w, img = W.icon_name(p.stem)[0], imread(p)
        if w not in known and W.icon_quality(img) >= W.ICON_CONTRAST_MIN:
            new.append((w, img))
    per = collections.Counter(w for w, _ in new)
    print(f"{len(new)} icons for {len(per)} weapons: " + ", ".join(f"{w} {n}" for w, n in sorted(per.items())))
    if not a.write:
        return
    for p in old:
        p.unlink()
    for w, img in new:
        W.save_template(w, img)
    print(f"Replaced {len(old)} icons in {ICONS} with {len(new)}.")


if __name__ == "__main__":
    main()
