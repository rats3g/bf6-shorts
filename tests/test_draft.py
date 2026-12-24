"""Quick drafts (build.draft_short): the short as it will be, small; never taken for the built video, its cuts never for
rendered ones."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import threading

import cv2
import numpy as np
import pytest
import yaml

from bf6 import auto as AU
from bf6 import backup as BK
from bf6 import build as B
from bf6 import disk as D
from bf6 import export as EX
from bf6 import home as H
from bf6 import shorts as R
from bf6 import upload as UP
from bf6 import util
from bf6.moments import FIELDS as MOMENT_FIELDS
from bf6.util import ROOT, WORK, atomic_write_json, find_tool, write_csv
from conftest import REPO, wait_until
from dev.synthetic import make_clip
from test_disk import clean, moment

SEG = {"src_id": "abc", "in": 7.0, "out": 12.0, "label": "double", "weapons": "M4A1", "kills": 2, "kill_times": [10.0, 11.0],
       "counter_offset": 0, "audio": [1]}


# ---------------------------------------------------------------- without ffmpeg
@pytest.mark.parametrize("size, small", [
    ((1080, 1920), (540, 960)), ((1440, 2560), (540, 960)), ((2160, 3840), (540, 960)), ((1920, 1080), (960, 540)),
    ((1080, 1080), (540, 540)), ((1080, 1350), (540, 676)), ((270, 480), (270, 480))])
def test_the_short_side_is_540(size, small):
    style = {"output": {"width": size[0], "height": size[1], "fps": 60, "preset": "slow", "crf": 18}, "audio": {"music": "a.mp3"}}
    got = B.draft_style(style)
    assert (got["output"]["width"], got["output"]["height"], got["output"]["fps"]) == (*small, 60)
    assert got["audio"] == style["audio"] and style["output"]["width"] == size[0]         # (the style itself stays as it was)


@pytest.mark.parametrize("name", sorted(p.stem for p in (REPO / "styles").glob("*.yaml")))
def test_a_drafts_cuts_are_kept_apart(name):
    """Real cuts keep the names they have (also tests/test_disk.py and test_looks.py, with names written down)."""
    style = yaml.safe_load((REPO / "styles" / f"{name}.yaml").read_text(encoding="utf-8"))
    was = B.cut_file(SEG, style)
    draft = B.cut_file(SEG, B.draft_style(style))
    assert was == B.cut_file(SEG, style) and was.parent == WORK / "cuts"
    assert draft.parent == WORK / "drafts" / "cuts" and draft.name != was.name


def test_what_is_in_pixels_is_smaller_too():
    looks = {"overlays": {"kill_counter": {"enabled": True, "font": "Anton"}, "watermark": {"text": "me", "font": "Anton"}}}

    def filters(side: int, draft: bool) -> str:
        style = {**looks, "output": {"width": side, "height": side * 16 // 9, "framing": "blur"}}
        style = B.draft_style(style) if draft else style
        return B.cut_filters(style, SEG, 60, style["output"]["width"], style["output"]["height"], True)
    for side, blur, counter, mark in ((1080, 24, 3, 2), (2160, 24, 6, 2)):
        got = filters(side, False)
        assert f"boxblur={blur}:2" in got and f"borderw={counter}:bordercolor=black@0.8" in got and f"borderw={mark}:bordercolor=black@0.4" in got
    for side, blur, counter, mark in ((1080, 12, 2, 1), (2160, 6, 2, 1)):
        got = filters(side, True)
        assert f"boxblur={blur}:2" in got and f"borderw={counter}:bordercolor=black@0.8" in got and f"borderw={mark}:bordercolor=black@0.4" in got


# ---------------------------------------------------------------- a small library with real clips
STYLE = """output: {width: 1080, height: 1920, fps: 15, framing: blur, preset: ultrafast, crf: 20}
transition: {type: slideleft, duration: 0.5}
title_cards: {enabled: true, text: "{label}", size: 90, position: top, margin: 200, duration: 2}
overlays:
  kill_counter: {enabled: true, size: 120, position: top-right}
  watermark: {text: my name, size: 60, position: bottom}
audio: {game_volume: 1.0, music: clips/music.wav, music_volume: 0.8, duck: 0.35, loudnorm: true, target_lufs: -14}
intro: clips/intro.mp4
outro: clips/outro.mp4
"""


def ff(*args):
    subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", *map(str, args)], check=True)


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    top = tmp_path_factory.mktemp("clips")
    make_clip(top / "here.mp4", 20, [None])
    make_clip(top / "gone.mp4", 20, [None])
    for name, color in (("intro", "orange"), ("outro", "purple")):
        ff("-f", "lavfi", "-i", f"color=c={color}:s=640x360:r=30:d=1.5", "-f", "lavfi", "-i", "sine=f=200:d=1.5", "-c:v", "libx264",
           "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", top / f"{name}.mp4")
    ff("-f", "lavfi", "-i", "sine=f=900:d=4", top / "music.wav")
    return top


@pytest.fixture
def lib(clips, monkeypatch):
    """Short "s", in a style with everything on: a double in clip "here", a single in "gone" (which is there, until a test takes it)."""
    clean()
    for d in ("recipes", "styles"):
        shutil.copytree(REPO / d, ROOT / d)
    shutil.copytree(clips, ROOT / "clips")
    (ROOT / "styles" / "all-on.yaml").write_text(STYLE, encoding="utf-8")
    (ROOT / "config.yaml").write_text("clip_sources: [clips/]\nplayer_name: Tester\n", encoding="utf-8")
    atomic_write_json(ROOT / "clips.json", {c: {"name": f"{c}.mp4", "path": str(ROOT / "clips" / f"{c}.mp4"), "duration": 20, "fps": 30}
                                            for c in ("here", "gone")})
    write_csv(ROOT / "moments.csv", [moment("here_500", "here", 2), moment("here_1500", "here"), moment("gone_600", "gone")], MOMENT_FIELDS)
    monkeypatch.setattr(H, "JOBS", H.Jobs())
    R.new_short("s", "all", style="all-on", hint=False)
    cuts("s", ("here_500", 3.5, 7.5), ("gone_600", 5, 8))
    yield ROOT
    clean()


def cuts(name: str, *rows):
    R.save_cutlist(name, [{"moment_id": m, "in": a, "out": b} for m, a, b in rows])


def take(clip: str):
    """The recording is gone."""
    (ROOT / "clips" / f"{clip}.mp4").unlink()


def everything_else() -> dict:
    """Every file but the drafts and the texts to draw: its time and what is in it."""
    skip = (WORK / "drafts", WORK / "cuts" / "text")
    return {p.relative_to(ROOT).as_posix(): (p.stat().st_mtime_ns, hashlib.sha1(p.read_bytes()).hexdigest())
            for p in ROOT.rglob("*") if p.is_file() and not any(p.is_relative_to(s) for s in skip)}


def seen_of(name: str) -> dict:
    """All that the pages, the uploads and the automations see of a short, but its draft."""
    st = H.build_status(name)
    usage = D.scan()
    return {"built": R.built(name), "card": next(s for s in H.library()["shorts"] if s["name"] == name), "posted": R.posted(name),
            "status": {k: v for k, v in st.items() if k != "draft"}, "timeline": R.built_timeline(name), "last build": B.last_build(name),
            "upload": UP.for_short(name), "frame": UP.for_short(name)["thumbnail_from"], "export": EX.made(name), "sequels": R.sequels(),
            "untouched": AU.untouched(name), "phone": (H._build_of(name), H.PH._built(name)), "videos": usage["videos"],
            "video to delete": usage["shorts"], "backup": sorted(BK._sources())}


def picture(video, t: float) -> np.ndarray:
    """The picture at t, in the draft's size."""
    raw = subprocess.run([find_tool("ffmpeg"), "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", "-vf", "scale=540:960:flags=area",
                          "-pix_fmt", "bgr24", "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(960, 540, 3).astype(float)


def apart(a, b, t: float) -> float:
    """How much two videos differ at t, 0 to 255: of the worst of 8 x 6 areas."""
    d = np.abs(cv2.GaussianBlur(picture(a, t), (0, 0), 2) - cv2.GaussianBlur(picture(b, t), (0, 0), 2)).mean(axis=2)
    return max(area.mean() for row in np.array_split(d, 8) for area in np.array_split(row, 6, axis=1))


def loudness(video) -> float:
    err = subprocess.run([find_tool("ffmpeg"), "-i", str(video), "-af", "ebur128", "-f", "null", "-"], capture_output=True).stderr.decode()
    return float(err.rsplit("I:", 1)[1].split("LUFS")[0])


@pytest.mark.media
def test_a_draft_is_the_short_only_smaller(lib):
    draft, real = B.draft_short("s"), B.build_short("s")
    stream = subprocess.run([find_tool("ffprobe"), "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height,avg_frame_rate",
                             "-of", "csv=p=0", str(draft)], capture_output=True, check=True).stdout.decode().strip()
    assert stream == "540,960,15/1"
    assert B.picture_length(draft) == pytest.approx(B.picture_length(real), abs=0.001) == pytest.approx(1.5 + 4 + 3 + 1.5 - 3 * 0.5, abs=0.05)
    # The intro, into the first cut, its title and counter, the slide to the next cut, that one, and the outro.
    for t in (0.5, 1.25, 2.5, 3.5, 5.25, 6.5, 8.3):
        assert apart(draft, real, t) < 6, f"at {t} s"
    assert apart(draft, real, 0.5) < 6 < np.abs(picture(real, 0.5) - picture(real, 3.5)).mean()        # (it can tell)
    assert loudness(draft) == pytest.approx(loudness(real), abs=0.5)


@pytest.mark.media
def test_a_draft_leaves_out_the_quiet_parts_too(lib):
    write_csv(ROOT / "moments.csv", [{**moment("here_500", "here", 2), "kill_times": "5.00;11.00"}], MOMENT_FIELDS)
    R.save_cutlist("s", [{"moment_id": "here_500", "in": 4, "out": 12, "parts": R.without_quiet(4, 12, [5, 11])}])
    assert len(R.load_short("s")["cutlist"]) == 2
    draft, real = B.draft_short("s"), B.build_short("s")
    assert B.picture_length(draft) == pytest.approx(B.picture_length(real), abs=0.001) == pytest.approx(1.5 + 2 + 2.5 + 1.5 - 2 * 0.5, abs=0.05)
    for t in (2, 2.8, 3.2, 4.8):           # before and after what was left out, with the counter's number on both sides
        assert apart(draft, real, t) < 6, f"at {t} s"
    assert not H.build_status("s")["draft"]["made"]["stale"]


@pytest.mark.media
@pytest.mark.parametrize("built", [False, True])
def test_a_draft_never_counts_as_the_built_video(lib, built):
    if built:
        B.build_short("s")
        R.set_posted("s", "2026-12-20", "https://youtu.be/abc")
        cuts("s", ("here_500", 3.5, 7), ("gone_600", 5, 8))          # changed since: a draft doesn't make it up to date
    atomic_write_json(R.short_dir("s") / "auto.json", {"automation": "a", "name": "A", "short": "s", "first": "2026-12-01T20:00:00", "clips": [],
                                                       "files": AU._files("s")})
    seen, files = seen_of("s"), everything_else()
    assert (seen["built"] is not None and seen["built"]["stale"]) == built and (seen["built"] is None) == (not built)
    f = B.draft_short("s")
    assert everything_else() == files                                 # it wrote nowhere else, so nothing else can see it
    assert seen_of("s") == seen
    if not built:
        assert seen["untouched"] is True                            # so playing on may still replace this short
    got = H.build_status("s")["draft"]["made"]
    assert f == WORK / "drafts" / "s.mp4" and (got["width"], got["height"], got["stale"]) == (540, 960, False)
    assert got["video"].startswith("/media/work/drafts/s.mp4?v=")


@pytest.mark.media
def test_a_real_build_never_uses_a_drafts_cut(lib, monkeypatch):
    asked = []
    real_run = B.run
    monkeypatch.setattr(B, "run", lambda cmd, **kw: asked.append(" ".join(map(str, cmd))) or real_run(cmd, **kw))
    B.draft_short("s")
    assert sorted(p.suffix for p in (WORK / "drafts" / "cuts").iterdir()) == [".mp4"] * 4      # two cuts, the intro and the outro
    assert not list((WORK / "cuts").glob("*.mp4"))
    asked.clear()
    B.build_short("s")
    assert asked and not [c for c in asked if "drafts" in c]
    assert len(list((WORK / "cuts").glob("*.mp4"))) == 4
    # Nor when it would be the only copy: a cut that was only made for a draft is left out, as without a draft.
    cuts("s", ("gone_600", 4.5, 8))
    B.draft_short("s")
    take("gone")
    assert B.plan_short("s", quiet=True)["skipped"] == [("gone_600", B.CLIP_MISSING)]
    with pytest.raises(SystemExit, match="Nothing to render"):
        B.build_short("s")
    with pytest.raises(SystemExit, match="Nothing to render"):         # and the draft shows what the build would
        B.draft_short("s")


@pytest.mark.media
def test_a_recording_that_is_gone_comes_from_its_rendered_cut(lib):
    real = B.build_short("s")
    only = next(s["file"] for s in B.plan_short("s", quiet=True)["segs"] if s["id"] == "gone_600")
    take("gone")
    files = everything_else()
    for _ in range(2):                             # the second time from its small copy
        draft = B.draft_short("s")
        assert apart(draft, real, 6.5) < 6 and B.picture_length(draft) == pytest.approx(B.picture_length(real), abs=0.001)
        assert everything_else() == files and only.is_file()
    D.clean()                                      # which never takes the only copy for the draft's
    assert only.is_file() and not (WORK / "drafts").exists()
    B.draft_short("s")
    only.write_bytes(b"damaged")
    with pytest.raises(B.NotBuilt, match=r"Cut 2 \(single · M4A1\) couldn't be read: its clip is missing"):
        B.draft_short("s")


@pytest.mark.media
def test_a_draft_says_when_the_short_changed_since(lib):
    def stale() -> bool:
        return R.draft("s")["stale"]
    fake_draft("s")
    was = R.load_short("s")["cutlist"]
    assert not stale()
    cuts("s", ("here_500", 3.5, 7), ("gone_600", 5, 8))
    assert stale()
    R.save_cutlist("s", was)
    assert not stale()
    R.set_style("s", "vertical-1080p")
    assert stale()
    R.set_style("s", "all-on")
    (ROOT / "styles" / "all-on.yaml").write_text(STYLE.replace("slideleft", "fade"), encoding="utf-8")
    assert stale()
    first = R.draft("s")
    B.draft_short("s")                           # one per short: the new one takes its place
    assert not stale() and R.draft("s")["mtime"] > first["mtime"]
    assert sorted(p.name for p in (WORK / "drafts").iterdir() if p.is_file()) == ["s.json", "s.mp4"]


@pytest.mark.media
def test_a_cancelled_draft_leaves_the_one_before(lib, monkeypatch):
    B.draft_short("s")
    was = R.draft("s")
    cuts("s", ("gone_600", 5, 8))
    last = threading.Event()

    def never_ends(*_):
        last.set()
        util.run([sys.executable, "-c", "import time; time.sleep(60)"])
    monkeypatch.setattr(B, "finish_audio", never_ends)
    job = H.start_draft("s")
    wait_until(lambda: last.is_set() and job.stop.program, 60, "the last step")
    H.JOBS.stop_build("s", "draft")
    assert job.state == "stopped" and H.draft_status("s")["job"] is None
    assert R.draft("s") == {**was, "stale": True} and not list((WORK / "drafts" / "making").glob("*"))


# ---------------------------------------------------------------- renaming, deleting, cleaning up
def fake_draft(name: str, data: bytes = b"draft"):
    R.DRAFTS.mkdir(parents=True, exist_ok=True)
    R.draft_video(name).write_bytes(data)
    st = R.draft_video(name).stat()
    atomic_write_json(R.draft_file(name), {"video": {"size": st.st_size, "mtime": st.st_mtime}, "made_from": R.fingerprint(name),
                                           "width": 540, "height": 960})


@pytest.mark.media
def test_a_draft_goes_along_with_its_short(lib):
    fake_draft("s")
    fake_draft("t", b"of a short whose folder is gone")
    was = R.draft("s")
    H.rename_short("s", "t")
    assert R.draft("s") is None and R.draft("t") == {**was, "file": str(R.draft_video("t"))}
    assert R.draft_video("t").read_bytes() == b"draft"
    R.new_short("other", "all", hint=False)
    fake_draft("u")
    H.rename_short("other", "u")                      # without a draft: it doesn't get another's
    assert R.draft("u") is None and not R.draft_video("u").exists()
    H.delete_short("t")
    assert not [p for p in R.DRAFTS.iterdir() if p.is_file()]
    fake_draft("t")                                     # a folder deleted by hand leaves it: not for a new short of that name
    R.new_short("t", "all", hint=False)
    assert R.draft("t") is None


@pytest.mark.media
def test_a_file_that_isnt_the_draft_it_says_is_none(lib):
    fake_draft("s")
    R.draft_video("s").write_bytes(b"another one")
    assert R.draft("s") is None
    fake_draft("s")
    R.draft_file("s").write_bytes(b"\0" * 20)
    assert R.draft("s") is None and H.draft_status("s") == {"job": None, "made": None}


@pytest.mark.media
def test_clean_up_takes_the_drafts(lib):
    fake_draft("s")
    (R.DRAFTS / "cuts").mkdir()
    (R.DRAFTS / "cuts" / "0123456789abcdef.mp4").write_bytes(b"x" * 100)
    group = next(g for g in D.scan()["groups"] if g["key"] == "drafts")
    assert group["cache"] and group["files"] == group["unused_files"] == 3
    D.clean()
    assert not R.DRAFTS.exists() and R.draft("s") is None


# ---------------------------------------------------------------- in line with the builds
@pytest.fixture
def slow(lib, monkeypatch):
    """Builds and drafts that wait for go.set()."""
    go, ran = threading.Event(), []

    def fake(kind):
        def make(name):
            ran.append((kind, name))
            while not go.wait(0.02):
                if util.working.stop.asked:
                    raise util.Stopped
            return R.video(name)
        return make
    monkeypatch.setattr(B, "build_short", fake("build"))
    monkeypatch.setattr(B, "draft_short", fake("draft"))
    R.new_short("t", "all", hint=False)
    yield go, ran
    go.set()
    for j in list(H.JOBS.current.values()):
        j.over.wait(10)


@pytest.mark.media
def test_drafts_wait_in_line_with_the_builds(slow):
    go, ran = slow
    H.start_build("s")
    d = H.start_draft("s")
    H.start_build("t")
    assert (d.state, d.position, H.JOBS.builds["t"].position) == ("waiting", 1, 2) and H.start_draft("s") is d
    assert H._build_of("s")["kind"] == "build" and set(H.JOBS.builds) == {"s", "t"}           # what the phone and automations go by
    assert H.status()["drafting"]["s"]["state"] == "waiting"
    H.JOBS.stop_build("s")                                                   # the build only: the draft starts
    assert d.state == "running" and H.JOBS.builds.get("s") is None and H.JOBS.view("build")["kind"] == "draft"
    with pytest.raises(H.Refused, match="A draft of s is being made"):
        H.rename_short("s", "x")
    with pytest.raises(H.Refused, match="A draft of s is being made"):
        H.delete_short("s")
    with pytest.raises(H.Refused, match="Wait until analysis and builds"):
        H.clean_disk()
    with pytest.raises(H.Refused, match="Making a draft of s is still running"):
        H.start_draft("s")
    waits = H.start_draft("t")
    with pytest.raises(H.Refused, match="t is waiting for a draft; cancel that first"):
        H.rename_short("t", "x")
    d.stop.too_late = True
    with pytest.raises(H.Refused, match="The draft of s is as good as done: too late to cancel"):
        H.JOBS.stop_build("s", "draft")
    d.stop.too_late = False
    H.JOBS.stop_build("s", "draft")
    H.JOBS.stop_build("t", "draft")                                       # takes it out of the line
    assert (d.state, waits.state, H.status()["drafting"]) == ("stopped", "waiting", {}) and "t" not in H.JOBS.drafts
    go.set()
    wait_until(lambda: not H.JOBS.running(), what="the line")
    assert ran == [("build", "s"), ("draft", "s"), ("build", "t")]


@pytest.mark.media
def test_an_automation_that_replaces_a_short_stops_its_draft(slow):
    d = H.start_draft("s")
    H.replace_short("s")
    assert d.state == "stopped" and not R.short_dir("s").exists() and R.draft("s") is None


@pytest.mark.media
def test_the_pages_actions(slow):
    srv = H.Server(("127.0.0.1", 0), H.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    from test_home import call
    try:
        st, got = call(srv.url + "short/s/api/draft", {})
        assert st == 200 and got["draft"]["job"]["state"] == "running" and got["job"] is None and got["built"] is None
        st, got = call(srv.url + "short/s/api/draft-cancel", {})
        assert (st, got["draft"]) == (200, {"job": None, "made": None})
        assert call(srv.url + "short/nope/api/draft", {})[0] == 404
    finally:
        srv.shutdown()
        srv.server_close()
