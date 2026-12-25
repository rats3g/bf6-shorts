"""Stage 3: name the weapon used for each kill from its kill-feed icon.

BF6 shows no weapon name by the ammo counter, only an icon, so every kill is labelled
from the icon on its own kill-feed line (never per clip: weapon switches happen).

Icons are see-through, so crops are compared as normalised pale-pixel masks plus edge
maps at a standard size, each icon cut to its own extent and slid along the other line.
Crops that match a saved template in icons/ clearly better than any other weapon are
labelled directly; the rest are grouped by similarity and each group is named once by you.
Only weapons you named become icons, and only clear crops (not faint ones on bright
backgrounds). dev/eval_weapons.py measures all this against kills with a known weapon.
"""
from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path

import cv2
import numpy as np
from rapidfuzz import fuzz, process

from . import kills as K
from .detect import light_mask
from .util import (ASSETS, CMD, ICONS, WORK, atomic_imwrite, atomic_write_bytes, atomic_write_json, delete_file, imread, locked, log,
                   read_made)

STD_W, STD_H = 150, 30   # the saved icon window (1080p reference size)
MATCH_OK = 0.945         # similarity to accept a saved icon (PW7A2 and SGX reach 0.943)
MARGIN_MIN = 0.03        # ... and its lead over the next weapon (look-alike rifles tie closer)
GUESS_MIN = 0.80         # below MATCH_OK but above this: best guess, flagged for review
GUESS_CONF = 0.6         # confidence cap for guesses (below the 0.7 review threshold)
LEFTOVER_MAX = 2         # groups this small are guessed and reviewed rather than asked about
GROUP_T = 0.88           # average similarity within a group
ICON_CONTRAST_MIN = 100  # fainter crops (icon over a bright background) never become icons or get named for sure
ICONS_PER_WEAPON = 12
ICON_INK_MIN = 150       # icon pixels a usable crop shows (top-hat > 60 in its first 90 columns)
GROUPS_JSON = WORK / "groups" / "groups.json"


# ---------------------------------------------------------------- features
SHIFT_Y = 4   # px of vertical misalignment tolerated when comparing icons (any horizontal)


def feature(img: np.ndarray) -> np.ndarray | None:
    """Icon window (fixed size, starts right after my name) -> normalised feature image.

    The icon is see-through, so instead of raw pixels we keep what is brighter than its
    local surroundings (a large white top-hat, which flattens sky and walls), combined with
    edges, and blank out the red victim name that follows short icons.
    """
    if img is None or img.size == 0:
        return None
    img = cv2.resize(img, (STD_W, STD_H), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    th = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (25, 25)))
    th = th.astype(np.float32)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    e = cv2.magnitude(gx, gy)
    f = th / (th.max() + 1e-6) + 0.5 * e / (e.max() + 1e-6)
    # Blank out everything from the victim name (first wide run of red) onward.
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    red = (((hsv[..., 0] < 12) | (hsv[..., 0] > 165)) & (hsv[..., 1] > 90) & (hsv[..., 2] > 140))
    cols = red.sum(axis=0) >= 2
    run = 0
    for c in range(8, STD_W):
        run = run + 1 if cols[c] else 0
        if run >= 4:
            f[:, c - run + 1:] = 0
            break
    # Keep only the weapon icon: stop at the first clear gap after it, so modifier icons
    # that follow it (e.g. the arrow marker) don't split one weapon into several groups.
    cols = (th > 40).sum(axis=0) >= 2
    on = np.where(cols)[0]
    if on.size:
        gap, c = 0, on[0]
        while c < STD_W:
            gap = 0 if cols[c] else gap + 1
            if gap >= 7:
                f[:, c - gap + 1:] = 0
                break
            c += 1
    f = cv2.GaussianBlur(f, (3, 3), 0)
    return f.astype(np.float32)


def aspect(img) -> float:
    return 1.0


def _icon_extent(f: np.ndarray) -> np.ndarray:
    """The part of a feature image that holds the icon (rows and columns with feature mass)."""
    col, row = f.sum(0), f.sum(1)
    cs = np.where(col > 0.08 * col.max())[0]
    rs = np.where(row > 0.08 * row.max())[0]
    if not cs.size or not rs.size:
        return f
    return f[rs[0]:rs[-1] + 1, cs[0]:cs[-1] + 1]


def similarity(fa, fb, aa: float = 1.0, ab: float = 1.0) -> float:
    """How alike two icons are: each, cut to its own extent, is slid along the other's whole
    line (so a crop that starts early still lines up) and the lower of the two scores counts."""
    if fa is None or fb is None:
        return 0.0
    out = 1.0
    for line, icon in ((fa, fb), (fb, fa)):
        t = _icon_extent(icon)
        if t.shape[0] < 4 or t.shape[1] < 8 or t.std() < 1e-6:
            return 0.0
        padded = cv2.copyMakeBorder(line, SHIFT_Y, SHIFT_Y, 4, 4, cv2.BORDER_CONSTANT, value=0)
        if padded.shape[0] < t.shape[0] or padded.shape[1] < t.shape[1]:
            return 0.0
        out = min(out, float(cv2.matchTemplate(padded, t, cv2.TM_CCOEFF_NORMED).max()))
    return out


def _tophat(img) -> np.ndarray:
    gray = cv2.cvtColor(cv2.resize(img, (STD_W, STD_H), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    return cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (25, 25)))


def contrast(img) -> float:
    """How clearly the icon stands out (peak of a white top-hat): low over bright backgrounds."""
    if img is None or img.size == 0:
        return 0.0
    return float(_tophat(img).max())


_NAME_TPLS: list | None = None


def shows_my_name(img) -> bool:
    """Does the crop show "▸ <my name>" (the crop window started too early, so the icon is
    cut off or missing)? Same marker and name templates as detection."""
    global _NAME_TPLS
    from .detect import tophat, tophat_kernel
    from .names import BUILT, _scaled, marker_template

    if _NAME_TPLS is None:
        _NAME_TPLS = [(marker_template(1080), 0.9)]
        for p in BUILT.glob("*_*.png"):
            h = p.stem.rsplit("_", 1)[1]
            if h.isdigit():
                t = imread(p, cv2.IMREAD_GRAYSCALE)
                if t is not None:
                    t = _scaled(t, int(h), 1080)
                    _NAME_TPLS += [(t, 0.75), (t[:, t.shape[1] // 3:], 0.75)]
    th = tophat(cv2.resize(img, (STD_W, STD_H), interpolation=cv2.INTER_AREA), tophat_kernel(1080))
    for t, need in _NAME_TPLS:
        if t is not None and t.shape[0] <= th.shape[0] and t.shape[1] <= th.shape[1] and t.std() > 0:
            if float(cv2.matchTemplate(th, t, cv2.TM_CCOEFF_NORMED).max()) >= need:
                return True
    return False


def icon_quality(img) -> float:
    """How usable a crop is as an icon or for a sure name: its contrast, or 0 when little of an
    icon shows (ICON_INK_MIN) or the crop shows my own name instead."""
    if img is None or img.size == 0:
        return 0.0
    th = _tophat(img)
    if int((th[:, :90] > 60).sum()) < ICON_INK_MIN or shows_my_name(img):
        return 0.0
    return float(th.max())


def pick_icons(examples: list[tuple], per_weapon: int = ICONS_PER_WEAPON,
               keep: set[int] = frozenset(), sim=None) -> list[int]:
    """Which examples (weapon, feature, icon_quality[, clip]) to keep as icons: per weapon, the
    kept ones (`keep`, e.g. icons already saved) and then usable examples, most typical first
    (most like the weapon's examples from other clips), skipping near-copies, up to
    per_weapon. Returns indexes. Typical rather than varied: an odd example (overlapping
    line, cut-off icon) makes a bad icon that names other weapons' kills; and odd crops from
    one clip look like each other, so they don't count for each other. sim(i, j): similarity
    of two examples (cached by callers that pick often)."""
    if sim is None:
        sim = lambda i, j: similarity(examples[i][1], examples[j][1])
    clip = lambda i: examples[i][3] if len(examples[i]) > 3 else i
    by: dict[str, list[int]] = {}
    for i, (w, f, q, *_) in enumerate(examples):
        if f is not None and (i in keep or q >= ICON_CONTRAST_MIN):
            by.setdefault(w, []).append(i)
    out: list[int] = []
    for w, idx in by.items():
        def typical(i):
            others = [j for j in idx if clip(j) != clip(i)] or [j for j in idx if j != i]
            s = sorted((sim(i, j) for j in others), reverse=True)[:5]
            return float(np.mean(s)) if s else 1.0
        have = [i for i in idx if i in keep]
        for i in sorted((i for i in idx if i not in keep), key=typical, reverse=True):
            if len(have) >= per_weapon:
                break
            if not have or max(sim(i, h) for h in have) < 0.985:
                have.append(i)
        out += have
    return out


def sim_to_conf(sim: float) -> float:
    return float(np.clip((sim - 0.80) / 0.15, 0.0, 1.0))


# ---------------------------------------------------------------- names
def _weapon_lines() -> list[str]:
    p = ASSETS / "weapons.txt"
    if not p.exists():
        return []
    return [ln.strip() for ln in p.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]


def weapon_list() -> list[str]:
    return [ln for ln in _weapon_lines() if "=" not in ln]


def aliases() -> dict[str, str]:
    out = {}
    for ln in _weapon_lines():
        if "=" in ln:
            a, _, b = ln.partition("=")
            out[a.strip().lower()] = b.strip()
    return out


def normalise_name(name: str) -> str:
    name = name.strip()
    if name.lower() in aliases():
        return aliases()[name.lower()]
    names = weapon_list()
    if not names or not name:
        return name
    best = process.extractOne(name, names, scorer=fuzz.WRatio)
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    if best and (best[1] >= 92 or norm(best[0]) == norm(name)):
        return best[0]
    return name


def safe_file(name: str) -> str:
    """A weapon's name as icon file names start: characters Windows refuses become "_", and so
    do "~" (see icon_file) and a trailing " (2)", so every icon name reads back (icon_name)."""
    s = re.sub(r'[\\/:*?"<>|~]', "_", name).strip()
    return re.sub(r" \((\d+)\)$", r" _\1_", s) or "unnamed"


NAME_MAX = 40


def names_there(rows: list[dict]) -> set[str]:
    """The weapons that have kills or icons."""
    return {(r.get("weapon") or "").strip() for r in rows} - {""} | {icon_name(p.stem)[0] for p in _icon_paths()}


def weapon_name(typed: str, there, known: bool = True) -> str:
    """The name for a weapon that someone typed: as it is spelled already (among `there`, those with kills or icons,
    and the tool's list), whatever the case (known). SystemExit: it can't be one. Icons are files named after their
    weapon, and moments.csv separates weapons with ";": a name that one of them can't hold would become two weapons."""
    name = " ".join(str(typed or "").split())
    if name in there:
        return name
    if known:
        name = next((w for w in ["unknown", "not a kill", *there, *weapon_list()] if w.lower() == name.lower()), name)
    if name.lower() == "any":           # what a recipe calls all of them
        raise SystemExit(f"{name!r} isn't a weapon's name")
    if len(name) > NAME_MAX:
        raise SystemExit(f"That name is too long ({NAME_MAX} characters at most)")
    if name not in there and (safe_file(name) != name or ";" in name or not name.isprintable()):
        raise SystemExit(r"A weapon's name can't hold \ / : * ? " + '" < > | ~ ; or end in a number in brackets')
    return name


# ---------------------------------------------------------------- templates
def load_templates() -> list[tuple[str, np.ndarray, float, Path]]:
    """Saved icons. Any named `unknown` are ignored: matching one names nothing."""
    migrate_icon_names()
    out = []
    for p in _icon_paths():
        w = icon_name(p.stem)[0]
        if w.lower() == "unknown":
            continue
        img = imread(p)
        f = feature(img)
        if f is not None:
            out.append((w, f, aspect(img), p))
    return out


def best_template(img, templates) -> tuple[str | None, float]:
    name, sim, _ = best_template_margin(img, templates)
    return name, sim


def best_template_margin(img, templates) -> tuple[str | None, float, float]:
    """Best weapon, its similarity, and its lead over the next-best *different* weapon."""
    f = feature(img)
    per: dict[str, float] = {}
    for name, tf, _, _ in templates:
        s = similarity(f, tf)
        if s > per.get(name, -1.0):
            per[name] = s
    if not per:
        return None, -1.0, 0.0
    ranked = sorted(per.items(), key=lambda kv: -kv[1])
    second = ranked[1][1] if len(ranked) > 1 else -1.0
    return ranked[0][0], ranked[0][1], ranked[0][1] - second


_NUMBERED = re.compile(r"(?P<w>.+?)(?: \((?P<k>\d+)\)|~(?P<old>\d+))")
_ICON_LOCK = threading.Lock()


def icon_file(base: str, k: int) -> str:
    """The file name of a weapon's k-th icon: <base>.png, then <base> (2).png, <base> (3).png ...

    Up to v0.8.0 they were <base>~2.png ...: on drives that make 8.3 short names, Windows gives
    a long name such as USG-90~15.png the alias USG-90~2.PNG, and creating USG-90~2.png then
    opened that file and wrote over it (git writes a checkout in name order). A name without
    "~" is never an alias, and with a space it isn't an 8.3 name either, so it can't clash
    with any short name, whatever order files are written in. (tests/test_icon_names.py)"""
    return f"{base}.png" if k == 1 else f"{base} ({k}).png"


def icon_name(stem: str) -> tuple[str, int]:
    """(weapon, k) from an icon's file name without .png: both <base> (k) and the old <base>~k."""
    m = _NUMBERED.fullmatch(stem)
    return (m["w"], int(m["k"] or m["old"])) if m else (stem, 1)


def _icon_paths() -> list[Path]:
    """icons/*.png by weapon, then number."""
    def key(p):
        w, k = icon_name(p.stem)
        return w, k, p.name
    return sorted(ICONS.glob("*.png"), key=key)


def migrate_icon_names() -> int:
    """Renames icons/<base>~k.png (releases up to v0.8.0 and icons saved with them) to
    <base> (k).png, or the weapon's next free number if that name is taken: no icon is ever
    written over. A file with the same bytes as the icon already there is a copy and is
    dropped. Returns how many it renamed or dropped; running it again changes nothing.

    Goes by the folder's listing, never by whether a name opens: once USG-90~2.png is renamed,
    another file may get USG-90~2.PNG as its 8.3 alias, and that name then opens it. Renames
    in place (os.rename), so NTFS name tunneling can't swap in an old long name: the new
    names have a space, and a short name never does."""
    if not ICONS.is_dir():
        return 0
    with _ICON_LOCK:
        listed = {n.lower(): n for n in os.listdir(ICONS)}   # long names only, never aliases
        old = [n for n in listed.values() if n.lower().endswith(".png") and _legacy(n[:-4])]
        done = 0
        for n in sorted(old, key=lambda n: (icon_name(n[:-4]), n)):
            base, k = icon_name(n[:-4])
            src = ICONS / n
            try:
                data = src.read_bytes()
                k = max(k, 2)
                while (there := listed.get(icon_file(base, k).lower())) and (ICONS / there).read_bytes() != data:
                    k += 1
                if there:                                   # a copy of the icon already there
                    os.remove(src)
                    log(f"  icons/{n} is a copy of icons/{there}: removed")
                else:
                    dst = icon_file(base, k)
                    os.rename(src, ICONS / dst)             # (Windows: raises if dst exists, never writes over it)
                    listed[dst.lower()] = dst
                    now = set(os.listdir(ICONS))
                    if dst not in now or n in now or (ICONS / dst).read_bytes() != data:
                        log(f"  icons/{n} -> {dst}: the rename didn't come out as expected")
                        continue
                del listed[n.lower()]
                done += 1
            except OSError as e:                            # (a locked file; another thread got there first)
                log(f"  could not rename icons/{n}: {e}")
        if done:
            log(f"  renamed {done} icon(s) in icons/ from <weapon>~N.png to <weapon> (N).png")
        return done


def _legacy(stem: str) -> bool:
    m = _NUMBERED.fullmatch(stem)
    return bool(m and m["old"])


def save_template(name: str, img: np.ndarray) -> Path:
    ICONS.mkdir(exist_ok=True)
    migrate_icon_names()
    base = safe_file(name)
    k = 1
    while (ICONS / icon_file(base, k)).exists():
        k += 1
    p = ICONS / icon_file(base, k)
    atomic_imwrite(p, img)
    return p


def restore_icon(p: Path, data: bytes) -> Path:
    """Puts a removed icon back as it was, under its weapon's next free name if another icon has
    taken its own since. Returns the file."""
    base, k = icon_name(p.stem)
    while p.exists() and p.read_bytes() != data:
        k += 1
        p = ICONS / icon_file(base, k)
    if not p.exists():
        atomic_write_bytes(p, data)
    return p


# ---------------------------------------------------------------- stage 3
@locked
def run_weapons(clips: dict, todo: list[str], hint: str | None = None) -> dict:
    """Label kills of clips in `todo`. Returns counts. Clips whose kills all have a weapon
    are marked done; kills in unnamed groups wait for review-kills (or `run.py name`)."""
    log(f"Stage 3: weapon identification ({len(todo)} clip{'s' if len(todo) != 1 else ''})")
    rows = K.load()
    templates = load_templates()
    todo_set = set(todo)
    pending = []
    matched = 0
    for r in rows:
        if r["clip"] not in todo_set or K.is_true(r["manual"]) or r.get("weapon"):
            continue
        img = imread(K.crop_path(r["clip"], r["timestamp"]))
        if img is None:
            r["weapon"], r["method"] = "unknown", "no-icon"
            r["confidence"] = f"{min(float(r['detect_conf'] or 0), 0.3):.2f}"
            continue
        if match_icon(r, img, templates):
            matched += 1
        else:
            pending.append(r)
    K.save(rows)
    texts = sum(1 for r in rows if r["clip"] in todo_set and r.get("method") == "text")
    log(f"  {matched} kills matched saved icons, {len(pending)} need a name"
        + (f", {texts} read from weapon text" if texts else ""))
    if pending:
        groups = build_groups(pending)
        if label_leftovers():
            log("  only tiny groups: labeled with best guesses for the low-confidence review")
        else:
            log(f"  {len(pending)} kill(s) in {len(groups)} group(s) of look-alike icons need a weapon name:")
            where = f"at {hint}" if hint else f"with {CMD} review-kills"
            log(f"  name them {where} (naming one names the look-alikes)")
    else:            # the groups of an earlier run may hold kills named since
        _save_groups(read_made(GROUPS_JSON, []) or [], {K.key(r): r for r in rows})
    mark_weapon_stage(clips, todo)
    return {"matched": matched, "pending": len(pending)}


def match_icon(r: dict, img, templates) -> str | None:
    """Name kill `r` from a saved icon its crop matches (MATCH_OK). Nearly tied with another
    weapon, or a faint crop (bright background): named with low confidence, so you're asked."""
    name, sim, margin = best_template_margin(img, templates)
    if not name or sim < MATCH_OK:
        return None
    _set_weapon(r, name, "icon-match", sim)
    if margin < MARGIN_MIN or icon_quality(img) < ICON_CONTRAST_MIN:
        r["confidence"] = f"{min(float(r['confidence']), GUESS_CONF):.2f}"
    return name


def _set_weapon(r: dict, name: str, method: str, sim: float):
    r["weapon"] = name
    r["method"] = method
    wconf = sim_to_conf(sim)
    r["confidence"] = f"{min(float(r.get('detect_conf') or 1), wconf):.2f}"


def mark_weapon_stage(clips: dict, todo: list[str]):
    from datetime import datetime
    from .inventory import save_clips

    rows = K.load()
    for cid in todo:
        if cid not in clips:
            continue
        mine = [r for r in rows if r["clip"] == cid]
        if all(r.get("weapon") for r in mine) and clips[cid].get("stages", {}).get("detect"):
            clips[cid].setdefault("stages", {})["weapons"] = {"done": datetime.now().isoformat(timespec="seconds")}
        else:
            clips[cid].get("stages", {}).pop("weapons", None)
    save_clips(clips)


def build_groups(pending: list[dict]) -> list[dict]:
    """Group unlabelled crops by visual similarity; write a sample sheet per group."""
    items = []
    for r in pending:
        img = imread(K.crop_path(r["clip"], r["timestamp"]))
        f = feature(img)
        if f is not None:
            items.append({"key": K.key(r), "row": r, "img": img, "f": f, "a": aspect(img)})
    # Average-linkage clustering: a crop joins a group only if it resembles the group as a
    # whole, so similar rifles don't chain together the way nearest-member grouping does.
    # (Checked on clips named after their weapon: ~96% of kills land with their own weapon.)
    groups: list[list[dict]] = [[it] for it in items]
    if len(items) > 1:
        from scipy.cluster.hierarchy import fcluster, linkage
        from scipy.spatial.distance import squareform

        n = len(items)
        S = np.eye(n, dtype=np.float32)
        for i in range(n):
            for j in range(i + 1, n):
                S[i, j] = S[j, i] = similarity(items[i]["f"], items[j]["f"])
        Z = linkage(squareform(np.clip(1 - S, 0, 2), checks=False), "average")
        labels = fcluster(Z, 1 - GROUP_T, "distance")
        by: dict[int, list[dict]] = {}
        for it, lab in zip(items, labels):
            by.setdefault(int(lab), []).append(it)
        groups = list(by.values())
    groups.sort(key=len, reverse=True)

    gdir = GROUPS_JSON.parent
    gdir.mkdir(parents=True, exist_ok=True)
    for old in gdir.glob("group_*.png"):
        delete_file(old)
    from .inventory import load_clips
    clips = load_clips()
    out = []
    for i, g in enumerate(groups, 1):
        rep = max(g, key=lambda m: np.mean([similarity(m["f"], o["f"], m["a"], o["a"]) for o in g]))
        gid = f"group_{i:02d}"
        sheet = group_sheet(rep, g)
        atomic_imwrite(gdir / f"{gid}.png", sheet)
        proposal, why = propose(g, clips)
        out.append({"id": gid, "size": len(g), "members": [m["key"] for m in g], "rep": rep["key"],
                    "proposal": proposal, "why": why, "image": str(gdir / f"{gid}.png")})
    atomic_write_json(GROUPS_JSON, out)
    write_overview(out)
    return out


def write_overview(groups: list[dict]):
    """All group sample sheets stacked in one image: work/groups/overview.png."""
    ims = []
    for g in groups:
        im = imread(g["image"])
        if im is None:
            continue
        label = f"{g['id']}: {g['size']} kill(s)" + (f"  proposed: {g['proposal']}" if g.get("proposal") else "")
        head = np.full((26, im.shape[1], 3), 60, np.uint8)
        cv2.putText(head, label, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        ims.append(np.vstack([head, im]))
    if ims:
        w = max(i.shape[1] for i in ims)
        ims = [cv2.copyMakeBorder(i, 0, 4, 0, w - i.shape[1], cv2.BORDER_CONSTANT, value=(30, 30, 30)) for i in ims]
        atomic_imwrite(GROUPS_JSON.parent / "overview.png", np.vstack(ims))


def group_sheet(rep: dict, members: list[dict]) -> np.ndarray:
    """Large sample on top, then up to 12 members, all on a dark background."""
    def fit(img, h):
        return cv2.resize(img, (max(1, int(img.shape[1] * h / img.shape[0])), h), interpolation=cv2.INTER_CUBIC)
    top = fit(rep["img"], 96)
    thumbs = [fit(m["img"], 40) for m in members[:12]]
    width = max(top.shape[1], sum(t.shape[1] + 8 for t in thumbs) // 2 + 8, 320)
    canvas = np.full((96 + 16 + 2 * 48 + 8, width, 3), 30, np.uint8)
    canvas[8:8 + 96, 8:8 + top.shape[1]] = top[:, : width - 8]
    x, y = 8, 96 + 16
    for t in thumbs:
        if x + t.shape[1] > width - 8:
            x, y = 8, y + 48
        if y + 40 > canvas.shape[0]:
            break
        canvas[y:y + 40, x:x + t.shape[1]] = t
        x += t.shape[1] + 8
    return canvas


def propose(group: list[dict], clips: dict) -> tuple[str | None, str]:
    """Guess a name from clip file names like 'P90_Triple_Kill.mp4' (the label you used)."""
    votes: dict[str, int] = {}
    for m in group:
        name = clips.get(m["row"]["clip"], {}).get("name", "")
        pre = re.match(r"([A-Za-z0-9]+)_", name)
        if pre and not re.match(r"\d{4}", pre.group(1)):
            w = normalise_name(pre.group(1))
            if w in weapon_list():
                votes[w] = votes.get(w, 0) + 1
    if not votes:
        return None, ""
    w, n = max(votes.items(), key=lambda kv: kv[1])
    total = sum(votes.values())
    if n >= 2 and n / total >= 0.7:
        return w, f"{n} of {total} kills from clips you named {w}_*"
    return None, ""


def apply_group_name(group_id: str, name: str) -> int:
    groups = read_made(GROUPS_JSON, []) or []
    g = next((g for g in groups if g["id"] == group_id), None)
    if not g:
        raise SystemExit(f"No group {group_id}. Run `{CMD} name --list`.")
    if not name.strip():         # "group_01= M4A1": the space makes two of it
        raise SystemExit(f'No weapon name for {group_id}. Run e.g. `{CMD} name "{group_id}=M250"`.')
    rows = K.load()
    if name.strip().lower() != "skip":
        name = weapon_name(name, names_there(rows))
    name = name.strip()
    by_key = {K.key(r): r for r in rows}
    # A kill corrected since (`fix` leaves the groups) shows another weapon: no icon of it for this one.
    members = [r for k in g["members"] if (r := by_key.get(k)) and not K.is_true(r["manual"])]
    rep = by_key.get(g["rep"])
    if rep not in members:
        rep = members[0] if members else None
    if name.lower() != "skip":
        # Save the representative plus up to four varied members (e.g. on bright backgrounds)
        # so later kills of this weapon match without asking.
        imgs = [imread(K.crop_path(r["clip"], r["timestamp"])) for r in members]
        rep_img = imread(K.crop_path(rep["clip"], rep["timestamp"])) if rep else None
        if rep_img is not None:
            keep = [rep_img]
            rf0 = feature(rep_img)
            others = sorted((similarity(feature(i), rf0), n) for n, i in enumerate(imgs) if i is not None)
            keep += [imgs[n] for sim, n in others if 0.85 <= sim < 0.95][:4]
            for img in (i for i in keep if icon_quality(i) >= ICON_CONTRAST_MIN):
                p = save_template(name, img)
                log(f"  saved template icons/{p.name}")
    rf, ra = None, 1.0
    if rep:
        ri = imread(K.crop_path(rep["clip"], rep["timestamp"]))
        rf, ra = feature(ri), aspect(ri)
    for r in members:
        img = imread(K.crop_path(r["clip"], r["timestamp"]))
        sim = similarity(feature(img), rf, aspect(img), ra) if img is not None else 0.0
        _set_weapon(r, "unknown" if name.lower() == "skip" else name, "icon-group", max(sim, 0.85))
    K.save(rows)
    groups = [x for x in groups if x["id"] != group_id]
    atomic_write_json(GROUPS_JSON, groups)
    return len(members)


def label_leftovers(force: bool = False) -> int:
    """Kills still unnamed once every group of LEFTOVER_MAX+1 or more kills is named: give
    each its best guess (or 'unknown') with low confidence so the low-confidence review
    (stage 5) covers them instead of a question per tiny group."""
    templates = load_templates()
    rows = K.load()
    groups = read_made(GROUPS_JSON, []) or []
    if not groups or (not force and any(g["size"] > LEFTOVER_MAX for g in groups)):
        return 0
    keys = {k for g in groups for k in g["members"]}
    n = 0
    for r in rows:
        if K.key(r) not in keys or r.get("weapon") or K.is_true(r["manual"]):
            continue
        img = imread(K.crop_path(r["clip"], r["timestamp"]))
        name, sim = best_template(img, templates) if img is not None else (None, 0.0)
        if name and sim >= GUESS_MIN:
            r["weapon"], r["method"] = name, "icon-guess"
        else:
            r["weapon"], r["method"] = "unknown", "icon-unmatched"
        r["confidence"] = f"{min(float(r.get('detect_conf') or 1), GUESS_CONF * max(0.0, min(1.0, sim)) / 0.93):.2f}"
        n += 1
    K.save(rows)
    atomic_write_json(GROUPS_JSON, [])
    return n


def icons_of(name: str) -> list[Path]:
    """A weapon's icons, by number."""
    return [p for p in _icon_paths() if icon_name(p.stem)[0] == safe_file(name)]


def free_icon(name: str, k: int = 1) -> Path:
    """The weapon's first icon file from number k on that isn't there yet."""
    while (ICONS / icon_file(safe_file(name), k)).exists():
        k += 1
    return ICONS / icon_file(safe_file(name), k)


def move_icon(p: Path, dst: Path, wait: float = 3.0):
    """Renames an icon, never over another; tries for a moment, as Windows refuses while a page
    is loading it."""
    end = time.monotonic() + wait
    while True:
        if dst.exists() and not os.path.samefile(p, dst):   # (samefile: a case-only rename)
            raise FileExistsError(f"not renaming {p.name}: {dst.name} already exists")
        try:
            return os.rename(p, dst)
        except PermissionError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.05)


def move_icons(old: str, new: str) -> list[tuple[str, str]]:
    """Gives a weapon's icons to another name: all of them, or none if one can't be renamed (the
    error is raised). They take the new weapon's free names (gaps first); no icon is ever
    written over. Returns the file names, (before, after)."""
    migrate_icon_names()
    same = safe_file(old).lower() == safe_file(new).lower()     # only its case: the numbers stay
    done: list[tuple[str, str]] = []
    try:
        for p in icons_of(old):
            dst = free_icon(new)
            if same:
                dst = ICONS / icon_file(safe_file(new), icon_name(p.stem)[1])
                if dst.exists() and not os.path.samefile(p, dst):
                    dst = free_icon(new)
            if p.name != dst.name:
                move_icon(p, dst)
            done.append((p.name, dst.name))
    except OSError:
        put_back(done)
        raise
    return done


def put_back(moves: list[tuple[str, str]]):
    """Takes move_icons back."""
    for was, now in reversed(moves):
        if was != now:
            move_icon(ICONS / now, ICONS / was)


def trusted_examples() -> list[tuple[str, np.ndarray, dict]]:
    """Kill crops whose weapon you decided (manual=true): (weapon, crop, kills.csv row).
    Only these teach icons/: a kill the tool named itself may be wrong, and saving its icon
    would name more kills wrongly."""
    out = []
    for r in K.load():
        w = (r.get("weapon") or "").strip()
        if not K.is_true(r["manual"]) or not w or w == "unknown" or K.is_text(r):
            continue        # text lines: the crop shows "[weapon]" text, not an icon
        img = imread(K.crop_path(r["clip"], r["timestamp"]))
        if img is not None:
            out.append((w, img, r))
    return out


def enrich_templates(max_per_weapon: int = ICONS_PER_WEAPON) -> int:
    """Add examples of each weapon you named to icons/ (see pick_icons), so later kills on
    other backgrounds match without being asked about again. Returns how many were added."""
    templates = load_templates()
    named = {n for n, _, _, _ in templates}
    ex = [(n, f, 255.0) for n, f, _, _ in templates]
    keep = set(range(len(ex)))
    cands = [(w, img, r) for w, img, r in trusted_examples() if w in named]
    ex += [(w, feature(img), icon_quality(img), r["clip"]) for w, img, r in cands]
    added = 0
    for i in pick_icons(ex, max_per_weapon, keep):
        if i not in keep:
            save_template(*cands[i - len(templates)][:2])
            added += 1
    return added


def match_saved_icons(keys=None, templates=None) -> list[tuple[str, str]]:
    """Label still-unnamed kills (`keys`, or every kill in an icon group) that now match a
    saved icon, and drop named kills from their groups (group ids stay, no regrouping).
    Returns (key, weapon) for each kill it named."""
    templates = load_templates() if templates is None else templates
    rows = K.load()
    by_key = {K.key(r): r for r in rows}
    groups = read_made(GROUPS_JSON, []) or []
    if keys is None:
        keys = [k for g in groups for k in g["members"]]
    matched: dict[str, str] = {}
    for k in keys:
        r = by_key.get(k)
        if not r or r.get("weapon") or K.is_true(r["manual"]) or k in matched:
            continue
        img = imread(K.crop_path(r["clip"], r["timestamp"]))
        name = match_icon(r, img, templates) if img is not None else None
        if name:
            matched[k] = name
    if matched:
        K.save(rows)
    if groups:
        _save_groups(groups, by_key)
    return list(matched.items())


def _save_groups(groups: list[dict], by_key: dict[str, dict]):
    """Saves the icon groups with only their kills that still have no name."""
    for g in groups:
        keep = [k for k in g["members"] if k in by_key and not by_key[k].get("weapon")
                and not K.is_true(by_key[k]["manual"])]
        g["members"], g["size"] = keep, len(keep)
        if keep and g["rep"] not in keep:
            g["rep"] = keep[0]
    atomic_write_json(GROUPS_JSON, [g for g in groups if g["members"]])


def restore_groups(groups: list[dict]):
    """The icon groups as they were (`groups`), for kills that lost their name again. Not when
    stage 3 has grouped kills anew since: those groups are others with the same ids."""
    had = {g["id"]: set(g["members"]) for g in groups}
    now = read_made(GROUPS_JSON, []) or []
    if groups and all(set(g["members"]) <= had.get(g["id"], set()) for g in now):
        _save_groups(groups, {K.key(r): r for r in K.load()})


def rematch_pending():
    """After naming: label pending kills that now match a saved icon, and drop them from
    their groups. Group ids stay as they are (no regrouping) so you can keep naming."""
    from .inventory import load_clips

    matched = len(match_saved_icons())
    groups = read_made(GROUPS_JSON, []) or []
    mark_weapon_stage(load_clips(), sorted({r["clip"] for r in K.load()}))
    log(f"{matched} more kill(s) matched the saved icons; {sum(g['size'] for g in groups)} kill(s) "
        f"in {len(groups)} group(s) still unnamed")
    n = label_leftovers()
    if n:
        log(f"Only groups of {LEFTOVER_MAX} or fewer kills were left: gave those {n} kill(s) a best guess with low "
            f"confidence; they are listed by the low-confidence review (stage 5)")
        mark_weapon_stage(load_clips(), sorted({r["clip"] for r in K.load()}))


