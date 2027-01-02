"""The published releases updating themselves on Windows, as a user's copy does: every release that has
an updater, to the newest one or to a build that isn't released yet. (test_update_exe.py tests what can
go wrong within one build.) The workflow "Published update" runs it for when there's no Windows PC at
hand, and "Windows release" runs it on a build before publishing it, both with a machine for each version.

    python packaging/test_published_update.py                             # every release -> the newest
    python packaging/test_published_update.py --from v0.11.0 v0.9.0       # only these
    python packaging/test_published_update.py --to build/bf6-shorts-v0.13.0-win64.zip --part command button
    python packaging/test_published_update.py --to next                   # the newest -> itself, one version up

Parts, all of them unless --part names some (it runs each, also after one fails):
  command  `update` from a terminal: files as the new release lists them, yours kept, the new home page opens;
  button   the Update button in Edge (from v0.6.0): the same, and the page is back by itself;
  phone    the button while phone access is on (from v0.12.0);
  look     what the home page offers when it last asked GitHub hours, or over a day, ago (from v0.6.0).
button and phone need Playwright. Every copy asks GitHub, unless --to is given or GitHub refuses.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

from make_zip import make_zip   # packaging/, the folder of this script
from test_update_exe import EXE, Quiet, free_port, get_json, leftovers, manifest, run, sha_file, version, wait_for, write_manifest

API = "https://api.github.com/repos/rats3g/bf6-shorts/releases"
FIRST = (0, 3, 0)             # the first release that can update itself
SINCE = {"command": FIRST, "button": (0, 6, 0), "look": (0, 6, 0), "phone": (0, 12, 0)}
OLD_PAGE = (0, 12, 0)         # up to this release, the page can miss that the tool restarts with the new version;
                              # releases after it make such a page load again
TOO_SOON = (0, 18, 1)         # up to this release, the old process could name the new version just before it stopped: the
                              # page then loads again before the new one answers, and may show the browser's error
FAILED: list[str] = []
OUT, LINES = threading.Lock(), threading.local()


def say(text: str):
    LINES.all.append(text)


def check(ok: bool, what: str, detail: str = ""):
    say(("  ok    " if ok else "  FAIL  ") + what)
    if not ok:
        raise SystemExit(f"{what}\n{detail}")


def parse(tag: str) -> tuple:
    try:
        return tuple(int(x) for x in tag.removeprefix("v").split("."))
    except ValueError:
        return ()


def github(path: str, token: str = ""):
    head = {"User-Agent": "bf6-shorts-tests", "Accept": "application/vnd.github+json"}
    if token:
        head["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(API + path, headers=head), timeout=30) as r:
        return json.load(r)


def download(rel: dict, to: Path) -> Path:
    """The release's program folder, unpacked."""
    asset = next(a for a in rel["assets"] if a["name"].endswith("-win64.zip"))
    to.mkdir(parents=True)
    z = to / asset["name"]
    urllib.request.urlretrieve(asset["browser_download_url"], z)
    if "sha256:" + sha_file(z) != asset["digest"]:
        raise SystemExit(f"{z.name} isn't the file GitHub lists")
    return unpack(z, to)


def unpack(z: Path, to: Path) -> Path:
    with zipfile.ZipFile(z) as f:
        f.extractall(to)
    return to / "bf6-shorts"


def serve_release(z: Path, tag: str, srv: Path, port: int) -> str:
    """Offers the zip in srv the way GitHub offers its newest release. The address to ask."""
    (srv / "latest.json").write_text(json.dumps({
        "tag_name": tag, "html_url": f"http://127.0.0.1:{port}/notes",
        "assets": [{"name": z.name, "size": z.stat().st_size, "digest": "sha256:" + sha_file(z),
                    "browser_download_url": f"http://127.0.0.1:{port}/{z.name}"}]}))
    return f"http://127.0.0.1:{port}/latest.json"


# ---------------------------------------------------------------- a user's copy
def install(dist: Path, at: Path) -> Path:
    """With settings, a short, an edited recipe and an icon of their own."""
    shutil.copytree(dist, at)
    (at / "config.yaml").write_text("clip_sources: [clips/]\nplayer_name: tester\n")
    (at / "clips").mkdir()
    (at / "shorts" / "mine").mkdir(parents=True)
    (at / "shorts" / "mine" / "notes.txt").write_text("mine")
    recipe = at / "recipes" / "all.yaml"
    recipe.write_text(recipe.read_text(encoding="utf-8") + "# my edit\n", encoding="utf-8")
    (at / "icons" / "MyGun.png").write_bytes(b"mine")
    return at


def check_files(app: Path, before: dict):
    """The new release's files are there, what it dropped is gone, and yours are as they were."""
    check("tester" in (app / "config.yaml").read_text() and (app / "shorts" / "mine" / "notes.txt").exists()
          and "my edit" in (app / "recipes" / "all.yaml").read_text(encoding="utf-8")
          and (app / "icons" / "MyGun.png").read_bytes() == b"mine", "settings, short, edited recipe and own icon kept")
    m = manifest(app)
    wrong = [f for f, sha in m["files"].items()
             if f != "recipes/all.yaml" and (not (app / f).is_file() or sha_file(app / f) != sha)]
    wrong += [f"{f} (dropped)" for f in before["files"] if f not in m["files"] and f != "recipes/all.yaml" and (app / f).exists()]
    wrong += [f"{p} (program)" for p in m["program"] if not (app / p).exists()]
    check(not wrong, f"all {len(m['files'])} files are the new release's", ", ".join(wrong[:20]))


class Home:
    """The home page of a copy, without opening a browser."""

    def __init__(self, app: Path, env: dict):
        self.app, self.env, self.log = app, env, app.parent / "home.txt"

    def __enter__(self):
        port = free_port()
        self.url = f"http://127.0.0.1:{port}/"
        self.out = open(self.log, "w")
        self.p = subprocess.Popen([str(self.app / EXE), "home", "--no-browser", "--port", str(port)], cwd=self.app,
                                  env=self.env, stdout=self.out, stderr=subprocess.STDOUT)
        try:
            wait_for(lambda: self.ping(), 120, "the home page to answer")
        except BaseException as e:
            self.__exit__(type(e))
            raise
        return self

    def __exit__(self, kind=None, *a):
        # The first copy and the new version it started.
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.p.pid)], capture_output=True)
        self.p.wait(30)
        self.out.close()
        if kind:
            say("  --- its window ---\n" + self.log.read_text(encoding="utf-8", errors="replace")[-4000:])

    def ping(self) -> str | None:
        return (get_json(self.url + "api/ping") or {}).get("version")

    def offers(self, seconds: float) -> str | None:
        """The version the page offers within so many seconds."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            st = get_json(self.url + "api/home")
            if st and st["update"]["available"]:
                return st["update"]["available"]
            time.sleep(0.5)
        return None


# ---------------------------------------------------------------- the parts
def look(dist: Path, at: Path, env: dict, have: str, new: str):
    app = install(dist, at)
    (app / "work").mkdir(exist_ok=True)
    for hours in (3, 25):
        (app / "work" / "update-check.json").write_text(json.dumps(
            {"tag": have, "url": "", "size": 0, "sha256": "", "page": "", "checked": time.time() - hours * 3600}))
        with Home(app, env) as home:
            got = home.offers(10 if hours < 24 else 60)
        what = f"last asked {hours} h ago, when {have} was the newest: the page offers {got or 'no update'}"
        if hours < 24:
            say(f"  note  {what} (it asks once a day)")
            p = run(app, "update", "--check", env=env)
            check(f"{new} is available" in p.stdout, "`update --check` finds it all the same", p.stdout + p.stderr)
        else:
            check(got == new, what)


def command(dist: Path, at: Path, env: dict, have: str, new: str):
    app = install(dist, at)
    before = manifest(app)
    check(version(app, env) == f"bf6-shorts {have}", f"{have} runs")
    p = run(app, "update", env=env)
    check(p.returncode == 0 and f"Updated to {new}" in p.stdout, "update succeeds", p.stdout + p.stderr)
    check(version(app, env) == f"bf6-shorts {new}", f"{new} runs")
    check_files(app, before)
    with Home(app, env) as home:
        st, lib = get_json(home.url + "api/home"), get_json(home.url + "api/library")
        check(bool(st) and st["version"] == new and bool(lib) and not lib.get("error"), "its home page opens", f"{st}\n{lib}"[:3000])
    check(leftovers(app) == [] and not (app / "work" / "update").exists(), "next start cleans up", str(leftovers(app)))


def button(dist: Path, at: Path, env: dict, have: str, new: str, reloads: bool, phone: bool = False):
    from playwright.sync_api import sync_playwright

    app = install(dist, at)
    before = manifest(app)
    with Home(app, env) as home, sync_playwright() as pw:
        check(home.offers(60) == new, f"the page offers {new}")
        wait_for(lambda: (s := get_json(home.url + "api/home")) and not any(
            j and j["state"] == "running" for j in s["jobs"].values()), 120, "the analysis at the start")
        if phone:
            st = get_json(home.url + "api/phone", {"do": "on"})
            check(bool(st) and not st.get("error"), "phone access is on", str(st))
        browser = pw.chromium.launch(channel="msedge")
        try:
            page = browser.new_page()
            page.on("dialog", lambda d: d.accept())
            page.goto(home.url)
            page.evaluate("window.oldPage = true")
            page.click("#ubtn", timeout=30_000)
            ask = page.locator("dialog.ask button.accept")      # from v0.17.0 the page asks in a dialog of its own
            if ask.count():
                ask.click()
            said, old, ready, end = [], True, None, time.monotonic() + 300
            # Until the new version answers and the page has loaded again, or hasn't 15 s later.
            while time.monotonic() < end and not (ready and (not old or time.monotonic() - ready > 15)):
                page.wait_for_timeout(200)
                try:
                    old = page.evaluate("!!window.oldPage")
                    text = page.evaluate("[...document.querySelectorAll('#ustat, #offline.on')].map(e => e.textContent).filter(t => t).join(' | ')")
                except Exception:                     # it is just loading again
                    continue
                if old and text and text not in said:
                    said.append(text)
                if not ready and home.ping() == new:
                    ready = time.monotonic()
            for text in said:
                say(f"  page  {text}")
            for _ in range(60):             # (what named the new version can have been the old process: TOO_SOON)
                if home.ping() == new:
                    break
                time.sleep(1)
            check(home.ping() == new and home.p.poll() is None, f"{new} answers on the same address")
            check(version(app, env) == f"bf6-shorts {new}", f"{new} is installed")
            check_files(app, before)
            lost = [t for t in said if "isn't answering" in t]
            mine = parse(have) > OLD_PAGE
            if not old:
                try:
                    page.wait_for_selector("#ustat", state="attached", timeout=15_000)
                except Exception:
                    check(parse(have) <= TOO_SOON, "the page that loaded again is the tool's", page.url)
                    say("  note  the page loaded again too soon and shows the browser's error (fixed after v0.18.1)")
            for ok, must, good, bad in (
                    (not old, mine or reloads, "the page loaded again by itself", "the page did NOT load again by itself"),
                    (not lost, mine, "the page knew the tool was restarting", "the page said the tool isn't answering")):
                if not ok and not must:
                    say(f"  note  {bad} (fixed after v{'.'.join(map(str, OLD_PAGE))})")
                else:
                    check(ok, good)
        finally:
            browser.close()


PARTS = {"command": command, "button": button, "phone": partial(button, phone=True), "look": look}


def one(rel: dict, parts: list[str], work: Path, env: dict, new: str, reloads: bool, ready: Path | None = None):
    """Every part for one installed release (ready: its program folder). reloads: the new one has an old page load again."""
    have, LINES.all = rel["tag_name"], []
    at = work / have
    try:
        dist = ready or download(rel, at / "dist")
        for part in parts:
            if parse(have) < SINCE[part]:
                continue
            start, folder = time.monotonic(), at / f"{part} é"        # a folder's name can have spaces and accents
            say(f"\n{have} -> {new}: {part}")
            try:
                more = {"reloads": reloads} if part in ("button", "phone") else {}
                PARTS[part](dist, folder / "bf6-shorts", env, have, new, **more)
            except (Exception, SystemExit) as e:
                FAILED.append(f"{have} -> {new}: {part}: {(str(e) or type(e).__name__).splitlines()[0]}")
                say(f"  {e}" if isinstance(e, SystemExit) else traceback.format_exc())
            say(f"  ({time.monotonic() - start:.0f} s)")
            shutil.rmtree(folder, ignore_errors=True)
    except (Exception, SystemExit) as e:
        FAILED.append(f"{have}: {e}")
        say(traceback.format_exc())
    finally:
        shutil.rmtree(at, ignore_errors=True)
        with OUT:
            print("\n".join(LINES.all), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="old", nargs="+", metavar="VERSION", help="installed versions (default: all that can update)")
    ap.add_argument("--to", help="a release's zip that isn't published yet, or 'next' (default: the newest release)")
    ap.add_argument("--part", nargs="+", choices=PARTS, default=list(PARTS))
    ap.add_argument("--jobs", type=int, default=1, help="versions tested at the same time (default 1)")
    ap.add_argument("--list", action="store_true", help="only print the versions that can update, as JSON")
    a = ap.parse_args()
    token = os.environ.pop("GH_TOKEN", "")            # not for the copies: users have none
    newest = github("/latest", token)
    rels = {r["tag_name"]: r for r in github("?per_page=100", token)
            if parse(r["tag_name"]) >= FIRST and not r["draft"] and not r["prerelease"]}
    olds = a.old or [t for t in rels if a.to or t != newest["tag_name"]]
    if a.to == "next":
        olds = [newest["tag_name"]]
    if a.list:
        print(json.dumps(olds))
        return
    work = Path(tempfile.mkdtemp(prefix="bf6-published-"))
    srv = work / "srv"
    srv.mkdir()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(srv)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    env = {k: v for k, v in os.environ.items() if k not in ("BF6_ROOT", "BF6_UPDATE_API")}
    dist, reloads = None, parse(newest["tag_name"]) > OLD_PAGE
    try:
        if a.to:
            build = download(newest, work / "to") if a.to == "next" else unpack(Path(a.to), work / "to")
            new = manifest(build)["version"]
            reloads = not parse(new) or parse(new) > OLD_PAGE
            if a.to != "next" and parse(new):         # as it will be published
                z = Path(shutil.copy(a.to, srv))
            else:                                     # the same files, one version up from the newest
                dist = build if a.to == "next" else None
                x, y, c = parse(newest["tag_name"])
                new = f"v{x}.{y}.{c + 1}"
                up = work / "up" / "bf6-shorts"
                shutil.copytree(build, up)
                write_manifest(up, {**manifest(up), "version": new})
                z = srv / f"bf6-shorts-{new}-win64.zip"
                make_zip(z, up.parent, "bf6-shorts")
                shutil.rmtree(up.parent)
            env["BF6_UPDATE_API"] = serve_release(z, new, srv, port)
        else:
            new = newest["tag_name"]
            try:
                github("/latest")
            except OSError as e:                      # runners share addresses, and their hourly limit
                (srv / "latest.json").write_text(json.dumps(newest))
                env["BF6_UPDATE_API"] = f"http://127.0.0.1:{port}/latest.json"
                print(f"GitHub refuses this PC without a token ({e}): the copies get its answer from here "
                      "(the zip still comes from GitHub).")
        olds = [t for t in olds if parse(t) < parse(new)]
        print(f"To {new}, from {', '.join(olds)}", flush=True)
        if not olds:
            sys.exit("No version to update from")
        with ThreadPoolExecutor(a.jobs) as pool:
            list(pool.map(lambda t: one(rels[t], a.part, work, env, new, reloads, dist), olds))
    finally:
        httpd.shutdown()
        shutil.rmtree(work, ignore_errors=True)
    print("\n" + ("\n".join(["FAILED:", *(f"  {x}" for x in FAILED)]) if FAILED else "All checks passed."))
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
