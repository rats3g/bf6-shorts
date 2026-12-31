"""The two settings the tool can't do without, asked for on the home page: the clip folders and the
player's name (`clip_sources` and `player_name` in config.yaml). And the default sound (`audio_tracks`).

  look()        what is set now, with the clips in each folder, and folders on this PC to suggest
  browse()      a folder's folders, for the page's folder picker
  find_names()  the names the newest clips show next to the kill feed's marker (names.suggest)
  audio_choices()  the audio tracks of the newest recordings, to tick the default ones
  save()        writes them into config.yaml; the rest of the file and its comments stay
  build_on_card()  the home page's tick to build shorts with the graphics card (bf6/encode.py)

The page's own form decides what is asked: nothing here changes config.yaml but the last two.
"""
from __future__ import annotations

import base64
import os
import re
import string
import sys
import time
from pathlib import Path

import cv2
import yaml

from . import audio as A
from . import encode as E
from . import names as N
from . import voices as V
from .inventory import being_written, in_source, load_clips, probe_info
from .serving import Refused
from .util import CONFIG, DEFAULTS, ROOT, atomic_write_text, load_config, log

if sys.platform == "win32":
    import winreg

NAME_MAX = 64
LOOK_IN = 12            # newest clips looked at for the name; and while none has one, up to
LOOK_IN_MAX = 30
VIDEOS_FOLDER = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
BF6 = re.compile(r"battlefield\W*6|\bbf\W*6", re.I)
DEPTH, FOLDERS_MAX, SECONDS_MAX = 4, 400, 2.0      # how far suggested folders are looked for
SUGGEST_MAX = 4
TRACKS_IN = 12          # newest recordings whose audio tracks can be picked


# ---------------------------------------------------------------- folders
def _clips(source: str, cfg: dict) -> list[Path] | None:
    """A source's clips; None when it isn't there (or can't be opened)."""
    try:
        return in_source(source, cfg["exclude"], cfg["extensions"])
    except (OSError, ValueError):
        return None


def folder_info(source: str, cfg: dict) -> dict:
    got = _clips(source, cfg)
    return {"path": source, "clips": len(got or []), "missing": got is None}


def _videos_in(folder: Path, exts: set[str]) -> tuple[list[str], list[Path]]:
    """The names of the videos directly in a folder, and its folders (no hidden ones)."""
    videos, folders = [], []
    with os.scandir(folder) as it:
        for e in it:
            try:
                if e.name.startswith((".", "$")) or getattr(e.stat(follow_symlinks=False), "st_file_attributes", 0) & 2:
                    continue
                if e.is_dir():
                    folders.append(Path(e.path))
                elif Path(e.name).suffix.lower() in exts:
                    videos.append(e.name)
            except OSError:
                continue
    return videos, sorted(folders, key=lambda p: p.name.lower())


def _exts(cfg: dict) -> set[str]:
    return {"." + str(e).lower().lstrip(".") for e in cfg["extensions"]}


def video_places() -> list[Path]:
    """Where recorders save: this user's Videos folder (moved ones too)."""
    if os.environ.get("BF6_VIDEOS"):         # the tests: not the owner's
        return [Path(os.environ["BF6_VIDEOS"])]
    places = [Path.home() / "Videos"]
    if sys.platform == "win32":
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, VIDEOS_FOLDER) as k:
                places.insert(0, Path(os.path.expandvars(winreg.QueryValueEx(k, "My Video")[0])))
        except OSError:
            pass
    return list(dict.fromkeys(places))


def suggested_folders(cfg: dict) -> list[dict]:
    """Folders with videos in the usual places: those named after the game (or whose videos are) first,
    then the fullest. {"path", "clips", "bf6"}"""
    exts, found, end, left = _exts(cfg), [], time.monotonic() + SECONDS_MAX, FOLDERS_MAX
    level = video_places()
    for _ in range(DEPTH):
        below = []
        for folder in level:
            left -= 1
            if left < 0 or time.monotonic() > end:
                break
            try:
                videos, folders = _videos_in(folder, exts)
            except OSError:
                continue
            below += folders
            if videos:
                bf6 = bool(BF6.search(folder.name)) or sum(bool(BF6.search(v)) for v in videos) > len(videos) / 2
                n = len(_clips(str(folder), cfg) or [])
                if n:
                    found.append({"path": folder.as_posix(), "clips": n, "bf6": bf6})
        level = below
    return sorted(found, key=lambda f: (not f["bf6"], -f["clips"], f["path"]))[:SUGGEST_MAX]


def same_folder(a: str, b: str) -> bool:
    full = lambda p: os.path.normcase(os.path.abspath(ROOT / os.path.expandvars(os.path.expanduser(p))))  # noqa: E731
    return full(a) == full(b)


def is_set(cfg: dict) -> bool:
    return bool(cfg["player_name"].strip())


def look() -> dict:
    """What the form starts with. While nothing was ever set, an empty `clips/` folder (the default)
    isn't listed: a suggested folder with the game's name is, in its place."""
    cfg = load_config()
    folders = [folder_info(str(s), cfg) for s in cfg["clip_sources"]]
    suggested = suggested_folders(cfg)
    if not is_set(cfg):
        folders = [f for f in folders if f["clips"] or f["path"] not in DEFAULTS["clip_sources"]]
        if not folders and suggested and suggested[0]["bf6"]:
            folders = [folder_info(suggested[0]["path"], cfg)]
    suggested = [s for s in suggested if not any(same_folder(s["path"], f["path"]) for f in folders)]
    return {"name": cfg["player_name"].strip(), "folders": folders, "suggested": suggested, "audio": audio_choices(cfg),
            "voices": {**V.view(), "on": V.by_default(cfg)}}


# ---------------------------------------------------------------- the default sound
def _same_track(pick):
    return pick.lower() if isinstance(pick, str) else pick


def audio_choices(cfg: dict) -> list[dict]:
    """The tracks to pick the default sound from: [{"pick": name or number, "on"}], with those that are
    set now. A number is for a track without a name that tells it apart. [] when there is nothing to pick."""
    now = A.parse(cfg.get("audio_tracks"))
    try:
        clips = sorted(load_clips().values(), key=lambda c: str(c.get("recorded_at") or ""), reverse=True)
        paths = [c["path"] for c in clips if Path(c.get("path") or "").is_file()][:TRACKS_IN]
    except (Exception, SystemExit):         # the rest of the form works without
        paths = []
    picks: dict = {}
    for p in paths:
        have = A.tracks(p)
        labels = [t["label"].lower() for t in have]
        for t in have if len(have) > 1 else []:
            named = t["label"] and not t["label"].isdigit() and labels.count(t["label"].lower()) == 1
            pick = t["label"] if named else t["n"]
            picks.setdefault(_same_track(pick), pick)
    for pick in now:                        # of older recordings, or written by hand
        picks.setdefault(_same_track(pick), pick)
    on = {_same_track(p) for p in now}
    return [{"pick": p, "on": k in on} for k, p in picks.items()]


def check_audio(audio) -> list:
    if not isinstance(audio, list) or not all(isinstance(p, str) and p.strip() or type(p) is int and p > 0 for p in audio):
        raise Refused("Send the audio tracks as a list of names and numbers")
    return audio


def _drives() -> list[str]:
    if sys.platform == "win32":
        return [f"{c}:/" for c in string.ascii_uppercase if os.path.isdir(f"{c}:/")]
    return ["/"]


def browse(path: str) -> dict:
    """A folder for the picker: {"path", "up", "clips", "folders": [{"name", "path"}]}. '' is the list of
    drives (there's nothing above them); None starts in the Videos folder."""
    cfg = load_config()
    if path is None:
        path = next((str(p) for p in video_places() if p.is_dir()), str(Path.home()))
    if not isinstance(path, str):
        raise Refused("Send the folder's path")
    path = path.strip().strip('"')
    if not path:
        return {"path": "", "up": None, "clips": 0, "folders": [{"name": d, "path": d} for d in _drives()]}
    p = Path(os.path.expandvars(os.path.expanduser(path)))
    if re.fullmatch(r"[A-Za-z]:", str(p)):        # "D:" alone is the folder that drive is in now
        p = Path(f"{p}/")
    if not p.is_absolute():
        p = ROOT / p
    try:
        if p.is_file():
            p = p.parent
        p = Path(os.path.abspath(p))
        _, folders = _videos_in(p, set())
        clips = len(_clips(str(p), cfg) or [])
    except PermissionError:
        raise Refused(f"{p} can't be opened: this user may not look in it")
    except (OSError, ValueError):
        raise Refused(f"There is no folder {path}")
    up = p.parent.as_posix() if p.parent != p else ""
    return {"path": p.as_posix(), "up": up, "clips": clips, "folders": [{"name": f.name, "path": f.as_posix()} for f in folders]}


# ---------------------------------------------------------------- the name
def newest_clips(folders: list[str], cfg: dict) -> list[Path]:
    """The folders' clips, newest first; without those still being written."""
    found: dict[Path, float] = {}
    for source in folders:
        for f in _clips(source, cfg) or []:
            try:
                mtime = f.stat().st_mtime
            except OSError:
                continue
            found[f] = mtime
    return [f for f in sorted(found, key=lambda f: -found[f]) if not being_written(f, found[f])]


def _readable(files: list[Path]) -> list[tuple[str, dict]]:
    out = []
    for f in files:
        try:
            info = probe_info(f)
        except (OSError, ValueError):
            continue
        # Portrait video is an edited Short: no normal kill feed (names._key).
        if info["codec"] and not info.get("unreadable") and info["width"] >= info["height"] > 0:
            out.append((str(f), {**info, "name": f.name}))
    return out


def find_names(folders: list[str], progress=lambda done, total: None) -> dict:
    """{"looked": clips looked at, "names": [{"name", "sure", "clips", "reads", "picture": data URL}]}."""
    cfg = load_config()
    files = newest_clips(folders, cfg)
    log(f"Looking for your name in the kill feed of the newest of {len(files)} clip{'s' if len(files) != 1 else ''} ...")
    looked, names = 0, []
    for a, b in ((0, LOOK_IN), (LOOK_IN, LOOK_IN_MAX)):
        clips = _readable(files[a:b])
        looked += len(clips)
        names = N.suggest(clips, cfg.get("hwaccel", "auto"), progress)
        if names:
            break
    log("  found: " + ", ".join(n["name"] for n in names) if names else "  no name found")
    return {"looked": looked, "names": [{k: n[k] for k in ("name", "sure", "clips", "reads")}
                                        | {"picture": _picture(n["picture"])} for n in names]}


def _picture(img) -> str:
    """A feed line as a picture for the page, all about equally tall."""
    scale = 56 / img.shape[0]
    img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return "data:image/jpeg;base64," + base64.b64encode(jpg.tobytes()).decode()


# ---------------------------------------------------------------- saving
def check(name, folders) -> tuple[str, list[str]]:
    if not isinstance(name, str) or not isinstance(folders, list) or not all(isinstance(f, str) for f in folders):
        raise Refused("Send a name and a list of folders")
    name = " ".join(name.replace("\u25b8", " ").split())         # pasted with the marker, or a line break
    if not name:
        raise Refused("Type your name as the kill feed shows it")
    if len(name) > NAME_MAX or not name.isprintable():
        raise Refused("That can't be a name in the kill feed")
    if not N.readable(name):
        raise Refused("The tool can't look for this name: it only reads the letters a to z and digits")
    out: list[str] = []
    for f in (f.strip() for f in folders):
        if f and not any(same_folder(f, g) for g in out):
            out.append(f)
    if not out:
        raise Refused("Add the folder your clips are in")
    return name, out


def save(name, folders, audio=None, voices=None) -> dict:
    """Writes the settings to config.yaml (audio: the default tracks, [] the first one; voices: remove them from every
    cut? None: as they are).
    Returns {"name", "folders", "renamed": the name before, if this is another one}, and "sound": True when
    the default sound is another one now."""
    name, folders = check(name, folders)
    if voices is not None and not isinstance(voices, bool):
        raise Refused("Send voices: true or false")
    audio = None if audio is None else check_audio(audio)
    cfg = load_config()
    before = cfg["player_name"].strip()
    text = CONFIG.read_text(encoding="utf-8")
    new = text
    if folders != [str(s) for s in cfg["clip_sources"]]:
        new = with_setting(new, "clip_sources", folders)
    if name != cfg["player_name"]:
        new = with_setting(new, "player_name", name)
    sound = audio is not None and {*map(_same_track, audio)} != {*map(_same_track, A.parse(cfg.get("audio_tracks")))}
    if sound:
        new = with_setting(new, "audio_tracks", audio)
    other = voices is not None and voices != V.by_default(cfg)
    if other:
        new = with_setting(new, "remove_voices", voices)
    if new != text:
        atomic_write_text(CONFIG, new)
        log(f"Saved in {CONFIG.name}: player_name {name}, clip_sources {', '.join(folders)}"
            + (f", audio_tracks {', '.join(map(str, audio)) or 'the first'}" if sound else "")
            + (f", remove_voices {str(voices).lower()}" if other else ""))
    return {"name": name, "folders": folders, "renamed": before if before and before != name else "",
            **({"sound": True} if sound or other else {})}


def build_on_card(on) -> dict:
    """Switches building with the graphics card on, when this PC has one that is worth it, or off."""
    if not isinstance(on, bool):
        raise Refused("Send on: true or false")
    if on and not E.find():
        raise Refused("No graphics card here makes video faster than the processor. (The log says what was tried.)")
    text = CONFIG.read_text(encoding="utf-8")
    if on != (load_config()["build_on_card"] is True):
        atomic_write_text(CONFIG, with_setting(text, "build_on_card", on))
        log(f"Shorts are built with the {f'{E.known()} graphics card' if on else 'processor'} from now on")
    return {"on": on, "name": E.known()}


def with_setting(text: str, key: str, value) -> str:
    """config.yaml's text with one setting changed (or added at the end), the rest and its comments kept."""
    want = {**(yaml.safe_load(text) or {}), key: value}
    fits = lambda new: _loads(new) == want  # noqa: E731
    scalar = lambda v: yaml.safe_dump(v, allow_unicode=True, width=float("inf")).removesuffix("\n").removesuffix("\n...")  # noqa: E731
    written = f"{key}:" + ("".join(f"\n  - {scalar(v)}" for v in value) if isinstance(value, list) and value else f" {scalar(value)}")
    doc = yaml.compose(text, yaml.SafeLoader)
    found = next(((k, v) for k, v in doc.value if k.value == key), None) if doc else None
    if found and isinstance(value, list) and fits(new := _with_items(text, found[1], value, scalar)):
        return new
    if found:
        k, v = found
        last = v
        while isinstance(last, yaml.CollectionNode) and not last.flow_style and last.value:
            last = last.value[-1]
        a, b = k.start_mark.index, max(k.end_mark.index + 1, last.end_mark.index)
        rest, note = text[b:], ""
        if "\n" in written and (m := re.match(r"[ \t]*(#[^\n]*)", rest)):      # a comment on the line of the old value
            note, rest = m[1], rest[m.end():]
        new = text[:a] + (written.replace(":\n", f":  {note}\n", 1) if note else written) + rest
    else:
        new = text + ("" if text.endswith("\n") or not text else "\n") + written + "\n"
    return new if fits(new) else yaml.safe_dump(want, sort_keys=False, allow_unicode=True)      # written in some other way


def _loads(text: str):
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError:
        return None


def _with_items(text: str, node: yaml.Node, value: list, scalar) -> str:
    """A list written with an item per line: only the lines of items that go or come change, so comments
    between them (folders someone switched off) stay."""
    if not isinstance(node, yaml.SequenceNode) or node.flow_style or not node.value:
        return text
    lines = text.splitlines(keepends=True)
    items = {i.start_mark.line: i.value for i in node.value}
    last = max(items)
    indent = lines[last][:len(lines[last]) - len(lines[last].lstrip())]
    new = "".join(f"{indent}- {scalar(v)}\n" for v in value if v not in items.values())
    if not lines[last].endswith("\n"):
        lines[last] += "\n"
    return "".join(("" if n in items and items[n] not in value else line) + (new if n == last else "")
                   for n, line in enumerate(lines))
