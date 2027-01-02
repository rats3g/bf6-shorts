"""End-to-end test of `bf6-shorts update` with a real build: the exe replaces itself while
it runs. The release workflow runs it on every build before publishing.

    python packaging/test_update_exe.py build/dist/bf6-shorts

From the built folder it makes an "installed" v0.0.1 (with the user's data and edits, and an
old program folder "legacy") and a "newer" v0.0.2 (changed recipes and icons, a new program
folder "extras"), serves v0.0.2 like GitHub on localhost, and checks:
  1. `update` from a terminal: installs, keeps data and edits, swaps program folders, and
     the next start deletes what the update left behind;
  2. a double-clicked start (own console) answering "y": updates, then runs the new version;
  3. a swap that fails half-way (a file in tools/ held open): everything is put back;
  4. another copy running: the update is refused;
  5. the home page's Update button: installs, then the new version takes over the page's port.
Before that: what the exe starts of itself without a window (`hear`, `unvoice`) ends by itself.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from make_zip import make_zip   # packaging/, the folder of this script

EXE = "bf6-shorts.exe"
OLD, NEW = "v0.0.1", "v0.0.2"


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def sha_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def manifest(app: Path) -> dict:
    return json.loads((app / "_internal" / "bf6-release.json").read_text(encoding="utf-8"))


def write_manifest(app: Path, m: dict):
    (app / "_internal" / "bf6-release.json").write_text(json.dumps(m, indent=2), encoding="utf-8")


def make_new_release(dist: Path, work: Path, srv: Path, port: int) -> Path:
    rel = work / "rel" / "bf6-shorts"
    shutil.copytree(dist, rel)
    m = manifest(rel)
    (rel / "recipes" / "all.yaml").write_text((rel / "recipes" / "all.yaml").read_text() + "# upstream change\n")
    (rel / "recipes" / "marauders.yaml").write_text((rel / "recipes" / "marauders.yaml").read_text() + "# upstream\n")
    (rel / "recipes" / "new-one.yaml").write_text("# new in this release\n")
    dropped = next(k for k in m["files"] if k.startswith("icons/"))
    (rel / dropped).unlink()
    (rel / "extras").mkdir()
    (rel / "extras" / "new-tool.txt").write_text("added")
    files = {k: sha_file(rel / k) for k in list(m["files"]) + ["recipes/new-one.yaml"] if (rel / k).exists()}
    write_manifest(rel, {**m, "version": NEW, "program": m["program"] + ["extras"], "files": files})
    z = srv / f"bf6-shorts-{NEW}-win64.zip"
    make_zip(z, rel.parent, "bf6-shorts")                  # as build.ps1 zips a release
    (srv / "latest.json").write_text(json.dumps({
        "tag_name": NEW, "html_url": f"http://127.0.0.1:{port}/notes",
        "assets": [{"name": z.name, "size": z.stat().st_size, "digest": "sha256:" + sha_file(z),
                    "browser_download_url": f"http://127.0.0.1:{port}/{z.name}"}]}))
    shutil.rmtree(rel.parent)
    return Path(dropped)


def make_install(dist: Path, at: Path) -> Path:
    if at.exists():
        shutil.rmtree(at)
    shutil.copytree(dist, at)
    m = manifest(at)
    write_manifest(at, {**m, "version": OLD, "program": m["program"] + ["legacy"]})
    (at / "legacy").mkdir()
    (at / "legacy" / "old.dll").write_text("retired")
    (at / "config.yaml").write_text("clip_sources: [clips/]\nplayer_name: tester\n")
    (at / "kills.csv").write_text("clip,timestamp\n")
    (at / "shorts" / "mine").mkdir(parents=True)
    (at / "shorts" / "mine" / "cutlist.csv").write_text("order\n")
    (at / "recipes" / "marauders.yaml").write_text((at / "recipes" / "marauders.yaml").read_text() + "# my edit\n")
    (at / "icons" / "MyGun.png").write_bytes(b"mine")
    return at


def run(app: Path, *args, env=None, **kw) -> subprocess.CompletedProcess:
    return subprocess.run([str(app / EXE), *args], cwd=app, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=600, **kw)


def version(app: Path, env) -> str:
    return run(app, "--version", env=env).stdout.strip()


def leftovers(app: Path) -> list[str]:
    return sorted(p.name for p in app.iterdir() if ".old-" in p.name)


def free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get_json(url: str, body: dict | None = None) -> dict | None:
    """GET (or POST body) url as JSON; None while nothing answers there."""
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return json.load(e)
    except OSError:
        return None


def wait_for(check_fn, timeout: float, what: str):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        got = check_fn()
        if got:
            return got
        time.sleep(0.5)
    raise SystemExit(f"FAILED: timed out waiting for {what}")


def check(ok: bool, what: str, detail: str = ""):
    print(("  ok    " if ok else "  FAIL  ") + what)
    if not ok:
        raise SystemExit(f"FAILED: {what}\n{detail}")


def check_hidden(app: Path, work: Path, env: dict):
    """In a console of its own, as the tool starts them, they must not wait for Enter: nobody sees it ask."""
    engine = work / "engine"
    (engine / "transcribe_cpp").mkdir(parents=True)
    (engine / "transcribe_cpp" / "__init__.py").write_text(
        "class Model:\n    def __init__(self, *a, **k): pass\n    def __enter__(self): return self\n    def __exit__(self, *a): pass\n"
        "    def session(self, **k): return Model()\n    def supports(self, what): return False\n", encoding="utf-8")
    hidden = subprocess.STARTUPINFO()
    hidden.dwFlags = subprocess.STARTF_USESHOWWINDOW          # (wShowWindow 0: not shown)
    for what, folder, code in (("hear", engine, 0), ("hear", work / "none", 1), ("unvoice", work / "none", 1)):
        job = work / "job.json"
        job.write_text(json.dumps({"engine": str(folder), "model": "none", "cpu": True, "words": [], "pieces": []}), encoding="utf-8")
        p = subprocess.Popen([str(app / EXE), what, str(job)], env=env, creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=hidden)
        try:
            got = p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            got = "still running after 30 s"
        check(got == code, f"{what} {'works' if code == 0 else 'fails'} and ends by itself", f"{got}, expected {code}")


def main(dist: Path):
    dist = dist.resolve()
    if not (dist / EXE).exists():
        sys.exit(f"No {EXE} in {dist}")
    work = Path(tempfile.mkdtemp(prefix="bf6-update-test-"))
    srv = work / "srv"
    srv.mkdir()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(srv)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    env = {**os.environ, "BF6_UPDATE_API": f"http://127.0.0.1:{port}/latest.json"}
    env.pop("BF6_ROOT", None)
    try:
        print("0. programs without a window")
        check_hidden(dist, work, {**env, "BF6_ROOT": str(work / "hidden")})

        print("Making the test releases ...")
        dropped = make_new_release(dist, work, srv, port)

        print("1. update from a terminal")
        app = make_install(dist, work / "a" / "bf6-shorts")
        check(version(app, env) == f"bf6-shorts {OLD}", "installed version is " + OLD)
        p = run(app, "update", env=env)
        check(p.returncode == 0 and f"Updated to {NEW}" in p.stdout, "update succeeds", p.stdout + p.stderr)
        check(version(app, env) == f"bf6-shorts {NEW}", "new version runs")
        check("upstream change" in (app / "recipes" / "all.yaml").read_text(), "unchanged recipe updated")
        mar = (app / "recipes" / "marauders.yaml").read_text()
        check("my edit" in mar and "upstream" not in mar, "edited recipe kept")
        check((app / "recipes" / "new-one.yaml").exists(), "new recipe added")
        check(not (app / dropped).exists(), "icon dropped by the release removed")
        check((app / "icons" / "MyGun.png").read_bytes() == b"mine", "own icon kept")
        check("tester" in (app / "config.yaml").read_text() and (app / "kills.csv").exists()
              and (app / "shorts" / "mine" / "cutlist.csv").exists(), "config, kills and shorts kept")
        check((app / "extras" / "new-tool.txt").exists(), "new program folder installed")
        check(not (app / "legacy").exists(), "retired program folder moved aside")
        p = run(app, "name", "--list", env=env)
        check(p.returncode == 0, "next start works", p.stdout + p.stderr)
        check(leftovers(app) == [] and not (app / "work" / "update").exists(), "next start cleans up", str(leftovers(app)))

        print("2. double-clicked start, answering y")
        app = make_install(dist, work / "b" / "bf6-shorts")
        answers = work / "answers.txt"
        answers.write_text("y\n\n")
        out = work / "double-click.txt"
        with open(answers) as fin, open(out, "w") as fout:
            p = subprocess.run([str(app / EXE), "name", "--list"], cwd=app, env=env, stdin=fin, stdout=fout,
                               stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NEW_CONSOLE, timeout=600)
        text = out.read_text(encoding="utf-8", errors="replace")
        check(p.returncode == 0 and "Update now?" in text and "Starting the new version" in text
              and "Press Enter to close" in text, "prompt, update, new version, pause", text)
        check(version(app, env) == f"bf6-shorts {NEW}", "new version installed")

        print("3. swap fails half-way")
        app = make_install(dist, work / "c" / "bf6-shorts")
        held = next(p for p in (app / "tools").rglob("*") if p.is_file())
        holder = subprocess.Popen([sys.executable, "-c", f"import time; f = open({str(held)!r}, 'rb'); time.sleep(300)"])
        time.sleep(1)
        try:
            p = run(app, "update", env=env)
        finally:
            holder.kill()
            holder.wait()
        check(p.returncode == 1 and "could not replace" in p.stderr, "update reports the failure", p.stdout + p.stderr)
        check(version(app, env) == f"bf6-shorts {OLD}", "old version still runs")
        check(leftovers(app) == [] and (app / "legacy").exists(), "everything put back", str(leftovers(app)))

        print("4. another copy running")
        other = subprocess.Popen([str(app / EXE), "review-kills", "--no-browser", "--port", "0"], cwd=app, env=env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(3)
        try:
            p = run(app, "update", env=env)
        finally:
            other.kill()
            other.wait()
        check(p.returncode == 1 and "still running" in p.stderr, "update refused", p.stdout + p.stderr)
        check(version(app, env) == f"bf6-shorts {OLD}", "nothing changed")

        print("5. the home page's Update button")
        app = make_install(dist, work / "e" / "bf6-shorts")
        hport = free_port()
        url = f"http://127.0.0.1:{hport}/"
        log = work / "home.txt"
        with open(log, "w") as fout:
            home = subprocess.Popen([str(app / EXE), "home", "--no-browser", "--port", str(hport)], cwd=app, env=env,
                                    stdout=fout, stderr=subprocess.STDOUT)
        try:
            st = wait_for(lambda: (s := get_json(url + "api/home")) and s["update"]["available"]
                          and not any(j and j["state"] == "running" for j in s["jobs"].values()) and s, 120,
                          "the home page to offer the update")
            check(st["version"] == OLD and st["update"]["available"] == NEW, f"page offers {NEW}", json.dumps(st)[:2000])
            job = get_json(url + "api/update", {})
            check(job and job.get("state") == "running", "update starts", str(job))
            wait_for(lambda: (p := get_json(url + "api/ping")) and p.get("version") == NEW, 300,
                     "the new version to answer on the same port")
            check(home.poll() is None, "first copy waits for the new version (same console)")
            check(version(app, env) == f"bf6-shorts {NEW}", "new version installed")
            check("tester" in (app / "config.yaml").read_text() and (app / "shorts" / "mine" / "cutlist.csv").exists(),
                  "config and shorts kept")
            st = get_json(url + "api/home")
            check(st["version"] == NEW and not st["update"]["available"], "new page has no update to offer", str(st)[:2000])
        finally:
            # The first copy and the new version it started.
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(home.pid)], capture_output=True)
            home.wait(30)
        text = log.read_text(encoding="utf-8", errors="replace")
        check("Starting the new version" in text, "console says it restarted", text)
        print("All update checks passed.")
    finally:
        httpd.shutdown()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "build/dist/bf6-shorts"))
