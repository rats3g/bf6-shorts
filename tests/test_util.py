import os
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from bf6 import util
from bf6.util import Progress, fmt_duration, fmt_time, parse_dt, parse_since
from conftest import delete


def test_parse_since():
    assert parse_since("18h") == timedelta(hours=18)
    assert parse_since(" 3d ") == timedelta(days=3)
    assert parse_since("1.5w") == timedelta(weeks=1.5)
    with pytest.raises(ValueError):
        parse_since("yesterday")
    with pytest.raises(ValueError):          # Python knows no such date
        parse_since("99999999d")


@pytest.mark.parametrize("text", ["2026-12-15T21:46:58", "2026-12-15 21:46:58", "2026/12/15 21:46:58"])
def test_parse_dt(text):
    assert parse_dt(text) == datetime(2026, 12, 15, 21, 46, 58)


def test_parse_dt_date_only():
    assert parse_dt("2026-12-15") == datetime(2026, 12, 15)


def test_fmt_time():
    assert fmt_time(0) == "0:00.0"
    assert fmt_time(75.25) == "1:15.2"
    assert fmt_time(-3) == "0:00.0"


@pytest.mark.parametrize("secs, text", [(0, "1 s"), (30, "30 s"), (90, "2 min"), (125, "2 min"),
                                        (3569, "59 min"), (3570, "1 h"), (3599, "1 h"), (3600, "1 h"), (5400, "1 h 30 min")])
def test_fmt_duration(secs, text):
    assert fmt_duration(secs) == text


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_progress_estimates_from_weights():
    clock = Clock()
    p = Progress(100, clock)
    clock.t = 10                      # 10 s for the first 10% of the work
    assert p.step(10) == "about 2 min left"   # 90 s
    clock.t = 60                      # then 60 s for 50%: 60 s left
    assert p.step(40) == "about 1 min left"


def test_progress_says_nothing_too_early_or_when_done():
    clock = Clock()
    p = Progress(2, clock)
    clock.t = 0.5
    assert p.step() == ""             # under a second: too early to tell
    clock.t = 5
    assert p.step() == ""             # finished


def test_a_single_clip_source_can_be_written_without_a_list(monkeypatch, tmp_path):
    """clip_sources: "D:/Clips" was read letter by letter: no clips, and all known ones missing."""
    from bf6 import util
    monkeypatch.setattr(util, "CONFIG", tmp_path / "config.yaml")
    util.CONFIG.write_text("clip_sources: D:/Clips\nexclude: '*bad*'\nextensions: mp4\n", encoding="utf-8")
    cfg = util.load_config()
    assert (cfg["clip_sources"], cfg["exclude"], cfg["extensions"]) == (["D:/Clips"], ["*bad*"], ["mp4"])


@pytest.mark.parametrize("t, text", [(59.97, "1:00.0"), (59.94, "0:59.9"), (119.99, "2:00.0")])
def test_a_time_just_under_a_minute_rounds_up_to_it(t, text):
    assert fmt_time(t) == text          # it was 0:60.0


def test_a_save_waits_while_something_reads_the_file(monkeypatch, tmp_path):
    """Windows won't replace a file that is open: a page loading kills.csv, a virus scanner or
    OneDrive at that moment made the save fail, and with it the analysis."""
    f = tmp_path / "kills.csv"
    f.write_text("old")
    reader = open(f)
    if os.name != "nt":
        replace = os.replace
        def as_windows(src, dst):
            if not reader.closed:
                raise PermissionError(13, "Access is denied", str(src), None, str(dst))
            replace(src, dst)
        monkeypatch.setattr(os, "replace", as_windows)
    threading.Timer(0.3, reader.close).start()
    util.atomic_write_text(f, "new")
    assert f.read_text() == "new"


def test_waiting_for_a_file_that_is_just_being_replaced():
    """Windows refuses to open a file while the tool replaces it: wait_until tries again, and says
    why if it stays refused."""
    from conftest import wait_until

    tries = []

    def check():
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError(13, "Permission denied")
        return "saved"

    assert wait_until(check, 5) == "saved"

    def refused():
        raise PermissionError(13, "Permission denied")

    with pytest.raises(AssertionError, match="timed out waiting for the file") as e:
        wait_until(refused, 0.2, "the file")
    assert isinstance(e.value.__cause__, PermissionError)


@pytest.mark.parametrize("text, name", [("12345678", "12345678"), ("007", "007"), ("No", "No"), ("1_000", "1_000"),
                                        ("'  x '", "  x "), ("rats3g", "rats3g"), ("", ""), ("~", "")])
def test_a_player_name_that_yaml_reads_as_something_else(monkeypatch, tmp_path, text, name):
    """A name of digits only came as a number, and No as false: finding it in the kill feed crashed."""
    monkeypatch.setattr(util, "CONFIG", tmp_path / "config.yaml")
    util.CONFIG.write_text(f"clip_sources: [clips/]\nplayer_name: {text}\n", encoding="utf-8")
    assert util.load_config()["player_name"] == name


def test_a_name_the_console_cant_show_is_logged_all_the_same(monkeypatch):
    """A Windows console with an old code page; the home page's log gets the whole name."""
    import io
    raw, seen = io.BytesIO(), []
    monkeypatch.setattr(util.sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    monkeypatch.setattr(util, "LOG_SINKS", [seen.append])
    util.log("Finding 'Жук42' in", 3, "clips")
    assert raw.getvalue().split(b"\n")[-2].strip() == b"Finding '???42' in 3 clips"
    assert seen == ["Finding 'Жук42' in 3 clips"]


def test_csv_files_come_back_as_they_were_saved(tmp_path):
    rows = [{"clip": "a", "victim": 'He said "hi", twice'}, {"clip": "Жук", "victim": " +5\n"}]
    util.write_csv(tmp_path / "k.csv", [{**r, "left out": 1} for r in rows], ["clip", "victim"])
    assert util.read_csv(tmp_path / "k.csv") == rows
    (tmp_path / "excel.csv").write_bytes("\ufeffclip,victim\r\na,b\r\n".encode())         # saved by Excel
    assert util.read_csv(tmp_path / "excel.csv") == [{"clip": "a", "victim": "b"}]
    assert util.read_csv(tmp_path / "none.csv") == []


def test_a_program_that_fails_says_what_it_said():
    with pytest.raises(util.CommandFailed) as e:
        util.run([sys.executable, "-c", "import sys; print('no such codec', file=sys.stderr); sys.exit(3)"])
    assert "no such codec" in str(e.value) and "3" in str(e.value)
    assert util.run([sys.executable, "-c", "raise SystemExit(3)"], check=False).returncode == 3


def test_a_missing_tool_is_named(monkeypatch, tmp_path):
    monkeypatch.setattr(util, "_TOOL_CACHE", {})
    monkeypatch.setattr(util, "TOOLS", tmp_path)
    monkeypatch.setattr(util.shutil, "which", lambda name: None)
    with pytest.raises(SystemExit, match="Could not find some-tool"):
        util.find_tool("some-tool")
    (tmp_path / "ffmpeg").mkdir()
    (tmp_path / "ffmpeg" / "ffprobe.exe").write_text("")
    assert util.find_tool("ffprobe") == str(tmp_path / "ffmpeg" / "ffprobe.exe")            # the release's own first


@pytest.mark.parametrize("read, text, got", [(util.read_json, '{"a": 1}', {"a": 1}), (util.read_csv, "a,b\n1,2\n", [{"a": "1", "b": "2"}])])
def test_a_file_windows_refuses_for_a_moment_is_read_all_the_same(tmp_path, monkeypatch, read, text, got):
    """It does just while the file is replaced: the page that asked for it then got an error."""
    f = tmp_path / "data"
    f.write_text(text, encoding="utf-8")
    refusals = [PermissionError(13, "Permission denied")] * 2
    real = open

    def busy(*args, **kw):
        if refusals:
            raise refusals.pop()
        return real(*args, **kw)
    monkeypatch.setattr("builtins.open", busy)
    monkeypatch.setattr("io.open", busy)            # (pathlib's)
    assert read(f) == got


def test_a_json_file_saved_by_notepad_is_read(tmp_path):
    f = tmp_path / "data.json"
    f.write_bytes(b"\xef\xbb\xbf" + b'{"a": 1}')
    assert util.read_json(f) == {"a": 1}


def test_a_file_can_be_read_while_it_is_replaced(tmp_path):
    f, stop, wrong = tmp_path / "data.json", threading.Event(), []
    util.atomic_write_json(f, {"n": 0})

    def write():
        n = 0
        while not stop.is_set():
            n += 1
            util.atomic_write_json(f, {"n": n})
    writer = threading.Thread(target=write)
    writer.start()
    try:
        for _ in range(1500):
            try:
                assert util.read_json(f)["n"] >= 0
            except Exception as e:
                wrong.append(e)
    finally:
        stop.set()
        writer.join()
    assert wrong == []


@pytest.mark.parametrize("value, low", [(0.6, 0.6), ("0.5", 0.5), ("high", 0.7), ([1], 0.7)])
def test_low_confidence_that_is_no_number_is_the_usual_one(value, low):
    assert util.low_confidence({"low_confidence": value}) == low


def test_two_that_save_one_file_at_once_both_do(tmp_path):
    """Such as the two clicks of a double-click on Save: one of them used to find its temporary file gone."""
    f, wrong = tmp_path / "a.yaml", []

    def save(what):
        try:
            for _ in range(40):
                util.atomic_write_text(f, what * 5000)
        except OSError as e:
            wrong.append(e)
    both = [threading.Thread(target=save, args=(c,)) for c in "ab"]
    [x.start() for x in both]
    [x.join() for x in both]
    assert wrong == []
    assert f.read_text(encoding="utf-8") in ("a" * 5000, "b" * 5000)
    assert [x.name for x in tmp_path.iterdir()] == ["a.yaml"]


def test_two_that_make_one_file_dont_write_in_each_others(tmp_path):
    """The one that was left behind (the tool was stopped dead, its ffmpeg goes on) and the one that makes it again."""
    f = tmp_path / "cut.mp4"
    left = util.part_file(f)
    with open(left, "wb") as old:
        old.write(b"half")
        with util.making(f) as tmp:
            assert tmp != left and tmp.suffix == ".mp4" and tmp.name.startswith("cut.part.")
            tmp.write_bytes(b"whole")
        old.write(b" and the rest, written later")
    assert f.read_bytes() == b"whole"
    with pytest.raises(ValueError), util.making(f) as tmp:
        tmp.write_bytes(b"not finished")
        raise ValueError
    assert f.read_bytes() == b"whole" and sorted(p.name for p in tmp_path.iterdir()) == sorted([left.name, "cut.mp4"])


@pytest.mark.parametrize("damage", [b"\0" * 20, b"\xff\xfe\xfd", b'{"half": [1, 2', b""])
def test_a_damaged_file_the_tool_made_counts_as_none(tmp_path, damage):
    f = tmp_path / "home.json"
    assert util.read_made(f, {}) == {}
    f.write_bytes(damage)
    assert util.read_made(f, {}) == {} and util.read_made(f) is None
    with pytest.raises(ValueError):
        util.read_json(f)
    f.write_text('{"a": 1}', encoding="utf-8")
    assert util.read_made(f, {}) == {"a": 1}


def test_a_file_that_is_open_is_only_kept_when_its_name_says_whats_in_it(tmp_path, monkeypatch):
    """A preview made again, which the browser has open (Windows): not to be taken for the new one."""
    f = tmp_path / "x.mp4"
    f.write_bytes(b"old")

    def is_open(src, dst, wait=3.0):
        raise PermissionError(13, "in use")
    monkeypatch.setattr(util, "replace_file", is_open)
    with util.making(f, by_content=True) as tmp:
        tmp.write_bytes(b"old")
    with pytest.raises(PermissionError), util.making(f) as tmp:
        tmp.write_bytes(b"new")
    assert [p.name for p in tmp_path.iterdir()] == ["x.mp4"]
    f.unlink()
    with pytest.raises(PermissionError), util.making(f, by_content=True) as tmp:
        tmp.write_bytes(b"new")


def test_the_tests_wait_to_delete_a_file_that_is_open(tmp_path, monkeypatch):
    """Windows' virus scanner had a file open that a test had just written: its cleanup failed."""
    f, real, tries = tmp_path / "config.yaml", Path.unlink, []
    f.write_text("x", encoding="utf-8")

    def unlink(self, missing_ok=False):
        tries.append(self)
        if len(tries) < 3:
            raise PermissionError(13, "in use")
        real(self, missing_ok)
    monkeypatch.setattr(Path, "unlink", unlink)
    delete(f)
    delete(f)                     # gone already
    assert len(tries) == 4 and not f.exists()
