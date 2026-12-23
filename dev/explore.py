"""Helpers for looking for bugs and ideas in the real pages (the explore skill).

    python dev/explore.py serve [NAME] [--phone]        # a fresh test copy of the tool, until Ctrl+C
    python dev/explore.py prove tests/test_x.py::test_y  # does this test fail without the fix, and pass with it?

In a script (put the repo on sys.path first):

    with copy("double-clicks") as c, sync_playwright() as p:      # c.url, c.root, c.short, c.log
        page = p.chromium.launch(channel=CHANNEL).new_page()
        seen = watch(page)                       # fills with the page's errors and refused requests
        page.goto(c.url)
    picture(browser, [("Now", a), ("Proposed", b)], Path("docs/ideas/x.jpg"))

Every copy has a folder name with an apostrophe, a space, a % and brackets, as a user's can have.
Everything is in build/explore/, never next to run.py.
"""
from __future__ import annotations

import argparse
import base64
import io
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from dev.synthetic import SHORT, sandbox  # noqa: E402

HOME = REPO / "build" / "explore"
ODD = "it's 100% [odd]"
CHANNEL = "msedge" if os.name == "nt" else "chrome"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def base() -> Path:
    """The synthetic library the copies are made from, made once for each version of dev/synthetic.py."""
    lib, made_by = HOME / "base", HOME / "base.txt"
    now = (REPO / "dev" / "synthetic.py").read_text(encoding="utf-8")
    if not made_by.exists() or made_by.read_text(encoding="utf-8") != now:
        made_by.unlink(missing_ok=True)
        sandbox(lib)
        made_by.write_text(now, encoding="utf-8")
    return lib


@contextmanager
def copy(name: str, setup=None, phone: bool = False, library: Path | None = None, home: Path = HOME):
    """The home page (it serves every page) on a fresh copy of the synthetic library, without analyzing on
    start. `setup(root)` changes the copy before the server starts. `phone`: "Use my phone" works, but only
    on this PC. The server's output is in c.log. The copy stays for a look afterwards, until the next one
    of that name."""
    root = home / ODD / name
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(library or base(), root)
    if setup:
        setup(root)
    port, log = free_port(), root.with_name(f"{name}.log")
    args = ([str(REPO / "dev" / "phone_here.py"), str(port), str(free_port())] if phone else
            [str(REPO / "run.py"), "home", "--no-browser", "--no-analyze", "--port", str(port)])
    env = {**os.environ, "BF6_ROOT": str(root), "BF6_RECYCLE": "0", "PYTHONIOENCODING": "utf-8"}
    with open(log, "w", encoding="utf-8") as out:
        proc = subprocess.Popen([sys.executable, *args], env=env, stdout=out, stderr=out)
    url = f"http://127.0.0.1:{port}/"
    try:
        end = time.monotonic() + 30
        while True:
            try:
                urllib.request.urlopen(url + "api/ping", timeout=1).close()
                break
            except OSError:
                if proc.poll() is not None or time.monotonic() > end:
                    raise RuntimeError(f"the server didn't start:\n{log.read_text(encoding='utf-8')[-2000:]}") from None
                time.sleep(0.1)
        yield SimpleNamespace(url=url, root=root, short=root / "shorts" / SHORT, log=log, proc=proc)
    finally:
        proc.terminate()
        proc.wait(10)


def watch(page) -> list[str]:
    """A list that fills with what goes wrong on the page without anything showing it: script errors,
    console errors, refused and failed requests."""
    seen: list[str] = []
    page.on("pageerror", lambda e: seen.append(f"script error: {e}"))
    page.on("console", lambda m: seen.append(f"console: {m.text}") if m.type == "error" else None)
    page.on("response", lambda r: seen.append(f"{r.status} {r.request.method} {r.url}") if r.status >= 400 else None)
    # A video that is left stops loading: that is no error.
    page.on("requestfailed", lambda r: seen.append(f"failed: {r.method} {r.url} ({r.failure})")
            if "ABORTED" not in str(r.failure) else None)
    return seen


def run_tests(repo: Path, tests: list[str]) -> dict[str, tuple[str, str]]:
    """Each test's outcome (passed, failed, skipped, broken) and why. Broken: the test never got to
    check anything."""
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.xml"
        channel = [] if os.name == "nt" else ["--browser-channel", CHANNEL]
        p = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=short", f"--junitxml={report}", *channel, *tests],
                           cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
        cases = list(ET.parse(report).iter("testcase")) if report.exists() else []
    if not cases or p.returncode > 1:
        raise SystemExit(f"pytest could not run {' '.join(tests)}:\n{(p.stdout + p.stderr)[-2500:]}")
    found = {}
    for c in cases:
        got = {x.tag: x.get("message") or "" for x in c}
        why = next((got[k] for k in ("error", "failure", "skipped") if k in got), "")
        broken = "error" in got or why.startswith(("NameError", "SyntaxError", "ImportError", "ModuleNotFoundError"))
        found[c.get("name")] = ("broken" if broken else "failed" if "failure" in got else
                                "skipped" if "skipped" in got else "passed", why.split("\n")[0][:160])
    return found


def prove(tests: list[str], repo: Path = REPO) -> bool:
    """Whether every test fails on the last commit and passes with the changes that aren't committed yet.
    The last commit is tried in a folder of its own, with tests/ and dev/ as they are now: the working
    folder isn't touched."""
    with tempfile.TemporaryDirectory(prefix="bf6-before-") as tmp:
        old = subprocess.run(["git", "archive", "--format=zip", "HEAD"], cwd=repo, capture_output=True, check=True).stdout
        zipfile.ZipFile(io.BytesIO(old)).extractall(tmp)
        for d in ("tests", "dev"):
            if (repo / d).exists():
                shutil.rmtree(Path(tmp) / d, ignore_errors=True)
                shutil.copytree(repo / d, Path(tmp) / d, ignore=shutil.ignore_patterns("__pycache__"))
        before = run_tests(Path(tmp), tests)
    after = run_tests(repo, tests)
    ok = True
    for name, (state, why) in before.items():
        then = after.get(name, ("missing", ""))
        good = state == "failed" and then[0] == "passed"
        ok = ok and good
        note = {"passed": " It proves nothing: it passes without the fix.", "broken": " The test itself is broken.",
                "skipped": " It can't be proved on this system."}.get(state, "")
        print(f"{'OK ' if good else 'NO '} {name}: {state} before ({why or '-'}), {then[0]} after"
              f"{f' ({then[1]})' if then[1] else ''}.{note}")
    return ok


def picture(browser, parts: list[tuple[str, Path]], out: Path, width: int = 1100, row: bool = False) -> Path:
    """Screenshots under each other (or side by side: `row`), each `width` px wide with its label above,
    as one .jpg of at most 1500 px. `browser`: a Playwright browser."""
    import cv2
    import numpy as np

    def cell(label, p):
        kind = "jpeg" if Path(p).suffix.lower() in (".jpg", ".jpeg") else "png"
        data = base64.b64encode(Path(p).read_bytes()).decode()
        return f'<div><p>{label}</p><img src="data:image/{kind};base64,{data}" style="width:{width}px;display:block"></div>'
    page = browser.new_page(device_scale_factor=2)
    try:
        page.set_content("<style>body{margin:0;background:#0c0d0f}p{font:600 14px system-ui,sans-serif;color:#c9ced8;"
                         f"margin:0;padding:10px 4px 7px}}#x{{display:{'flex' if row else 'block'};gap:20px;padding:4px 10px 12px;"
                         f"width:max-content}}</style><div id=x>{''.join(cell(*x) for x in parts)}</div>")
        page.wait_for_function("[...document.images].every(i => i.complete && i.naturalWidth)")
        shot = page.locator("#x").screenshot()
    finally:
        page.close()
    img = cv2.imdecode(np.frombuffer(shot, np.uint8), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    if w > 1500:
        img = cv2.resize(img, (1500, round(h * 1500 / w)), interpolation=cv2.INTER_AREA)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80, cv2.IMWRITE_JPEG_OPTIMIZE, 1])[1].tobytes())
    return out


def main():
    ap = argparse.ArgumentParser(description="Helpers for looking for bugs and ideas (the explore skill).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="a fresh test copy of the tool, until Ctrl+C")
    s.add_argument("name", nargs="?", default="by-hand")
    s.add_argument("--phone", action="store_true", help='"Use my phone" works, on this PC only')
    p = sub.add_parser("prove", help="does a test fail without the uncommitted fix, and pass with it?")
    p.add_argument("tests", nargs="+", metavar="tests/test_x.py::test_y")
    a = ap.parse_args()
    if a.cmd == "prove":
        sys.exit(0 if prove(a.tests) else 1)
    with copy(a.name, phone=a.phone) as c:
        print(f"{c.url}  (data: {c.root}, output: {c.log})", flush=True)
        try:
            c.proc.wait()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
