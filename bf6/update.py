"""Updating the Windows release in place from GitHub Releases.

A release carries _internal/bf6-release.json (written by packaging/build.ps1): its version,
the SHA-256 of every project file it ships (icons/, recipes/, styles/, assets/, docs), and its
"program": the top-level items (bf6-shorts.exe, _internal/, tools/, ...) that are replaced as
a whole. The new release's list says what to install and the old one's what to retire, so a
release can add or drop program folders without this (old) updater knowing about them.

Updating:
  1. Downloads the newest release's zip into work/update/ and checks its SHA-256.
  2. Unpacks it there and merges the project files: new ones are added and ones you
     haven't changed are updated; icons, recipes and styles you added, edited, renamed or
     deleted are left as they are.
  3. Last of all, swaps the program for the new one. Windows lets a running program rename
     its own files, so the old items become <name>.old-<time> and are deleted on the next
     start. After the swap this process must not import anything
     (PyInstaller would read the new exe), so it only prints, starts the new exe or exits.

Your data (config.yaml, kills.csv, deaths.csv, moments.csv, stars.txt, titles.txt, clips.json, work/, shorts/) is never touched,
nor is your sign-in to YouTube (google-token.dat).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

import yaml

from .util import APP, CMD, CONFIG, FROZEN, atomic_write_json, log, read_json, read_made

REPO = "rats3g/bf6-shorts"
# BF6_UPDATE_API points the updater at another "latest release" JSON (for testing updates).
API = os.environ.get("BF6_UPDATE_API") or f"https://api.github.com/repos/{REPO}/releases/latest"
AGENT = "bf6-shorts-updater"
CHECK_EVERY = 24 * 3600          # the start-up check asks GitHub at most once a day
CHECK_TIMEOUT = 4                # seconds; the start-up check never holds up the tool for long
ROOT = APP                       # the install folder (even when BF6_ROOT moves the data elsewhere)
CHECK_FILE = ROOT / "work" / "update-check.json"
STAGE = ROOT / "work" / "update"  # on the install's drive, so the swap can rename into place
EXE = "bf6-shorts.exe"
PROGRAM = [EXE, "_internal", "tools"]   # program items of releases whose manifest doesn't list them
# Never program items, whatever a release's manifest says: they hold your data.
PROTECTED = {"config.yaml", "kills.csv", "deaths.csv", "moments.csv", "stars.txt", "titles.txt", "automations.json", "voice-tracks.json", "clips.json", "work", "shorts", "icons",
             "recipes", "styles", "assets", "clips", "google-client.json", "google-token.dat"}
OLD = re.compile(r".+\.old-\d{14}")   # program items moved aside by an update
MERGED = ("icons/", "recipes/", "styles/", "assets/")   # files you may add, edit, rename or delete
SKIP_CLEANUP = "BF6_JUST_UPDATED"   # set for the new exe started right after a swap


class UpdateError(Exception):
    pass


# ---------------------------------------------------------------- versions
def release_info() -> dict:
    if not FROZEN:
        return {}
    return read_json(Path(getattr(sys, "_MEIPASS", ROOT / "_internal")) / "bf6-release.json", {}) or {}


_RUNNING = release_info().get("version") or "dev"


def current() -> str:
    """The version that runs, as it was when it started: once an update is in place the files are the new one's. The old
    process, asked in its last moments, named that version, and the open page loaded again before anything was there."""
    return _RUNNING


def parse(tag: str) -> tuple | None:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(tag or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def newer(tag: str, than: str) -> bool:
    a, b = parse(tag), parse(than)
    return bool(a and b and a > b)


# ---------------------------------------------------------------- GitHub
def _get(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)


def latest(timeout: float = 15) -> dict:
    """The newest release: {"tag", "url", "size", "sha256", "page"}."""
    with _get(API, timeout) as r:
        rel = json.load(r)
    tag = rel.get("tag_name", "")
    asset = next((a for a in rel.get("assets", []) if a.get("name", "").endswith("-win64.zip")), None)
    if not asset:
        raise UpdateError(f"release {tag} has no Windows zip")
    digest = asset.get("digest") or ""
    return {"tag": tag, "url": asset["browser_download_url"], "size": asset.get("size") or 0,
            "sha256": digest.split(":", 1)[1] if digest.startswith("sha256:") else "",
            "page": rel.get("html_url", "")}


def releases(timeout: float = 15) -> list[dict]:
    """The published releases, newest version first: [{"tag", "date", "notes" (Markdown), "page"}]."""
    with _get(API.removesuffix("/latest") + "?per_page=100", timeout) as r:
        found = json.load(r)
    if not isinstance(found, list):
        raise UpdateError("the answer isn't a list of releases")
    out = [{"tag": rel["tag_name"], "date": (rel.get("published_at") or "")[:10], "notes": rel.get("body") or "",
            "page": rel.get("html_url") or ""}
           for rel in found if parse(rel.get("tag_name")) and not rel.get("draft") and not rel.get("prerelease")]
    return sorted(out, key=lambda rel: parse(rel["tag"]), reverse=True)


def _checks_enabled() -> bool:
    if not CONFIG.exists():
        return True
    try:
        data = yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}
    except Exception:
        return True
    return data.get("update_check", True) is not False


def cached_latest() -> dict | None:
    """The newest release, asking GitHub at most once a day; None when that fails."""
    saved = read_made(CHECK_FILE, {}) or {}
    if time.time() - saved.get("checked", 0) < CHECK_EVERY:
        return saved if saved.get("tag") else None
    try:
        info = latest(CHECK_TIMEOUT)
    except Exception:
        # Offline or GitHub unreachable: don't ask again for an hour.
        atomic_write_json(CHECK_FILE, {**saved, "checked": time.time() - CHECK_EVERY + 3600})
        return saved if saved.get("tag") else None
    atomic_write_json(CHECK_FILE, {**saved, **info, "checked": time.time()})
    return info


def check_now() -> dict:
    """The newest release, asking GitHub however recent the last check was. Raises when that fails."""
    info = latest()
    atomic_write_json(CHECK_FILE, {**(read_made(CHECK_FILE, {}) or {}), **info, "checked": time.time()})
    return info


# ---------------------------------------------------------------- start-up
def cleanup():
    """Deletes what an update left behind (the old program and the download)."""
    if not FROZEN or os.environ.get(SKIP_CLEANUP):
        return
    for p in ROOT.iterdir():
        if OLD.fullmatch(p.name):
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else _unlink(p)
    if STAGE.exists():
        shutil.rmtree(STAGE, ignore_errors=True)


def _unlink(p: Path):
    try:
        p.unlink()
    except OSError:
        pass


def startup(argv: list[str], ask: bool) -> int | None:
    """Run before every command of the Windows release. Says when a newer release is out;
    with ask (started by double-click) offers to install it and then runs the new version
    with the same arguments, returning its exit code. None means: carry on as usual."""
    cleanup()
    if not FROZEN or os.environ.get(SKIP_CLEANUP) or parse(current()) is None or not _checks_enabled():
        return None
    info = cached_latest()
    if not info or not newer(info["tag"], current()):
        return None
    log(f"bf6-shorts {info['tag']} is available (you have {current()}).")
    saved = read_made(CHECK_FILE, {}) or {}
    if not ask or (saved.get("declined") == info["tag"] and time.time() - saved.get("declined_at", 0) < CHECK_EVERY):
        log(f"Run  {CMD} update  to install it. Your data is kept.\n")
        return None
    try:
        yes = input("Update now? Your data is kept. [Y/n] ").strip().lower() in ("", "y", "yes")
    except (EOFError, KeyboardInterrupt):
        yes = False
    log("")
    if not yes:   # ask again tomorrow
        atomic_write_json(CHECK_FILE, {**saved, "declined": info["tag"], "declined_at": time.time()})
        return None
    try:
        install(info)
    except UpdateError as e:
        log(f"Update failed: {e}\nContinuing with {current()}.\n")
        return None
    # The swap is done: nothing may be imported from here on (see the module docstring).
    return run_new(argv)


def run_new(argv: list[str]) -> int:
    """Runs the version just installed with argv, in this console, and returns its exit code.
    Called after the swap, so it imports nothing."""
    print("\nStarting the new version ...\n", flush=True)
    return subprocess.call([str(ROOT / EXE), *argv], env={**os.environ, SKIP_CLEANUP: "1"})


# ---------------------------------------------------------------- install
def command(check_only: bool = False, force: bool = False):
    """The `update` command."""
    if not FROZEN:
        sys.exit("You're running from source: update with  git pull  (and pip install -r requirements.txt).")
    try:
        info = check_now()
    except UpdateError as e:
        sys.exit(f"Update failed: {e}")
    except Exception as e:
        sys.exit(f"Could not reach GitHub to check for updates: {e}")
    have = current()
    if not force and parse(have) is None:
        log(f"This build has no version number ({have}), so it can't tell whether {info['tag']} is newer. "
            f"Use  {CMD} update --force  to install {info['tag']}.")
        return
    if not force and not newer(info["tag"], have):
        log(f"You have the latest version ({have}).")
        return
    if newer(info["tag"], have):
        log(f"bf6-shorts {info['tag']} is available (you have {have}). Release notes: {info['page']}")
    else:
        log(f"Reinstalling {info['tag']} (you have {have}).")
    if check_only:
        log(f"Run  {CMD} update  to install it.")
        return
    try:
        install(info)
    except UpdateError as e:
        sys.exit(f"Update failed: {e}\n{have} is still installed.")
    print(f"\nUpdated to {info['tag']}. Run {CMD} again to use it.", flush=True)


def install(info: dict):
    """Downloads, checks and installs a release. Raises UpdateError before anything in the
    install folder has changed, except merged project files (which are fine with either
    version)."""
    others = _other_instances()
    if others:
        raise UpdateError(f"bf6-shorts is still running ({others} other cop{'y' if others == 1 else 'ies'}). Close its other windows and try again. "
                          f"If you see none, one is running without a window: end {EXE} in Task Manager (Details), or restart your PC.")
    if STAGE.exists():
        shutil.rmtree(STAGE, ignore_errors=True)
    STAGE.mkdir(parents=True, exist_ok=True)
    need = max(info.get("size") or 0, 300 << 20) * 4
    if shutil.disk_usage(STAGE).free < need:
        raise UpdateError(f"not enough free disk space (needs about {need >> 30} GB)")
    zip_path = STAGE / f"bf6-shorts-{info['tag']}.zip"
    _download(info, zip_path)
    log("Unpacking ...")
    new = _unpack(zip_path, STAGE / "new")
    _unlink(zip_path)
    log("Updating icons, recipes and styles ...")
    _merge(new)
    log("Installing ...")
    _swap(new, _program(release_info()), _program(read_json(new / "_internal" / "bf6-release.json", {}) or {}))


def _download(info: dict, dst: Path):
    total = info.get("size") or 0
    log(f"Downloading {info['tag']} ({total / 2**20:.0f} MB) ...")
    h, got, shown = hashlib.sha256(), 0, -1
    try:
        req = urllib.request.Request(info["url"], headers={"User-Agent": AGENT})
        with urllib.request.urlopen(req, timeout=60) as r, open(dst, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                pct = int(got * 100 / total) if total else 0
                if total and pct // 10 != shown:
                    shown = pct // 10
                    log(f"  {pct:3d}%")
    except OSError as e:
        raise UpdateError(f"download failed: {e}") from e
    if total and got != total:
        raise UpdateError(f"download incomplete ({got} of {total} bytes)")
    if info.get("sha256") and h.hexdigest() != info["sha256"].lower():
        raise UpdateError("the download is damaged (SHA-256 doesn't match); try again")


def _unpack(zip_path: Path, dst: Path) -> Path:
    try:
        with zipfile.ZipFile(zip_path) as z:
            for name in z.namelist():   # refuse paths that would land outside dst
                target = (dst / name).resolve()
                if not str(target).startswith(str(dst.resolve())):
                    raise UpdateError(f"unexpected path in the zip: {name}")
            z.extractall(dst)
    except zipfile.BadZipFile as e:
        raise UpdateError(f"the download isn't a valid zip: {e}") from e
    app = dst / "bf6-shorts"
    if not (app / EXE).exists() or not (app / "_internal" / "bf6-release.json").exists():
        raise UpdateError("the download doesn't look like a bf6-shorts release")
    program = _program(read_json(app / "_internal" / "bf6-release.json", {}) or {})
    missing = [n for n in program if not (app / n).exists()]
    if EXE not in program or "_internal" not in program or missing:
        raise UpdateError(f"the download's program list doesn't match its files ({', '.join(missing) or EXE})")
    return app


def _program(release: dict) -> list[str]:
    names = release.get("program") or PROGRAM
    bad = [n for n in names if n in PROTECTED or not n or "/" in n or "\\" in n or n.startswith(".")]
    if bad:
        raise UpdateError(f"the release lists {', '.join(bad)} as program files")
    return list(names)


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _merge(new: Path):
    """Brings the project files up to date without undoing your own changes:
    - a file you haven't changed is updated (or removed, if the new release dropped it);
    - a file you edited, renamed or deleted stays that way;
    - docs (README.md, LICENSE, ...) are always replaced."""
    old_files = release_info().get("files", {})
    new_files = (read_json(new / "_internal" / "bf6-release.json", {}) or {}).get("files", {})
    kept = []
    for rel in sorted(set(old_files) | set(new_files)):
        if rel in PROTECTED:
            continue
        src, dst = new / rel, ROOT / rel
        mine = _sha256(dst) if dst.is_file() else None
        before, after = old_files.get(rel), new_files.get(rel)
        if not rel.startswith(MERGED):          # docs and config.example.yaml
            if after:
                _copy(src, dst)
            elif mine and mine == before:
                _unlink(dst)
            continue
        if after is None:                       # dropped by the new release
            if mine and mine == before:
                _unlink(dst)
        elif mine == after:
            pass
        elif mine is None:
            if before is None:                  # new in this release
                _copy(src, dst)
            # else: you deleted or renamed it; leave it gone
        elif mine == before:                    # unchanged by you: update it
            _copy(src, dst)
        else:
            kept.append(rel)
    for rel in kept:
        log(f"  kept your version of {rel}")


def _copy(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".tmp")
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)


def _swap(new: Path, old_program: list[str], new_program: list[str]):
    """Moves the running program aside and the new one into place, undoing it all if any
    step fails. Old program items the new release no longer has are moved aside too (and
    deleted on the next start)."""
    stamp = time.strftime("%Y%m%d%H%M%S")
    done: list[tuple[Path, Path]] = []
    try:
        for name in dict.fromkeys(old_program + new_program):   # each once, in order
            cur = ROOT / name
            if cur.exists():
                aside = ROOT / f"{name}.old-{stamp}"
                os.replace(cur, aside)
                done.append((aside, cur))
            if name in new_program:
                os.replace(new / name, cur)
                done.append((cur, new / name))
    except OSError as e:
        for a, b in reversed(done):
            try:
                os.replace(a, b)
            except OSError:
                pass
        raise UpdateError(f"could not replace the program files ({e}). Close every bf6-shorts window and "
                          "anything using its folder, then try again") from e


def same_file(a, b) -> bool:
    """Are these two paths the same file? Windows reports a program's path as it was started,
    e.g. in 8.3 form (C:\\Users\\RUNNER~1\\...), so the text can differ."""
    if Path(a).name.lower() != Path(b).name.lower() and "~" not in str(a) + str(b):
        return False
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _other_instances() -> int:
    """How many other processes are running this folder's bf6-shorts.exe."""
    if sys.platform != "win32":
        return 0
    import ctypes
    from ctypes import wintypes

    k = ctypes.windll.kernel32
    me, exe = os.getpid(), ROOT / EXE
    pids = (wintypes.DWORD * 4096)()
    got = wintypes.DWORD()
    if not ctypes.windll.psapi.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(got)):
        return 0
    n = 0
    for pid in pids[: got.value // ctypes.sizeof(wintypes.DWORD)]:
        if pid in (0, me):
            continue
        h = k.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            continue
        try:
            buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) and same_file(buf.value, exe):
                n += 1
        finally:
            k.CloseHandle(h)
    return n
