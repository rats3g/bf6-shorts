"""Weapon-naming check: how well kill-feed icons name weapons, on kills with a known weapon
(tests/eval/weapons.csv and weapons/, made by dev/make_weapon_eval.py).

    python dev/eval_weapons.py            # a fresh start: icons picked from the examples
    python dev/eval_weapons.py --icons    # the icons in icons/ as they are
    python dev/eval_weapons.py --list     # also list each wrongly named kill

Fresh start: each clip in turn is named with icons picked (bf6.weapons.pick_icons) from the
examples of all other clips, as if you had named those, and decided like stage 3:
  named     best weapon >= MATCH_OK and ahead of the next one by MARGIN_MIN
  flagged   best weapon >= MATCH_OK but nearly tied, or a faint crop: named with low
            confidence, so you're asked
  unnamed   left for you to name (grouped with look-alikes)
A wrongly *named* kill is the failure that matters (you'd have to notice it): exit code 1.
Grouping: the share of examples that land in a group whose majority is their own weapon.
"""
from __future__ import annotations

import argparse
import collections
import csv
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from bf6 import weapons as W  # noqa: E402
from bf6.util import imread    # noqa: E402

EVAL = REPO / "tests" / "eval"


def load():
    ex = list(csv.DictReader(open(EVAL / "weapons.csv", encoding="utf-8")))
    imgs = [imread(EVAL / "weapons" / e["file"]) for e in ex]
    return ex, imgs


def decide(scores: dict[str, float], contrast: float) -> tuple[str, str | None, float]:
    """scores: weapon -> best similarity. Returns (outcome, weapon, similarity), as
    bf6.weapons.match_icon decides."""
    if not scores:
        return "unnamed", None, 0.0
    rk = sorted(scores.items(), key=lambda kv: -kv[1])
    best, s = rk[0]
    second = rk[1][1] if len(rk) > 1 else -1.0
    if s < W.MATCH_OK:
        return "unnamed", best, s
    sure = s - second >= W.MARGIN_MIN and contrast >= W.ICON_CONTRAST_MIN
    return ("named" if sure else "flagged"), best, s


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--icons", action="store_true", help="use icons/ as it is instead of a fresh start")
    ap.add_argument("--list", action="store_true", help="list each wrongly named or flagged kill")
    a = ap.parse_args()

    ex, imgs = load()
    lab = [e["weapon"] for e in ex]
    clip = [e["clip"] for e in ex]
    feats = [W.feature(i) for i in imgs]
    cons = [W.icon_quality(i) for i in imgs]
    n = len(ex)
    print(f"{n} kills with a known weapon, {len(set(lab))} weapons, {len(set(clip))} clips")
    S = np.eye(n, dtype=np.float32)
    for i in range(n):
        for j in range(i + 1, n):
            S[i, j] = S[j, i] = W.similarity(feats[i], feats[j])

    res = collections.Counter()
    bad = []
    if a.icons:
        tpl = W.load_templates()
        print(f"icons/: {len(tpl)} icons of {len({t[0] for t in tpl})} weapons")
        for i in range(n):
            scores: dict[str, float] = {}
            for name, tf, _, path in tpl:
                s = W.similarity(feats[i], tf)
                if s < 0.999:        # not the icon saved from this very kill
                    scores[name] = max(scores.get(name, -1.0), s)
            out, w, s = decide(scores, cons[i])
            res[out, w == lab[i]] += 1
            if out != "unnamed" and w != lab[i]:
                bad.append((out, i, w, s))
    else:
        examples = list(zip(lab, feats, cons, clip))
        sim = lambda i, j: float(S[i, j])
        for c in sorted(set(clip)):
            others = [i for i in range(n) if clip[i] != c]
            picked = W.pick_icons([examples[i] for i in others], sim=lambda x, y: sim(others[x], others[y]))
            icons = [others[k] for k in picked]
            for i in (i for i in range(n) if clip[i] == c):
                scores = {}
                for j in icons:
                    scores[lab[j]] = max(scores.get(lab[j], -1.0), float(S[i, j]))
                out, w, s = decide(scores, cons[i])
                res[out, w == lab[i]] += 1
                if out != "unnamed" and w != lab[i]:
                    bad.append((out, i, w, s))

    named, wrong = res["named", True], res["named", False]
    print(f"named:   {named + wrong:4d}  right {named}, WRONG {wrong}")
    print(f"flagged: {res['flagged', True] + res['flagged', False]:4d}  "
          f"(guess right {res['flagged', True]}, wrong {res['flagged', False]}; you're asked)")
    print(f"unnamed: {res['unnamed', True] + res['unnamed', False]:4d}  (you name them, look-alikes grouped)")
    if bad:
        print("Confusions:", ", ".join(f"{t} -> {w}: {k}" for (t, w), k in collections.Counter(
            (lab[i], w) for _, i, w, _ in bad).most_common()))
    if a.list:
        for out, i, w, s in sorted(bad, key=lambda b: (b[0], lab[b[1]])):
            print(f"  {out:7s} {ex[i]['file']} {lab[i]} -> {w} ({s:.3f})  {clip[i]} @ {ex[i]['time']}")

    from scipy.cluster.hierarchy import fcluster, linkage
    from scipy.spatial.distance import squareform
    groups = fcluster(linkage(squareform(np.clip(1 - S, 0, 2), checks=False), "average"), 1 - W.GROUP_T, "distance")
    by = collections.defaultdict(list)
    for g, w in zip(groups, lab):
        by[g].append(w)
    pure = sum(collections.Counter(v).most_common(1)[0][1] for v in by.values()) / n
    print(f"grouping: {len(by)} groups, {pure:.1%} of kills grouped with their own weapon")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
