"""Naming kills on the review-kills page: look-alikes named from a confirmed icon, list order,
and stage 3 leaving unnamed kills to that page instead of asking in the terminal."""
from __future__ import annotations

import shutil
from pathlib import Path

import cv2
import numpy as np
import pytest

from bf6 import kills as K
from bf6 import kill_review as KR
from bf6 import weapons as W
from bf6.util import DEFAULTS, ROOT, atomic_imwrite, atomic_write_json
from conftest import delete

CLIP = "c1"


def icon(shape: str, shift: int = 0, seed: int = 0) -> np.ndarray:
    """A kill-feed crop: a white weapon-like shape on a dark, slightly noisy background."""
    rng = np.random.default_rng(seed)
    img = rng.integers(20, 40, (30, 150, 3), dtype=np.uint8)
    x = 20 + shift
    if shape == "rifle":
        cv2.rectangle(img, (x, 12), (x + 90, 17), (235, 235, 235), -1)
        cv2.rectangle(img, (x + 30, 17), (x + 38, 27), (235, 235, 235), -1)
    else:   # "pistol"
        cv2.rectangle(img, (x, 8), (x + 40, 15), (235, 235, 235), -1)
        cv2.rectangle(img, (x + 4, 15), (x + 13, 28), (235, 235, 235), -1)
    return img


def key(t: float) -> str:
    return f"{CLIP}@{t:.2f}"


def make_lib(root: Path):
    """In `root`: kills.csv with five unnamed icon kills (crops, lines and snapshots on disk) in
    two stage-3 groups (three rifles, two pistols), plus one low-confidence M4A1 kill."""
    import csv

    kills = [(10.0, "rifle", 0), (20.0, "rifle", 1), (30.0, "pistol", 0), (40.0, "rifle", 2), (50.0, "pistol", 1)]
    rows = []
    for t, shape, s in kills:
        img = icon(shape, shift=s, seed=int(t))
        for kind, ext in (("crops", "png"), ("lines", "png"), ("snaps", "jpg")):
            atomic_imwrite(root / "work" / kind / CLIP / f"{t:08.2f}.{ext}", img)
        rows.append({"clip": CLIP, "timestamp": f"{t:.2f}", "recorded_at": "2026-12-01T20:00:00", "weapon": "",
                     "method": "", "confidence": "0.90", "manual": "false", "victim": "x", "detect_conf": "0.90",
                     "weapon_text": ""})
    rows.append(dict(rows[0], timestamp="5.00", weapon="M4A1", method="icon-match", confidence="0.50"))
    with open(root / "kills.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, K.FIELDS)
        w.writeheader()
        w.writerows(rows)
    atomic_write_json(root / "work" / "groups" / "groups.json", [
        {"id": "group_01", "size": 3, "members": [key(10), key(20), key(40)], "rep": key(10), "proposal": "", "why": ""},
        {"id": "group_02", "size": 2, "members": [key(30), key(50)], "rep": key(30), "proposal": "", "why": ""}])


@pytest.fixture
def lib():
    """make_lib in the tests' data folder, removed again afterwards."""
    def clean():
        for p in ("work", "icons"):
            shutil.rmtree(ROOT / p, ignore_errors=True)
        for p in ("kills.csv", "moments.csv", "clips.json", "config.yaml"):
            delete(ROOT / p)
    clean()
    make_lib(ROOT)
    yield key
    clean()


def weapons() -> dict[str, tuple[str, str]]:
    return {K.key(r): (r["weapon"], r["method"]) for r in K.load()}


def test_match_saved_icons_names_look_alikes_and_tidies_groups(lib):
    W.save_template("SCW-10", icon("rifle", seed=99))
    got = dict(W.match_saved_icons())
    assert got == {lib(10): "SCW-10", lib(20): "SCW-10", lib(40): "SCW-10"}
    assert weapons()[lib(30)] == ("", "")
    groups = W.read_made(W.GROUPS_JSON, [])
    assert [(g["id"], g["members"]) for g in groups] == [("group_02", [lib(30), lib(50)])]


def test_queue_lists_unnamed_kills_by_group_then_low_confidence(lib):
    st = KR.State(dict(DEFAULTS), None, None)
    assert st.queue == [lib(10), lib(20), lib(40), lib(30), lib(50), lib(5)]
    assert st.group[lib(30)] == "group_02" and lib(5) not in st.group


def test_confirming_one_kill_names_its_look_alikes_and_changing_it_unnames_them(lib):
    st = KR.State(dict(DEFAULTS), None, None)
    res = KR.decide(st, lib(10), "SCW-10", False)
    assert res["icon_added"] and sorted(a["key"] for a in res["also_named"]) == [lib(20), lib(40)]
    w = weapons()
    assert w[lib(10)] == ("SCW-10", "manual")
    assert w[lib(20)] == ("SCW-10", "icon-match") and w[lib(40)] == ("SCW-10", "icon-match")
    assert w[lib(30)] == ("", "")
    assert lib(20) in st.auto_named()

    # A look-alike corrected by hand stays as decided when the first kill changes.
    KR.decide(st, lib(40), "M4A1", False)
    res = KR.decide(st, lib(10), "Mk 24", False)
    assert lib(20) in res["reverted"] and lib(40) not in res["reverted"]
    w = weapons()
    assert w[lib(40)] == ("M4A1", "manual")
    # The new icon names the same look-alike again, now as Mk 24; the old SCW-10 icon is gone.
    assert [a["key"] for a in res["also_named"]] == [lib(20)] and w[lib(20)] == ("Mk 24", "icon-match")
    assert sorted(p.stem for p in (ROOT / "icons").glob("*.png")) == ["M4A1", "Mk 24"]   # M4A1: from kill 40


@pytest.mark.parametrize("typed, why", [("a/b", "can't hold"), ("A; B", "can't hold"), ("M67~2", "can't hold"), ("any", "isn't a weapon's name"),
                                        ("x" * 41, "too long")])
def test_a_name_that_a_weapon_cant_have_is_refused(lib, typed, why):
    """The kill got it, its icon (and so its look-alikes) another: two weapons."""
    st, was = KR.State(dict(DEFAULTS), None, None), weapons()
    assert why in KR.decide(st, lib(10), typed, False)["error"]
    assert weapons() == was and not list((ROOT / "icons").glob("*.png"))


@pytest.mark.parametrize("typed, name", [("scw-10", "SCW-10"), ("  mk  24 ", "Mk 24"), ("my own gun", "my own gun"), ("Unknown", "unknown"),
                                         ("Not a kill", "not a kill"), ("not-a-kill", "not a kill")])
def test_a_typed_name_is_the_weapon_that_is_there(lib, typed, name):
    KR.decide(KR.State(dict(DEFAULTS), None, None), lib(40), "SCW-10", False)
    KR.decide(KR.State(dict(DEFAULTS), None, None), lib(30), "Mk 24", False)
    st = KR.State(dict(DEFAULTS), None, None)
    assert KR.decide(st, lib(5), typed, False)["weapon"] == name and weapons()[lib(5)] == (name, "manual")
    assert {p.stem.partition(" (")[0] for p in (ROOT / "icons").glob("*.png")} <= {"SCW-10", "Mk 24", "my own gun"}


def test_a_name_from_before_these_rules_can_still_be_given(lib):
    rows = K.load()
    rows[0].update(weapon="a/b", manual="true")
    K.save(rows)
    assert KR.decide(KR.State(dict(DEFAULTS), None, None), lib(30), "a/b", False)["weapon"] == "a/b"


def test_correcting_a_wrong_match_saves_the_icon_even_unlike_the_weapons_icons(lib):
    # Saved icons call this rifle SCW-10; its real weapon's only icon looks nothing like it.
    W.save_template("SCW-10", icon("rifle", seed=99))
    W.save_template("M4A1", icon("pistol", seed=98))
    st = KR.State(dict(DEFAULTS), None, None)
    res = KR.decide(st, lib(10), "M4A1", False)
    assert res["icon_added"]
    assert W.best_template(icon("rifle", seed=10), W.load_templates())[0] == "M4A1"


def test_a_confirmed_icon_unlike_its_weapons_only_icon_is_saved(lib):
    # The weapon's only icon is a bad crop that looks nothing like it: the clear kill you
    # confirm is still saved, and names its look-alikes.
    W.save_template("M4A1", icon("pistol", seed=98))
    st = KR.State(dict(DEFAULTS), None, None)
    res = KR.decide(st, lib(10), "M4A1", False)
    assert res["icon_added"] and {lib(20), lib(40)} <= {a["key"] for a in res["also_named"]}


def test_candidate_icon_urls_open_the_icon_file(lib):
    """Icon names have spaces and brackets (MK 1 Mod 0 (2).png), and a weapon name may have a
    "#" or "%": the page gets each icon's URL encoded, and the server decodes it to the file."""
    from urllib.parse import unquote
    for name in ("MK 1 Mod 0", "Gun #5%"):
        W.save_template(name, icon("pistol", seed=97))
        W.save_template(name, icon("rifle", seed=99))
    st = KR.State(dict(DEFAULTS), None, None)
    cands = [c for k in KR.payload(st)["kills"] for c in KR.candidates(st, k["key"])]
    urls = {c["icon"] for c in cands}
    assert urls and all(" " not in u and "#" not in u and u.startswith("/media/icons/") for u in urls)
    assert all((ROOT / unquote(u[len("/media/"):])).is_file() for u in urls)
    assert "/media/icons/MK%201%20Mod%200%20%282%29.png" in urls


def test_icons_named_unknown_are_not_used_for_matching(lib):
    W.save_template("unknown", icon("rifle", seed=99))
    W.save_template("unknown", icon("pistol", seed=99))
    assert W.load_templates() == []
    assert W.match_saved_icons() == []


def test_not_a_kill_names_nothing_else(lib):
    st = KR.State(dict(DEFAULTS), None, None)
    res = KR.decide(st, lib(10), None, True)
    assert res["also_named"] == [] and not res["icon_added"]
    assert weapons()[lib(20)] == ("", "")


def test_stage_3_never_asks_in_the_terminal(lib, monkeypatch):
    def no_input(*a):
        raise AssertionError("stage 3 asked for input")
    monkeypatch.setattr("builtins.input", no_input)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    logged = []
    monkeypatch.setattr(W, "log", lambda m="": logged.append(m))
    W.run_weapons({}, [CLIP])
    assert any("review-kills" in m for m in logged)
    assert weapons()[lib(10)] == ("", "")


@pytest.mark.parametrize("ask,answer,opened", [(True, "", True), (True, "n", False), (False, "", False)])
def test_double_click_run_offers_the_page_when_kills_need_a_name(lib, monkeypatch, ask, answer, opened):
    import run
    import bf6.pipeline
    monkeypatch.setattr(bf6.pipeline, "run_all", lambda *a, **k: None)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    asked, served = [], []
    monkeypatch.setattr("builtins.input", lambda q="": asked.append(q) or answer)
    monkeypatch.setattr(KR, "serve", lambda *a, **k: served.append(1))
    run.cmd_analyse([], ask=ask)
    assert bool(asked) == ask and bool(served) == opened


# ---------------------------------------------------------------- icon candidates, one kill at a time
def old_candidates(r: dict) -> list[dict]:
    from urllib.parse import quote
    """What the page's whole list used to work out for every kill up front (kill_view)."""
    if K.is_text(r):
        from bf6.weapon_text import snap
        txt = r["weapon_text"]
        name, q = snap(txt)
        return [{"weapon": name, "sim": q, "icon": None, "text": f"read: [{txt}]"}]
    f = W.feature(W.imread(K.crop_path(r["clip"], r["timestamp"])))
    best: dict[str, tuple[float, str]] = {}
    for name, tf, _, path in W.load_templates():
        s = W.similarity(f, tf)
        if s > best.get(name, (-1.0, ""))[0]:
            best[name] = (s, path.name)
    return [{"weapon": n, "sim": round(s, 3), "icon": "/media/icons/" + quote(p)}
            for n, (s, p) in sorted(best.items(), key=lambda kv: -kv[1][0])[:3]]


def count_similarity(monkeypatch) -> list:
    calls = []
    real = W.similarity
    monkeypatch.setattr(W, "similarity", lambda *a, **k: calls.append(1) or real(*a, **k))
    return calls


@pytest.fixture
def icons(lib):
    """Saved icons for four weapons (two of one), and kill 50 a text kill."""
    for name, shape, seed in (("SCW-10", "rifle", 99), ("SCW-10", "rifle", 97), ("M4A1", "rifle", 98),
                              ("ES 5.7", "pistol", 96), ("Mk 24", "pistol", 95)):
        W.save_template(name, icon(shape, seed=seed))
    rows = K.load()
    next(r for r in rows if K.key(r) == lib(50))["weapon_text"] = "M4A1"
    K.save(rows)
    KR.clear_candidates()
    yield lib
    KR.clear_candidates()


def test_the_list_loads_without_working_out_icon_candidates(icons, monkeypatch):
    calls = count_similarity(monkeypatch)
    res = KR.payload(KR.State(dict(DEFAULTS), None, None))
    assert len(res["kills"]) == 6 and calls == []
    assert all("candidates" not in k for k in res["kills"])


def test_one_kills_candidates_are_what_the_list_used_to_show(icons):
    st = KR.State(dict(DEFAULTS), None, None)
    KR.payload(st)
    rows = {K.key(r): r for r in K.load()}
    for t in (10, 20, 30, 50):
        want = old_candidates(rows[icons(t)])
        assert KR.candidates(st, icons(t)) == want, t
    assert [c["weapon"] for c in KR.candidates(st, icons(10))][:1] == ["SCW-10"]
    assert KR.candidates(st, icons(50))[0]["text"] == "read: [M4A1]"
    assert KR.candidates(st, "c1@99.00") is None


def test_candidates_are_remembered_until_the_icons_change(icons, monkeypatch):
    st = KR.State(dict(DEFAULTS), None, None)
    KR.payload(st)
    first = KR.candidates(st, icons(30))
    calls = count_similarity(monkeypatch)
    assert KR.candidates(st, icons(30)) == first and calls == []
    # Reloading the page (a fresh list) reuses them too.
    st = KR.State(dict(DEFAULTS), None, None)
    KR.payload(st)
    assert KR.candidates(st, icons(30)) == first and calls == []

    # Confirming kill 30 as a new weapon saves its icon: the candidates are worked out again
    # and include it.
    res = KR.decide(st, icons(30), "PW7A2", False)
    assert res["icon_added"]
    calls.clear()
    again = KR.candidates(st, icons(30))
    assert calls and "PW7A2" not in [c["weapon"] for c in first] and again[0]["weapon"] == "PW7A2"


@pytest.mark.parametrize("command", [["fix", "c1", "5.0", "--weapon", "NSW-4"], ["rename", "M4A1", "NSW-4"],
                                     ["name", "group_01=NSW-4"]])
def test_naming_a_kill_on_the_command_line_updates_its_moment(lib, monkeypatch, command):
    """As the kill page does: recipes pick by the moment's weapons."""
    import run
    from bf6 import moments as M
    (ROOT / "config.yaml").write_text("player_name: Tester\n", encoding="utf-8")
    atomic_write_json(ROOT / "clips.json", {"c1": {"name": "c1.mp4", "path": "/x/c1.mp4", "duration": 60}})
    monkeypatch.setattr(run.sys, "argv", ["run.py", *command])
    M.run_moments(run.load_config())
    assert not any("NSW-4" in m["weapons"] for m in M.load())
    run.main()
    assert any("NSW-4" in m["weapons"] for m in M.load())


# ---------------------------------------------------------------- undo
def everything() -> dict[str, bytes]:
    """Every file a decision can change."""
    files = [ROOT / "kills.csv", ROOT / "moments.csv", W.GROUPS_JSON, *(ROOT / "icons").glob("*.png")]
    return {p.name: p.read_bytes() for p in files if p.exists()}


@pytest.fixture
def st(lib):
    """The page's list, on kills with details only an exact undo keeps, and moments built."""
    rows = K.load()
    for r in rows:
        if not r["weapon"]:
            r.update(method="template", confidence="0.55")
    K.save(rows)
    st = KR.State(dict(DEFAULTS), None, None)
    KR.refresh(st, [lib(10)])
    W.restore_groups(W.read_made(W.GROUPS_JSON, []))       # written as the tool writes it
    return st


@pytest.mark.parametrize("weapon,nak", [("SCW-10", False), (None, True), ("unknown", False)])
def test_undo_puts_everything_back_as_it_was(lib, st, weapon, nak):
    before, view = everything(), KR.payload(st)
    res = KR.decide(st, lib(10), weapon, nak)
    assert everything() != before
    got = KR.undo(st, lib(10))
    assert got["ok"] and got["kept"] == []
    assert everything() == before and KR.payload(st) == view
    assert {k["key"] for k in got["kills"]} == {lib(10), *(a["key"] for a in res["also_named"])}
    assert len(st.templates) == 0
    assert "error" in KR.undo(st, lib(10))                 # once


def test_undoing_a_change_of_mind_goes_back_to_the_first_decision(lib, st):
    KR.decide(st, lib(10), "SCW-10", False)
    first, view = everything(), KR.payload(st)
    KR.decide(st, lib(10), "Mk 24", False)
    assert "Mk 24.png" in everything() and "SCW-10.png" not in everything()
    KR.undo(st, lib(10))
    assert everything() == first and KR.payload(st) == view
    # The first decision still knows its icon and look-alikes: changing it takes them back.
    assert set(KR.decide(st, lib(10), None, True)["reverted"]) == {lib(20), lib(40)}
    assert "SCW-10.png" not in everything()


def test_undo_leaves_kills_decided_by_hand_since(lib, st):
    KR.decide(st, lib(10), "SCW-10", False)
    KR.decide(KR.State(dict(DEFAULTS), None, CLIP), lib(20), "SCW-10", False)    # in another tab, the same name
    rows = K.load()
    next(r for r in rows if K.key(r) == lib(40))["weapon"] = "M4A1"              # in kills.csv, in a spreadsheet
    from bf6.util import KILLS_CSV, write_csv
    write_csv(KILLS_CSV, rows, K.FIELDS)

    res = KR.undo(st, lib(10))
    assert sorted(res["kept"]) == [lib(20), lib(40)]
    w = weapons()
    assert w[lib(20)] == ("SCW-10", "manual") and w[lib(40)] == ("M4A1", "manual")
    assert w[lib(10)] == ("", "template") and not (ROOT / "icons" / "SCW-10.png").exists()
    assert W.read_made(W.GROUPS_JSON, [])[0]["members"] == [lib(10)]
    assert {k["key"]: k["weapon"] for k in res["kills"]} == {lib(10): "", lib(20): "SCW-10", lib(40): "M4A1"}


def test_undo_refuses_when_the_kill_itself_was_decided_again(lib, st):
    KR.decide(st, lib(10), "SCW-10", False)
    KR.decide(KR.State(dict(DEFAULTS), None, CLIP), lib(10), "M4A1", False)
    now = everything()
    assert "changed again" in KR.undo(st, lib(10))["error"]
    assert everything() == now


def test_only_the_last_decision_can_be_undone(lib, st):
    KR.decide(st, lib(10), "SCW-10", False)
    KR.decide(st, lib(30), None, True)
    now = everything()
    assert "error" in KR.undo(st, lib(10)) and everything() == now
    assert KR.undo(st, lib(30))["ok"]
    assert weapons()[lib(10)] == ("SCW-10", "manual") and weapons()[lib(20)] == ("SCW-10", "icon-match")


@pytest.mark.parametrize("another_icon", [False, True])
def test_undo_takes_back_kills_an_analysis_named_from_the_icon_since(lib, st, another_icon):
    rows = K.load()
    late = next(r for r in rows if K.key(r) == lib(40))
    K.save([r for r in rows if r is not late])             # a clip that's analyzed after the decision
    KR.decide(st, lib(10), "SCW-10", False)
    if another_icon:                                       # of that weapon, which matches it too
        W.save_template("SCW-10", icon("rifle", seed=77))
    K.save(K.load() + [late])
    W.run_weapons({}, [CLIP])
    assert weapons()[lib(40)] == ("SCW-10", "icon-match")
    KR.undo(st, lib(10))
    assert weapons()[lib(20)] == ("", "template")
    assert weapons()[lib(40)] == (("SCW-10", "icon-match") if another_icon else ("", ""))


def test_undo_never_writes_over_or_removes_another_icon(lib, st):
    KR.decide(st, lib(10), "SCW-10", False)
    first = (ROOT / "icons" / "SCW-10.png").read_bytes()
    KR.decide(st, lib(10), "Mk 24", False)
    other = W.save_template("SCW-10", icon("pistol", seed=77)).read_bytes()      # takes the free name
    (ROOT / "icons" / "Mk 24.png").write_bytes(other)                            # and this one was replaced
    KR.undo(st, lib(10))
    assert (ROOT / "icons" / "SCW-10.png").read_bytes() == other == (ROOT / "icons" / "Mk 24.png").read_bytes()
    assert (ROOT / "icons" / "SCW-10 (2).png").read_bytes() == first
    KR.decide(st, lib(10), None, True)                     # that decision's own icon goes, not the other
    assert (ROOT / "icons" / "SCW-10.png").exists() and not (ROOT / "icons" / "SCW-10 (2).png").exists()


# ---------------------------------------------------------------- on the command line
def test_naming_a_group_makes_no_icon_of_a_kill_corrected_since(lib):
    """`fix` leaves the groups as they are: naming the group saved that kill's icon, another weapon's,
    as this weapon's."""
    rows = K.load()
    for r in rows:
        if K.key(r) == lib(10):                     # the group's representative
            atomic_imwrite(K.crop_path(CLIP, 10.0), icon("pistol"))
            r.update(weapon="PW7A2", method="manual", manual="true")
    K.save(rows)
    assert W.apply_group_name("group_01", "M4A1") == 2
    assert weapons()[lib(10)][0] == "PW7A2" and weapons()[lib(20)][0] == "M4A1"
    pistol, rifle = W.feature(icon("pistol")), W.feature(icon("rifle"))
    saved = [f for name, f, *_ in W.load_templates() if name == "M4A1"]
    assert saved and all(W.similarity(f, rifle) > W.similarity(f, pistol) for f in saved)
    assert all(float(r["confidence"]) >= 0.85 for r in K.load() if r["weapon"] == "M4A1" and r["method"] == "icon-group")


def test_correcting_a_kill_by_its_clips_exact_name(lib):
    """"Clip.mp4" is part of "Best Clip.mp4" too: the kill nearest in either was corrected."""
    from bf6.lowconf import fix_kill
    atomic_write_json(ROOT / "clips.json", {"c1": {"name": "Clip.mp4", "path": "/x/Clip.mp4"},
                                            "c2": {"name": "Best Clip.mp4", "path": "/x/Best Clip.mp4"}})
    rows = K.load()
    K.save(rows + [dict(rows[0], clip="c2", timestamp="5.30", weapon="M4A1")])
    fix_kill("Clip.mp4", 5.2, "NSW-4", False)
    assert {K.key(r): r["weapon"] for r in K.load() if float(r["timestamp"]) < 6} == {"c1@5.00": "NSW-4", "c2@5.30": "M4A1"}
    fix_kill("best clip", 5.2, None, True)
    assert next(r["weapon"] for r in K.load() if r["clip"] == "c2") == "not a kill"
    for clip, t, why in (("other", 5.2, "No clip matches 'other'"), ("Clip.mp4", 7.0, "No kill within 0.6 s of 7.0")):
        with pytest.raises(SystemExit, match=why):
            fix_kill(clip, t, "NSW-4", False)


def test_groups_whose_kills_all_have_a_name_are_gone_after_stage_3(lib, monkeypatch):
    """`name --list` went on asking for them."""
    import run
    rows = K.load()
    for r in rows:
        r.update(weapon="M4A1", manual="true")
    K.save(rows)
    W.run_weapons({}, [CLIP])
    logged = []
    monkeypatch.setattr(run, "log", logged.append)
    run.cmd_name(["--list"])
    assert logged == ["No unnamed icon groups."]


def test_low_confidence_sheets_go_once_their_kills_are_checked(lib):
    from bf6 import lowconf as L
    atomic_write_json(ROOT / "clips.json", {"c1": {"name": "Clip.mp4", "path": "/x/Clip.mp4"}})
    found = L.run_lowconf(DEFAULTS)
    assert [K.key(r) for r in found] == [lib(5)]
    sheets = lambda: sorted(p.name for p in L.LOWCONF_CSV.parent.glob("*.jpg"))      # noqa: E731
    assert sheets() == ["lowconf_01.jpg"] and "Clip.mp4,5.00,M4A1,0.50" in L.LOWCONF_CSV.read_text(encoding="utf-8")
    L.fix_kill("c1", 5.0, "M4A1", False)
    assert L.run_lowconf(DEFAULTS) == [] and sheets() == []


# ---------------------------------------------------------------- weapons written as text
def make_text(root: Path):
    """The kills of make_lib as text kills: 10, 20 and 40 say [AK-203] (20 was taken for the AK-205 on
    the list before that was flagged), 30 [VECTOR], 50 couldn't be read."""
    from bf6.util import read_csv, write_csv
    (root / "assets").mkdir(exist_ok=True)
    (root / "assets" / "weapons.txt").write_text("AK-205\nM4A1\n", encoding="utf-8")
    label = {"10.00": ("AK-203", "0.50", "AK-203"), "20.00": ("AK-205", "0.85", "AK-203"), "40.00": ("AK-203", "0.50", "AK-203"),
             "30.00": ("VECTOR", "0.50", "VECTOR"), "50.00": ("unknown", "0.30", "?")}
    rows = read_csv(root / "kills.csv")
    for r in rows:
        if r["timestamp"] in label:
            r["weapon"], r["confidence"], r["weapon_text"] = label[r["timestamp"]]
            r["method"] = "text"
    write_csv(root / "kills.csv", rows, K.FIELDS)
    (root / "work" / "groups" / "groups.json").unlink()


@pytest.fixture
def text(lib, monkeypatch):
    make_text(ROOT)
    KR.refresh(KR.State(dict(DEFAULTS), None, None), [lib(10)])
    K.save(K.load())
    yield lib
    shutil.rmtree(ROOT / "assets", ignore_errors=True)


def test_confirming_a_text_name_names_the_kills_with_that_text(text):
    st = KR.State(dict(DEFAULTS), None, None)
    before, view, start = everything(), KR.payload(st), weapons()
    res = KR.decide(st, text(10), "AK-203", False)
    # The one silently taken for an AK-205 too, though it isn't on the list to check.
    assert {a["key"]: a["weapon"] for a in res["also_named"]} == {text(20): "AK-203", text(40): "AK-203"}
    assert weapons() == start | {text(10): ("AK-203", "manual"), text(20): ("AK-203", "text")}
    assert [r["confidence"] for r in K.load() if r["weapon"] == "AK-203"] == ["1.00", "0.90", "0.90"]
    assert text(40) not in KR.State(dict(DEFAULTS), None, None).queue
    assert not res["icon_added"] and not list((ROOT / "icons").glob("*.png"))
    assert KR.undo(st, text(10))["kept"] == [] and everything() == before and KR.payload(st) == view


def test_changing_a_text_decision_takes_its_names_back(text):
    st = KR.State(dict(DEFAULTS), None, None)
    start = K.load()
    KR.decide(st, text(10), "AK-203", False)
    res = KR.decide(st, text(10), None, True)
    assert set(res["restored"]) == {text(20), text(40)} and res["also_named"] == []
    assert [r for r in K.load() if K.key(r) != text(10)] == [r for r in start if K.key(r) != text(10)]
    # Two kills named so: changing one leaves the name known by the other.
    KR.decide(st, text(10), "AK-203", False)
    KR.decide(st, text(40), "AK-203", False)
    res = KR.decide(st, text(10), None, True)
    assert [a["key"] for a in res["also_named"]] == [text(20)] and weapons()[text(20)] == ("AK-203", "text")


def test_undoing_a_text_decision_also_flags_kills_found_since(text):
    st = KR.State(dict(DEFAULTS), None, None)
    KR.decide(st, text(10), "AK-203", False)
    rows = K.load()
    new = dict(next(r for r in rows if K.key(r) == text(40)), timestamp="60.00", confidence="0.90")
    K.save([*rows, new])
    KR.undo(st, text(10))
    got = next(r for r in K.load() if r["timestamp"] == "60.00")
    assert (got["weapon"], got["confidence"]) == ("AK-203", "0.50")


def test_a_text_close_to_a_listed_name_offers_both(text):
    st = KR.State(dict(DEFAULTS), None, None)
    KR.payload(st)
    names = lambda t: [c["weapon"] for c in KR.candidates(st, text(t))]  # noqa: E731
    assert names(10) == ["AK-203", "AK-205"] and names(20) == ["AK-205", "AK-203"]     # its current name first
    assert names(30) == ["VECTOR"] and names(50) == []
    KR.decide(st, text(10), "AK-203", False)
    assert names(40) == ["AK-203"]


def test_fix_names_the_kills_with_that_text_too(text):
    from bf6.lowconf import fix_kill
    atomic_write_json(ROOT / "clips.json", {"c1": {"name": "Clip.mp4", "path": "/x/Clip.mp4"}})
    fix_kill("c1", 10.0, "AK-203", False)
    assert weapons()[text(20)] == ("AK-203", "text") and weapons()[text(30)] == ("VECTOR", "text")
