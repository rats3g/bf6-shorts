"""Make the weapon-naming check's examples (tests/eval/weapons/ and weapons.csv) from a library.

    python dev/make_weapon_eval.py              # from the library next to run.py (or BF6_ROOT)

An example is a kill-feed crop (work/crops) whose weapon is trusted:
  manual     a weapon you set by hand (kills.csv manual=true), unless listed in DOUBTFUL
  clip-name  a kill in a clip named after its weapon (`M250_...`, `B36_...`, aliases from
             assets/weapons.txt) that analysis also named that weapon
Text lines (weapon written as text) are left out: they never use icons.
The examples replace what is there; dev/eval_weapons.py reads them.
"""
from __future__ import annotations

import csv
import re
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from bf6 import kills as K            # noqa: E402
from bf6 import weapons as W          # noqa: E402
from bf6.inventory import load_clips  # noqa: E402
from bf6.util import imread, atomic_imwrite  # noqa: E402

OUT = REPO / "tests" / "eval" / "weapons"
CSV = REPO / "tests" / "eval" / "weapons.csv"
FIELDS = ["file", "weapon", "source", "clip", "time"]

# Hand corrections whose weapon is in doubt (clip name, time): left out until checked again.
DOUBTFUL = {
    # One rifle, confirmed as B36A4; it isn't one (M4A1 or NSW-4, the icons tie).
    ("Battlefield 6 2026.11.27 - 22.32.56.101.DVR.mp4", 7.17), ("Battlefield 6 2026.11.27 - 22.32.56.101.DVR.mp4", 22.17),
    ("Battlefield 6 2026.11.27 - 22.32.24.100.DVR.mp4", 115.83), ("Battlefield 6 2026.11.27 - 22.32.24.100.DVR.mp4", 6.17),
    ("Battlefield 6 2026.11.27 - 22.32.24.100.DVR.mp4", 48.50),
    ("Battlefield 6 2026.11.27 - 22.40.56.102.DVR.mp4", 29.83), ("Battlefield 6 2026.11.27 - 22.40.56.102.DVR.mp4", 115.18),
    ("Battlefield 6 2026.11.27 - 22.40.56.102.DVR.mp4", 26.17), ("Battlefield 6 2026.11.27 - 22.40.56.102.DVR.mp4", 36.83),
    ("Battlefield 6 2026.11.27 - 22.40.56.102.DVR.mp4", 78.83), ("Battlefield 6 2026.11.27 - 22.40.56.102.DVR.mp4", 87.17),
    ("Battlefield 6 2026.11.27 - 22.40.56.102.DVR.mp4", 115.17),
    ("Battlefield 6 2026.08.23 - 22.59.42.11.DVR.mp4", 52.83),     # B36A4, but the M4A1 icon
    # Interdictor or MK 1 Mod 0; Mk 24 or MK 1 Mod 0; PW7A2 or M250; PW7A2 or SGX; SGX or M123K,
    # MK 1 Mod 0 or NSW-4.
    ("Battlefield 6 2026.10.17 - 23.03.42.07.DVR.mp4", 116.50), ("Battlefield 6 2026.10.17 - 23.03.42.07.DVR.mp4", 117.50),
    ("Battlefield 6 2026.12.13 - 22.15.44.100.DVR.mp4", 117.17),
    ("Battlefield 6 2026.01.17 - 14.14.13.08.DVR.mp4", 111.50),
    ("Battlefield 6 2026.12.07 - 22.50.05.31.DVR.mp4", 110.83),
    ("Battlefield 6 2026.12.06 - 21.38.48.18.DVR.mp4", 117.50),
    ("Battlefield 6 2026.12.13 - 22.16.07.101.DVR.mp4", 4.50),
    ("Battlefield 6 2026.11.11 - 23.01.53.05.DVR.mp4", 104.83),
    # Weapon in doubt, or the crop is no use as an example (found as bad icons on 2026-12-18).
    ("Battlefield 6 2026.11.10 - 16.05.08.04.DVR.mp4", 118.50),  # B36A4, but the M4A1 icon
    ("Battlefield 6 2026.11.27 - 22.32.24.100.DVR.mp4", 18.17),  # PW7A2, but a rifle icon
    ("Battlefield 6 2026.11.27 - 22.32.56.101.DVR.mp4", 29.50),  # PW7A2, but a rifle icon
    ("Battlefield 6 2026.01.11 - 23.55.17.03.DVR.mp4", 37.17),   # M250, but not an M250 icon
    ("KORD_Iberian_A_Overwatch.mp4", 57.17),                     # a teammate's line
    ("Battlefield 6 2026.12.08 - 22.13.44.36.DVR.mp4", 61.50),   # blurred
    ("Battlefield 6 2026.10.17 - 22.58.50.05.DVR.mp4", 105.17),  # blurred, crop starts early
    ("Battlefield 6 2026.08.11 - 15.38.22.07.DVR.mp4", 58.17),   # blurred
    ("Battlefield 6 2026.01.12 - 00.00.31.04.DVR.mp4", 26.50),   # another line overlaps
    ("Battlefield 6 2026.01.12 - 00.10.27.05.DVR.mp4", 32.83),   # another line overlaps
    ("2026-01-18_4_rats3g.mov", 77.50),                          # faint
    ("KORD_9_Streak.mp4", 62.17),                                # faint
    ("Battlefield 6 2026.12.13 - 22.16.07.101.DVR.mp4", 0.50),   # Mk 24, but like MK 1 Mod 0
    ("Battlefield 6 2026.12.13 - 22.16.07.101.DVR.mp4", 4.83),   # Mk 24, but like MK 1 Mod 0
    ("Battlefield 6 2026.01.31 - 01.14.53.11.DVR.mp4", 106.50),  # M123K, but like B36A4
    ("Battlefield 6 2026.01.31 - 01.14.53.11.DVR.mp4", 75.50),   # M123K, but like B36A4
    ("AK4D_Marauder_5_In_A_Box.mp4", 14.17),                     # a name hides the icon
    # A gun with a triangular skeleton stock, labelled MK 1 Mod 0 here and Interdictor at
    # 23.03.42.07 116.50/117.50; it is neither (the owner, 2026-12-18). Name not known yet.
    ("Battlefield 6 2026.10.17 - 23.03.42.07.DVR.mp4", 7.17),
    ("Battlefield 6 2026.10.17 - 23.03.42.07.DVR.mp4", 8.83),
    ("Battlefield 6 2026.10.18 - 22.04.30.13.DVR.mp4", 59.83),
    # NVO-228E by hand, but each shows another gun: B36A4-like, AK-like, ... (the owner,
    # 2026-12-18; the clip once named NVO_Marauder_7.mp4 is an SVK-8.6 one, now SVK_Marauder_7).
    ("B36_Right_Wing_Extremists.mp4", 74.83),
    ("Battlefield 6 2026.01.27 - 23.14.20.09.DVR.mp4", 2.83),
    ("Battlefield 6 2026.01.30 - 21.20.13.04.DVR.mp4", 109.17),
    ("Battlefield 6 2026.12.08 - 22.03.07.35.DVR.mp4", 116.83),
}


def clip_weapon(name: str) -> str | None:
    """The weapon a clip is named after (`M250_5_Kills.mp4` -> M250), if it is one."""
    m = re.match(r"([A-Za-z0-9\-. ]+?)_", name)
    if not m:
        return None
    w = W.normalise_name(m.group(1))
    return w if w in W.weapon_list() else None


def main():
    clips = load_clips()
    rows = []
    for r in K.load():
        if K.is_text(r) or r["clip"] not in clips:
            continue
        name, t = clips[r["clip"]]["name"], float(r["timestamp"])
        w = (r.get("weapon") or "").strip()
        if K.is_true(r["manual"]):
            if not w or w == "unknown" or (name, round(t, 2)) in DOUBTFUL:
                continue
            source = "manual"
        elif w and w == clip_weapon(name):
            source = "clip-name"
        else:
            continue
        img = imread(K.crop_path(r["clip"], t))
        if img is not None:
            rows.append((w, source, name, t, img))
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    rows.sort(key=lambda x: (x[0].lower(), x[2], x[3]))
    with open(CSV, "w", newline="", encoding="utf-8") as f:
        out = csv.DictWriter(f, FIELDS)
        out.writeheader()
        for i, (w, source, name, t, img) in enumerate(rows, 1):
            file = f"{i:04d}.png"
            atomic_imwrite(OUT / file, img)
            out.writerow({"file": file, "weapon": w, "source": source, "clip": name, "time": f"{t:.2f}"})
    weapons = sorted({x[0] for x in rows})
    print(f"{len(rows)} examples of {len(weapons)} weapons in {OUT.relative_to(REPO)}")


if __name__ == "__main__":
    main()
