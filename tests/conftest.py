"""Shared test setup.

BF6_ROOT is pointed at an empty temporary folder before anything imports bf6, so no test can
read or change the real config, kills, shorts or work/ next to run.py. Tests that need data
make their own (see dev/synthetic.py). BF6_RECYCLE=0: a deleted short goes to shorts/.deleted/,
not the owner's Recycle Bin. BF6_VIDEOS: where clip folders to suggest are looked for.
BF6_NOTIFY=0: no notifications of Windows. BF6_STARTUP: used instead of the owner's Startup folder.
"""
from __future__ import annotations

import os
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
os.environ["BF6_ROOT"] = tempfile.mkdtemp(prefix="bf6-tests-")
os.environ["BF6_RECYCLE"] = "0"
os.environ["BF6_VIDEOS"] = os.path.join(os.environ["BF6_ROOT"], "no-videos")
os.environ["BF6_NOTIFY"] = "0"
os.environ["BF6_STARTUP"] = os.path.join(os.environ["BF6_ROOT"], "startup")
sys.path.insert(0, str(REPO))

import pytest  # noqa: E402
from playwright.sync_api import expect  # noqa: E402

# How long a check on a page waits before it fails. Playwright's 5 s is too short for a PC that runs several tests at
# once; a check that passes takes no longer for it.
expect.set_options(timeout=15_000)

# A server looks twice a second whether it should stop: a test that stops two of them waited a second for nothing.
socketserver.BaseServer.serve_forever.__defaults__ = (0.02,)


def pytest_addoption(parser):
    parser.addoption("--shard", metavar="I/N", help="only the I-th of N parts of the tests, for as many computers (CI)")


def pytest_collection_modifyitems(config, items):
    """--shard: every N-th test, so the slow files are spread over all parts."""
    if part := config.getoption("--shard"):
        i, n = map(int, part.split("/"))
        if not 1 <= i <= n:
            raise pytest.UsageError(f"--shard {part}: from 1/{n} to {n}/{n}")
        config.hook.pytest_deselected(items=[t for k, t in enumerate(items) if k % n != i - 1])
        items[:] = items[i - 1::n]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_until(check, timeout: float = 15.0, what: str = "condition"):
    """Polls check() until it returns something truthy; returns that. A PermissionError counts as
    not yet: Windows refuses to open a file at the moment the tool replaces it."""
    end = time.monotonic() + timeout
    while True:
        refused = None
        try:
            got = check()
            if got:
                return got
        except PermissionError as e:
            refused = e
        if time.monotonic() > end:
            raise AssertionError(f"timed out waiting for {what}") from refused
        time.sleep(0.1)


def double_click(button, answered):
    """A double-click as a person makes one: by the second click the page has answered the first (answered() returns),
    so another button can be in that place."""
    mouse = button.page.mouse
    button.hover()
    for n in (1, 2):
        mouse.down(click_count=n)
        mouse.up(click_count=n)
        if n == 1:
            answered()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item):
    """A page that asks for something all the time does so while its server is stopped too: the test's own answers
    (page.route) must not fail on that, as it counts as an error of the next test."""
    page = getattr(item, "funcargs", {}).get("page")
    if hasattr(page, "unroute_all") and not page.is_closed():      # (test_website.py has files as `page`)
        page.unroute_all(behavior="ignoreErrors")


def answer(page, yes: bool = True, typed: str | None = None) -> str:
    """Answer the question that the page asks (Ask in web/common.js): the button that does it, or Cancel. What it asked."""
    from playwright.sync_api import expect
    asks = page.locator("dialog.ask")
    expect(asks).to_be_visible()
    said = asks.inner_text()
    if typed is not None:
        asks.get_by_role("textbox").fill(typed)
    buttons = asks.get_by_role("button")
    (buttons.last if yes else buttons.first).click()
    expect(asks).to_have_count(0)
    return said


def from_menu(card, name: str):
    """Press one of the lines in the "…" menu of a short on the home page."""
    card.get_by_role("button", name="More for ").click()
    card.get_by_role("menuitem", name=name, exact=True).click()


def late(page, address: str):
    """Answers to `address` only after what the test types meanwhile. Returns a function that waits until the page has
    such an answer, and lets later ones through at once. (Not page.unroute: that breaks an answer still on its way.)"""
    answered, slow = [], [True]

    def answer(route):
        got = route.fetch()
        if slow:
            page.wait_for_timeout(300)
        route.fulfill(response=got)
        answered.append(address)

    def arrived():
        wait_until(lambda: page.evaluate("1") and answered, what=f"the answer to {address}")
        page.wait_for_timeout(200)
        slow.clear()
    page.route(address, answer)
    return arrived


def delete(path: Path):
    """Deletes a file, if it's there. Windows refuses while anything has it open, such as its virus scanner just after
    it was written: then a moment later."""
    wait_until(lambda: path.unlink(missing_ok=True) is None, what=f"{path.name} to be let go of")


def made_once(tmp_path_factory, name: str, make) -> Path:
    """The library make(folder) makes: with pytest -n, the first worker to need it makes it and the
    others wait for that one."""
    if "PYTEST_XDIST_WORKER" not in os.environ:      # not running in parallel
        return make(tmp_path_factory.mktemp(name) / "lib")
    from filelock import FileLock
    shared = tmp_path_factory.getbasetemp().parent / name       # the workers' common folder
    done = shared / "done"
    with FileLock(f"{shared}.lock"):
        if not done.exists():            # make() starts over if an earlier try failed
            make(shared / "lib")
            done.touch()
    return shared / "lib"


@pytest.fixture(scope="session")
def library(tmp_path_factory) -> Path:
    """The synthetic library: two test-pattern clips, three moments, short 'demo'."""
    from dev.synthetic import sandbox
    return made_once(tmp_path_factory, "synthetic", sandbox)


@pytest.fixture(scope="session")
def played(library, tmp_path_factory) -> Path:
    """The synthetic library with eight play sessions (dev/synthetic.py play_sessions)."""
    from dev.synthetic import play_sessions

    def make(root: Path) -> Path:
        shutil.rmtree(root, ignore_errors=True)
        shutil.copytree(library, root)
        play_sessions(root)
        return root
    return made_once(tmp_path_factory, "played", make)


@pytest.fixture(scope="session")
def slow(library, tmp_path_factory) -> Path:
    """The synthetic library with kills that have quiet time between them (dev/synthetic.py slow_kills)."""
    from dev.synthetic import slow_kills

    def make(root: Path) -> Path:
        shutil.rmtree(root, ignore_errors=True)
        shutil.copytree(library, root)
        slow_kills(root)
        return root
    return made_once(tmp_path_factory, "slow", make)


@pytest.fixture(scope="session")
def twice(library, tmp_path_factory) -> Path:
    """The synthetic library with a multi-kill that goes on in the next recording (dev/synthetic.py saved_twice)."""
    from dev.synthetic import saved_twice

    def make(root: Path) -> Path:
        shutil.rmtree(root, ignore_errors=True)
        shutil.copytree(library, root)
        saved_twice(root)
        return root
    return made_once(tmp_path_factory, "twice", make)


@pytest.fixture
def twice_review(twice, tmp_path):
    """A review server for short 'demo' on a copy of `twice`."""
    yield from serve_review(twice, tmp_path)


@pytest.fixture
def review(library, tmp_path):
    """A review server for short 'demo' on a fresh copy of the synthetic library."""
    yield from serve_review(library, tmp_path)


@pytest.fixture
def slow_review(slow, tmp_path):
    """The same on a copy of `slow`."""
    yield from serve_review(slow, tmp_path)


def serve_review(library, tmp_path):
    root = tmp_path / "lib"
    shutil.copytree(library, root)
    port = free_port()
    proc = subprocess.Popen([sys.executable, str(REPO / "run.py"), "review", "demo", "--no-browser", "--port", str(port)],
                            env={**os.environ, "BF6_ROOT": str(root)},
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    url = f"http://127.0.0.1:{port}/short/demo/"

    def up():
        if proc.poll() is not None:
            raise AssertionError(f"review server exited: {proc.stderr.read().decode(errors='replace')}")
        try:
            return urllib.request.urlopen(url + "api/state", timeout=1).status == 200
        except OSError:
            return False

    wait_until(up, 30, "the review server")
    yield SimpleNamespace(url=url, root=root, short=root / "shorts" / "demo")
    proc.terminate()
    proc.wait(10)
