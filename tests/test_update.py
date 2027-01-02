"""The updater's logic, on fake releases in temporary folders. (packaging/test-update.ps1
tests the real thing: a built bf6-shorts.exe replacing itself while it runs.)"""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from bf6 import update as U

PROGRAM = ["bf6-shorts.exe", "_internal", "tools"]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def make_release(app: Path, version: str, files: dict[str, str], program=PROGRAM, exe="exe") -> dict:
    """A release folder like the zip's bf6-shorts/: program items plus project files."""
    app.mkdir(parents=True)
    for name in program:
        if "." in name:
            (app / name).write_text(f"{exe} {version}")
        else:
            (app / name).mkdir()
            (app / name / "lib.dll").write_text(f"{name} {version}")
    for rel, text in files.items():
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_bytes(text.encode())
    manifest = {"version": version, "program": list(program), "files": {k: sha(v) for k, v in files.items()}}
    (app / "_internal" / "bf6-release.json").write_text(json.dumps(manifest))
    return manifest


OLD_FILES = {"recipes/all.yaml": "all v1", "recipes/marauders.yaml": "marauders v1", "icons/AK4D.png": "ak",
             "icons/AK4D~2.png": "ak2", "icons/B36A4.png": "b36", "README.md": "readme v1"}
NEW_FILES = {"recipes/all.yaml": "all v2", "recipes/marauders.yaml": "marauders v2", "recipes/new.yaml": "new",
             "icons/AK4D.png": "ak", "icons/B36A4.png": "b36", "README.md": "readme v2"}


@pytest.fixture
def install(tmp_path, monkeypatch):
    """An installed v0.1.0 with the user's own data and edits; the updater pointed at it."""
    root = tmp_path / "install"
    old = make_release(root, "v0.1.0", OLD_FILES)
    (root / "config.yaml").write_text("player_name: tester\n")
    (root / "kills.csv").write_text("clip,timestamp\n")
    (root / "shorts" / "mine").mkdir(parents=True)
    (root / "icons" / "MyGun.png").write_text("mine")                       # named by the user
    (root / "icons" / "B36A4.png").rename(root / "icons" / "Renamed.png")    # renamed by the user
    (root / "recipes" / "marauders.yaml").write_text("my marauders")         # edited by the user
    monkeypatch.setattr(U, "ROOT", root)
    monkeypatch.setattr(U, "STAGE", root / "work" / "update")
    monkeypatch.setattr(U, "CHECK_FILE", root / "work" / "update-check.json")
    monkeypatch.setattr(U, "CONFIG", root / "config.yaml")
    monkeypatch.setattr(U, "release_info", lambda: old)
    monkeypatch.setattr(U, "_other_instances", lambda: 0)
    return root


def text(p: Path) -> str:
    return p.read_text() if p.exists() else None


# ---------------------------------------------------------------- versions
@pytest.mark.parametrize("a, b, newer", [("v0.3.0", "v0.2.9", True), ("v0.10.0", "v0.9.0", True),
                                         ("v0.3.0", "v0.3.0", False), ("v1.0.0", "dev", False),
                                         ("v1.0.0-rc1", "v0.1.0", False)])
def test_newer(a, b, newer):
    assert U.newer(a, b) is newer


@pytest.mark.parametrize("program", [["bf6-shorts.exe", "work"], ["kills.csv"], ["../evil"], ["a/b"], [".git"]])
def test_program_lists_naming_data_are_refused(program):
    with pytest.raises(U.UpdateError):
        U._program({"program": program})


def test_program_list_defaults_for_old_manifests():
    assert U._program({}) == PROGRAM


# ---------------------------------------------------------------- merge
def test_merge_updates_only_what_the_user_left_alone(install, tmp_path):
    new = tmp_path / "new" / "bf6-shorts"
    make_release(new, "v0.2.0", NEW_FILES)
    U._merge(new)
    assert text(install / "recipes/all.yaml") == "all v2"                  # untouched: updated
    assert text(install / "recipes/marauders.yaml") == "my marauders"      # edited: kept
    assert text(install / "recipes/new.yaml") == "new"                     # new: added
    assert text(install / "icons/AK4D~2.png") is None                      # dropped upstream: removed
    assert text(install / "icons/MyGun.png") == "mine"                     # the user's own: kept
    assert text(install / "icons/B36A4.png") is None                       # renamed by the user: stays renamed
    assert text(install / "icons/Renamed.png") == "b36"
    assert text(install / "README.md") == "readme v2"                      # docs: replaced
    assert text(install / "config.yaml") == "player_name: tester\n"


def test_merge_keeps_an_edited_file_the_new_release_dropped(install, tmp_path):
    (install / "icons/AK4D~2.png").write_text("edited")
    new = tmp_path / "new" / "bf6-shorts"
    make_release(new, "v0.2.0", NEW_FILES)
    U._merge(new)
    assert text(install / "icons/AK4D~2.png") == "edited"


def test_update_from_icons_named_with_a_tilde_loses_none(tmp_path, monkeypatch):
    """Releases up to v0.8.0 shipped icons/<weapon>~N.png; later ones <weapon> (N).png. The
    installed (old) updater drops the shipped ~N files the user left alone and adds the new
    names; the new version then renames what is left (the user's own icons, an edited one)."""
    from bf6 import weapons as W
    shipped = {"icons/USG-90.png": "u1", "icons/USG-90~2.png": "u2", "icons/USG-90~50.png": "u10",
               "icons/AK4D~2.png": "ak2", "README.md": "readme"}
    renamed = {"icons/USG-90.png": "u1", "icons/USG-90 (2).png": "u2", "icons/USG-90 (10).png": "u10",
               "icons/AK4D (2).png": "ak2", "README.md": "readme"}
    root = tmp_path / "install"
    old = make_release(root, "v0.8.0", shipped)
    (root / "icons" / "USG-90~54.png").write_text("my usg")         # saved by the user
    (root / "icons" / "AK4D~3.png").write_text("my ak")
    (root / "icons" / "AK4D~2.png").write_text("ak2 edited")        # a shipped one the user changed
    monkeypatch.setattr(U, "ROOT", root)
    monkeypatch.setattr(U, "release_info", lambda: old)
    new = tmp_path / "new" / "bf6-shorts"
    make_release(new, "v0.9.0", renamed)
    U._merge(new)
    monkeypatch.setattr(W, "ICONS", root / "icons")
    W.migrate_icon_names()
    got = {p.name: p.read_text() for p in (root / "icons").iterdir()}
    assert got == {"USG-90.png": "u1", "USG-90 (2).png": "u2", "USG-90 (10).png": "u10", "USG-90 (54).png": "my usg",
                   "AK4D (2).png": "ak2", "AK4D (3).png": "ak2 edited", "AK4D (4).png": "my ak"}


# ---------------------------------------------------------------- swap
def test_swap_installs_new_program_items_and_retires_dropped_ones(install, tmp_path):
    (install / "legacy").mkdir()
    new = tmp_path / "new" / "bf6-shorts"
    make_release(new, "v0.2.0", NEW_FILES, program=PROGRAM + ["extras"])
    U._swap(new, PROGRAM + ["legacy"], PROGRAM + ["extras"])
    assert text(install / "bf6-shorts.exe") == "exe v0.2.0"
    assert text(install / "_internal" / "lib.dll") == "_internal v0.2.0"
    assert (install / "extras").is_dir() and not (install / "legacy").exists()
    aside = sorted(p.name.split(".old-")[0] for p in install.iterdir() if U.OLD.fullmatch(p.name))
    assert aside == ["_internal", "bf6-shorts.exe", "legacy", "tools"]
    assert text(install / "kills.csv") == "clip,timestamp\n"


def test_swap_failure_puts_everything_back(install, tmp_path, monkeypatch):
    new = tmp_path / "new" / "bf6-shorts"
    make_release(new, "v0.2.0", NEW_FILES)
    real, calls = U.os.replace, []

    def flaky(a, b):
        calls.append(a)
        if Path(a).name == "tools" and Path(a).parent == install:
            raise PermissionError("in use")
        return real(a, b)

    monkeypatch.setattr(U.os, "replace", flaky)
    with pytest.raises(U.UpdateError, match="could not replace"):
        U._swap(new, PROGRAM, PROGRAM)
    assert text(install / "bf6-shorts.exe") == "exe v0.1.0"
    assert text(install / "_internal" / "lib.dll") == "_internal v0.1.0"
    assert (new / "bf6-shorts.exe").exists()          # the new program is back in the staging folder
    assert not [p for p in install.iterdir() if U.OLD.fullmatch(p.name)]


def test_cleanup_removes_only_what_updates_left(install, monkeypatch):
    monkeypatch.setattr(U, "FROZEN", True)
    (install / "_internal.old-20261217130311").mkdir()
    (install / "bf6-shorts.exe.old-20261217130311").write_text("old")
    (install / "tools.old").mkdir()                   # not an updater name: left alone
    U.STAGE.mkdir(parents=True)
    U.cleanup()
    assert sorted(p.name for p in install.iterdir() if ".old" in p.name) == ["tools.old"]
    assert not U.STAGE.exists()


# ---------------------------------------------------------------- download and install
@pytest.fixture
def server(tmp_path):
    """Serves tmp_path/srv over HTTP; yields (folder, base url)."""
    srv = tmp_path / "srv"
    srv.mkdir()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(srv)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield srv, f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def publish(tmp_path, srv: Path, base: str, version: str, files=NEW_FILES, program=PROGRAM, bad_digest=False) -> dict:
    """Zips a release, writes a GitHub-like latest.json for it, returns the updater's info."""
    stage = tmp_path / f"rel-{version}"
    make_release(stage / "bf6-shorts", version, files, program)
    z = Path(shutil.make_archive(str(srv / f"bf6-shorts-{version}-win64"), "zip", stage, "bf6-shorts"))
    digest = hashlib.sha256(z.read_bytes()).hexdigest()
    (srv / "latest.json").write_text(json.dumps({
        "tag_name": version, "html_url": f"{base}/{version}",
        "assets": [{"name": z.name, "size": z.stat().st_size, "browser_download_url": f"{base}/{z.name}",
                    "digest": "sha256:" + ("0" * 64 if bad_digest else digest)}]}))
    return {"tag": version, "url": f"{base}/{z.name}", "size": z.stat().st_size,
            "sha256": "0" * 64 if bad_digest else digest, "page": ""}


def test_install_end_to_end(install, tmp_path, server):
    srv, base = server
    U.install(publish(tmp_path, srv, base, "v0.2.0"))
    assert text(install / "bf6-shorts.exe") == "exe v0.2.0"
    assert text(install / "recipes/all.yaml") == "all v2"
    assert text(install / "recipes/marauders.yaml") == "my marauders"
    assert text(install / "config.yaml") == "player_name: tester\n"


def test_install_refuses_a_damaged_download(install, tmp_path, server):
    srv, base = server
    with pytest.raises(U.UpdateError, match="damaged"):
        U.install(publish(tmp_path, srv, base, "v0.2.0", bad_digest=True))
    assert text(install / "bf6-shorts.exe") == "exe v0.1.0"
    assert text(install / "recipes/all.yaml") == "all v1"


def test_install_refuses_a_zip_whose_program_list_is_wrong(install, tmp_path, server):
    srv, base = server
    info = publish(tmp_path, srv, base, "v0.2.0")
    z = srv / "bf6-shorts-v0.2.0-win64.zip"
    stage = tmp_path / "broken"
    shutil.unpack_archive(z, stage)
    shutil.rmtree(stage / "bf6-shorts" / "tools")      # listed in its program, but missing
    z.unlink()
    shutil.make_archive(str(z.with_suffix("")), "zip", stage, "bf6-shorts")
    info.update(size=z.stat().st_size, sha256=hashlib.sha256(z.read_bytes()).hexdigest())
    with pytest.raises(U.UpdateError, match="program list"):
        U.install(info)
    assert text(install / "bf6-shorts.exe") == "exe v0.1.0"


def test_install_refuses_while_another_copy_runs(install, monkeypatch):
    monkeypatch.setattr(U, "_other_instances", lambda: 1)
    with pytest.raises(U.UpdateError, match="still running.*Task Manager"):   # (it may have no window to close)
        U.install({"tag": "v0.2.0", "url": "http://127.0.0.1:9/none.zip", "size": 1, "sha256": ""})


# ---------------------------------------------------------------- the command and the start-up check
@pytest.fixture
def frozen(install, monkeypatch, server):
    srv, base = server
    monkeypatch.setattr(U, "FROZEN", True)
    monkeypatch.setattr(U, "API", f"{base}/latest.json")
    monkeypatch.setattr(U, "current", lambda: "v0.1.0")
    return srv, base


def test_update_check_only(frozen, tmp_path, capsys):
    publish(tmp_path, *frozen, "v0.2.0")
    U.command(check_only=True)
    out = capsys.readouterr().out
    assert "v0.2.0 is available (you have v0.1.0)" in out
    assert text(U.ROOT / "bf6-shorts.exe") == "exe v0.1.0"


def test_update_when_up_to_date(frozen, tmp_path, capsys):
    publish(tmp_path, *frozen, "v0.1.0")
    U.command()
    assert "You have the latest version (v0.1.0)" in capsys.readouterr().out


def test_update_command_installs(frozen, tmp_path, capsys):
    publish(tmp_path, *frozen, "v0.2.0")
    U.command()
    assert "Updated to v0.2.0" in capsys.readouterr().out
    assert text(U.ROOT / "bf6-shorts.exe") == "exe v0.2.0"


def test_startup_notice_from_a_terminal(frozen, tmp_path, capsys, monkeypatch):
    publish(tmp_path, *frozen, "v0.2.0")
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("a terminal run must not prompt"))
    assert U.startup([], ask=False) is None
    assert "update  to install it" in capsys.readouterr().out


def test_startup_asks_at_most_once_a_day_after_no(frozen, tmp_path, capsys, monkeypatch):
    publish(tmp_path, *frozen, "v0.2.0")
    monkeypatch.setattr("builtins.input", lambda *a: "n")
    assert U.startup([], ask=True) is None
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("asked again the same day"))
    assert U.startup([], ask=True) is None
    assert "update  to install it" in capsys.readouterr().out
    # A day later it asks again.
    saved = json.loads(U.CHECK_FILE.read_text())
    saved["declined_at"] -= U.CHECK_EVERY + 1
    U.CHECK_FILE.write_text(json.dumps(saved))
    monkeypatch.setattr("builtins.input", lambda *a: "n")
    calls = []
    monkeypatch.setattr("builtins.input", lambda *a: calls.append(a) or "n")
    U.startup([], ask=True)
    assert calls


def test_startup_yes_installs_and_runs_the_new_version(frozen, tmp_path, monkeypatch):
    publish(tmp_path, *frozen, "v0.2.0")
    monkeypatch.setattr("builtins.input", lambda *a: "")
    ran = []
    monkeypatch.setattr(U.subprocess, "call", lambda args, env: ran.append((args, env[U.SKIP_CLEANUP])) or 7)
    assert U.startup(["name", "--list"], ask=True) == 7
    assert ran == [([str(U.ROOT / "bf6-shorts.exe"), "name", "--list"], "1")]
    assert text(U.ROOT / "bf6-shorts.exe") == "exe v0.2.0"


def test_startup_checks_github_once_a_day(frozen, tmp_path, monkeypatch):
    publish(tmp_path, *frozen, "v0.2.0")
    asked = []
    real = U.latest
    monkeypatch.setattr(U, "latest", lambda timeout=15: asked.append(1) or real(timeout))
    U.startup([], ask=False)
    U.startup([], ask=False)
    assert len(asked) == 1


def test_startup_offline_tries_again_after_an_hour(frozen, monkeypatch):
    monkeypatch.setattr(U, "API", "http://127.0.0.1:9/latest.json")
    t0 = time.monotonic()
    assert U.startup([], ask=False) is None
    assert time.monotonic() - t0 < U.CHECK_TIMEOUT + 1
    saved = json.loads(U.CHECK_FILE.read_text())
    assert U.CHECK_EVERY - 3600 - 5 < time.time() - saved["checked"] < U.CHECK_EVERY - 3600 + 5


def test_update_check_false_in_config_turns_the_notice_off(frozen, tmp_path, capsys):
    publish(tmp_path, *frozen, "v0.2.0")
    (U.ROOT / "config.yaml").write_text("update_check: false\n")
    assert U.startup([], ask=True) is None
    assert capsys.readouterr().out == ""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 8.3 short names")
def test_same_file_matches_a_short_8dot3_path(tmp_path):
    import ctypes
    exe = tmp_path / "averylongfoldername" / "bf6-shorts.exe"
    exe.parent.mkdir()
    exe.write_text("x")
    buf = ctypes.create_unicode_buffer(1024)
    ctypes.windll.kernel32.GetShortPathNameW(str(exe), buf, 1024)
    if "~" not in buf.value:
        pytest.skip("this drive makes no 8.3 names")
    assert U.same_file(buf.value, exe)
    assert not U.same_file(str(exe.with_name("other.exe")), exe)


# ---------------------------------------------------------------- downloads that go wrong
class CutOff(QuietHandler):
    """Promises the whole file and hangs up halfway."""
    def do_GET(self):
        data = Path(self.translate_path(self.path)).read_bytes()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data[: len(data) // 2])


def test_install_refuses_a_download_that_stopped_halfway(install, tmp_path, server):
    srv, _ = server
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(CutOff, directory=str(srv)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with pytest.raises(U.UpdateError, match="incomplete|download failed"):
            U.install(publish(tmp_path, srv, f"http://127.0.0.1:{httpd.server_address[1]}", "v0.2.0"))
    finally:
        httpd.shutdown()
    assert text(install / "bf6-shorts.exe") == "exe v0.1.0" and text(install / "recipes/all.yaml") == "all v1"


@pytest.mark.parametrize("files, why", [
    (None, "isn't a valid zip"),
    ({"something.txt": "else"}, "doesn't look like a bf6-shorts release"),
    ({"../outside.txt": "x", "bf6-shorts/bf6-shorts.exe": "x"}, "unexpected path"),
])
def test_unpack_refuses_what_isnt_a_release(tmp_path, files, why):
    import zipfile
    z = tmp_path / "a.zip"
    if files is None:
        z.write_text("<html>Sign in to this network</html>")
    else:
        with zipfile.ZipFile(z, "w") as f:
            for name, body in files.items():
                f.writestr(name, body)
    with pytest.raises(U.UpdateError, match=why):
        U._unpack(z, tmp_path / "new" / "app")
    assert not list(tmp_path.rglob("outside.txt"))


def test_install_refuses_without_room_for_it(install, monkeypatch):
    monkeypatch.setattr(U.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 9, 1))
    with pytest.raises(U.UpdateError, match="not enough free disk space"):
        U.install({"tag": "v0.2.0", "url": "http://127.0.0.1:9/none.zip", "size": 1, "sha256": ""})


def test_releases_newest_first_without_drafts_and_other_tags(monkeypatch):
    rel = {"published_at": "2026-12-18T10:00:00Z", "html_url": "https://example.invalid/r", "body": "- a"}
    found = [{**rel, "tag_name": "v0.9.0"}, {**rel, "tag_name": "v0.10.0", "body": None},
             {**rel, "tag_name": "v0.11.0", "draft": True}, {**rel, "tag_name": "eval-data-v1"},
             {**rel, "tag_name": "v0.12.0", "prerelease": True}]
    asked = []
    monkeypatch.setattr(U, "API", "https://example.invalid/releases/latest")
    monkeypatch.setattr(U, "_get", lambda url, timeout: asked.append(url) or io.BytesIO(json.dumps(found).encode()))
    got = U.releases()
    assert asked == ["https://example.invalid/releases?per_page=100"]
    assert [r["tag"] for r in got] == ["v0.10.0", "v0.9.0"]
    assert got[0]["notes"] == "" and got[1] == {"tag": "v0.9.0", "date": "2026-12-18", "notes": "- a", "page": rel["html_url"]}


def test_a_release_without_a_windows_zip_or_an_answer(frozen, monkeypatch):
    srv, _ = frozen
    (srv / "latest.json").write_text(json.dumps({"tag_name": "v0.2.0", "assets": [{"name": "source.tar.gz"}]}))
    with pytest.raises(SystemExit, match="release v0.2.0 has no Windows zip"):
        U.command()
    monkeypatch.setattr(U, "API", "http://127.0.0.1:9/latest.json")
    with pytest.raises(SystemExit, match="Could not reach GitHub"):
        U.command()


def test_update_when_the_install_fails_says_what_is_still_there(frozen, tmp_path):
    publish(tmp_path, *frozen, "v0.2.0", bad_digest=True)
    with pytest.raises(SystemExit, match="damaged(.|\n)*v0.1.0 is still installed"):
        U.command()


def test_a_build_without_a_version_updates_only_when_told_to(frozen, tmp_path, monkeypatch, capsys):
    publish(tmp_path, *frozen, "v0.2.0")
    monkeypatch.setattr(U, "current", lambda: "dev")
    U.command()
    assert "no version number" in capsys.readouterr().out and text(U.ROOT / "bf6-shorts.exe") == "exe v0.1.0"
    U.command(force=True)
    assert text(U.ROOT / "bf6-shorts.exe") == "exe v0.2.0"


def test_from_source_there_is_nothing_to_install(monkeypatch):
    monkeypatch.setattr(U, "FROZEN", False)
    with pytest.raises(SystemExit, match="git pull"):
        U.command()


def test_the_old_process_keeps_its_version_after_the_swap(monkeypatch, tmp_path):
    """Its files are the new release's then. Naming that version made the open page load again before the new one answered."""
    was = U.current()
    (tmp_path / "bf6-release.json").write_text('{"version": "v9.9.9"}', encoding="utf-8")
    monkeypatch.setattr(U, "FROZEN", True)
    monkeypatch.setattr(U.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert U.release_info()["version"] == "v9.9.9" and U.current() == was
