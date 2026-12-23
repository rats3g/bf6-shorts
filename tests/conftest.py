"""Shared test setup.

BF6_ROOT is pointed at an empty temporary folder before anything imports bf6, so no test can
read or change the real config, kills, shorts or work/ next to run.py. Tests that need data
make their own (see dev/synthetic.py). BF6_RECYCLE=0: a deleted short goes to shorts/.deleted/,
not the owner's Recycle Bin. BF6_VIDEOS: where clip folders to suggest are looked for.
BF6_NOTIFY=0: no notifications of Windows.
"""
from __future__ import annotations

import os
import shutil
import socket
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
sys.path.insert(0, str(REPO))

import pytest  # noqa: E402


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


@pytest.fixture(scope="session")
def library(tmp_path_factory) -> Path:
    """The synthetic library (two test-pattern clips, three moments, short 'demo'), made once:
    with pytest -n, the first worker to need it makes it and the others wait for that one."""
    from dev.synthetic import sandbox
    if "PYTEST_XDIST_WORKER" not in os.environ:      # not running in parallel
        return sandbox(tmp_path_factory.mktemp("synthetic") / "lib")
    from filelock import FileLock
    shared = tmp_path_factory.getbasetemp().parent / "synthetic"       # the workers' common folder
    done = shared / "done"
    with FileLock(f"{shared}.lock"):
        if not done.exists():            # sandbox() starts over if an earlier try failed
            sandbox(shared / "lib")
            done.touch()
    return shared / "lib"


@pytest.fixture
def review(library, tmp_path):
    """A review server for short 'demo' on a fresh copy of the synthetic library."""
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
