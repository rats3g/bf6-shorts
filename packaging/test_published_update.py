"""The published releases updating themselves on Windows, from GitHub, as a user's copy does.
test_update_exe.py tests a new build before it is released; this tests what users have now.
The workflow "Published update" runs it, for when there's no Windows PC at hand.

    python packaging/test_published_update.py --from v0.11.0

Needs Windows, Microsoft Edge and Playwright. It runs every check, also after one fails:
  1. what the home page offers when the last look at GitHub was hours, or over a day, ago;
  2. `update` from a terminal, --from to the newest release;
  3. the Update button in Edge, --from to the newest release, several times (is the page back by itself?);
  4. the newest release to the next one (the same files with a higher version, served here), with
     `update`, and with the button while phone access is on.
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
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

from make_zip import make_zip   # packaging/, the folder of this script
from test_update_exe import (EXE, Quiet, check, free_port, get_json, leftovers, manifest, run, sha_file, version,
                             wait_for, write_manifest)

REPO = "rats3g/bf6-shorts"
API = f"https://api.github.com/repos/{REPO}/releases"
FAILED: list[str] = []


def github(path: str, token: str = "") -> dict:
    head = {"User-Agent": "bf6-shorts-tests", "Accept": "application/vnd.github+json"}
    if token:
        head["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(f"{API}/{path}", headers=head), timeout=30) as r:
        return json.load(r)


def download(rel: dict, to: Path) -> Path:
    """The release's zip, unpacked: its program folder."""
    asset = next(a for a in rel["assets"] if a["name"].endswith("-win64.zip"))
    z = to / asset["name"]
    urllib.request.urlretrieve(asset["browser_download_url"], z)
    check("sha256:" + sha_file(z) == asset["digest"], f"{z.name} is the file GitHub lists")
    with zipfile.ZipFile(z) as f:
        f.extractall(to / rel["tag_name"])
    z.unlink()
    return to / rel["tag_name"] / "bf6-shorts"


def install(dist: Path, at: Path) -> Path:
    """A user's copy: with settings, kills, a short, an edited recipe and an icon of their own."""
    shutil.copytree(dist, at)
    (at / "config.yaml").write_text("clip_sources: [clips/]\nplayer_name: tester\n")
    (at / "clips").mkdir()
    (at / "shorts" / "mine").mkdir(parents=True)
    (at / "shorts" / "mine" / "notes.txt").write_text("mine")
    recipe = at / "recipes" / "all.yaml"
    recipe.write_text(recipe.read_text(encoding="utf-8") + "# my edit\n", encoding="utf-8")
    (at / "icons" / "MyGun.png").write_bytes(b"mine")
    return at


def check_kept(app: Path):
    check("tester" in (app / "config.yaml").read_text() and (app / "shorts" / "mine" / "notes.txt").exists()
          and "my edit" in (app / "recipes" / "all.yaml").read_text(encoding="utf-8")
          and (app / "icons" / "MyGun.png").read_bytes() == b"mine", "settings, short, edited recipe and own icon kept")


class Home:
    """The home page of a copy, started as a double-click does (but no browser)."""

    def __init__(self, app: Path, env: dict):
        self.app, self.env, self.log = app, env, app.parent / "home.txt"

    def __enter__(self):
        port = free_port()
        self.url = f"http://127.0.0.1:{port}/"
        self.out = open(self.log, "w")
        self.p = subprocess.Popen([str(self.app / EXE), "home", "--no-browser", "--port", str(port)], cwd=self.app,
                                  env=self.env, stdout=self.out, stderr=subprocess.STDOUT)
        try:
            wait_for(lambda: get_json(self.url + "api/ping"), 120, "the home page to answer")
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *a):
        # The first copy and the new version it started.
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.p.pid)], capture_output=True)
        self.p.wait(30)
        self.out.close()
        if a and a[0]:
            print("  --- its window ---\n" + self.log.read_text(encoding="utf-8", errors="replace")[-4000:])

    def offers(self, seconds: float) -> str | None:
        """The version the page offers within so many seconds."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            st = get_json(self.url + "api/home")
            if st and st["update"]["available"]:
                return st["update"]["available"]
            time.sleep(0.5)
        return None


def scenario(title: str, f, *args):
    print(f"\n{title}", flush=True)
    try:
        f(*args)
    except (Exception, SystemExit) as e:
        FAILED.append(f"{title}: {str(e).splitlines()[0] if str(e) else type(e).__name__}")
        print(f"  {e}" if isinstance(e, SystemExit) else traceback.format_exc(), flush=True)


def looked(app: Path, tag: str, hours: float):
    (app / "work").mkdir(exist_ok=True)
    (app / "work" / "update-check.json").write_text(json.dumps(
        {"tag": tag, "url": "", "size": 0, "sha256": "", "page": "", "checked": time.time() - hours * 3600}))


def offered(dist: Path, at: Path, env: dict, have: str, new: str, hours: float):
    app = install(dist, at)
    looked(app, have, hours)
    with Home(app, env) as home:
        got = home.offers(25)
    print(f"  the page offers {got or 'no update'}")
    p = run(app, "update", "--check", env=env)
    check(f"{new} is available" in p.stdout, "`update --check` finds it", p.stdout + p.stderr)
    check(got == new, f"the home page offers {new}")


def by_command(dist: Path, at: Path, env: dict, have: str, new: str):
    app = install(dist, at)
    check(version(app, env) == f"bf6-shorts {have}", f"{have} runs")
    p = run(app, "update", env=env)
    check(p.returncode == 0 and f"Updated to {new}" in p.stdout, "update succeeds", p.stdout + p.stderr)
    check(version(app, env) == f"bf6-shorts {new}", f"{new} runs")
    check_kept(app)
    p = run(app, "name", "--list", env=env)
    check(p.returncode == 0, "next start works", p.stdout + p.stderr)
    check(leftovers(app) == [] and not (app / "work" / "update").exists(), "next start cleans up", str(leftovers(app)))


def by_button(dist: Path, at: Path, env: dict, have: str, new: str, phone: bool = False):
    from playwright.sync_api import sync_playwright

    app = install(dist, at)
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
            page.on("pageerror", lambda e: print(f"  page error: {e}"))
            page.goto(home.url)
            page.evaluate("window.oldPage = true")
            page.click("#ubtn", timeout=30_000)
            said, ready, end = [], None, time.monotonic() + 300
            while time.monotonic() < end:
                try:
                    old = page.evaluate("!!window.oldPage")
                    text = page.evaluate("[...document.querySelectorAll('#ustat, #offline.on')].map(e => e.textContent).join(' | ')")
                except Exception:                     # it is just loading again
                    page.wait_for_timeout(200)
                    continue
                if text and (not said or said[-1] != text):
                    said.append(text)
                if not old:
                    break
                if not ready and (get_json(home.url + "api/ping") or {}).get("version") == new:
                    ready = time.monotonic()
                if ready and time.monotonic() - ready > 20:
                    break
                page.wait_for_timeout(200)
            for text in said:
                print(f"  page said: {text}")
            wait_for(lambda: (get_json(home.url + "api/ping") or {}).get("version") == new, 60, f"{new} to answer")
            check(home.p.poll() is None, f"{new} took over on the same address")
            check(version(app, env) == f"bf6-shorts {new}", f"{new} is installed")
            check_kept(app)
            check(not old, "the page loaded again by itself")
            check(not any("isn't answering" in t for t in said), "the page never said the tool isn't answering")
        finally:
            browser.close()


def next_release(dist: Path, work: Path, srv: Path, port: int, tag: str) -> str:
    """The same release one patch version up, served like GitHub's newest. Its version."""
    a, b, c = tag.lstrip("v").split(".")
    new = f"v{a}.{b}.{int(c) + 1}"
    rel = work / "next" / "bf6-shorts"
    shutil.copytree(dist, rel)
    write_manifest(rel, {**manifest(rel), "version": new})
    z = srv / f"bf6-shorts-{new}-win64.zip"
    make_zip(z, rel.parent, "bf6-shorts")
    shutil.rmtree(rel.parent)
    (srv / "next.json").write_text(json.dumps({
        "tag_name": new, "html_url": f"http://127.0.0.1:{port}/notes",
        "assets": [{"name": z.name, "size": z.stat().st_size, "digest": "sha256:" + sha_file(z),
                    "browser_download_url": f"http://127.0.0.1:{port}/{z.name}"}]}))
    return new


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="old", required=True, help="the installed version, like v0.11.0")
    ap.add_argument("--times", type=int, default=3, help="how often to try the Update button (default 3)")
    a = ap.parse_args()
    token = os.environ.pop("GH_TOKEN", "")            # not for the copies: users have none
    work = Path(tempfile.mkdtemp(prefix="bf6-published-"))
    srv = work / "srv"
    srv.mkdir()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(srv)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    env = {k: v for k, v in os.environ.items() if k not in ("BF6_ROOT", "BF6_UPDATE_API")}
    try:
        newest = github("latest", token)
        old, new = a.old, newest["tag_name"]
        print(f"{old} -> {new}")
        try:
            github("latest")
            print("The copies ask GitHub itself.")
        except OSError as e:                          # many runners share an address, and its hourly limit
            (srv / "latest.json").write_text(json.dumps(newest))
            env["BF6_UPDATE_API"] = f"http://127.0.0.1:{port}/latest.json"
            print(f"GitHub refuses this runner without a token ({e}): the copies get its answer from here "
                  "(the zip still comes from GitHub).")
        dist_old, dist_new = download(github(f"tags/{old}", token), work), download(newest, work)
        for hours in (3, 25):
            scenario(f"1. last look at GitHub {hours} h ago, when {old} was the newest", offered, dist_old,
                     work / f"look{hours}" / "bf6-shorts", env, old, new, hours)
        scenario(f"2. {old} -> {new}, `update`", by_command, dist_old, work / "My Games é" / "bf6 shorts", env, old, new)
        for n in range(a.times):
            scenario(f"3. {old} -> {new}, the Update button (try {n + 1})", by_button, dist_old,
                     work / f"button{n}" / "bf6-shorts", env, old, new)
        nxt = next_release(dist_new, work, srv, port, new)
        env = {**env, "BF6_UPDATE_API": f"http://127.0.0.1:{port}/next.json"}
        scenario(f"4. {new} -> {nxt} (test), `update`", by_command, dist_new, work / "next1" / "bf6-shorts", env, new, nxt)
        for on in (False, True):
            scenario(f"4. {new} -> {nxt} (test), the Update button" + (", phone access on" if on else ""), by_button,
                     dist_new, work / f"next-phone{on}" / "bf6-shorts", env, new, nxt, on)
    finally:
        httpd.shutdown()
        shutil.rmtree(work, ignore_errors=True)
    print("\n" + ("\n".join(["FAILED:", *(f"  {x}" for x in FAILED)]) if FAILED else "All checks passed."))
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
