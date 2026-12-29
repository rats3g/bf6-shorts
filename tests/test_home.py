"""The home page's server (bf6/home.py) in this process: background jobs and their progress,
the numbers it shows, starting and listing shorts, building, updating, and its routes."""
from __future__ import annotations

import http.client
import json
import os
import shutil
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

import run
from bf6 import home as H
from bf6 import kill_review as KR
from bf6 import kills as K
from bf6 import shorts as R
from bf6 import update as U
from bf6 import util
from bf6 import weapons as W
from bf6.moments import FIELDS as MOMENT_FIELDS
from bf6.util import DATA_LOCK, Progress, ROOT, atomic_write_json, log, write_csv
from conftest import REPO, delete, wait_until

DATA = ("shorts", "recipes", "styles", "work", "icons")
FILES = ("kills.csv", "moments.csv", "clips.json", "config.yaml", "automations.json")


def clean():
    for p in DATA:
        shutil.rmtree(ROOT / p, ignore_errors=True)
    for p in FILES:
        delete(ROOT / p)


def moment(mid: str, clip: str, when: str, kills: int, weapons: str = "M4A1") -> dict:
    times = [10.0 + 2 * i for i in range(kills)]
    return {"id": mid, "clip": clip, "recorded_at": when, "start": "7.00", "end": f"{times[-1] + 2:.2f}",
            "kills": kills, "label": {1: "single", 3: "triple", 5: "penta"}[kills], "weapons": weapons,
            "min_confidence": "0.90", "thumbnail": f"work/previews/{mid}.jpg", "preview": f"work/previews/{mid}.mp4",
            "kill_times": ";".join(f"{t:.2f}" for t in times), "preview_start": "0.00", "preview_end": "30.00",
            "clip_name": f"{clip}.mp4"}


@pytest.fixture
def data():
    """A small library in the tests' data folder: recipes and styles, three moments (a single,
    a triple and a penta on different days), removed again afterwards."""
    clean()
    for d in ("recipes", "styles"):
        shutil.copytree(REPO / d, ROOT / d)
    (ROOT / "config.yaml").write_text("clip_sources: [clips/]\nplayer_name: Tester\n", encoding="utf-8")
    atomic_write_json(ROOT / "clips.json", {c: {"name": f"{c}.mp4", "path": f"/x/{c}.mp4", "duration": 60}
                                            for c in ("c1", "c2")})
    write_csv(ROOT / "moments.csv", [moment("c1_1000", "c1", "2026-12-01T20:00:00", 1),
                                     moment("c1_4000", "c1", "2026-12-10T20:00:00", 3),
                                     moment("c2_1000", "c2", "2026-12-15T21:00:00", 5, "M4A1;P90")], MOMENT_FIELDS)
    (ROOT / "work" / "previews").mkdir(parents=True)
    (ROOT / "work" / "previews" / "c1_1000.mp4").write_bytes(b"0123456789")
    yield ROOT
    clean()


@pytest.fixture
def jobs(monkeypatch):
    """Fresh jobs, with the log and progress hooks the home page installs."""
    j = H.Jobs()
    monkeypatch.setattr(H, "JOBS", j)
    monkeypatch.setattr(H, "LOGBOOK", H.LogBook())
    monkeypatch.setattr(util, "LOG_SINKS", [H._on_log])
    monkeypatch.setattr(util, "PROGRESS_SINKS", [H._on_progress])
    yield j
    for job in j.current.values():   # let nothing outlive the test (an analysis gives way: a busy PC keeps it waiting)
        wait_until(lambda: job.state != "running", 60, f"job {job.title}")


@pytest.fixture
def server(data, jobs, monkeypatch):
    """The home page's server on a free port, without analysing on start."""
    srv = H.Server(("127.0.0.1", 0), H.Handler)
    monkeypatch.setattr(H, "SERVER", srv)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.url
    srv.shutdown()
    srv.server_close()


def call(url: str, body=None) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def raw_get(url: str, path: str, headers=None) -> http.client.HTTPResponse:
    """A GET with the path sent as it is (urllib would tidy '..' away)."""
    host, port = url.split("//")[1].rstrip("/").split(":")
    c = http.client.HTTPConnection(host, int(port), timeout=10)
    c.request("GET", path, headers=headers or {})
    return c.getresponse()


# ---------------------------------------------------------------- jobs
def test_a_job_follows_the_pipelines_stages_and_progress(jobs):
    go = threading.Event()

    def work(job):
        log("Stage 2: kill detection (3 clips to process)")
        p = Progress(4)
        p.step()
        p.step()
        go.wait(10)
        log("Stage 4: moments")
        return {"unnamed": 2}

    job = jobs.start("analyse", "Analyzing new clips", work)
    wait_until(lambda: job.done == 2, what="progress")
    v = job.view()
    assert (v["state"], v["phase"], v["progress"], v["last"]) == \
        ("running", "Stage 2 of 6: kill detection", 0.5, "Stage 2: kill detection (3 clips to process)")
    log("a request's line")                      # another thread: the log, not the job
    go.set()
    wait_until(lambda: job.state == "done", what="the job")
    v = job.view()
    assert (v["phase"], v["progress"], v["result"]) == ("Stage 4 of 6: moments", None, {"unnamed": 2})
    assert "a request's line" not in v["lines"]
    assert "a request's line" in [l["text"] for l in H.LOGBOOK.since(0)]


@pytest.mark.parametrize("error, shown", [
    (SystemExit("Set player_name in config.yaml"), "Set player_name in config.yaml"),
    (SystemExit(1), "Stopped: see the log"),
    (RuntimeError("command failed (1): ffmpeg ...\nlots of output"), "command failed (1): ffmpeg ..."),
])
def test_a_failed_job_says_why(jobs, error, shown):
    def work(job):
        raise error
    job = jobs.start("build", "Building x", work, short="x")
    wait_until(lambda: job.state != "running", what="the job")
    assert (job.state, job.error) == ("failed", shown)
    assert ("lots of output" in job.view()["details"]) == isinstance(error, RuntimeError)


def test_one_job_per_lane_and_an_update_runs_alone(jobs):
    go = threading.Event()
    wait = lambda job: go.wait(10)
    jobs.start("analyse", "Analyzing new clips", wait)
    with pytest.raises(H.Refused, match="Analyzing new clips is still running"):
        jobs.start("analyse", "Re-detecting every kill", wait)
    jobs.start("build", "Building a", wait, short="a")       # a build alongside analysis is fine
    with pytest.raises(H.Refused, match="Wait until"):
        jobs.start("update", "Updating", wait)
    go.set()
    wait_until(lambda: not jobs.running(), what="the jobs")
    go.clear()
    jobs.start("update", "Updating", wait)
    with pytest.raises(H.Refused, match="Updating"):
        jobs.start("analyse", "Analyzing new clips", wait)
    go.set()
    wait_until(lambda: not jobs.running(), what="the update")
    jobs.blocked = "Restarting"
    with pytest.raises(H.Refused, match="Restarting"):
        jobs.start("build", "Building a", wait, short="a")


def test_log_and_progress_reach_the_sinks(monkeypatch):
    lines, steps = [], []
    monkeypatch.setattr(util, "LOG_SINKS", [lines.append])
    monkeypatch.setattr(util, "PROGRESS_SINKS", [lambda *a: steps.append(a)])
    log("3 kill(s)", "in", 2)
    Progress(2).step()
    assert lines == ["3 kill(s) in 2"] and steps == [(1.0, 2.0, "")]


# ---------------------------------------------------------------- analysis
def test_analysis_waits_for_player_name(data, jobs):
    (ROOT / "config.yaml").write_text("clip_sources: [clips/]\n", encoding="utf-8")
    with pytest.raises(H.Refused, match="your name on the home page"):
        H.start_analysis("new")
    assert not jobs.current


def test_analysis_modes(data, jobs, monkeypatch):
    calls = []
    monkeypatch.setattr(H.P, "run_all", lambda cfg, **kw: (calls.append(kw), ["a.mkv"])[1])
    monkeypatch.setattr(H.P, "unnamed_kills", lambda: 4)
    for mode in ("new", "weapons", "redetect"):
        job = H.start_analysis(mode)
        wait_until(lambda: job.state != "running", what=mode)
        assert job.result == {"unnamed": 4, "writing": ["a.mkv"]}
    hint = H.base_url() + "kills/"
    assert calls == [{"redo": None, "hint": hint},
                     {"stage": 3, "redo": "all", "hint": hint}, {"redo": None, "hint": hint},
                     {"redo": "all", "hint": hint}]
    assert json.loads((ROOT / "work" / "home.json").read_text())["mode"] == "redetect"
    with pytest.raises(H.Refused):
        H.start_analysis("everything")


def test_counts(data):
    rows = [("1.00", "", "false", "0.90"), ("2.00", "", "false", "0.90"),   # unnamed, in one group
            ("3.00", "M4A1", "false", "0.50"),                               # low confidence
            ("4.00", "M4A1", "true", "1.00"), ("5.00", "not a kill", "true", "1.00"),
            ("6.00", "", "true", "1.00")]                                      # cleared by hand: not asked again
    write_csv(ROOT / "kills.csv", [{"clip": "c1", "timestamp": t, "weapon": w, "manual": m, "confidence": c}
                                   for t, w, m, c in rows], K.FIELDS)
    atomic_write_json(W.GROUPS_JSON, [{"id": "group_01", "members": ["c1@1.00", "c1@2.00"]},
                                      {"id": "group_02", "members": ["c1@3.00"]}])   # named since
    c = H.counts()
    assert {k: c[k] for k in ("unnamed", "groups", "lowconf", "kills", "moments", "clips", "no_preview")} == \
        {"unnamed": 2, "groups": 1, "lowconf": 1, "kills": 5, "moments": 3, "clips": 2, "no_preview": 2}


def test_stage_3_points_at_the_home_page_when_it_runs_there(monkeypatch):
    from test_kill_review import make_lib
    clean()
    make_lib(ROOT)
    logged = []
    monkeypatch.setattr(W, "log", lambda m="": logged.append(m))
    try:
        W.run_weapons({}, ["c1"], hint="http://127.0.0.1:8765/kills/")
    finally:
        clean()
    assert any("name them at http://127.0.0.1:8765/kills/" in m for m in logged)


def test_naming_a_kill_waits_while_analysis_writes(monkeypatch):
    from test_kill_review import make_lib
    clean()
    make_lib(ROOT)
    try:
        st = KR.State(dict(util.DEFAULTS), None, None)
        done = []
        with DATA_LOCK:
            t = threading.Thread(target=lambda: done.append(KR.decide_locked(st, "c1@10.00", "SCW-10", False)))
            t.start()
            time.sleep(0.3)
            assert not done
        t.join(10)
        assert done and done[0]["ok"]
    finally:
        clean()


# ---------------------------------------------------------------- shorts
@pytest.mark.parametrize("rng, args", [("all", (None, None, None)), ("7d", ("7d", None, None)),
                                       ("custom", (None, "2026-12-01", "2026-12-02T23:59:59"))])
def test_range_args(rng, args):
    assert H.range_args(rng, "2026-12-01", "2026-12-02T23:59:59") == args


def test_range_args_refuses_anything_else():
    with pytest.raises(H.Refused):
        H.range_args("forever")


@pytest.mark.parametrize("name, ok", [("marauders-2026-12-17", True), ("Friday night", True), ("v1.2", True),
                                      ("../x", False), ("a/b", False), (".hidden", False), ("end.", False), ("", False),
                                      ("aux", False), ("CON", False), ("nul.2026", False), ("com1", False),
                                      ("LPT9 .x", False), ("com¹", False),       # Windows' own (devices)
                                      ("auxiliary", True), ("con 2", True), ("com10", True), ("my.aux", True)])
def test_short_names(name, ok):
    if ok:
        assert R.check_name(name) == name
    else:
        with pytest.raises(SystemExit):
            R.check_name(name)


def test_new_short_from_the_page(server):
    st, res = call(server + "api/match?recipe=all&range=custom&from=2026-12-05&to=2026-12-15T23:59:59")
    assert (st, res) == (200, {"moments": 2, "style": "vertical-1080p"})
    st, res = call(server + "api/match?recipe=multi-kills&range=all&style=vertical-4k")
    assert res == {"moments": 2, "style": "vertical-4k"}

    st, res = call(server + "api/match?recipe=all&range=custom&from=2026-12-15&to=2026-12-05T23:59:59")
    assert st == 400 and res["error"] == 'No moment can match: "from" (2026-12-15) is after "to" (2026-12-05)'
    st, res = call(server + "api/new", {"name": "back", "recipe": "all", "range": "custom", "from": "2026-12-15",
                                        "to": "2026-12-05T23:59:59"})
    assert st == 400 and "is after" in res["error"] and not R.short_dir("back").exists()

    body = {"name": "dec", "recipe": "all", "range": "custom", "from": "2026-12-05", "to": "2026-12-15T23:59:59",
            "style": "vertical-4k"}
    st, res = call(server + "api/new", body)
    assert (st, res) == (200, {"ok": True, "name": "dec", "moments": 2, "url": "/short/dec/"})
    recipe = R.load_short("dec")["recipe"]
    assert recipe["style"] == "vertical-4k" and recipe["recorded"] == {"from": "2026-12-05T00:00:00",
                                                                  "to": "2026-12-15T23:59:59"}
    assert call(server + "api/new", body)[0] == 409                          # exists
    st, res = call(server + "api/new", {**body, "name": "../up"})
    assert st == 400 and "can't be a short's name" in res["error"]
    st, res = call(server + "api/new", {**body, "name": "x", "recipe": "nope"})
    assert st == 400 and "No recipe 'nope'" in res["error"]


@pytest.mark.parametrize("v, out", [(None, None), ("", None), ("any", "any"), ("P90", ["P90"]),
                                    ("P90;M4A1", ["P90", "M4A1"]), (["P90", "M4A1"], ["P90", "M4A1"]), ([], [])])
def test_weapons_param(v, out):
    assert H.weapons_param(v) == out


def test_new_short_with_other_weapons_than_the_recipe(server):
    assert call(server + "api/match?recipe=all&weapons=")[1]["moments"] == 3               # the recipe's: any
    assert call(server + "api/match?recipe=all&weapons=p90")[1]["moments"] == 1            # the penta, any case
    assert call(server + "api/match?recipe=all&weapons=SCW-10%3BP90")[1]["moments"] == 1
    assert call(server + "api/match?recipe=all&weapons=SCW-10")[1]["moments"] == 0

    st, res = call(server + "api/new", {"name": "p90", "recipe": "all", "weapons": ["P90", " SCW-10 "]})
    assert (st, res["moments"]) == (200, 1)
    text = (R.short_dir("p90") / "recipe.yaml").read_text(encoding="utf-8")
    assert text.startswith("# Copied from all.yaml") and R.load_short("p90")["recipe"]["weapons"] == ["P90", "SCW-10"]

    st, res = call(server + "api/new", {"name": "none", "recipe": "all", "weapons": []})
    assert st == 400 and res["error"] == "Pick at least one weapon" and not R.short_dir("none").exists()

    st, res = call(server + "api/new", {"name": "every", "recipe": "multi-kills", "weapons": "any"})
    assert (st, res["moments"]) == (200, 2) and R.load_short("every")["recipe"]["weapons"] == "any"


def test_library_lists_each_recipes_weapons(server):
    (ROOT / "recipes" / "p90.yaml").write_text("weapons: P90\n", encoding="utf-8")
    (ROOT / "recipes" / "smgs.yaml").write_text("weapons: [P90, SCW-10]\n", encoding="utf-8")
    recipes = {r["name"]: r["weapons"] for r in call(server + "api/library")[1]["recipes"]}
    assert (recipes["all"], recipes["p90"], recipes["smgs"]) == ("any", ["P90"], ["P90", "SCW-10"])


def test_recipes_and_styles_from_the_page(server):
    st, got = call(server + "presets/api/list")
    assert st == 200 and [r["name"] for r in got["recipes"]] == ["all", "kill-streaks", "kill-streaks-10", "marauders", "multi-kills"]
    assert got["weapons"] == [] and got["orders"]["newest"] == "Newest first"
    st, item = call(server + "presets/api/item?kind=recipe&name=multi-kills")
    assert st == 200 and item["data"]["kills_min"] == 2 and item["about"].startswith("Multi-kills: moments with 2 or more")

    data = {**item["data"], "kills_min": 5, "weapons": ["P90"]}
    st, res = call(server + "presets/api/save", {"kind": "recipe", "name": "p90-pentas", "data": data, "about": "P90 pentas.",
                                                 "new": True, "base": "multi-kills"})
    assert (st, res["name"]) == (200, "p90-pentas")
    assert call(server + "api/match?recipe=p90-pentas")[1]["moments"] == 1       # New short counts with it
    assert any(r["name"] == "p90-pentas" for r in call(server + "api/library")[1]["recipes"])

    st, res = call(server + "presets/api/save", {"kind": "recipe", "name": "p90-pentas", "data": data, "new": True})
    assert (st, res["error"]) == (400, "There is already a recipe called 'p90-pentas'")
    st, res = call(server + "presets/api/save", {"kind": "recipe", "name": "p90-pentas", "data": {**data, "kills_min": 0}})
    assert st == 400 and res["error"] == "Kills at least must be between 1 and 99"
    st, res = call(server + "presets/api/item?kind=style&name=nope")
    assert (st, res["error"]) == (400, "No style called 'nope'")
    st, res = call(server + "presets/api/item?kind=icon&name=x")
    assert st == 400 and "unknown kind" in res["error"]

    st, res = call(server + "presets/api/delete", {"kind": "style", "name": "vertical-1080p"})
    assert st == 400 and "used by recipes all, kill-streaks, kill-streaks-10, marauders, multi-kills, p90-pentas" in res["error"]
    assert call(server + "presets/api/delete", {"kind": "recipe", "name": "p90-pentas"}) == (200, {"ok": True, "name": "p90-pentas"})
    assert not (ROOT / "recipes" / "p90-pentas.yaml").exists()


def test_a_video_built_again_within_a_second_has_another_address(server):
    """The page tells by it that there is a new one, and the browser would play the old one from its memory."""
    from bf6 import phone
    R.new_short("quick", "all", hint=False)
    v, seen = R.video("quick"), set()
    v.write_bytes(b"mp4")
    for ms in (0, 200, 900):
        os.utime(v, ns=(1_800_000_000_000_000_000 + ms * 1_000_000,) * 2)
        seen |= {H.video_url("quick"), phone._built("quick")["video"], phone._built("quick")["save"]}
    assert len(seen) == 9


def test_library_lists_shorts_with_their_built_video(server):
    R.new_short("older", "all", hint=False)
    R.new_short("newer", "multi-kills", hint=False)
    R.save_cutlist("newer", [{"moment_id": "c2_1000", "in": 7, "out": 20}, {"moment_id": "gone_1", "in": 0, "out": 1}])
    R.video("newer").write_bytes(b"mp4")
    st, lib = call(server + "api/library")
    assert [r["name"] for r in lib["recipes"]] == ["all", "kill-streaks", "kill-streaks-10", "marauders", "multi-kills"]
    assert lib["recipes"][0]["about"] == "Every kill, oldest first."
    assert {s["name"] for s in lib["styles"]} == {"vertical-1080p", "vertical-2k", "vertical-4k"}
    newer = next(s for s in lib["shorts"] if s["name"] == "newer")
    assert (newer["cuts"], newer["length"], newer["missing"], newer["candidates"]) == (2, 13.0, 1, 1)     # the build skips the gone one
    assert newer["thumb"] == "/media/work/previews/c2_1000.jpg"
    assert newer["video"].startswith("/media/shorts/newer/newer.mp4?v=") and not newer["built"]["stale"]
    older = next(s for s in lib["shorts"] if s["name"] == "older")
    assert (older["cuts"], older["candidates"], older["built"], older["video"]) == (0, 3, None, None)
    with urllib.request.urlopen(server + newer["video"].lstrip("/")) as r:
        assert r.read() == b"mp4"


def test_mark_a_short_as_posted_from_the_page(server):
    call(server + "api/new", {"name": "fri day", "recipe": "all"})
    R.video("fri day").write_bytes(b"mp4")
    posted = lambda: call(server + "api/library")[1]["shorts"][0]["posted"]  # noqa: E731
    assert posted() is None
    code, res = call(server + "api/posted", {"short": "fri day"})
    assert code == 200 and res["posted"] == posted() == {"date": time.strftime("%Y-%m-%d"), "link": ""}
    call(server + "api/posted", {"short": "fri day", "date": "2026-12-20", "link": "https://youtu.be/abc"})
    assert posted() == {"date": "2026-12-20", "link": "https://youtu.be/abc"}
    code, res = call(server + "api/posted", {"short": "fri day", "date": "2026-12-20", "link": "no link"})
    assert code == 400 and "isn't a web address" in res["error"] and posted()["link"] == "https://youtu.be/abc"
    assert R.built("fri day")["stale"] is False                   # no reason to build it again
    call(server + "api/rename-short", {"short": "fri day", "name": "friday"})
    assert posted()["date"] == "2026-12-20"
    assert call(server + "api/posted", {"short": "friday", "posted": False})[1]["posted"] is None
    assert posted() is None
    assert call(server + "api/posted", {"short": "nope"})[0] == 404
    assert call(server + "api/posted", {"short": ".."})[0] == 404


def test_a_build_is_stale_once_its_style_changes(data):
    """What the style builds counts, not how its file is written."""
    from bf6 import build as B
    from bf6 import presets as PR
    R.new_short("s", "all", hint=False)
    f = ROOT / "styles" / "vertical-1080p.yaml"
    f.write_text("output: {width: 1080, height: 1920, crf: 20}\n", encoding="utf-8")
    R.video("s").write_bytes(b"mp4")
    B.write_timeline("s", [], [], R.fingerprint("s"))
    stale = lambda: R.built("s")["stale"]  # noqa: E731
    assert not stale()

    PR.save("style", "vertical-1080p", {}, "Every setting written out")        # the same style
    assert "punch_in" in f.read_text(encoding="utf-8") and not stale()
    PR.save("style", "vertical-1080p", {"punch_in": {"enabled": True}})
    assert stale() and next(s for s in R.list_shorts() if s["name"] == "s")["built"]["stale"]
    PR.save("style", "vertical-1080p", {"punch_in": {"enabled": False}})
    assert not stale()                                                         # as it was built again
    PR.save("style", "vertical-2k", {"output": {"crf": 10}})                   # another short's
    assert not stale()
    f.write_text("output: {crf: 20", encoding="utf-8")                         # can't be read: can't tell it's the same
    assert stale()

    PR.save("style", "vertical-1080p", {"output": {"crf": 20}, "punch_in": {"enabled": False}})
    assert not stale()
    PR.save_picks("s", {"kills_min": 3, "padding": {"before": 1}})             # what it picks isn't in the video
    assert not stale()
    R.set_style("s", "vertical-2k")                                            # ... its style is
    assert stale()
    R.set_style("s", "vertical-1080p")
    assert not stale()

    # A video from before the style's settings were kept: only the short's own files say.
    tl = json.loads((R.short_dir("s") / "timeline.json").read_text(encoding="utf-8"))
    del tl["made_from"]["style"]
    tl["made_from"]["recipe.yaml"] = R.fingerprint("s")["recipe.yaml"]
    atomic_write_json(R.short_dir("s") / "timeline.json", tl)
    assert not stale()
    R.save_skipped("s", ["x"])
    assert not stale()
    R.set_style("s", "vertical-2k")
    assert stale()


def test_a_build_is_stale_once_the_cut_list_changes(data):
    R.new_short("s", "all", hint=False)
    v = R.video("s")
    v.write_bytes(b"mp4")
    later = time.time() + 5
    os.utime(v, (later, later))
    assert R.built("s")["stale"] is False
    os.utime(R.short_dir("s") / "cutlist.csv", (later + 5, later + 5))
    assert R.built("s")["stale"] is True


def test_upload_help_routes(server):
    R.new_short("a", "all", hint=False)
    R.save_cutlist("a", [{"moment_id": "c2_1000", "in": 7, "out": 20}])
    st, res = call(server + "short/a/api/upload")
    assert st == 200 and res["title"] == "PENTA kill with the M4A1 and P90 | Battlefield 6"
    assert "#Shorts" in res["description"] and res["tags"][:2] == ["Battlefield 6", "BF6"]
    assert res["thumbnail"] is None                       # no clip or preview to take a frame from
    r = raw_get(server, "/short/a/api/thumbnail.jpg")
    assert r.status == 404 and json.load(r)["error"]
    assert res["thumbnail_text"]["text"] == "a"
    st, _ = call(server + "short/a/api/thumbnail-text", {"text": "BROKEN", "position": "bottom"})
    assert st == 200
    look = call(server + "short/a/api/upload")[1]["thumbnail_text"]
    assert (look["text"], look["position"]) == ("BROKEN", "bottom")
    r = raw_get(server, "/fonts/roboto.woff2")
    assert r.status == 200 and r.getheader("Content-Type") == "font/woff2" and r.read(4) == b"wOF2"
    assert raw_get(server, "/fonts/../home.html").status == 404
    r = raw_get(server, "/fonts.css")
    assert r.status == 200 and r.getheader("Content-Type").startswith("text/css") and b"T Roboto" in r.read()


def test_a_watermarks_picture_for_the_preview(server, tmp_path):
    import cv2
    import numpy as np
    f = tmp_path / "my logo.jpg"
    f.write_bytes(cv2.imencode(".jpg", np.zeros((6, 9, 3), np.uint8))[1].tobytes())
    path = "/api/picture?path=" + urllib.parse.quote(f'"{f}"')           # as Windows' Copy as path gives it
    r = raw_get(server, path)
    assert r.status == 200 and r.getheader("Content-Type") == "image/png"
    assert cv2.imdecode(np.frombuffer(r.read(), np.uint8), cv2.IMREAD_UNCHANGED).shape == (6, 9, 4)
    assert raw_get(server, path, {"Sec-Fetch-Site": "same-origin"}).status == 200
    assert raw_get(server, path, {"Sec-Fetch-Site": "cross-site"}).status == 403     # a web page elsewhere
    assert raw_get(server, "/api/picture?path=" + urllib.parse.quote(str(tmp_path / "no.png"))).status == 404
    assert raw_get(server, "/api/picture?path=config.yaml").status == 404


def test_build_from_the_review_page(server, monkeypatch):
    R.new_short("a", "all", hint=False)
    R.new_short("b", "all", hint=False)
    go = threading.Event()

    def fake_build(name):
        log(f"Building {name}: 1 cuts, style vertical-1080p")
        p = Progress(3)
        p.step()
        go.wait(10)
        R.video(name).write_bytes(b"mp4")
        return R.video(name)

    monkeypatch.setattr(H.B, "build_short", fake_build)
    st, res = call(server + "short/a/api/build", {})
    assert st == 200 and res["job"]["state"] == "running" and res["built"] is None
    wait_until(lambda: call(server + "short/a/api/build")[1]["job"]["progress"], what="progress")
    st, res = call(server + "short/a/api/build", {})               # again while it builds
    assert st == 409 and res["error"] == "Building a is still running"
    go.set()
    res = wait_until(lambda: (r := call(server + "short/a/api/build")[1])["job"]["state"] == "done" and r, what="build")
    assert res["job"]["result"] == {"file": str(R.video("a"))} and res["video"].startswith("/media/shorts/a/a.mp4")
    st, state = call(server + "short/a/api/state")
    assert state["short"] == "a" and state["built"]["size"] == 3 and state["video"] == res["video"]


@pytest.fixture
def slow_builds(monkeypatch):
    """Builds that wait for finish(name), which returns once that build has ended; `ran` is the
    order they ran in. A short called "bad" fails."""
    class Builds:
        ran: list = []
        gates: dict = {}

        def build(self, name):
            self.ran.append(name)
            assert self.gates.setdefault(name, threading.Event()).wait(10)
            if name == "bad":
                raise RuntimeError("no such font")
            R.video(name).write_bytes(b"mp4")
            return R.video(name)

        def finish(self, name):
            job = H.JOBS.builds[name]
            self.gates.setdefault(name, threading.Event()).set()
            wait_until(lambda: job.state in ("done", "failed"), what=f"the build of {name}")

    b = Builds()
    b.ran, b.gates = [], {}
    monkeypatch.setattr(H.B, "build_short", b.build)
    yield b
    for name in ("a", "b", "c", "bad"):
        b.gates.setdefault(name, threading.Event()).set()


def builds(server) -> dict:
    return {n: (j["state"], j["position"]) for n, j in call(server + "api/home")[1]["builds"].items()}


def test_builds_wait_in_line(server, slow_builds):
    for n in ("a", "bad", "b", "c"):
        R.new_short(n, "all", hint=False)
        st, res = call(server + f"short/{n}/api/build", {})
        assert st == 200 and res["job"]["state"] == ("running" if n == "a" else "waiting")
    assert builds(server) == {"a": ("running", 0), "bad": ("waiting", 1), "b": ("waiting", 2), "c": ("waiting", 3)}
    assert call(server + "short/b/api/build", {})[1]["job"]["position"] == 2     # asked twice: keeps its place

    st, res = call(server + "short/b/api/build-cancel", {})                       # Don't build
    assert (st, res["job"]) == (200, None)
    assert builds(server) == {"a": ("running", 0), "bad": ("waiting", 1), "c": ("waiting", 2)}
    slow_builds.finish("a")
    assert builds(server) == {"a": ("done", 0), "bad": ("running", 0), "c": ("waiting", 1)}
    slow_builds.finish("bad")                                        # one that fails doesn't hold up the next
    assert builds(server)["c"] == ("running", 0)
    slow_builds.finish("c")
    assert slow_builds.ran == ["a", "bad", "c"]
    assert call(server + "api/home")[1]["builds"]["bad"]["error"] == "no such font"   # still said later
    assert not H.JOBS.running() and not H.JOBS.waiting


def test_exports_wait_in_line_with_the_builds(server, slow_builds, monkeypatch):
    ran = []
    monkeypatch.setattr(H.EX, "export", lambda name, kind: ran.append((name, kind)) or {"file": "cuts", "files": 1, "left_out": [], "tracks": ""})
    for n in ("a", "b"):
        R.new_short(n, "all", hint=False)

    def of(name):
        return {k: x["job"] and (x["job"]["state"], x["job"]["position"]) for k, x in call(server + f"short/{name}/api/build")[1]["exports"].items()}
    call(server + "short/a/api/build", {})
    assert of("a") == {"resolve": None, "cuts": None}
    st, res = call(server + "short/a/api/export", {"kind": "resolve"})         # behind its own build
    assert st == 200 and res["exports"]["resolve"]["job"]["state"] == "waiting" and res["job"]["state"] == "running"
    call(server + "short/b/api/build", {})
    call(server + "short/b/api/export", {"kind": "cuts"})
    call(server + "short/a/api/export", {"kind": "cuts"})
    call(server + "short/a/api/export", {"kind": "resolve"})                   # asked twice: keeps its place
    assert of("a") == {"resolve": ("waiting", 1), "cuts": ("waiting", 4)} and of("b")["cuts"] == ("waiting", 3)
    assert builds(server)["b"] == ("waiting", 2)
    assert call(server + "api/home")[1]["exporting"]["a"]["kind"] == "resolve"

    st, res = call(server + "short/a/api/export-cancel", {"kind": "cuts"})      # Don't export: the other stays
    assert (st, res["exports"]["cuts"]["job"], res["exports"]["resolve"]["job"]["position"]) == (200, None, 1)
    assert call(server + "short/a/api/export", {"kind": "../x"})[0] == 409
    call(server + "short/b/api/build-cancel", {})
    why = "b is waiting to be exported; press Don't export first"
    assert call(server + "api/delete-short", {"short": "b"}) == (409, {"error": why})
    assert call(server + "api/rename-short", {"short": "b", "name": "z"}) == (409, {"error": why})

    slow_builds.finish("a")
    wait_until(lambda: of("b")["cuts"] == ("done", 0), what="the exports")
    assert ran == [("a", "resolve"), ("b", "cuts")] and call(server + "api/home")[1]["exporting"] == {}
    assert call(server + "api/rename-short", {"short": "b", "name": "z"})[0] == 200
    assert of("z")["cuts"] is None                     # what it said was of files under the old name


def test_nothing_else_starts_between_two_builds(jobs):
    """While builds wait, an update, a clean-up or going back to a backup is refused throughout."""
    seen, go = [], threading.Event()

    def build(job):
        go.wait(10)
        seen.append(jobs.running())

    line = [jobs.start("build", f"Building {n}", build, short=str(n), line=True) for n in range(30)]
    idle = []

    def watch():
        while line[-1].state != "done":
            with jobs.lock:
                if not jobs.running() and line[-1].state != "done":
                    idle.append(1)

    t = threading.Thread(target=watch)
    t.start()
    go.set()
    t.join(10)
    assert seen == [True] * 30 and idle == [] and not t.is_alive()


def test_leaving_the_line_brings_back_the_build_before(server, slow_builds):
    for n in ("a", "bad"):
        R.new_short(n, "all", hint=False)
    call(server + "short/bad/api/build", {})
    slow_builds.finish("bad")
    call(server + "short/a/api/build", {})
    assert call(server + "short/bad/api/build", {})[1]["job"]["state"] == "waiting"
    job = call(server + "short/bad/api/build-cancel", {})[1]["job"]
    assert (job["state"], job["error"]) == ("failed", "no such font")
    assert call(server + "short/bad/api/build-cancel", {})[0] == 200               # not in line: nothing to do


def test_a_short_in_line_can_be_changed_but_not_deleted_or_renamed(server, slow_builds):
    for n in ("a", "b"):
        R.new_short(n, "all", hint=False)
        call(server + f"short/{n}/api/build", {})
    why = "b is waiting to be built; press Don't build first"
    assert call(server + "api/delete-short", {"short": "b"}) == (409, {"error": why})
    assert call(server + "api/rename-short", {"short": "b", "name": "z"}) == (409, {"error": why})
    assert call(server + "short/b/api/rename", {"name": "z"}) == (409, {"error": why})
    assert call(server + "short/b/api/style", {"style": "vertical-4k"})[0] == 200   # it builds as it is by then
    call(server + "short/b/api/build-cancel", {})
    assert call(server + "api/rename-short", {"short": "b", "name": "z"})[0] == 200


def test_change_a_shorts_style_from_the_review_page(server, monkeypatch):
    R.new_short("a", "all", hint=False)
    f = R.short_dir("a") / "recipe.yaml"
    st, state = call(server + "short/a/api/state")
    assert state["style"] == "vertical-1080p" and {s["name"] for s in state["styles"]} >= {"vertical-2k", "vertical-4k"}

    st, res = call(server + "short/a/api/style", {"style": "nope"})
    assert st == 400 and res["error"] == "No style 'nope' in styles/"
    assert call(server + "short/a/api/style", {"style": "../recipes/all"})[0] == 400

    # The style line changes; the rest of the file, comments too, stays as it was.
    before = f.read_text(encoding="utf-8")
    assert call(server + "short/a/api/style", {"style": "VERTICAL-4K"}) == (200, {"ok": True, "style": "vertical-4k"})
    after = f.read_text(encoding="utf-8")
    assert after == before.replace("style: vertical-1080p", "style: vertical-4k")
    assert "# a style in styles/" in after and R.load_yaml(f)["style"] == "vertical-4k"
    assert call(server + "short/a/api/state")[1]["style"] == "vertical-4k"

    # A built short is out of date once its style changes.
    R.video("a").write_bytes(b"mp4")
    earlier = time.time() - 60
    os.utime(f, (earlier, earlier))
    assert R.built("a")["stale"] is False
    call(server + "short/a/api/style", {"style": "vertical-2k"})
    assert R.built("a")["stale"] is True

    # A short made with a retired style shows the style it builds with.
    f.write_text(after.replace("style: vertical-4k", "style: shorts-plain"), encoding="utf-8")
    assert call(server + "short/a/api/state")[1]["style"] == "vertical-1080p"
    # A recipe without a style line gets one.
    f.write_text("kills_min: 1\n", encoding="utf-8")
    call(server + "short/a/api/style", {"style": "vertical-2k"})
    assert f.read_text(encoding="utf-8") == "kills_min: 1\nstyle: vertical-2k\n"

    # Not while it builds: the build read the old style, and its video would look current.
    go = threading.Event()

    def fake_build(name):
        go.wait(10)
        R.video(name).write_bytes(b"mp4")
        return R.video(name)

    monkeypatch.setattr(H.B, "build_short", fake_build)
    call(server + "short/a/api/build", {})
    st, res = call(server + "short/a/api/style", {"style": "vertical-4k"})
    assert st == 409 and res["error"] == "Wait until the build has finished"
    assert call(server + "short/a/api/style_changes", {"changes": {"output": {"fps": 30}}})[0] == 409
    assert call(server + "short/a/api/style_save_as", {"name": "x"})[0] == 409
    go.set()
    wait_until(lambda: call(server + "short/a/api/build")[1]["job"]["state"] == "done", what="build")
    assert R.load_yaml(f)["style"] == "vertical-2k"


def test_a_shorts_own_style_changes(server):
    R.new_short("a", "all", hint=False)
    url = server + "short/a/api/"
    R.video("a").write_bytes(b"mp4")
    earlier = time.time() - 60
    for f in ("recipe.yaml", "cutlist.csv"):
        os.utime(R.short_dir("a") / f, (earlier, earlier))
    assert R.built("a")["stale"] is False

    st, res = call(url + "style_changes", {"changes": {"transition": {"type": "fade", "duration": 1}}})
    assert (st, res["default_transition"], res["transition_duration"]) == (200, "fade:1", 1.0)
    assert R.built("a")["stale"] is True
    state = call(url + "state")[1]
    assert state["default_transition"] == "fade:1" and state["own_style"]["data"]["transition"]["type"] == "fade"
    assert state["own_style"]["base"]["transition"]["type"] == "cut"

    st, res = call(url + "style_changes", {"changes": {"output": {"width": 1081}}})
    assert (st, res["error"]) == (400, "Width and height must be even numbers")
    assert call(url + "style_save_as", {"name": "no spaces"})[0] == 400
    assert call(url + "style_save_as", {"name": "faded"}) == (200, {"ok": True, "style": "faded"})
    state = call(url + "state")[1]
    assert state["style"] == "faded" and state["own_style"]["base"] == state["own_style"]["data"]


def test_open_folder_shows_the_built_video(server, monkeypatch):
    R.new_short("a", "all", hint=False)
    opened = []
    monkeypatch.setattr(H, "open_folder", lambda folder, select=None: opened.append((folder, select)))
    assert call(server + "short/a/api/open", {}) == (200, {"ok": True})
    assert call(server + "api/open", {"short": "a"}) == (200, {"ok": True})
    assert call(server + "api/open", {"short": "../.."})[0] == 404
    assert opened == [(R.short_dir("a"), R.video("a"))] * 2


def test_a_thumbnail_is_saved_in_the_shorts_folder(server, monkeypatch):
    import base64
    R.new_short("a", "all", hint=False)
    opened, url = [], server + "short/a/api/"
    monkeypatch.setattr(H, "open_folder", lambda folder, select=None: opened.append((folder, select)))
    jpeg = b"\xff\xd8 a picture"
    assert call(url + "thumbnail-file", {"jpeg": base64.b64encode(jpeg).decode()}) == (200, {"ok": True, "file": "a-thumbnail.jpg"})
    assert R.thumbnail_file("a").read_bytes() == jpeg
    for bad in ({}, {"jpeg": 3}, {"jpeg": "?"}, {"jpeg": base64.b64encode(b"<html>").decode()}):
        assert call(url + "thumbnail-file", bad)[0] == 400
    assert R.thumbnail_file("a").read_bytes() == jpeg
    assert call(server + "short/b/api/thumbnail-file", {"jpeg": base64.b64encode(jpeg).decode()})[0] == 404
    assert not R.short_dir("b").exists()
    assert call(url + "open", {"thumbnail": True})[0] == 200
    assert opened == [(R.short_dir("a"), R.short_dir("a") / "a-thumbnail.jpg")]


def test_delete_a_short_from_the_page(server):
    R.new_short("a", "all", hint=False)
    R.new_short("b", "all", hint=False)
    R.video("a").write_bytes(b"mp4")
    moments = (ROOT / "moments.csv").read_bytes()
    assert call(server + "api/library")[1]["deletes_to"] == "shorts/.deleted"   # the tests: BF6_RECYCLE=0

    # The tests set BF6_RECYCLE=0: the folder moves to shorts/.deleted/ instead of the Recycle Bin.
    st, res = call(server + "api/delete-short", {"short": "a"})
    assert st == 200 and res["ok"] is True and res["name"] == "a" and res["where"].startswith("shorts/.deleted/a-")
    assert not R.short_dir("a").exists()
    first, gone = res["where"], ROOT / res["where"]
    assert (gone / "recipe.yaml").is_file() and (gone / "a.mp4").read_bytes() == b"mp4"
    assert [s["name"] for s in call(server + "api/library")[1]["shorts"]] == ["b"]   # .deleted is no short
    assert (ROOT / "moments.csv").read_bytes() == moments                            # moments untouched
    assert call(server + "short/a/api/state")[0] == 404

    st, res = call(server + "api/delete-short", {"short": "a"})
    assert st == 404 and res["error"] == "no short 'a'"
    for bad in ("", "..", "../b", "b/../b", "b\\", "./b", "B" if sys.platform == "win32" else "b/", "b.", "b ",
                ".deleted", str(R.short_dir("b")), str(R.short_dir("b").resolve()), None, ["b"], {"b": 1}, 3):
        assert call(server + "api/delete-short", {"short": bad})[0] == 404, bad
    assert R.short_dir("b").is_dir()

    # A second short of the same name, deleted the same second, gets a folder of its own.
    R.new_short("a", "all", hint=False)
    st, again = call(server + "api/delete-short", {"short": "a"})
    assert st == 200 and again["where"] != first
    assert len(list((ROOT / "shorts" / ".deleted").glob("a-*"))) == 2


def test_a_short_isnt_deleted_while_it_builds(server, monkeypatch):
    R.new_short("a", "all", hint=False)
    R.new_short("b", "all", hint=False)
    go = threading.Event()

    def fake_build(name):
        go.wait(10)
        R.video(name).write_bytes(b"mp4")
        return R.video(name)

    monkeypatch.setattr(H.B, "build_short", fake_build)
    call(server + "short/a/api/build", {})
    st, res = call(server + "api/delete-short", {"short": "a"})
    assert st == 409 and res["error"] == "a is building; wait until it's done"
    assert R.short_dir("a").is_dir()
    assert call(server + "api/delete-short", {"short": "b"})[0] == 200    # another short can go
    go.set()
    wait_until(lambda: call(server + "short/a/api/build")[1]["job"]["state"] == "done", what="build")
    assert call(server + "api/delete-short", {"short": "a"})[0] == 200
    R.new_short("a", "all", hint=False)                                  # a new 'a' has no old build
    assert call(server + "short/a/api/build")[1]["job"] is None


def test_rename_a_short(server, monkeypatch):
    R.new_short("a", "all", hint=False)
    R.new_short("b", "all", hint=False)
    monkeypatch.setattr(H.B, "build_short", lambda name: (R.video(name).write_bytes(b"mp4"), R.video(name))[1])
    call(server + "short/a/api/build", {})
    wait_until(lambda: call(server + "short/a/api/build")[1]["job"]["state"] == "done", what="build")
    before = R.built("a")

    for bad, why in (("", "can't be"), ("../x", "can't be"), (None, "can't be"), ("b", "already a short called 'b'")):
        st, res = call(server + "api/rename-short", {"short": "a", "name": bad})
        assert st == 400 and why in res["error"], bad
    for unknown in ("nope", "..", None, ["a"]):
        assert call(server + "api/rename-short", {"short": unknown, "name": "c"})[0] == 404

    st, res = call(server + "api/rename-short", {"short": "a", "name": " Friday night "})
    assert (st, res) == (200, {"ok": True, "name": "Friday night", "url": "/short/Friday%20night/"})
    after = R.built("Friday night")
    assert not R.short_dir("a").exists() and not (R.short_dir("Friday night") / "a.mp4").exists()
    assert (after["mtime"], after["stale"]) == (before["mtime"], before["stale"])
    job = call(server + "short/Friday%20night/api/build")[1]["job"]           # its last build goes along
    assert job["state"] == "done" and job["short"] == "Friday night"
    assert call(server + "short/a/api/state")[0] == 404

    assert call(server + "short/Friday%20night/api/rename", {"name": "friday night"})[1]["name"] == "friday night"
    assert {p.name for p in (ROOT / "shorts").iterdir()} == {"friday night", "b"}      # only the case changed
    assert R.video("friday night").name in {p.name for p in R.short_dir("friday night").iterdir()}
    assert call(server + "short/b/api/rename", {"name": "b"})[0] == 200                # the same name


def test_a_short_isnt_renamed_while_it_builds(server, monkeypatch):
    R.new_short("a", "all", hint=False)
    go = threading.Event()
    monkeypatch.setattr(H.B, "build_short", lambda name: go.wait(10))
    call(server + "short/a/api/build", {})
    st, res = call(server + "api/rename-short", {"short": "a", "name": "b"})
    assert st == 409 and res["error"] == "a is building; wait until it's done"
    go.set()


def test_a_rename_that_fails_changes_nothing(data, monkeypatch):
    R.new_short("a", "all", hint=False)
    R.video("a").write_bytes(b"mp4")
    real = os.rename

    def rename(src, dst):
        if str(src).endswith(".mp4"):
            raise PermissionError("in use")
        real(src, dst)

    monkeypatch.setattr(R.os, "rename", rename)
    monkeypatch.setattr(R._move, "__defaults__", (0.0,))
    with pytest.raises(SystemExit, match="open in another program"):
        R.rename("a", "b")
    assert R.video("a").read_bytes() == b"mp4" and not R.short_dir("b").exists()


def test_deleting_uses_the_recycle_bin_on_windows(data, monkeypatch):
    R.new_short("a", "all", hint=False)
    binned = []
    monkeypatch.delenv("BF6_RECYCLE", raising=False)
    monkeypatch.setattr(R.sys, "platform", "win32")
    monkeypatch.setattr(R, "recycle", lambda p: (binned.append(p), shutil.rmtree(p)))
    assert R.deletes_to() == "the Recycle Bin"
    assert R.trash(R.short_dir("a")) == "the Recycle Bin"
    assert binned == [R.short_dir("a")] and not R.short_dir("a").exists()
    assert not (ROOT / "shorts" / ".deleted").exists()


def test_a_short_that_the_recycle_bin_cant_take_is_kept_in_the_tools_folder(data, monkeypatch):
    """On a network drive Windows deleted it for good, and the page said it was in the Recycle Bin."""
    R.new_short("a", "all", hint=False)
    monkeypatch.delenv("BF6_RECYCLE", raising=False)
    monkeypatch.setattr(R.sys, "platform", "win32")

    def no_bin(folder):
        raise R.NoBin("N: is a network drive")
    monkeypatch.setattr(R, "recycle", no_bin)
    where = R.trash(R.short_dir("a"))
    assert where.startswith("shorts/.deleted/a-") and (ROOT / where / "recipe.yaml").is_file()


def test_a_failed_delete_keeps_the_short(server, monkeypatch):
    R.new_short("a", "all", hint=False)

    def fail(folder):
        raise OSError("The Recycle Bin said no (error 0x78)")

    monkeypatch.setattr(R, "trash", fail)
    st, res = call(server + "api/delete-short", {"short": "a"})
    assert st == 500 and "The Recycle Bin said no" in res["error"]
    assert [s["name"] for s in call(server + "api/library")[1]["shorts"]] == ["a"]


def test_a_deleted_shorts_review_page_says_so(server):
    # The page loads (it says the short is gone); its requests answer 404 with no_short.
    r = raw_get(server, "/short/gone/")
    assert r.status == 200 and b"<title>Short \xc2\xb7 bf6-shorts</title>" in r.read()
    for path, body in (("short/gone/api/state", None), ("short/gone/api/build", None), ("short/gone/api/accept", {})):
        st, res = call(server + path, body)
        assert st == 404 and res == {"error": "no short 'gone'", "no_short": True}, path
    assert raw_get(server, "/short/..%2Fconfig.yaml/").status == 404


# ---------------------------------------------------------------- routes
def test_routes(server):
    R.new_short("demo", "all", hint=False)
    assert raw_get(server, "/short/demo").getheader("Location") == "/short/demo/"
    assert raw_get(server, "/kills?weapon=M4A1").getheader("Location") == "/kills/?weapon=M4A1"
    assert raw_get(server, "/presets").getheader("Location") == "/presets/"
    for path, marker in (("/", b"<title>bf6-shorts</title>"), ("/short/demo/", b"<title>Short \xc2\xb7 bf6-shorts</title>"),
                         ("/kills/", b"<title>Kills \xc2\xb7 bf6-shorts</title>"), ("/presets/", b"<title>Recipes and styles \xc2\xb7 bf6-shorts</title>")):
        r = raw_get(server, path)
        assert r.status == 200 and marker in r.read()
    assert call(server + "short/nope/api/state")[0] == 404
    assert call(server + "short/demo/api/frobnicate", {})[0] == 404
    st, ping = call(server + "api/ping")
    assert ping == {"app": "bf6-shorts", "root": str(ROOT), "version": "dev"}


def test_media_only_from_work_icons_and_shorts(server):
    assert raw_get(server, "/media/config.yaml").status == 403
    assert raw_get(server, "/media/work/../config.yaml").status == 403
    assert raw_get(server, "/media/work/previews/..%2F..%2Fconfig.yaml").status == 403
    r = raw_get(server, "/media/work/previews/c1_1000.mp4", {"Range": "bytes=2-5"})
    assert (r.status, r.getheader("Content-Range"), r.read()) == (206, "bytes 2-5/10", b"2345")
    r = raw_get(server, "/media/work/previews/c1_1000.mp4", {"Range": "bytes=-3"})
    assert (r.status, r.read()) == (206, b"789")


def test_only_this_computers_pages_can_use_it(server):
    host, port = server.split("//")[1].rstrip("/").split(":")
    c = http.client.HTTPConnection(host, int(port), timeout=10)
    c.request("GET", "/api/home", headers={"Host": f"evil.example:{port}"})   # DNS rebinding
    assert c.getresponse().status == 403
    c = http.client.HTTPConnection(host, int(port), timeout=10)
    c.request("POST", "/api/analyse", body='{"mode": "redetect"}', headers={"Content-Type": "text/plain"})
    r = c.getresponse()
    assert r.status == 415 and json.load(r) == {"error": "send JSON"}
    assert H.JOBS.current == {}
    assert raw_get(server, "/api/ping", {"Host": f"localhost:{port}"}).status == 200


def test_a_refused_post_gets_its_answer_whatever_it_sent(server):
    host, port = server.split("//")[1].rstrip("/").split(":")
    c = http.client.HTTPConnection(host, int(port), timeout=10)     # unread, this much resets the connection anywhere
    c.request("POST", "/api/analyse", body=b"x" * 20_000_000, headers={"Content-Type": "text/plain"})
    assert c.getresponse().status == 415


@pytest.mark.parametrize("body", [b'{"mode": ', b"\xff\xfe", b'["mode"]', b'"new"'])
def test_a_post_that_is_no_json_object_gets_an_answer(server, body):
    """The connection was closed without one."""
    host, port = server.split("//")[1].rstrip("/").split(":")
    c = http.client.HTTPConnection(host, int(port), timeout=10)
    c.request("POST", "/api/analyse", body=body, headers={"Content-Type": "application/json"})
    r = c.getresponse()
    assert r.status == 400 and json.load(r) == {"error": "send a JSON object"}
    assert H.JOBS.current == {}


@pytest.mark.parametrize("gone", ["deleted", "renamed"])
def test_a_page_left_open_for_a_short_cannot_change_the_next_one_of_that_name(data, jobs, server, monkeypatch, gone):
    R.new_short("night", "all", hint=False)
    seen = call(server + "short/night/api/state")[1].get("changes", 0)
    if gone == "deleted":
        monkeypatch.setattr(R, "trash", lambda d: (shutil.rmtree(d), "the bin")[1])
        H.delete_short("night")
    else:
        H.rename_short("night", "evening")
    R.new_short("night", "all", hint=False)
    st, got = call(server + "short/night/api/cutlist", {"items": [], "seen": seen})
    assert st == 409 and got["error"] == "Not saved: another short got this name meanwhile"


def test_an_automation_replaces_a_short_that_is_being_built(data, jobs, monkeypatch):
    """Its build stops, and a review page that is open can't save its old cuts over the new short's."""
    from bf6 import review as RV
    R.new_short("night", "all", hint=False)

    def build(name):
        while not util.working.stop.asked:
            time.sleep(0.01)
        raise util.Stopped
    monkeypatch.setattr(H.B, "build_short", build)
    job = H.start_build("night")
    wait_until(lambda: job.state == "running", what="the build")
    changes = RV.changes("night")[0]
    H.replace_short("night")
    assert job.state == "stopped" and not R.short_dir("night").exists() and RV.changes("night")[0] > changes
    H.replace_short("night")                      # gone already


def test_no_automation_runs_while_it_updates(server, jobs):
    jobs.blocked = "Restarting with the new version ..."
    assert call(server + "auto/api/run", {"id": "x"}) == (409, {"error": "Restarting with the new version ..."})
    assert not H.AUTO.ready()
    jobs.blocked = ""
    assert call(server + "auto/api/run", {"id": "x"}) == (400, {"error": "That automation is gone"})


def test_every_page_has_the_favicon(server):
    for path in ("/favicon.svg", "/favicon.ico"):   # the pages link the .svg; browsers ask for .ico unprompted
        r = raw_get(server, path)
        assert (r.status, r.getheader("Content-Type")) == (200, "image/svg+xml")
        assert r.read() == (H.WEB / "favicon.svg").read_bytes()
    assert call(server + "api/new", {"name": "fav", "recipe": "all"})[0] == 200
    pages = {"/": "home.html", "/short/fav/": "review.html", "/kills/": "kills.html", "/presets/": "presets.html",
             "/stats/": "stats.html", "/disk/": "disk.html", "/weapons/": "weapons.html", "/auto/": "auto.html"}
    assert sorted(pages.values()) == sorted(f.name for f in H.WEB.glob("*.html") if not f.name.startswith("phone"))   # a new page: add it here
    for path in pages:
        r = raw_get(server, path)
        html = r.read()
        assert r.status == 200 and b'<link rel="icon" href="/favicon.svg" type="image/svg+xml">' in html, path
        assert b'<script src="/keys.js"></script>' in html and b"Keys.list(" in html, path      # `?`: the page's keys
    r = raw_get(server, "/keys.js")
    assert (r.status, r.getheader("Content-Type")) == (200, "text/javascript; charset=utf-8")


def test_status(server):
    st, s = call(server + "api/home")
    assert st == 200 and s["app"] == "bf6-shorts" and s["url"] == server
    assert s["config"]["problem"] == "" and s["jobs"] == {"analyse": None, "build": None, "update": None, "upload": None, "speech": None, "titles": None}
    assert s["update"]["available"] is None and "git pull" in s["update"]["note"]
    log("one more line")
    st, s2 = call(server + f"api/home?log={s['log_seq']}")
    assert [l["text"] for l in s2["log"]] == ["one more line"]


def test_kill_review_through_the_home_server(server):
    from test_kill_review import make_lib
    make_lib(ROOT)
    st, res = call(server + "kills/api/kills")
    assert len(res["kills"]) == 6
    st, res = call(server + "kills/api/decide", {"key": "c1@10.00", "weapon": "SCW-10"})
    assert st == 200 and res["weapon"] == "SCW-10"
    st, res = call(server + "kills/api/kills?weapon=M4A1")
    assert res["title"] == "All M4A1 kills" and [k["key"] for k in res["kills"]] == ["c1@5.00"]


# ---------------------------------------------------------------- start and update
def test_a_second_start_opens_the_first(server, monkeypatch):
    opened = []
    monkeypatch.setattr(H.webbrowser, "open", opened.append)
    port = int(server.rstrip("/").rsplit(":", 1)[1])
    assert H.serve(port, path="/short/demo/", open_browser=True) == 0
    assert opened == [server + "short/demo/"]


def test_update_from_the_page_installs_and_hands_over(data, jobs, monkeypatch):
    monkeypatch.setattr(H, "FROZEN", True)
    monkeypatch.setattr(U, "current", lambda: "v0.5.0")
    monkeypatch.setattr(H, "_latest", {"tag": "v0.6.0", "page": "https://example.invalid/notes"})
    assert H.update_status() == {"current": "v0.5.0", "available": "v0.6.0", "can_check": True,
                                 "page": "https://example.invalid/notes", "note": ""}
    installed, handed = [], []
    monkeypatch.setattr(U, "install", lambda info: installed.append(info["tag"]))
    monkeypatch.setattr(U, "run_new", lambda argv: handed.append(argv) or 0)
    monkeypatch.setattr(H, "check_update", lambda: None)   # never GitHub, nor the install's work/
    result = {}
    t = threading.Thread(target=lambda: result.update(code=H.serve(0, open_browser=False, analyse=False)),
                         daemon=True)
    old = H.SERVER
    t.start()
    srv = wait_until(lambda: H.SERVER is not old and H.SERVER, what="the server")
    try:
        port = srv.server_address[1]
        st, job = call(srv.url + "api/update", {})
        assert st == 200 and job["title"] == "Updating to v0.6.0"
        t.join(10)
    finally:
        if t.is_alive():
            srv.shutdown()
            t.join(10)
        H.SERVER = old
    assert installed == ["v0.6.0"] and result == {"code": 0}
    assert handed == [["home", "--no-browser", "--port", str(port)]]
    with pytest.raises(H.Refused, match="Restarting"):
        jobs.start("analyse", "Analyzing new clips", lambda job: None)


def test_check_for_updates_asks_github_right_away(server, monkeypatch, tmp_path):
    st, res = call(server + "api/check-update", {})
    assert st != 200 and "git pull" in res["error"]                      # from source
    monkeypatch.setattr(H, "FROZEN", True)
    monkeypatch.setattr(U, "current", lambda: "v0.5.0")
    monkeypatch.setattr(H, "_latest", {})
    monkeypatch.setattr(U, "CHECK_FILE", tmp_path / "update-check.json")
    U.CHECK_FILE.write_text(json.dumps({"tag": "v0.5.0", "checked": time.time(), "declined": "v0.4.0"}))
    release = {"tag": "v0.5.0", "url": "", "size": 0, "sha256": "", "page": "https://example.invalid/notes"}
    monkeypatch.setattr(U, "latest", lambda timeout=15: dict(release))
    st, res = call(server + "api/check-update", {})
    assert st == 200 and res["available"] is None
    release["tag"] = "v0.6.0"                                            # out since the check just now
    st, res = call(server + "api/check-update", {})
    assert st == 200 and res["available"] == "v0.6.0" and H.update_status() == res
    saved = json.loads(U.CHECK_FILE.read_text())
    assert saved["tag"] == "v0.6.0" and saved["declined"] == "v0.4.0"

    def offline(timeout=15):
        raise OSError("no network")

    monkeypatch.setattr(U, "latest", offline)
    st, res = call(server + "api/check-update", {})
    assert st != 200 and "Could not reach GitHub" in res["error"]
    assert H.update_status()["available"] == "v0.6.0"                    # still known


def test_release_notes(server, monkeypatch):
    def offline():
        raise OSError("no network")

    monkeypatch.setattr(H, "_notes", {})
    monkeypatch.setattr(U, "releases", offline)
    st, res = call(server + "api/release-notes")
    assert st != 200 and "Could not get the release notes" in res["error"]
    notes = [{"tag": "v0.6.0", "date": "2026-12-18", "notes": "- new", "page": ""}]
    asked = []
    monkeypatch.setattr(U, "releases", lambda: asked.append(1) or notes)
    for _ in range(2):
        assert call(server + "api/release-notes") == (200, {"current": "dev", "releases": notes})
    assert len(asked) == 1                                               # kept for a while
    H._notes["at"] = 0
    monkeypatch.setattr(U, "releases", offline)
    assert call(server + "api/release-notes")[1]["releases"] == notes    # those read before


def test_an_open_home_page_checks_again_until_an_update_installs(jobs, monkeypatch):
    checks = []

    def check():
        checks.append(1)
        if len(checks) == 1:
            raise PermissionError("work/ is read-only")                  # doesn't end the checking
        if len(checks) == 3:
            jobs.blocked = "Restarting with the new version ..."

    monkeypatch.setattr(H, "check_update", check)
    monkeypatch.setattr(H, "LOOK_EVERY", 0)
    t = threading.Thread(target=H.keep_checking, daemon=True)
    t.start()
    t.join(10)
    assert not t.is_alive() and len(checks) == 3


def test_update_refused_from_source_or_when_up_to_date(monkeypatch):
    with pytest.raises(H.Refused, match="git pull"):
        H.start_update()
    monkeypatch.setattr(H, "FROZEN", True)
    monkeypatch.setattr(U, "current", lambda: "v0.6.0")
    monkeypatch.setattr(H, "_latest", {"tag": "v0.6.0"})
    with pytest.raises(H.Refused, match="latest version"):
        H.start_update()


def test_double_click_opens_the_home_page(monkeypatch):
    called = []
    monkeypatch.setattr(run, "cmd_home", lambda argv: called.append(("home", argv)))
    monkeypatch.setattr(run, "cmd_analyse", lambda argv, ask=False: called.append(("analyse", argv)))
    monkeypatch.setitem(run.COMMANDS, "build", lambda argv: called.append(("build", argv)))
    for argv, ask in (([], True), ([], False), (["build", "x"], True), (["--stage", "4"], True)):
        monkeypatch.setattr(sys, "argv", ["run.py", *argv])
        run.main(ask=ask)
    assert called == [("home", []), ("analyse", []), ("build", ["x"]), ("analyse", ["--stage", "4"])]


def test_no_analyze_flag_and_its_old_spelling(monkeypatch):
    seen = []
    monkeypatch.setattr(H, "serve", lambda port, open_browser, analyse: seen.append(analyse) or 0)
    for argv in ([], ["--no-analyze"], ["--no-analyse"]):
        run.cmd_home(["--no-browser", *argv])
    assert seen == [True, False, False]


def test_stats_page_and_its_numbers(server):
    r = raw_get(server, "/stats")
    assert (r.status, r.getheader("Location")) == (302, "/stats/")
    code, s = call(server + "stats/api/stats")
    assert code == 200 and s["totals"]["moments"] == 3 and s["totals"]["best_moment"] == 5
    code, s = call(server + "stats/api/stats?days=3")
    assert code == 200 and s["totals"]["moments"] == 3   # data()'s clips have no date: nothing to cut


def test_a_change_made_while_the_short_builds_counts_as_changed(data, monkeypatch):
    """The video is written after the change, but doesn't have it."""
    from bf6 import build as B
    R.new_short("s", "all", hint=False)
    rows = [{"moment_id": "c1_1000", "in": 7, "out": 12}]
    R.save_cutlist("s", rows)
    seg = {"id": "c1_1000", "src": "", "in": 7.0, "out": 12.0, "kill_times": [10.0], "transition": "",
           "audio": [], "clip_gone": True, "file": ROOT / "cut.mp4"}
    monkeypatch.setattr(B, "plan_short", lambda name: {
        "recipe": {}, "style": {}, "segs": [seg], "extras": [], "skipped": [], "cutlist": rows})
    monkeypatch.setattr(B, "join_all", lambda *a: None)
    monkeypatch.setattr(B, "has_picture", lambda p: True)
    monkeypatch.setattr(B, "probe_duration", lambda p: 5.0)
    monkeypatch.setattr(B, "finish_audio", lambda src, dst, style: dst.write_bytes(b"mp4"))
    B.build_short("s")
    assert R.built("s")["stale"] is False

    def trimmed_meanwhile(src, dst, style):
        R.save_cutlist("s", [{**rows[0], "in": 8}])
        os.utime(R.short_dir("s") / "cutlist.csv", (time.time() - 5,) * 2)
        dst.write_bytes(b"mp4")
    monkeypatch.setattr(B, "finish_audio", trimmed_meanwhile)
    B.build_short("s")
    assert R.built("s")["stale"] is True
    R.save_cutlist("s", rows)                       # taken back: not what was built either way
    B.build_short("s")
    assert R.built("s")["stale"] is True
    monkeypatch.setattr(B, "finish_audio", lambda src, dst, style: dst.write_bytes(b"mp4"))
    B.build_short("s")
    assert R.built("s")["stale"] is False


def test_a_setting_that_makes_no_sense_leaves_out_that_file_only(data):
    """A typo in one recipe, or in one short's copy, and the home page listed nothing at all."""
    (ROOT / "recipes" / "typo.yaml").write_text("kills_min: three\n", encoding="utf-8")
    R.new_short("good", "all", hint=False)
    R.new_short("bad", "all", hint=False)
    (R.short_dir("bad") / "recipe.yaml").write_text("recorded: {from: yesterday}\n", encoding="utf-8")
    lib = H.library()
    names = [r["name"] for r in lib["recipes"]]
    assert "all" in names and "typo" not in names
    assert [s["name"] for s in lib["shorts"]] == ["good"]
    assert lib["unreadable"] == {
        "recipes": [{"name": "typo", "file": "typo.yaml", "why": "kills_min must be a whole number, not 'three'"}],
        "styles": [], "shorts": [{"name": "bad", "file": "recipe.yaml",
                                  "why": "recorded from must be a date, not 'yesterday'"}]}


@pytest.mark.parametrize("text, why", [
    (b"kills_min: 2\nweapons: [P90\norder: newest\n", "lines 2-3: "),       # the bracket is on line 2
    (b"kills_min: 2\nabout: a: b\n", "line 2: "),
    (b"kills_min: 2\n\tstyle: x\n", "line 2: "),
    (b"just some words\n", "not a list of settings"),
    (b"weapons: [\xff\xfe]\n", "it isn't saved as UTF-8 text"),
    (b"padding: 3\n", "padding must be settings in { }, not 3"),
    (b"padding: {after: two}\n", "padding after must be a number, not 'two'"),
    (b"recorded: {since: yesterday}\n", "recorded since must be a time like 18h, 3d or 2w, not 'yesterday'"),
])
def test_a_file_that_cant_be_read_says_why(data, text, why):
    """In plain words, with the line; the same for a recipe and a short's copy of one."""
    (ROOT / "recipes" / "typo.yaml").write_bytes(text)
    R.new_short("bad", "all", hint=False)
    (R.short_dir("bad") / "recipe.yaml").write_bytes(text)
    got = H.library()["unreadable"]
    (recipe,), (short,) = got["recipes"], got["shorts"]
    assert recipe["why"].startswith(why) and short["why"].startswith(why) and short["file"] == "recipe.yaml"
    listed = next(r for r in H.PR.listing()["recipes"] if r["name"] == "typo")      # to open and correct
    assert listed["why"] == recipe["why"]
    assert "typo.yaml can't be " in H.PR.read("recipe", "typo")["problem"]


def test_a_damaged_file_of_the_tools_own_stops_nothing(data, jobs):
    """In work/, and a short's timeline.json: made again, and until then as if it weren't there. The home page
    or every analysis failed on one, each time again."""
    from bf6 import disk, kills, upload, weapons
    R.new_short("s", "all", hint=False)
    R.video("s").write_bytes(b"0" * 10)
    for f in (H.STATE_JSON, weapons.GROUPS_JSON, kills.AUTO_JSON, R.short_dir("s") / "timeline.json"):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"\0" * 50)            # as a power cut leaves a file
    assert H.status()["last_analysis"] is None and kills.load() == []
    assert R.built("s")["size"] == 10 and upload.for_short("s")["from_video"] is False
    assert disk.scan() and H.KR.State(H.load_config(), None, None).queue == []


def test_a_style_with_a_mistake_is_named_and_so_are_the_shorts_that_use_it(data):
    R.new_short("mine", "all", style="vertical-4k", hint=False)
    f = ROOT / "styles" / "vertical-4k.yaml"
    f.write_text("output: {width: 2160\n", encoding="utf-8")
    lib = H.library()
    assert "vertical-4k" not in [s["name"] for s in lib["styles"]]
    (bad,) = lib["unreadable"]["styles"]
    assert bad["name"] == "vertical-4k" and bad["why"].startswith("lines 1-2: ")
    (card,) = lib["shorts"]                                       # still there: its style can be changed
    assert card["style_problem"].startswith("styles/vertical-4k.yaml can't be read: lines 1-2: ")
    f.unlink()
    assert H.library()["shorts"][0]["style_problem"] == "No style 'vertical-4k' in styles/"
    R.set_style("mine", "vertical-1080p")
    assert H.library()["shorts"][0]["style_problem"] == ""


def test_a_cut_list_with_a_mistake_doesnt_take_the_home_page_down(data):
    for name in ("good", "bad"):
        R.new_short(name, "all", hint=False)
        R.save_cutlist(name, [{"moment_id": "c1_1000", "in": 7, "out": 12, "transition": "fade:soon"}] * 2)
    lib = H.library()
    assert [s["length"] for s in lib["shorts"]] == [10, 10]      # a transition: the review page can put it right
    f = R.short_dir("bad") / "cutlist.csv"
    f.write_text(f.read_text(encoding="utf-8").replace("12.00", "end", 1), encoding="utf-8")
    lib = H.library()
    assert [s["name"] for s in lib["shorts"]] == ["good"]
    assert lib["unreadable"]["shorts"] == [{"name": "bad", "file": "cutlist.csv",
                                            "why": "cut 1: out must be a number, not 'end'"}]


def test_the_missing_previews_count_follows_the_files(data):
    """Previews are the last thing an analysis makes: no data file changes after them."""
    assert H.counts()["no_preview"] == 2
    time.sleep(0.02)
    (ROOT / "work" / "previews" / "c1_4000.mp4").write_bytes(b"mp4")
    assert H.counts()["no_preview"] == 1


def test_a_range_past_the_end_of_a_file_is_refused(server):
    ok = raw_get(server, "/media/work/previews/c1_1000.mp4", {"Range": "bytes=8-"})
    assert (ok.status, ok.getheader("Content-Range"), ok.read()) == (206, "bytes 8-9/10", b"89")
    r = raw_get(server, "/media/work/previews/c1_1000.mp4", {"Range": "bytes=10-"})
    assert (r.status, r.getheader("Content-Range")) == (416, "bytes */10")     # was: 206, "bytes 10-9/10"


def in_use(f: Path) -> bool:
    """Whether this process has the file open: Windows won't rename or replace it then."""
    if os.name == "nt":
        try:
            os.rename(f, f.with_suffix(".moved"))
        except PermissionError:
            return True
        os.rename(f.with_suffix(".moved"), f)
        return False
    return any(os.path.realpath(p) == str(f.resolve()) for p in Path("/proc/self/fd").iterdir())


def test_a_video_the_browser_has_paused_can_be_replaced(server):
    """A browser stops reading a video once it has enough of it ahead. The tool kept the file open
    until it went on, so on Windows building the short again failed at its last step."""
    f = R.video("s1")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"old!" * 5_000_000)
    r = raw_get(server, "/media/shorts/s1/s1.mp4")
    assert r.read(4) == b"old!"
    time.sleep(0.5)                                  # it has sent what the connection takes
    assert not in_use(f)
    f.with_suffix(".new").write_bytes(b"new!" * 5_000_000)
    os.replace(f.with_suffix(".new"), f)
    with pytest.raises(http.client.IncompleteRead) as e:
        r.read()
    assert b"new!" not in e.value.partial            # never half of one video and half of the other


def test_a_burst_of_requests_is_not_refused():
    """The weapons page asks for 100+ icons; reloading it leaves their connections waiting. Windows
    refuses one too many (then /keys.js didn't load, and the page did nothing); Linux lets it wait."""
    srv = H.Server(("127.0.0.1", 0), H.Handler)     # takes no connection yet, as when it's busy
    waiting = []
    try:
        for _ in range(60):
            waiting.append(socket.create_connection(srv.server_address, timeout=1))
    finally:
        for s in waiting:
            s.close()
        srv.server_close()
    assert len(waiting) == 60


def test_a_cancelled_build_never_was(server, monkeypatch):
    """Jobs.stop_build (the phone's Cancel): the build before it is the latest again, and the next one starts."""
    fail, clear = [True], []

    def build(name):
        if fail:
            fail.clear()
            raise RuntimeError("no such font")
        util.run([sys.executable, "-c", "import time; time.sleep(60)"])
    monkeypatch.setattr(H.B, "build_short", build)
    monkeypatch.setattr(H.B, "clear_unfinished", clear.append)
    for n in ("a", "b"):
        R.new_short(n, "all", hint=False)
    first = H.start_build("a")
    wait_until(lambda: first.state == "failed", what="the first build")
    job = H.start_build("a")
    H.start_build("b")
    wait_until(lambda: job.stop.program, what="its program")
    H.JOBS.stop_build("a")
    assert job.state == "stopped" and clear == ["a"]
    assert H.JOBS.builds["a"] is first and builds(server) == {"a": ("failed", 0), "b": ("running", 0)}
    H.JOBS.stop_build("b")
    assert builds(server) == {"a": ("failed", 0)} and not H.JOBS.running()
    H.JOBS.stop_build("b")                  # nothing to cancel
    done = H.start_build("a")
    wait_until(lambda: done.stop.program, what="its program")
    done.stop.too_late = True
    with pytest.raises(H.Refused, match="too late"):
        H.JOBS.stop_build("a")
    done.stop.too_late = False
    H.JOBS.stop_build("a")


def test_cancel_on_the_pcs_pages(server, monkeypatch):
    """A running build stops, and the next in line starts; when it's too late, the answer says so."""
    monkeypatch.setattr(H.B, "build_short", lambda name: util.run([sys.executable, "-c", "import time; time.sleep(60)"]))
    for n in ("a", "b"):
        R.new_short(n, "all", hint=False)
        call(server + f"short/{n}/api/build", {})
    a, b = H.JOBS.builds["a"], H.JOBS.builds["b"]
    wait_until(lambda: a.stop.program, what="its program")
    st, res = call(server + "short/a/api/build-cancel", {})
    assert (st, res["job"], a.state) == (200, None, "stopped")
    assert builds(server) == {"b": ("running", 0)}
    wait_until(lambda: b.stop.program, what="its program")
    b.stop.too_late = True
    assert call(server + "short/b/api/build-cancel", {}) == (409, {"error": "b is as good as built: too late to cancel"})
    assert b.state == "running"
    b.stop.too_late = False
    assert call(server + "short/b/api/build-cancel", {})[0] == 200 and builds(server) == {}


def test_a_page_from_before_an_update_loads_again(server):
    """Pages up to v0.12.0 load again after they saw an update end and then another version. One that was
    open while the tool was updated is given both, whatever it saw before (reload_old_page)."""
    for seen in ({"id": 7, "state": "running"}, None):       # it saw the update run, or was asleep in the background
        version, restarting, reloads_after = "v0.11.0", None, None
        for n in range(1, 5):                                # poll() and finished() of those pages
            st, s = call(server + "api/home?log=12")
            assert st == 200 and s["version"].strip() == H.U.current()
            version = s["version"]
            if restarting and version != restarting:
                reloads_after = n
                break
            j = s["jobs"]["update"]
            if j and seen and (seen["id"] != j["id"] or seen["state"] == "running") and j["state"] == "done":
                restarting = version
            seen = j and {"id": j["id"], "state": j["state"]}
        assert reloads_after and reloads_after <= 3
    for path in ("api/home", "api/home?reloads=1&log=0", "api/home?reloads=1&log=12", "api/home?log=0"):   # this version's page
        s = call(server + path)[1]
        assert s["version"] == H.U.current() and not s["jobs"]["update"]
