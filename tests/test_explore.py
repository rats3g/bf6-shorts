"""The helpers of the explore skill (dev/explore.py)."""
from __future__ import annotations

import json
import subprocess
import urllib.request

import cv2
import numpy as np
import pytest

from dev.explore import copy, picture, prove, watch


@pytest.fixture
def small_repo(tmp_path):
    """A repo whose last commit has a bug, with a fix and tests that aren't committed."""
    repo = tmp_path / "it's a repo"
    (repo / "tests").mkdir(parents=True)

    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *a],
                       cwd=repo, check=True, capture_output=True)
    (repo / "pytest.ini").write_text("[pytest]\npythonpath = .\n", encoding="utf-8")
    (repo / "adder.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    git("init", "-q")
    git("add", "-A")
    git("commit", "-q", "-m", "a bug")
    (repo / "adder.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (repo / "tests" / "test_adder.py").write_text(
        "from adder import add\n\n\ndef test_adds():\n    assert add(2, 3) == 5\n\n\n"
        "def test_of_nothing():\n    assert add(0, 0) == 0\n\n\ndef test_broken():\n    assert ad(2, 3) == 5\n", encoding="utf-8")
    return repo


def test_prove_wants_a_test_that_fails_without_the_fix(small_repo, capsys):
    fixed = (small_repo / "adder.py").read_text(encoding="utf-8")
    assert prove(["tests/test_adder.py::test_adds"], small_repo)
    assert "failed before" in capsys.readouterr().out
    assert not prove(["tests/test_adder.py::test_of_nothing"], small_repo)
    assert "It proves nothing" in capsys.readouterr().out
    assert not prove(["tests/test_adder.py::test_broken"], small_repo)
    assert "The test itself is broken" in capsys.readouterr().out
    assert (small_repo / "adder.py").read_text(encoding="utf-8") == fixed       # the working folder is as it was


@pytest.mark.browser
def test_a_copy_serves_the_tool_and_leaves_the_library_alone(library, tmp_path, page):
    kills = (library / "kills.csv").read_bytes()
    with copy("x", setup=lambda root: (root / "kills.csv").write_text("clip,timestamp\n", encoding="utf-8"), library=library, home=tmp_path) as c:
        assert json.load(urllib.request.urlopen(c.url + "short/demo/api/state"))["candidates"]
        seen = watch(page)
        page.goto(c.url + "stats/")
        page.wait_for_load_state("networkidle")
        assert not seen
        page.evaluate("fetch('/no/such/page')")
        page.wait_for_timeout(300)
        page.evaluate("setTimeout(() => nothing.here, 0)")
        page.wait_for_timeout(300)
        assert any(s.startswith("404 GET") for s in seen) and any(s.startswith("script error") for s in seen)
    assert c.proc.poll() is not None and c.short.is_dir()
    assert (library / "kills.csv").read_bytes() == kills


@pytest.mark.browser
def test_a_picture_of_now_and_proposed(browser, tmp_path):
    for name, color in (("now", (0, 0, 200)), ("new", (0, 200, 0))):
        cv2.imwrite(str(tmp_path / f"{name}.png"), np.full((300, 800, 3), color, np.uint8))
    out = picture(browser, [("Now", tmp_path / "now.png"), ("Proposed", tmp_path / "new.png")], tmp_path / "ideas" / "x.jpg", 900)
    img = cv2.imdecode(np.fromfile(out, np.uint8), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    assert w == 1500 and h > 900
    assert img[h // 4, w // 2, 2] > 150 and img[h * 3 // 4, w // 2, 1] > 150         # red above green
