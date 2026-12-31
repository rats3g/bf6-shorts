"""Disk use: what work/ and shorts/ take, and cleaning up what nothing needs any more.

work/ is mostly caches the tool makes again when they're needed: moment previews and
thumbnails (stage 6), rendered cuts (build), audio mixes (review page), upload thumbnails,
kill images (detection). Each file of a cache is

  used       something current needs it: kept
  only copy  used, and its clip is missing, so it can't be made again: kept
  unsure     a short can't be read or planned (a typing mistake in its recipe or style, say), or
             its last build had a cut of a missing clip that isn't rendered as the short is now
             (another style or trim): it can't be told which files are that short's, and one may
             be the only copy. Kept until the short is put right, goes back, or is built without it
  unused     nothing needs it: clean-up deletes it

Unused, by cache:
  previews  a moment that no longer exists (moments merge or split when kills change), a
            whole streak no cut list holds, or a moment of a missing clip that no cut list
            holds (made again by analysis if the clip comes back)
  cuts      no short's cut list (as it is now, in its style) renders it: a short going back to
            an old version renders it again. Cuts of a missing clip that a short uses are the
            only copy: build uses them in place of the clip (build.plan_short).
  mixes     a moment no short's cut list holds
  upload    a short that no longer exists
  build     what a build that didn't finish left (never while one runs: the home page
            refuses clean-up during analysis and builds)
  drafts    all of it: a quick draft is made to look at once, and soon made again
  kill images  a clip with no kills in kills.csv
Everything else in work/ (backups, name templates, logs, the update download, ...) is never
deleted here.

A built video (shorts/<name>/<name>.mp4) can be deleted on its own while the short can be
built again: every cut's clip is there, or its cut is in work/cuts.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from . import build as B
from . import kills as K
from . import shorts as R
from .inventory import load_clips
from .moments import STREAK, with_streaks
from .util import SHORTS, WORK, delete_file, log, read_csv

# key: (label, what it is, how it comes back)
GROUPS = {
    "previews": ("Moment previews", "previews and thumbnails of moments (review page)",
                 "made again by the next analysis"),
    "cuts": ("Rendered cuts", "every cut of a short, rendered for building",
             "rendered again by the next build that needs it"),
    "mixes": ("Audio mixes", "a cut's picked audio tracks, or its sound without voices", "made again when played or built"),
    "upload": ("Upload thumbnails", "thumbnail frames for upload help", "made again when shown"),
    "drafts": ("Quick drafts", "drafts of shorts and their cuts (review page)", "made again by Quick draft"),
    "speech": ("Subtitles", "the speech model and its program, downloaded when you enabled subtitles", "downloaded again when you enable them again"),
    "titles": ("Title ideas", "the language model and its program, downloaded when you switched title ideas on", "downloaded again when you switch them on again"),
    "voices": ("Voice remover", "the model that removes voices and its program, downloaded when you first ticked that", "downloaded again when you need it again"),
    "build": ("Unfinished builds", "what a build left when it stopped", "not needed"),
    "kills": ("Kill images", "kill feed crops and snapshots (kill page)", "made again by re-detecting the clip"),
    "backups": ("Backups", "copies of your weapon names, icons, shorts and settings (work/backup-*)", "the last 10 are kept"),
    "other": ("Other", "name templates, logs, settings and anything else in work/", "kept"),
}
CACHES = ("previews", "cuts", "mixes", "upload", "drafts", "build", "kills")
KILL_DIRS = ("crops", "lines", "snaps")


def _files(top: Path):
    for dirpath, _, names in os.walk(top):
        for n in names:
            p = Path(dirpath) / n
            try:
                yield p, p.stat().st_size
            except OSError:
                continue


class Facts:
    """What decides whether a cache file is used, read once per scan."""

    def __init__(self):
        self.clips = load_clips()
        self.moments = with_streaks()
        good, bad = R.read_shorts()
        unreadable = {s["name"]: ": ".join(x for x in (s["file"], s["why"]) if x) for s in bad}
        self.shorts = [s["name"] for s in good] + list(unreadable)
        self.in_cuts: set[str] = set()       # moment ids some cut list holds
        self.cut_files: dict[str, bool] = {}  # work/cuts names some short renders -> its clip is gone
        self.plans: dict[str, dict] = {}
        self.unplanned: dict[str, str] = {}   # shorts whose rendered cuts can't be told -> why
        self.unknown_moments = False          # a cut list can't be read: any moment may be in it
        for name in self.shorts:
            try:                              # on its own: a wrong recipe or length leaves its moments known
                self.in_cuts |= {r["moment_id"] for r in read_csv(R.short_dir(name) / "cutlist.csv", "moment_id")}
            except Exception:
                self.unknown_moments = True
            try:
                plan = B.plan_short(name, quiet=True)
            except (Exception, SystemExit) as e:  # a style that no longer loads, say
                self.unplanned[name] = unreadable.get(name) or R.why_unreadable(e)
                continue
            self.plans[name] = plan
            for seg in plan["segs"] + [x["seg"] for x in plan["extras"]]:
                gone = bool(seg.get("clip_gone"))
                self.cut_files[seg["file"].name] = self.cut_files.get(seg["file"].name, False) or gone
            lost = [mid for mid, why in plan["skipped"] if why == B.CLIP_MISSING]
            was = {mid for mid, _, _ in B.last_build(name)} if lost else set()
            n = sum(1 for mid in lost if mid in was)
            if n:
                self.unplanned[name] = (f"{n} cut{'s' if n != 1 else ''} whose clip is missing had another style or "
                                        "length when last built: change that back, or build it without")
        self.kill_clips = {r["clip"] for r in K.read()}

    def clip_gone(self, cid: str) -> bool:
        info = self.clips.get(cid)
        return not info or bool(info.get("missing")) or not Path(info.get("path") or "").exists()

    def moment_state(self, mid: str, needs_cut: bool = False) -> str:
        """For a file made from a moment's clip: used, only copy, unsure or unused."""
        m = self.moments.get(mid)
        if not m:
            return "unused"
        held = mid in self.in_cuts
        if self.clip_gone(m["clip"]):
            return "only copy" if held else "unsure" if self.unknown_moments else "unused"
        if (needs_cut or mid.startswith(STREAK)) and not held:
            return "unused"
        return "used"


def classify(p: Path, facts: Facts) -> tuple[str, str]:
    """(group, state) of a file in work/; state is used, only copy, unsure, unused, or kept (not
    a cache)."""
    rel = p.relative_to(WORK).parts
    top, name = rel[0], p.name
    partial = ".part." in name
    if top in ("previews", "thumbs") and len(rel) == 2:
        return "previews", "unused" if partial else facts.moment_state(name.split(".")[0])
    if top == "cuts":
        if len(rel) == 2 and name in facts.cut_files:
            return "cuts", "only copy" if facts.cut_files[name] else "used"
        if len(rel) == 2 and p.suffix == ".mp4" and not partial and facts.unplanned:
            return "cuts", "unsure"      # its name doesn't say which short it was rendered for
        return "cuts", "unused"          # old cuts, .part files, drawtext text (written for each render)
    if top == "mix" and len(rel) == 2:
        return "mixes", "unused" if partial else facts.moment_state(name.rsplit("_", 1)[0], needs_cut=True)
    if top == "upload" and (len(rel) == 2 or len(rel) == 3 and rel[1] == "strip"):      # upload.STRIPS
        return "upload", "used" if p.stem in facts.shorts and not partial else "unused"
    if top == "speech":
        return "speech", "kept"
    if top == "titles":
        return "titles", "kept"
    if top == "voices":
        return "voices", "kept"
    if top in ("speech-now", "titles-now", "voices-now"):              # sound that was being worked on; a question to the model
        return "build", "unused"
    if top in ("build", "drafts"):
        return top, "unused"
    if top in KILL_DIRS and len(rel) == 3:
        cid = rel[1]
        if cid not in facts.kill_clips:
            return "kills", "unused"
        return "kills", "only copy" if facts.clip_gone(cid) else "used"
    if top.startswith("backup"):
        return "backups", "kept"
    return "other", "kept"


def scan(with_files: bool = False) -> dict:
    """What work/ and shorts/ take. groups: per GROUPS key, bytes and files by state. Files
    are listed (path, group, state, size) only with with_files."""
    facts = Facts()
    groups = {k: {"key": k, "label": v[0], "about": v[1], "comes_back": v[2], "cache": k in CACHES,
                  "size": 0, "files": 0, "unused": 0, "unused_files": 0, "only_copy": 0, "only_copy_files": 0,
                  "unsure": 0, "unsure_files": 0}
              for k, v in GROUPS.items()}
    files = []
    if WORK.exists():
        for p, size in _files(WORK):
            g, state = classify(p, facts)
            G = groups[g]
            G["size"] += size
            G["files"] += 1
            if state == "unused":
                G["unused"] += size
                G["unused_files"] += 1
            elif state == "only copy":
                G["only_copy"] += size
                G["only_copy_files"] += 1
            elif state == "unsure":
                G["unsure"] += size
                G["unsure_files"] += 1
            if with_files:
                files.append((p, g, state, size))
    shorts = [short_view(name, facts) for name in facts.shorts]
    other_shorts = 0      # shorts/ beyond the shorts' videos: cut lists, timelines, shorts/.deleted
    if SHORTS.exists():
        other_shorts = sum(size for _, size in _files(SHORTS)) - sum(s["video_size"] for s in shorts)
    work = sum(G["size"] for G in groups.values())
    try:
        free = shutil.disk_usage(WORK if WORK.exists() else WORK.parent).free
    except OSError:
        free = None
    out = {"groups": list(groups.values()), "shorts": shorts, "work": work,
           "videos": sum(s["video_size"] for s in shorts), "shorts_other": other_shorts,
           "unused": sum(G["unused"] for G in groups.values()),
           "unused_files": sum(G["unused_files"] for G in groups.values()),
           "unsure": sum(G["unsure"] for G in groups.values()),
           "unplanned": [{"name": n, "why": why} for n, why in facts.unplanned.items()],
           "free": free}
    out["total"] = out["work"] + out["videos"] + other_shorts
    if with_files:
        out["files"] = files
    return out


def short_view(name: str, facts: Facts) -> dict:
    """A short's video, and whether it can be built again (and so deleted)."""
    v = R.video(name)
    size = v.stat().st_size if v.is_file() else 0
    b = R.built(name) if size else None
    plan = facts.plans.get(name)
    if plan is None:
        why = facts.unplanned[name]
    elif plan["skipped"]:
        n = len(plan["skipped"])
        why = f"{n} cut{'s' if n != 1 else ''} can't be made again ({plan['skipped'][0][1]})"
    elif not plan["segs"]:
        why = "its cut list is empty"
    else:
        why = ""
    return {"name": name, "video_size": size, "built": b["built"] if b else None, "stale": bool(b and b["stale"]),
            "rebuildable": not why, "why": why, "cuts": len(plan["segs"]) if plan else 0,
            "clip_gone": sum(1 for s in plan["segs"] if s.get("clip_gone")) if plan else 0}


def clean() -> dict:
    """Deletes every unused cache file (see the module's notes); returns what it freed."""
    got = scan(with_files=True)
    freed = n = 0
    failed = 0
    for p, g, state, size in got["files"]:
        if state != "unused":
            continue
        try:
            p.unlink()
            freed += size
            n += 1
        except OSError:
            failed += 1
    for sub in ("build", "drafts", "speech-now", "titles-now", "voices-now", "cuts/text", *KILL_DIRS):       # folders left empty
        top = WORK / sub
        if not top.is_dir():
            continue
        for d in sorted((d for d in top.rglob("*") if d.is_dir()), key=lambda d: -len(d.parts)) + \
                ([top] if sub in ("build", "drafts", "speech-now", "titles-now", "voices-now") else []):
            try:
                d.rmdir()
            except OSError:
                pass
    log(f"Disk clean-up: deleted {n} file{'s' if n != 1 else ''}, {size_text(freed)}"
        + (f" ({failed} could not be deleted)" if failed else ""))
    return {"freed": freed, "files": n, "failed": failed}


def delete_video(name: str) -> dict:
    """Deletes a short's built video (and its timeline) when the short can be built again."""
    facts = Facts()
    if name not in facts.shorts:
        raise LookupError(f"no short {name!r}")
    view = short_view(name, facts)
    if not view["video_size"]:
        raise ValueError(f"{name} has no video")
    if not view["rebuildable"]:
        raise ValueError(f"{name} couldn't be built again: {view['why']}")
    delete_file(R.video(name))
    # timeline.json describes that video only; build writes it again. last_build isn't needed
    # while every cut can be made again, which is the condition above.
    delete_file(R.short_dir(name) / "timeline.json")
    log(f"Deleted the video of {name} ({size_text(view['video_size'])}); build it again from its page")
    return {"ok": True, "freed": view["video_size"]}


def size_text(n: float | None) -> str:
    if n is None:
        return "?"
    for unit in ("bytes", "KB", "MB", "GB"):
        if abs(n) < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("bytes", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def report(got: dict | None = None) -> str:
    """The command line's table."""
    got = scan() if got is None else got
    lines = [f"Disk use: {size_text(got['total'])} (work/ {size_text(got['work'])}, "
             f"short videos {size_text(got['videos'])}); {size_text(got['free'])} free on the drive", ""]
    for G in got["groups"]:
        if not G["files"]:
            continue
        extra = []
        if G["unused"]:
            extra.append(f"{size_text(G['unused'])} unused")
        if G["only_copy"]:
            extra.append(f"{size_text(G['only_copy'])} only copy (clip missing)")
        if G["unsure"]:
            extra.append(f"{size_text(G['unsure'])} kept to be safe")
        lines.append(f"  {G['label']:<20} {size_text(G['size']):>10}  {G['files']:>6} files"
                     + (f"  ({', '.join(extra)})" if extra else ""))
    if got["shorts"]:
        lines.append("")
        for s in got["shorts"]:
            if s["video_size"]:
                lines.append(f"  video {s['name']:<30} {size_text(s['video_size']):>10}"
                             + ("" if s["rebuildable"] else f"  (can't be built again: {s['why']})"))
    if got["unsure"]:
        lines += ["", f"{size_text(got['unsure'])} is kept to be safe: it can't be told which files these "
                      "shorts need:"]
        lines += [f"  {s['name']}: {s['why']}" for s in got["unplanned"]]
    lines.append("")
    lines.append(f"Clean-up would free {size_text(got['unused'])} ({got['unused_files']} files)." if got["unused"]
                 else "Nothing to clean up.")
    return "\n".join(lines)
