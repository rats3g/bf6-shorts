"""What a build that fails tells the player (bf6/build.py): the cut, the cause, what to do."""
from __future__ import annotations

import errno
import subprocess
import threading

import pytest

from bf6 import build as B
from bf6 import util
from bf6.util import CommandFailed, find_tool
from conftest import wait_until

SEG = {"n": 3, "id": "c_1000", "src": "clip.mp4", "src_id": "c", "in": 8.0, "out": 12.0, "label": "quad", "weapons": "B36A4",
       "kills": 4, "kill_times": [9.0], "audio": [1]}
STYLE = {"output": {"width": 320, "height": 180, "fps": 30, "preset": "ultrafast"}}
OPENING = "[in#0 @ 0x55] {}\nError opening input files: Invalid data found when processing input\n"


def told(stderr: str, seg=None, what="It couldn't be made") -> B.NotBuilt:
    with pytest.raises(B.NotBuilt) as e, B.explained(what, seg):
        raise CommandFailed(["ffmpeg", "-i", "clip.mp4"], 234, stderr)
    return e.value


@pytest.mark.parametrize("stderr, says", [
    (OPENING.format("moov atom not found"), "its recording is cut off, it never finished. Remove that cut to build the rest."),
    (OPENING.format("Error opening input: No such file or directory"), "its recording is gone. Remove that cut to build the rest."),
    (OPENING.format("Error opening input: Permission denied"),
     "its recording can't be opened. Close any other program that uses it, then build again."),
    (OPENING.format("EBML header parsing failed"), "its recording is damaged. Remove that cut to build the rest."),
    ("[Parsed_drawtext_4 @ 0x5] [x] Cannot load the font.\nError initializing filters\n", 'ffmpeg says "Cannot load the font".'),
    ("", "ffmpeg stopped without saying why (code 234)."),
])
def test_a_cut_that_cant_be_made(stderr, says):
    cut = B.cut_named(SEG)
    e = told(stderr, cut, f"{cut['name']} couldn't be made")
    assert e.code == f"Cut 3 (quad · B36A4) couldn't be made: {says}"
    assert e.cut == {"n": 3, "moment_id": "c_1000", "in": 8.0, "out": 12.0}
    assert stderr.strip() in e.details and "Exit code 234: ffmpeg -i clip.mp4" in e.details


def test_a_full_disk_is_not_the_cuts_fault():
    e = told("[out#0/mp4 @ 0x5] Error writing trailer: No space left on device\n", B.cut_named(SEG))
    assert (e.code, e.cut) == (B.DISK_FULL, None)
    with pytest.raises(B.NotBuilt, match="disk is full"), B.explained("x"):
        raise OSError(errno.ENOSPC, "No space left on device")
    with pytest.raises(PermissionError), B.explained("x"):       # not something it can explain
        raise PermissionError("no")


def test_a_wrong_title_card_text_says_what_can_be_in_it():
    with pytest.raises(SystemExit, match="only {label}, {kills} and {weapons}"):
        B.cut_filters({"title_cards": {"enabled": True, "text": "{weapon}"}}, SEG, 30, 320, 180, True)


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    """20 s, its index at the front (so it still opens when its end is missing)."""
    out = tmp_path_factory.mktemp("video") / "clip.mp4"
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=20",
                    "-f", "lavfi", "-i", "sine=d=20", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                    "-movflags", "+faststart", str(out)], check=True)
    return out


def test_only_a_cut_with_picture_left_can_be_trimmed(monkeypatch):
    e = CommandFailed(["ffmpeg"], 0, B.NO_PICTURE)
    monkeypatch.setattr(B, "picture_end", lambda src: 20.0)
    assert B.source_problem("x.mp4", 15.0, e) == ("its recording is damaged there", "Remove that cut or trim it.")
    assert B.source_problem("x.mp4", 25.0, e) == ("its recording is cut off at 0:20.0", "Remove that cut to build the rest.")


@pytest.mark.media
def test_a_recording_cut_off_before_the_cut(clip, tmp_path):
    half = tmp_path / "half.mp4"
    half.write_bytes(clip.read_bytes()[:clip.stat().st_size // 2])
    seg = {**SEG, "src": str(half), "src_id": "half", "in": 15.0, "out": 18.0, "kill_times": [16.0]}
    dst = B.cut_file(seg, STYLE)
    with pytest.raises(B.NotBuilt, match=r"is cut off at 0:(09|10)\.\d\. Remove that cut to build the rest"), \
            B.explained("Cut 3 couldn't be made", B.cut_named(seg)):
        B.render_segment(seg, STYLE)
    assert not dst.exists() and not list(B.CUTS.glob("*.part.*"))      # nothing empty to use next time
    before = {**seg, "in": 2.0, "out": 4.0, "kill_times": [3.0]}
    assert B.has_picture(B.render_segment(before, STYLE))                # what is there still builds


@pytest.mark.media
def test_an_empty_cut_kept_by_an_earlier_version_is_made_again(clip):
    seg = {**SEG, "src": str(clip), "src_id": "whole"}
    dst = B.cut_file(seg, STYLE)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(b"")
    assert B.render_segment(seg, STYLE) == dst and B.has_picture(dst)
    made = dst.stat().st_mtime_ns
    B.render_segment(seg, STYLE)
    assert dst.stat().st_mtime_ns == made                                # and one that is fine isn't


@pytest.mark.media
def test_music_without_sound_is_named(clip, tmp_path):
    song = tmp_path / "song.mp3"
    song.write_text("not a song")
    with pytest.raises(SystemExit, match="music file can't be read, or has no sound in it: .*song.mp3"):
        B.finish_audio(clip, tmp_path / "out.mp4", {"audio": {"music": str(song)}})


@pytest.mark.media
def test_a_running_build_can_be_stopped(tmp_path):
    """Its ffmpeg ends at once, nothing half-made stays, and too late is too late."""
    stop, ended = util.Stop(), []

    def work():
        util.working.stop = stop
        try:
            util.run([util.find_tool("ffmpeg"), "-v", "error", "-y", "-re", "-f", "lavfi", "-i", "testsrc2=duration=60", tmp_path / "x.mp4"])
        except util.Stopped:
            ended.append("stopped")
        try:
            util.run([util.find_tool("ffmpeg"), "-version"])
        except util.Stopped:
            ended.append("starts no other")
    t = threading.Thread(target=work)
    t.start()
    wait_until(lambda: stop.program, what="ffmpeg")
    assert stop.ask()
    t.join(10)
    assert ended == ["stopped", "starts no other"]
    assert util.run([util.find_tool("ffmpeg"), "-version"]).returncode == 0          # other threads go on

    late = util.Stop()

    def finish():
        util.working.stop = late
        util.finishing()
    t = threading.Thread(target=finish)
    t.start()
    t.join(10)
    assert not late.ask()


@pytest.mark.media
def test_an_ffmpeg_left_behind_doesnt_damage_the_cut(clip, monkeypatch):
    """The tool was stopped dead in a build: its ffmpeg goes on, while the next build makes the same cut."""
    seg = {**SEG, "src": str(clip), "src_id": "left", "in": 2.0, "out": 4.0, "kill_times": [3.0]}
    real, files = B.run, []

    def run(cmd, *args, **kw):
        if "libx264" in cmd:
            files.append(cmd[-1])
        return real(cmd, *args, **kw)
    monkeypatch.setattr(B, "run", run)
    dst = B.render_segment(seg, STYLE)
    dst.unlink()
    assert B.render_segment(seg, STYLE) == dst and len(files) == 2 and files[0] != files[1]
    assert not list(B.CUTS.glob("*.part.*"))
