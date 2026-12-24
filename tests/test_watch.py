"""New recordings analyzed by themselves, and never while the game runs (bf6/watch.py): when an analysis
starts, pauses and goes on, and that a pause changes nothing in what it finds."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from bf6 import detect as D
from bf6 import home as H
from bf6 import kills as K
from bf6 import notify as N
from bf6 import util
from bf6 import watch as W
from bf6.moments import tally
from bf6.util import ROOT, Pause, Progress, atomic_write_json, load_config, read_json, working, write_csv
from conftest import wait_until
from dev.synthetic import make_clip
from test_home import call, data, jobs, moment, server  # noqa: F401 - fixtures


class Refused(Exception):
    pass


@pytest.fixture
def watch(data, monkeypatch):  # noqa: F811
    """A Watch of the folder clips/, with .started (how often it started an analysis), .running (that analysis)
    and .playing (does the game run)."""
    (ROOT / "clips").mkdir()
    w = W.Watch(start=lambda: w.begin(), job=lambda: w.running, ready=lambda: w.can, refused=Refused)
    w.auto, w.can, w.running, w.started, w.playing = True, True, None, 0, False

    def begin():
        w.note(load_config())
        w.started += 1
    w.begin = begin
    monkeypatch.setattr(W, "programs", lambda: {"explorer.exe", *(["bf6.exe"] if w.playing else [])})
    yield w
    shutil.rmtree(ROOT / "clips")


def record(name: str, ago: float = 3600, content: bytes = b"video"):
    f = ROOT / "clips" / name
    f.write_bytes(content)
    os.utime(f, (time.time() - ago,) * 2)
    return f


def analysis() -> SimpleNamespace:
    return SimpleNamespace(pause=Pause(), anyway=False)


# ---------------------------------------------------------------- when it starts
def test_new_recordings_are_analyzed_once(watch, capsys):
    watch.tick(0)
    assert (watch.on, watch.started) == (True, 0)                   # an empty folder
    record("a.mp4")
    watch.tick(30)
    assert watch.started == 0                                      # it looks once a minute
    watch.tick(60)
    assert watch.started == 1
    watch.tick(120)
    assert watch.started == 1                                      # also when it can't be read, or is a copy
    record("a.mp4", content=b"a longer video")
    watch.tick(180)
    assert watch.started == 2
    (ROOT / "clips" / "a.mp4").unlink()
    watch.tick(240)
    assert watch.started == 2
    assert "warning" not in capsys.readouterr().out                # the empty folder: said by an analysis, not each minute


def test_a_recording_being_written_is_left_until_its_done(watch):
    record("a.mp4", ago=5)
    watch.tick(0)
    assert watch.started == 0
    record("b.mp4")
    watch.tick(60)                                                 # a.mp4 isn't in this one
    assert watch.started == 1
    record("a.mp4", ago=70)
    watch.tick(120)
    assert watch.started == 2


@pytest.mark.parametrize("auto, config", [(False, ""), (True, "auto_analyze: false\n")])
def test_only_when_asked_for(watch, auto, config):
    watch.auto = auto
    with open(ROOT / "config.yaml", "a", encoding="utf-8") as f:
        f.write(config)
    record("a.mp4")
    watch.tick(0)
    assert (watch.on, watch.started) == (False, 0)


def test_not_while_it_cant(watch):
    record("a.mp4")
    watch.can = False                                              # updating, or no player_name yet
    watch.tick(0)
    assert watch.started == 0
    watch.can = True

    def refuse():
        raise Refused("Updating; wait until it's done")
    watch.begin, begin = refuse, watch.begin
    watch.tick(0)
    watch.begin = begin
    watch.tick(60)
    assert watch.started == 1


# ---------------------------------------------------------------- the game
def test_nothing_starts_while_the_game_runs(watch, monkeypatch):
    watch.playing = True
    record("a.mp4")
    monkeypatch.setattr(watch, "recordings", lambda cfg: pytest.fail("read the folders during the game"))
    watch.tick(0)
    watch.tick(100)
    assert (watch.game, watch.started) == ("Battlefield 6", 0)
    monkeypatch.undo()
    monkeypatch.setattr(W, "programs", set)
    watch.tick(200)
    watch.tick(255)
    assert (watch.game, watch.started) == ("", 0)                  # just closed: it may have crashed
    watch.tick(260)
    assert watch.started == 1


def test_the_analysis_at_the_start_waits_for_the_game(watch):
    """Also with auto_analyze: false, and with nothing new in the folders."""
    watch.auto, watch.owed, watch.playing = False, True, True
    watch.tick(0)
    watch.playing = False
    watch.tick(5)
    assert watch.started == 0
    watch.tick(65)
    watch.tick(200)
    assert watch.started == 1


def test_a_running_analysis_pauses_for_the_game(watch):
    job = watch.running = analysis()
    watch.auto = False                                             # one you started yourself too
    watch.tick(0)
    assert not job.pause.held
    watch.playing = True
    watch.tick(5)
    assert job.pause.held
    watch.playing = False
    watch.tick(10)
    assert job.pause.held
    watch.playing = True                                           # started again after a crash
    watch.tick(15)
    watch.tick(100)
    assert job.pause.held
    watch.playing = False
    watch.tick(105)
    watch.tick(165)
    assert not job.pause.held


def test_an_analysis_asked_for_during_the_game_goes_on(watch):
    job = watch.running = analysis()
    watch.playing, job.anyway = True, True
    watch.tick(0)
    assert not job.pause.held
    watch.playing = False
    watch.tick(5)
    watch.playing = True                                           # the next time it does wait
    watch.tick(10)
    assert job.pause.held
    job.anyway = True                                              # Continue now, at the moment it was paused
    watch.tick(15)
    assert not job.pause.held


@pytest.mark.parametrize("value, names", [
    ("bf6.exe", ["bf6.exe"]), (["BF6.exe", " bf2042 "], ["bf6.exe", "bf2042"]), ([], []), ("", []), (False, []), (None, [])])
def test_game_process(value, names, monkeypatch):
    assert W.games({"game_process": value}) == names
    monkeypatch.setattr(W, "programs", lambda: {"bf2042.exe"})
    assert W.running_game({"game_process": value}) == ("bf2042" if "bf2042" in names else "")


@pytest.mark.skipif(sys.platform not in ("win32", "linux"), reason="lists programs on Windows and Linux")
def test_a_program_that_runs_is_seen(tmp_path):
    """The system's own list, with a program that has the game's name."""
    cfg = {"game_process": "bf6-test-game.exe"}
    game = tmp_path / "BF6-Test-Game.exe"
    if sys.platform == "win32":
        shutil.copy(os.path.expandvars(r"%SystemRoot%\System32\PING.EXE"), game)
        cmd = [str(game), "-n", "60", "127.0.0.1"]
    else:
        shutil.copy(shutil.which("sleep"), game)
        cmd = [str(game), "60"]
    assert W.running_game(cfg) == ""
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL)
    try:
        wait_until(lambda: W.running_game(cfg) == "bf6-test-game.exe", what="the game in the list")
    finally:
        p.kill()
        p.wait()
    wait_until(lambda: W.running_game(cfg) == "", what="the game gone from the list")


def test_trouble_is_said_once_and_doesnt_end_it(watch, monkeypatch, capsys):
    ticks = []

    def tick(now):
        ticks.append(now)
        if len(ticks) < 3:
            raise OSError("the drive is away")
    monkeypatch.setattr(watch, "tick", tick)
    monkeypatch.setattr(W, "GAME_EVERY", 0)
    watch.keep(lambda: len(ticks) == 4)
    assert capsys.readouterr().out.count("the drive is away") == 1


# ---------------------------------------------------------------- a pause
def in_thread(fn, pause: Pause):
    def run():
        working.pause = pause
        fn()
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    path = tmp_path_factory.mktemp("clip") / "a.mp4"
    make_clip(path, 12, [None])
    return path


@pytest.mark.media
def test_a_pause_changes_nothing_in_what_is_read(clip, monkeypatch):
    """No ffmpeg runs during one, and each sample comes once, the same as without."""
    read = lambda: [(t, crop.copy()) for t, crop in D.iter_feed(str(clip), 1280, 720, 3, "none")]  # noqa: E731
    want, got, pause, started = read(), [], Pause(), []
    popen = subprocess.Popen

    def start(*a, **kw):
        started.append(popen(*a, **kw))
        return started[-1]
    monkeypatch.setattr(D.subprocess, "Popen", start)

    def work():
        for t, crop in D.iter_feed(str(clip), 1280, 720, 3, "none"):
            got.append((t, crop.copy()))
            if len(got) in (1, 20):
                pause.hold()
    t = in_thread(work, pause)
    for n in (1, 20):
        wait_until(lambda: len(got) == n and started[-1].returncode is not None, what="the pause")
        time.sleep(0.3)
        assert len(got) == n and len(started) == (1 if n == 1 else 2)
        pause.go()
    t.join(30)
    assert not t.is_alive() and len(want) == 36 and len(started) == 3
    assert [a for a, _ in got] == [a for a, _ in want]
    assert all(np.array_equal(a, b) for (_, a), (_, b) in zip(got, want))


@pytest.mark.media
def test_a_clip_that_cant_be_read_on_after_a_pause_fails(clip, tmp_path):
    """Not taken for done with the kills up to the pause: it's tried again at the next analysis."""
    clip = shutil.copy(clip, tmp_path / "a.mp4")
    samples = D.iter_feed(str(clip), 1280, 720, 3, "none")
    working.pause = Pause()
    try:
        for _ in range(5):
            next(samples)
        working.pause.hold()
        threading.Timer(0.5, lambda p=working.pause: (clip.write_bytes(b""), p.go())).start()
        with pytest.raises(RuntimeError, match="could not decode"):
            next(samples)
    finally:
        del working.pause


def test_time_left_doesnt_count_a_pause(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(util.time, "monotonic", lambda: now[0])
    working.pause = pause = Pause()
    try:
        p = Progress(2)
        now[0] += 10
        pause.hold()
        now[0] += 5000
        pause.go()
        now[0] += 10
        assert p.step() == "about 20 s left" and pause.seconds() == 5000
    finally:
        del working.pause


def test_the_threads_of_a_pool_pause_and_give_way_too(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.setattr(util.subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x4000, raising=False)
    pause, got = Pause(), []

    def work():
        util.give_way()
        with ThreadPoolExecutor(1, initializer=util.as_here()) as ex:
            got.extend(ex.submit(lambda: (working.pause, util.program_flags(window=True))).result())
    in_thread(work, pause).join(10)
    assert got == [pause, 0x4000] and util.program_flags(window=True) == 0         # not this thread's


@pytest.mark.skipif(sys.platform != "linux", reason="Linux only: Windows gets a flag per program")
def test_what_an_analysis_starts_has_a_low_priority():
    got = []

    def work():
        util.give_way()
        got.append(util.run([sys.executable, "-c", "import os; print(os.nice(0))"]).stdout)
    in_thread(work, Pause()).join(20)
    assert int(got[0]) >= 5


# ---------------------------------------------------------------- the home page's server
@pytest.fixture
def home_watch(monkeypatch):
    monkeypatch.setattr(H.WATCH, "game", "")
    monkeypatch.setattr(H.WATCH, "on", True)
    return H.WATCH


def test_pause_and_continue_from_the_page(server, home_watch, monkeypatch):  # noqa: F811
    step, waiting = threading.Event(), threading.Event()

    def run_all(cfg, **kw):
        step.wait(10)
        waiting.set()
        util.wait_while_paused()
        return []
    monkeypatch.setattr(H.P, "run_all", run_all)
    call(server + "api/analyse", {})
    job = H.JOBS.current["analyse"]
    monkeypatch.setattr(W, "programs", lambda: {"bf6.exe"})
    home_watch.tick(0)
    step.set()
    assert waiting.wait(10)
    st = call(server + "api/home")[1]
    assert st["watch"] == {"on": False, "game": "Battlefield 6"} and st["jobs"]["analyse"]["paused"]
    code, st = call(server + "api/analyse-anyway", {})
    assert code == 200 and not (st["jobs"]["analyse"] or {})["paused"]
    wait_until(lambda: job.state == "done", what="the analysis")
    call(server + "api/analyse", {})                               # started while the game runs: not paused at all
    assert H.JOBS.current["analyse"].anyway


def test_what_was_found_in_new_recordings(data, jobs, home_watch, monkeypatch):  # noqa: F811
    told = []
    monkeypatch.setattr(N, "notify", lambda title, text: told.append((title, text)))

    def run_all(cfg, **kw):
        clips = read_json(ROOT / "clips.json")
        clips["c2"]["stages"] = {"detect": {"done": "2026-12-15T22:00:00", "kills": 5}}
        atomic_write_json(ROOT / "clips.json", clips)
        return []
    monkeypatch.setattr(H.P, "run_all", run_all)
    write_csv(ROOT / "kills.csv", [{"clip": "c2", "timestamp": "10.00", "manual": "false"}], K.FIELDS)

    def analyse(mode="new"):
        job = H.start_analysis(mode)
        wait_until(lambda: job.state != "running", what="the analysis")
        assert job.state == "done", job.error
        return json.loads((ROOT / "work" / "home.json").read_text(encoding="utf-8"))["found"]
    found = analyse()
    assert (found["title"], found["text"]) == ("5 kills in 1 new clip", "1 penta")
    assert told == [("5 kills in 1 new clip", "1 penta. 1 kill needs a weapon name")]
    assert analyse() == found and analyse("redetect") == found and len(told) == 1      # nothing new: what it last found stays


def test_no_notification_for_nothing_or_when_turned_off(monkeypatch):
    monkeypatch.setattr(N, "notify", lambda *a: pytest.fail("notified"))
    H.tell({}, {"kills": 0, "title": "", "text": "", "naming": ""})
    H.tell({"notify": False}, {"kills": 3, "title": "", "text": "", "naming": ""})


def test_tally():
    ms = [moment(str(i), "c", "2026-12-01T20:00:00", n) for i, n in enumerate((1, 3, 5, 3))]
    ms += [{"kills": "8"}, {"kills": "8"}, {"kills": "9"}]
    assert tally(ms) == "1 9-kill moment, 2 8-kill moments, 1 penta, 2 triples" and tally(ms[:1]) == ""


@pytest.mark.parametrize("playing", [False, True])
def test_the_start_waits_for_the_game(data, jobs, monkeypatch, playing):  # noqa: F811
    """The whole tool, with short waits: at the start, and then a new recording."""
    (ROOT / "clips").mkdir()
    runs, programs = [], {"bf6.exe"} if playing else set()
    monkeypatch.setattr(H.P, "run_all", lambda cfg, **kw: runs.append(sorted(p.name for p in (ROOT / "clips").iterdir())) or [])
    monkeypatch.setattr(W, "programs", lambda: programs)
    for name, seconds in (("GAME_EVERY", 0.05), ("LOOK_EVERY", 0.1), ("AFTER_GAME", 0.3)):
        monkeypatch.setattr(W, name, seconds)
    monkeypatch.setattr(H, "WATCH", W.Watch(H.WATCH.start, H.WATCH.job, H.WATCH.ready, H.Refused))
    t = threading.Thread(target=H.serve, args=(0,), kwargs={"open_browser": False}, daemon=True)
    t.start()
    try:
        if playing:
            wait_until(lambda: H.WATCH.on, what="the first look")
            time.sleep(0.5)
            assert runs == [] and H.status()["watch"]["game"] == "Battlefield 6"
            programs.clear()
        wait_until(lambda: runs == [[]], what="the analysis at the start")
        record("new.mp4")
        wait_until(lambda: runs == [[], ["new.mp4"]], what="the analysis of the new recording")
        time.sleep(0.5)
        assert len(runs) == 2
    finally:
        jobs.blocked = "over"
        H.SERVER.shutdown()
        t.join(10)
        shutil.rmtree(ROOT / "clips")
        time.sleep(0.2)


# ---------------------------------------------------------------- the notification
@pytest.mark.skipif(sys.platform != "win32", reason="Windows' notifications")
def test_a_notification_is_shown():
    import ctypes
    find = ctypes.WinDLL("user32").FindWindowW
    find.argtypes, find.restype = [ctypes.c_wchar_p, ctypes.c_wchar_p], ctypes.c_void_p
    taskbar = bool(find("Shell_TrayWnd", None))
    assert N.show("bf6-shorts test", "1 quad, 3 triples", 1) == taskbar


def test_no_notifications_in_the_tests(monkeypatch):
    monkeypatch.setattr(N.threading, "Thread", lambda *a, **kw: pytest.fail("shown"))
    N.notify("a", "b")
