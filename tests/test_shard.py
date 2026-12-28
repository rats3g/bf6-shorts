"""The parts that GitHub's computers each run (--shard in conftest.py): together every test, each once."""
from __future__ import annotations

import subprocess
import sys

from conftest import REPO


def collect(*args) -> tuple[int, list[str]]:
    out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "tests/test_util.py", *args],
                         cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return out.returncode, [line for line in out.stdout.splitlines() if "::" in line]


def test_the_parts_are_all_the_tests():
    parts = [collect("--shard", f"{i}/3")[1] for i in (1, 2, 3)]
    assert all(parts) and sorted(sum(parts, [])) == sorted(collect()[1])


def test_a_part_that_isnt_there():
    """Not a green run of no tests."""
    assert collect("--shard", "4/3")[0] == 4        # pytest's code for wrong options
