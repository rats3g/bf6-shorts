"""Downloads of what doesn't ship with the tool: the models that some features need, and the programs that run them (speech.py, titles.py).
Only when someone asks for the feature. Each file has a fixed address, size and SHA-256; one that broke off goes on where it was."""
from __future__ import annotations

import hashlib
import math
import os
import secrets
import shutil
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from .util import Stopped, replace_file, working

AGENT = "bf6-shorts"


def get(what: str, home: Path, parts: list[dict], engine: Path, tell=lambda done, total, left: None):
    """Downloads what is missing of parts ({"url", "name", "size", "sha256"}) to home. Those with "zip" are the program: unpacked
    together into the folder engine, which is there once all of it is. what: what needs it ("Subtitles"). tell: (bytes, of how many, "")."""
    home.mkdir(parents=True, exist_ok=True)
    total, zips = sum(p["size"] for p in parts), [p for p in parts if p.get("zip")]
    free = shutil.disk_usage(home).free
    if free < total + 300 * 2**20:
        raise SystemExit(f"{what} need {math.ceil((total + 300 * 2**20) / 2**20)} MB on the drive of {home}, and {free // 2**20} MB is free")
    done = 0
    for p in parts:
        dst = home / p["name"]
        if not (dst.is_file() and dst.stat().st_size == p["size"]) and not (p.get("zip") and engine.exists()):
            fetch(p, dst, lambda n, d=done: tell(d + n, total, ""))
        done += p["size"]
        tell(done, total, "")
    if not engine.exists():
        unpack([home / p["name"] for p in zips], engine)
    for p in zips:
        (home / p["name"]).unlink(missing_ok=True)


def fetch(part: dict, dst: Path, tell):
    tmp, h, got = dst.with_name(dst.name + ".part"), hashlib.sha256(), 0
    if tmp.is_file() and tmp.stat().st_size < part["size"]:
        with open(tmp, "rb") as f:
            while chunk := f.read(1 << 20):
                h.update(chunk)
                got += len(chunk)
    stop = getattr(working, "stop", None)
    try:
        req = urllib.request.Request(part["url"], headers={"User-Agent": AGENT, **({"Range": f"bytes={got}-"} if got else {})})
        with urllib.request.urlopen(req, timeout=60) as r:
            if got and r.status != 206:             # from the start after all
                h, got = hashlib.sha256(), 0
            with open(tmp, "ab" if got else "wb") as f:
                while chunk := r.read(1 << 20):
                    if stop and stop.asked:
                        raise Stopped
                    f.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
                    tell(got)
    except (urllib.error.URLError, OSError) as e:
        raise SystemExit(f"The download stopped: {getattr(e, 'reason', None) or e}. Try again: it goes on where it was") from None
    if got < part["size"]:
        raise SystemExit("The download stopped early. Try again: it goes on where it was")
    if h.hexdigest() != part["sha256"]:
        tmp.unlink(missing_ok=True)
        raise SystemExit("The download is damaged (its SHA-256 isn't the one expected). Try again")
    replace_file(tmp, dst)


def unpack(zips: list[Path], into: Path):
    tmp = into.with_name(f"{into.name}.part.{secrets.token_hex(4)}")
    try:
        for f in zips:
            with zipfile.ZipFile(f) as z:
                for n in z.namelist():
                    if not (tmp / n).resolve().is_relative_to(tmp.resolve()):
                        raise SystemExit(f"Unexpected path in {f.name}: {n}")
                z.extractall(tmp)
        os.rename(tmp, into)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def remove(home: Path) -> int:
    """Deletes a download again; returns how much that was."""
    if not home.is_dir():
        return 0
    size = sum(f.stat().st_size for f in home.rglob("*") if f.is_file())
    shutil.rmtree(home)
    return size
