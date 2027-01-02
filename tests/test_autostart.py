"""Start with Windows (bf6/autostart.py): the shortcut in the Startup folder (here an empty one, BF6_STARTUP), the home
page's tick, and that a window nobody looks at never waits for an answer (run.py)."""
from __future__ import annotations

import ctypes
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import run
from bf6 import autostart as A
from bf6 import home as H
from bf6 import update as U
from bf6.serving import Refused
from bf6.util import APP
from test_home import call, data, jobs, server  # noqa: F401 - fixtures

windows = pytest.mark.skipif(sys.platform != "win32", reason="shortcuts are Windows' own")
OFF = {"on": False, "other": "", "blocked": False}
ON = {**OFF, "on": True}


@pytest.fixture
def startup(tmp_path, monkeypatch) -> Path:
    folder = tmp_path / "Stärt up"              # not there yet
    monkeypatch.setenv("BF6_STARTUP", str(folder))
    return folder


# ---------------------------------------------------------------- the shortcut
@windows
def test_on_makes_a_minimized_shortcut_and_off_takes_it_away(startup):
    assert A.status() == OFF
    assert A.switch(True) == A.status() == ON
    f = startup / "bf6-shorts.lnk"
    got = A.read(f)
    assert Path(got["exe"]).samefile(sys.executable) and Path(got["folder"]).samefile(APP)
    assert str(APP / "run.py") in got["args"] and got["args"].endswith("home --no-browser") and got["show"] == 7
    assert A.switch(True) == ON and A.switch(False) == A.status() == OFF
    assert list(startup.iterdir()) == [] and A.switch(False) == OFF


@windows
def test_the_release_starts_its_exe_without_a_script(startup, monkeypatch):
    monkeypatch.setattr(A, "FROZEN", True)
    A.switch(True)
    assert A.read(A.link())["args"] == "home --no-browser"


@windows
def test_deleted_by_hand_is_off(startup):
    A.switch(True)
    A.link().unlink()
    assert A.status() == OFF


@windows
@pytest.mark.parametrize("gone", [False, True])
def test_another_copys_shortcut_is_named_and_only_replaced_when_asked(startup, tmp_path, gone):
    other = tmp_path / "old copy"
    other.mkdir()
    startup.mkdir()
    A.write(A.link(), sys.executable, A.ARGS, other)
    if gone:                    # the tool's folder was moved: its shortcut stays behind
        other.rmdir()
    st = A.status()
    assert not st["on"] and Path(st["other"]).name == "old copy"
    A.switch(False)                                              # not this copy's to delete
    assert A.link().exists()
    assert A.switch(True) == ON and Path(A.read(A.link())["folder"]).samefile(APP)


@windows
def test_a_file_that_is_no_shortcut_is_replaced(startup):
    startup.mkdir()
    A.link().write_text("no shortcut")
    assert A.status() == OFF and A.switch(True) == ON


@windows
def test_switched_off_in_windows_settings_is_said(startup, monkeypatch):
    monkeypatch.setattr(A, "switched_off", lambda: True)
    assert A.status() == OFF                     # nothing to say without a shortcut
    assert A.switch(True) == {**ON, "blocked": True}


def test_what_windows_keeps_of_a_switched_off_program():
    assert [A._off(bytes([n]) + bytes(11)) for n in (2, 6, 3, 7)] == [False, False, True, True]
    assert not A._off(b"") and not A._off(None)


@windows
def test_a_startup_folder_that_cant_be_written_is_said(startup):
    startup.write_text("a file in its place")
    with pytest.raises(Refused, match="Could not change the Startup folder"):
        A.switch(True)


def test_a_test_copy_cant_start_with_windows(monkeypatch):
    monkeypatch.delenv("BF6_STARTUP")            # (BF6_ROOT is set: conftest)
    assert A.status() is None
    monkeypatch.setattr(A, "write", lambda *a: pytest.fail("made a shortcut"))
    with pytest.raises(Refused):
        A.switch(True)


# ---------------------------------------------------------------- the page's server
@windows
def test_the_tick_through_the_server(server, startup):  # noqa: F811
    assert call(server + "api/home")[1]["autostart"] == OFF
    assert call(server + "api/autostart", {"on": True}) == (200, ON)
    assert call(server + "api/home")[1]["autostart"] == ON and A.link().exists()
    assert call(server + "api/autostart", {"on": "yes"})[0] == 409 and A.link().exists()
    assert call(server + "api/autostart", {"on": False}) == (200, OFF)
    assert call(server + "api/autostart")[0] == 404                 # not with GET


# ---------------------------------------------------------------- the window it starts in
@pytest.mark.parametrize("args, asks", [(["home", "--no-browser"], False), ([], False), (["name", "--list"], True)])
def test_only_a_command_asks_to_update_in_its_window(monkeypatch, args, asks):
    asked, ran = [], []
    monkeypatch.setattr(run, "FROZEN", True)
    monkeypatch.setattr(U, "startup", lambda argv, ask: asked.append(ask))
    for name in ("home", "name"):
        monkeypatch.setitem(run.COMMANDS, name, ran.append)
    monkeypatch.setattr(run, "cmd_home", ran.append)
    monkeypatch.setattr(run.sys, "argv", ["bf6-shorts.exe", *args])
    run.main(ask=True)
    assert asked == [asks] and ran == [args[1:]]


@pytest.mark.parametrize("args, ends, code, waits", [
    ([], None, 0, False), (["home", "--no-browser"], None, 0, False),        # e.g. it was open already
    ([], SystemExit("No free port"), 1, True), ([], ValueError("x"), 1, True),
    (["name", "--list"], None, 0, True)])
def test_the_window_stays_only_when_there_is_something_to_read(monkeypatch, args, ends, code, waits):
    waited = []

    def main(ask):
        if ends:
            raise ends
    monkeypatch.setattr(run, "main", main)
    monkeypatch.setattr(run.sys, "argv", ["bf6-shorts.exe", *args])
    monkeypatch.setattr("builtins.input", waited.append)
    assert run.double_clicked() == code and bool(waited) == waits


@pytest.mark.parametrize("args, own", [([], True), (["name", "--list"], True), (["hear", "job.json"], False), (["unvoice", "job.json"], False)])
def test_a_program_without_a_window_never_waits_to_be_read(monkeypatch, args, own):
    """The release starts itself to listen: alone in a console that nobody sees, where "Press Enter to close" waited forever."""
    monkeypatch.setattr(run, "FROZEN", True)
    monkeypatch.setattr(run.sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=SimpleNamespace(GetConsoleProcessList=lambda ids, n: 1)), raising=False)
    monkeypatch.setattr(run.sys, "argv", ["bf6-shorts.exe", *args])
    assert run.own_console() is own


def test_a_second_start_ends_without_an_error(server, monkeypatch):  # noqa: F811
    monkeypatch.setattr(H.webbrowser, "open", lambda url: None)
    monkeypatch.setattr(run.sys, "argv", ["bf6-shorts.exe", "home", "--port", server.rstrip("/").rsplit(":", 1)[1]])
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("waits for Enter"))
    assert run.double_clicked() == 0
