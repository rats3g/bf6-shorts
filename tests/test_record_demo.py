"""The demo recorder (dev/record_demo.py): a real page, recorded to a video."""
from __future__ import annotations

import pytest

from bf6.build import probe_duration
from dev.record_demo import SCENES, Demo

pytestmark = pytest.mark.browser


def test_records_the_page_without_the_skipped_wait(page, tmp_path):
    page.set_content("<body style='background:#234'><header><button id=b onclick='this.textContent = 1'>0</button></header>")
    d = Demo(page)
    d.start()
    d.caption("A caption", 0.5)
    d.click("#b", 0.5)
    with d.skip():
        d.wait(2)
        page.evaluate("document.body.style.background = '#432'")
    d.caption("After the wait", 0.8)
    out = d.save(tmp_path / "videos" / "x.mp4")
    assert page.locator("#b").text_content() == "1"
    assert 1.5 < probe_duration(out) < 5 - 1      # about 3 s; over 4.5 with the wait
    assert not d.dir.exists()


def test_every_scene_says_what_it_shows():
    assert all(f.__doc__ for f in SCENES.values())
