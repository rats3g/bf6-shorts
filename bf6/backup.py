"""Backups of what was done by hand: weapon names given, their icons, shorts and settings.

An analysis that will change data makes one first, as does renaming a weapon (bf6/rename.py),
and otherwise the first analysis of a day (pipeline.run_all), unless nothing changed since the
last one. Each is a folder
work/backup-<date>-<time>/ holding, by their place in the tool's folder:

  kills.csv, deaths.csv, clips.json, stars.txt, titles.txt, automations.json, voice-tracks.json, config.yaml, recipes/ and styles/ (the yaml files), icons/
  shorts/<name>/ (the small files of SHORT_FILES; never the video)
  backup.json    when and why it was made, and what's in it (INFO)

The newest KEEP stay. Only folders this module made (by name and backup.json) are listed or
deleted: other work/backup-* folders, made by hand, are left alone.
Your sign-in to YouTube (google-token.dat) is never in one.

Going back (restore) first makes a backup of how things are now, so it can be taken back too:
  kills   clips analysed at the time get their kills and deaths of then; clips analysed since
          keep theirs. moments.csv is rebuilt.
  icons   those of then are put back under their names of then; icons saved since stay. (Older
          backups hold none: icons/ stays as it is.)
  files   config.yaml, stars.txt, titles.txt, automations.json, voice-tracks.json, recipes, styles and shorts of then are put back.
          Recipes, styles and shorts made since stay; so do built videos, and your stars and automations
          when the backup has none (it's from before there were any), and what each short's youtube.json says was
          uploaded: that has happened, whatever is gone back to.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

import yaml

from . import deaths as DT
from . import kills as K
from . import weapons as W
from .inventory import load_clips, save_clips
from .moments import NOT_KILLS, run_moments
from .util import (AUTOMATIONS_JSON, CLIPS_JSON, CONFIG, DEATHS_CSV, ICONS, KILLS_CSV, RECIPES, ROOT, SHORTS, STARS_TXT, STYLES, TITLES_TXT, VOICE_TRACKS_JSON, WORK,
                   atomic_write_bytes, delete_file, load_config, locked, log, read_csv, read_json, replace_file)

KEEP = 10
INFO = "backup.json"
NAME = re.compile(r"backup-\d{8}-\d{6}(-\d+)?")
PART = re.compile(NAME.pattern + r"\.part")     # being made, or being deleted
# What is by hand in a short's folder; a file that wasn't there then is removed on going back.
SHORT_HAND = ("recipe.yaml", "cutlist.csv", "skipped.txt", "used.txt", "style.yaml", "thumbnail.json",
              "upload.json", "posted.json", "switched-off.json", "subtitles.json")
# auto.json: which automation made the short (bf6/auto.py).
SHORT_FILES = (*SHORT_HAND, "timeline.json", "auto.json", "youtube.json", "titles.json")
# Put back only where there is none: they are about the built video and about what was uploaded (bf6/youtube.py), or ideas for a title.
AS_IT_IS = ("timeline.json", "youtube.json", "titles.json")
# Written by the tool alone: a change in these is no reason for another backup.
NOT_BY_HAND = ("clips.json", "timeline.json", "auto.json", "titles.json")


class Unreadable(Exception):
    """A backup that can't be gone back to (nothing was changed)."""


# ---------------------------------------------------------------- making one
def _sources() -> dict[str, Path]:
    """What a backup holds: place in it -> file."""
    files = [KILLS_CSV, DEATHS_CSV, CLIPS_JSON, STARS_TXT, TITLES_TXT, AUTOMATIONS_JSON, VOICE_TRACKS_JSON, CONFIG, *sorted(ICONS.glob("*.png"))]
    for d in (RECIPES, STYLES):
        files += sorted(d.glob("*.y*ml"))
    if SHORTS.exists():
        for d in sorted(SHORTS.iterdir()):
            if (d / "recipe.yaml").is_file():
                files += [d / n for n in SHORT_FILES]
    return {f.relative_to(ROOT).as_posix(): f for f in files if f.is_file()}


def _hash(content: dict[str, bytes]) -> str:
    h = hashlib.sha1()
    for rel, data in sorted(content.items()):
        if rel.rsplit("/", 1)[-1] not in NOT_BY_HAND:
            h.update(f"{rel}\0{len(data)}\0".encode())
            h.update(data)
    return h.hexdigest()


def _numbers() -> dict:
    """What the disk page says is in it. A kills.csv that can't be read is backed up as it is."""
    try:
        rows = K.read()
        kills = sum(1 for r in rows if (r.get("weapon") or "").strip().lower() not in NOT_KILLS)
        named = sum(1 for r in rows if K.is_true(r.get("manual")))
    except (Exception, SystemExit):
        kills = named = None
    return {"kills": kills, "named": named,
            "shorts": sum(1 for d in SHORTS.iterdir() if (d / "recipe.yaml").is_file()) if SHORTS.exists() else 0}


@locked
def make(why: str, spare: str | None = None) -> str | None:
    """Makes a backup and deletes the oldest beyond KEEP (never `spare`). Returns its name; None
    when nothing done by hand changed since the last one, or there is nothing yet."""
    try:
        K.load()       # marks weapons typed into kills.csv as yours (manual) before it's copied
    except (Exception, SystemExit):
        pass
    content = {rel: f.read_bytes() for rel, f in _sources().items()}
    if "kills.csv" not in content and not any(rel.startswith("shorts/") for rel in content):
        return None
    digest = _hash(content)
    had = listing()
    if had and had[0]["content"] == digest:
        return None
    for d in WORK.glob("backup-*.part"):        # left by one that was interrupted
        if PART.fullmatch(d.name):
            shutil.rmtree(d, ignore_errors=True)
    now = datetime.now()
    base = name = f"backup-{now:%Y%m%d-%H%M%S}"
    n = 2
    while (WORK / name).exists():
        name, n = f"{base}-{n}", n + 1
    part = WORK / f"{name}.part"
    for rel, data in content.items():
        (part / rel).parent.mkdir(parents=True, exist_ok=True)
        (part / rel).write_bytes(data)
    info = {"made": now.isoformat(timespec="microseconds"), "why": why, "content": digest, **_numbers()}
    (part / INFO).write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    replace_file(part, WORK / name)       # whole, or not there
    log(f"Backup of your weapon names, icons, shorts and settings: work/{name}")
    for old in listing()[KEEP:]:
        if old["name"] not in (spare, name):
            _delete(WORK / old["name"])
    return name


def _delete(folder: Path):
    """Renamed first: one half deleted must not look like a whole backup."""
    try:
        gone = folder.with_name(folder.name + ".part")
        replace_file(folder, gone)
        shutil.rmtree(gone, ignore_errors=True)
    except OSError as e:
        log(f"  could not delete the old backup {folder.name} ({e})")


def before_analysis(changes: str | None):
    """Before an analysis: a backup when it `changes` data (what it does), else once a day. A
    backup that fails doesn't stop the analysis."""
    try:
        had = listing()
        if changes or not had or had[0]["made"][:10] != datetime.now().date().isoformat():
            make(changes or "first analysis of the day")
    except Exception as e:
        log(f"  warning: could not back up your data ({e})")


# ---------------------------------------------------------------- the ones there are
def listing() -> list[dict]:
    """The backups made here, newest first: name, made, why, kills, named, shorts, size, content."""
    out = []
    for d in WORK.glob("backup-*") if WORK.exists() else ():
        if not NAME.fullmatch(d.name) or not d.is_dir():
            continue
        try:
            info = read_json(d / INFO)
            datetime.fromisoformat(info["made"])
            info["content"]
        except Exception:      # not one of these (a folder made by hand), or damaged
            continue
        size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
        out.append({**{k: info.get(k) for k in ("made", "why", "kills", "named", "shorts", "content")},
                    "name": d.name, "size": size})
    out.sort(key=lambda b: b["made"], reverse=True)
    return out


# ---------------------------------------------------------------- going back
def _analysed(entry: dict | None) -> bool:
    return bool(((entry or {}).get("stages") or {}).get("detect"))


def _read(folder: Path) -> dict:
    """Everything in a backup, checked before anything is changed."""
    try:
        files = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
        kills, deaths = read_csv(folder / "kills.csv"), read_csv(folder / "deaths.csv")
        for r in kills:
            K.key(r), r["weapon"], r["manual"]
        for r in deaths:
            K.key(r)
        clips = read_json(folder / "clips.json", {}) or {}
        if "config.yaml" in files and not isinstance(yaml.safe_load(files["config.yaml"].decode("utf-8")) or {}, dict):
            raise ValueError("config.yaml isn't a list of settings")
    except Exception as e:
        raise Unreadable(f"This backup can't be read: {str(e).splitlines()[0] if str(e) else type(e).__name__}") from e
    return {"files": files, "kills": kills, "deaths": deaths, "clips": clips}


def _now(load) -> list[dict] | dict | None:
    """The data as it is now; None when it's gone or can't be read (then the backup's is all there is)."""
    try:
        return load() or None
    except (Exception, SystemExit):
        return None


def _restore_kills(then: dict):
    """kills.csv, deaths.csv and clips.json: the clips analysed then as they were, the others as
    they are now."""
    kills, deaths = _now(K.load), _now(DT.load)
    clips = _now(load_clips) or {}
    old = {cid for cid, e in then["clips"].items() if _analysed(e)} | {r["clip"] for r in then["kills"]}
    for cid, e in then["clips"].items():
        if cid in clips:       # where the file is now stays; what was found in it goes back
            if cid in old:
                # (Not in a recording that has grown since: that is analyzed again.)
                clips[cid]["stages"] = (e.get("stages") or {}) if e.get("size") == clips[cid].get("size") else {}
        else:
            clips[cid] = e
    if kills is None:          # clips analysed since have lost their kills: analysed again next time
        for cid, e in clips.items():
            if cid not in old:
                e["stages"] = {}
    K.save(then["kills"] + [r for r in kills or [] if r["clip"] not in old])
    DT.save(then["deaths"] + [r for r in deaths or [] if r["clip"] not in old])
    save_clips(clips)


def _restore_icons(then: dict[str, bytes]):
    """icons/ as it was, by what the icons show: one that has another name since (its weapon was
    renamed) goes back to its own. Icons saved since stay, under another number if theirs is taken."""
    if not then:
        return
    known = set(then.values())
    for p in sorted(ICONS.glob("*.png")):
        data = p.read_bytes()
        if p.name in then and then[p.name] == data:
            continue
        if data in known:
            delete_file(p)
        elif p.name in then:
            name, k = W.icon_name(p.stem)
            while (dst := W.free_icon(name, k)).name in then:
                k = W.icon_name(dst.stem)[1] + 1
            W.move_icon(p, dst)
    for name, data in then.items():
        _put(f"icons/{name}", data)


def _put(rel: str, data: bytes):
    """Writes a file back; one that is the same stays as it is, with its time (an unchanged short
    must not count as changed since its build)."""
    f = ROOT / rel
    if not f.is_file() or f.read_bytes() != data:
        atomic_write_bytes(f, data)


@locked
def restore(name: str) -> dict:
    """Goes back to backup `name` (see the module's notes). Raises LookupError or Unreadable
    before changing anything. Returns {"made", "undo"}: when it's from, and the backup of now
    (None when the last one holds it already)."""
    got = next((b for b in listing() if b["name"] == name), None)
    if got is None:
        raise LookupError(f"no backup {name!r}")
    then = _read(WORK / name)
    undo = make("before going back to an older backup", spare=name)
    _restore_kills(then)
    _restore_icons({rel[len("icons/"):]: data for rel, data in then["files"].items() if rel.startswith("icons/")})
    shorts = set()
    for rel, data in then["files"].items():
        parts = rel.split("/")
        if parts[0] == "shorts" and len(parts) == 3:
            shorts.add(parts[1])
            if parts[2] in AS_IT_IS and (ROOT / rel).exists():
                continue
            _put(rel, data)
        elif rel in ("config.yaml", "stars.txt", "titles.txt", "automations.json", "voice-tracks.json") or (parts[0] in ("recipes", "styles") and len(parts) == 2):
            _put(rel, data)
    for s in shorts:
        for n in SHORT_HAND:
            if f"shorts/{s}/{n}" not in then["files"]:
                delete_file(SHORTS / s / n)
    run_moments(load_config())
    log(f"Went back to the backup of {got['made'][:16].replace('T', ' ')}"
        + (f"; how it was before is in work/{undo}" if undo else ""))
    return {"ok": True, "made": got["made"], "undo": undo}
