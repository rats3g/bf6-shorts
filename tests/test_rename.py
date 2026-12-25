"""Renaming a weapon everywhere and merging two (bf6/rename.py): what changes, what the page is told
before, the backup, and undo."""
from __future__ import annotations

import json
import shutil
import threading

import pytest

from bf6 import backup as BK
from bf6 import build as B
from bf6 import disk as D
from bf6 import home as H
from bf6 import kills as K
from bf6 import rename as RN
from bf6 import shorts as R
from bf6 import weapons as W
from bf6.moments import load as load_moments
from bf6.moments import run_moments
from bf6.util import ROOT, WORK, atomic_imwrite, atomic_write_json, imread, read_json
from conftest import REPO, wait_until
from test_backup import clean, clip, kill
from test_weapons import icon


@pytest.fixture
def lib():
    """SCW (2 kills, one by hand; 2 icons) and SCW-10 (1 kill, 1 icon) are one weapon. M4A1 has a kill.
    A recipe and a short pick SCW."""
    def wipe():
        clean()
        shutil.rmtree(ROOT / "icons", ignore_errors=True)
        shutil.rmtree(ROOT / "assets", ignore_errors=True)
    wipe()
    for d in ("recipes", "styles", "assets"):
        shutil.copytree(REPO / d, ROOT / d)
    (ROOT / "config.yaml").write_text("clip_sources: [clips/]\nplayer_name: Tester\n", encoding="utf-8")
    atomic_write_json(ROOT / "clips.json", {c: clip(c) for c in ("c1", "c2")})
    K.save([kill("c1", 10, "SCW", manual=True), kill("c1", 30, "SCW"), kill("c2", 10, "SCW-10"), kill("c2", 30, "M4A1")])
    for name, shape, seed in (("SCW", "rifle", 1), ("SCW", "rifle", 2), ("SCW-10", "rifle", 3), ("M4A1", "pistol", 4)):
        W.save_template(name, icon(shape, seed=seed))
    run_moments({})
    text = (ROOT / "recipes" / "all.yaml").read_text(encoding="utf-8")
    (ROOT / "recipes" / "smgs.yaml").write_text(text.replace("weapons: any ", "weapons: [scw, M67] "), encoding="utf-8")
    R.new_short("s", "all", hint=False, weapons=["SCW", "SCW-10"])
    yield ROOT
    wipe()


def weapons() -> dict:
    return {K.key(r): r["weapon"] for r in K.load()}


def icons() -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in (ROOT / "icons").iterdir()}


def everything() -> dict:
    """What a rename touches, as the tool reads it."""
    return {"kills": K.load(), "moments": load_moments(), "icons": icons(),
            "recipes": {f.name: f.read_bytes() for f in (ROOT / "recipes").iterdir()},
            "short": (R.short_dir("s") / "recipe.yaml").read_bytes()}


def picks(f) -> list[str]:
    return R.load_yaml(f)["weapons"]


# ---------------------------------------------------------------- renaming
def test_the_preview_says_what_changes_and_changes_nothing(lib):
    before = everything()
    p = RN.preview("SCW", "SCW-10")
    assert (p["merge"], p["name"], p["old"]["kills"], p["old"]["named"], p["new"]["kills"]) == (True, "SCW-10", 2, 1, 1)
    assert p["old"]["icons"] == ["SCW.png", "SCW (2).png"] and p["new"]["icons"] == ["SCW-10.png"]
    assert (p["recipes"], p["shorts"], p["listed"]) == (["smgs"], ["s"], False)
    p = RN.preview("SCW-10", "Scorpion")
    assert (p["merge"], p["new"], p["listed"]) == (False, None, True)          # on the tool's own list
    assert everything() == before and BK.listing() == []


def test_merging_two_spellings(lib):
    was = icons()
    got = RN.rename("SCW", "SCW-10", kills=2)
    assert (got["old"], got["new"], got["merge"], got["kills"], got["icons"]) == ("SCW", "SCW-10", True, 2, 2)
    assert weapons() == {"c1@10.00": "SCW-10", "c1@30.00": "SCW-10", "c2@10.00": "SCW-10", "c2@30.00": "M4A1"}
    assert [r["manual"] for r in K.load()] == ["true", "false", "false", "false"]       # not taken for edits by hand
    now = icons()
    assert sorted(now) == ["M4A1.png", "SCW-10 (2).png", "SCW-10 (3).png", "SCW-10.png"]
    assert sorted(now.values()) == sorted(was.values()) and now["SCW-10.png"] == was["SCW-10.png"]
    assert {m["weapons"] for m in load_moments()} == {"SCW-10", "M4A1"}
    assert picks(ROOT / "recipes" / "smgs.yaml") == ["SCW-10", "M67"] and picks(R.short_dir("s") / "recipe.yaml") == ["SCW-10"]
    assert "# or a list, e.g. [USG-90, M250]" in (ROOT / "recipes" / "smgs.yaml").read_text(encoding="utf-8")
    assert [e["name"] for e in RN.weapons()] == ["SCW-10", "M4A1"]


def test_a_backup_is_made_first_and_holds_the_icons(lib):
    before = everything()
    RN.rename("SCW", "SCW-10")
    b, = BK.listing()
    assert b["why"] == "before merging SCW into SCW-10"
    d = WORK / b["name"]
    assert {p.name: p.read_bytes() for p in (d / "icons").iterdir()} == before["icons"]
    late = W.save_template("SCW", icon("smg", seed=9))                # takes a name that is free now
    data = late.read_bytes()
    BK.restore(b["name"])
    now = everything()
    assert now["icons"].pop("SCW (3).png") == data                    # saved since: stays, over no other
    assert now == before


def test_no_backup_no_rename(lib, monkeypatch):
    before = everything()
    monkeypatch.setattr(BK, "make", lambda *a, **kw: (_ for _ in ()).throw(OSError("no space left")))
    with pytest.raises(SystemExit, match="Nothing was changed: the backup couldn't be made .no space left"):
        RN.rename("SCW", "SCW-10")
    assert everything() == before and RN.last() is None


def test_another_number_of_kills_than_was_confirmed(lib):
    before = everything()
    with pytest.raises(SystemExit, match="SCW has 2 kills now, not 5"):
        RN.rename("SCW", "SCW-10", kills=5)
    assert everything() == before and BK.listing() == []


@pytest.mark.parametrize("fails", ["icons", "kills"])
def test_a_rename_that_fails_changes_nothing(lib, monkeypatch, fails):
    before = everything()
    boom = lambda *a, **kw: (_ for _ in ()).throw(PermissionError("in use"))
    if fails == "icons":
        monkeypatch.setattr(W, "move_icons", boom)
    else:
        monkeypatch.setattr(K, "save", boom)
    with pytest.raises(SystemExit, match="Nothing was changed"):
        RN.rename("SCW", "SCW-10")
    monkeypatch.undo()
    assert everything() == before and RN.last() is None


@pytest.mark.parametrize("old, new, why", [
    ("SCW", " ", "Type"), ("SCW", "SCW", "already"), ("SCW", "not a kill", "isn't a weapon"), ("SCW", "Unknown", "isn't a weapon"),
    ("SCW", "any", "isn't a weapon"), ("SCW", "a;b", "can't hold"), ("SCW", "a/b", "can't hold"), ("SCW", "SCW (2)", "can't hold"),
    ("SCW", "x" * 41, "too long"), ("P90", "SCW", "No kills or icons")])
def test_names_that_cant_be(lib, old, new, why):
    before = everything()
    for f in (RN.preview, RN.rename):
        with pytest.raises(SystemExit, match=why):
            f(old, new)
    assert everything() == before


@pytest.mark.parametrize("typed, name", [("scw-10", "SCW-10"), ("usg-90", "USG-90"), ("scw", "scw"), ("My  Gun ", "My Gun")])
def test_a_name_is_spelled_as_it_is_known(lib, typed, name):
    assert RN.preview("SCW", typed)["name"] == name


def test_a_built_short_isnt_out_of_date_for_it(lib):
    v = R.video("s")
    v.write_bytes(b"mp4")
    B.write_timeline("s", [], [], R.fingerprint("s"))
    assert R.built("s")["stale"] is False
    RN.rename("SCW", "SCW-10")
    assert R.built("s")["stale"] is False
    RN.undo()
    assert R.built("s")["stale"] is False


def test_a_rendered_cut_whose_clip_is_gone_is_still_found(lib):
    """work/cuts names a cut after its weapons too, and here there's no timeline.json to go by."""
    R.save_cutlist("s", [{"moment_id": "c1_001000", "in": 7, "out": 12}])
    seg = {"src_id": "c1", "in": 7.0, "out": 12.0, "label": "Single", "weapons": "SCW", "kill_times": [10.0]}
    m = next(m for m in load_moments() if m["id"] == "c1_001000")
    f = B.cut_file({**seg, "label": m["label"]}, R.short_style("s", R.load_short("s")["recipe"]))
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"only copy")
    found = lambda: [s["file"].read_bytes() for s in B.plan_short("s", quiet=True)["segs"]]
    assert found() == [b"only copy"]
    RN.rename("SCW", "SCW-10")
    assert found() == [b"only copy"]
    D.clean()                                       # the old name is unused now
    assert found() == [b"only copy"] and not f.exists()
    RN.undo()
    assert found() == [b"only copy"]


# ---------------------------------------------------------------- undo
@pytest.mark.parametrize("new", ["SCW-10", "Scorpion", "scw"])
def test_undo_puts_everything_back(lib, new):
    before = everything()
    RN.rename("SCW", new)
    assert everything() != before
    assert RN.undo() == {"old": "SCW", "new": new, "kills": 2, "kept": 0}
    assert everything() == before and RN.last() is None
    with pytest.raises(SystemExit, match="no rename to undo"):
        RN.undo()


def test_a_recipe_keeps_its_windows_line_ends(lib):
    f = ROOT / "recipes" / "smgs.yaml"
    f.write_bytes(f.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    before = f.read_bytes()
    RN.rename("SCW", "SCW-10")
    now = f.read_bytes()
    assert picks(f) == ["SCW-10", "M67"] and now.count(b"\r\n") == now.count(b"\n") == before.count(b"\n")
    assert b"# or a list" in now
    RN.undo()
    assert f.read_bytes() == before


def test_undo_keeps_what_was_done_since(lib):
    RN.rename("SCW", "SCW-10")
    rows = {K.key(r): r for r in K.load()}
    rows["c1@10.00"].update(weapon="M67")                                       # corrected to another weapon
    rows["c1@30.00"].update(method="manual", manual="true", confidence="1.00")  # confirmed by hand
    K.save(list(rows.values()))
    f = ROOT / "recipes" / "smgs.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("M67", "M67, KV9"), encoding="utf-8")
    assert RN.undo()["kept"] == 1
    assert weapons() == {"c1@10.00": "M67", "c1@30.00": "SCW-10", "c2@10.00": "SCW-10", "c2@30.00": "M4A1"}
    assert picks(f) == ["SCW", "M67", "KV9"]


def test_undo_takes_along_what_was_named_from_the_icons_since(lib):
    """Else the weapon's icons and kills would be spread over both names."""
    RN.rename("SCW", "Scorpion")
    atomic_imwrite(K.crop_path("c2", 50), icon("rifle", seed=1))
    K.save(K.load() + [{**kill("c2", 50, "Scorpion"), "method": "icon-match"}])
    W.save_template("Scorpion", icon("rifle", seed=7))
    RN.undo()
    assert weapons()["c2@50.00"] == "SCW"
    assert {W.icon_name(n[:-4])[0] for n in icons()} == {"SCW", "SCW-10", "M4A1"}


def test_undo_of_icons_that_show_the_same_or_are_gone(lib):
    data = (ROOT / "icons" / "SCW.png").read_bytes()
    (ROOT / "icons" / "SCW (3).png").write_bytes(data)
    RN.rename("SCW", "Scorpion")
    (ROOT / "icons" / "Scorpion (2).png").unlink()
    RN.undo()
    assert {n for n in icons() if n.startswith("SC")} == {"SCW.png", "SCW (3).png", "SCW-10.png"}


def test_new_kills_are_named_as_the_merged_weapon(lib):
    crop = imread(ROOT / "icons" / "SCW.png")
    name, _, margin = W.best_template_margin(crop, W.load_templates())
    assert margin < W.MARGIN_MIN                    # two names for one weapon tie: never named for sure
    RN.rename("SCW", "SCW-10")
    name, sim, margin = W.best_template_margin(crop, W.load_templates())
    assert name == "SCW-10" and sim >= W.MATCH_OK and margin >= W.MARGIN_MIN


def test_a_damaged_note_offers_no_undo(lib):
    RN.LAST.parent.mkdir(exist_ok=True)
    RN.LAST.write_text("{", encoding="utf-8")
    assert RN.last() is None


# ---------------------------------------------------------------- recipes' text
@pytest.mark.parametrize("text, out", [
    ("a: 1\nweapons: [P90, SCW]   # mine\nb: 2\n", "a: 1\nweapons: [X, Y Z]  # mine\nb: 2\n"),
    ("weapons: SCW\n", "weapons: [X, Y Z]\n"),
    ("# top\nweapons:\n- P90\n- SCW\nb: 2  # two\n", "# top\nweapons:\n- X\n- Y Z\nb: 2  # two\n"),
    ("weapons:\n  - P90\n  - SCW\n", "weapons:\n- X\n- Y Z\n"),
])
def test_other_weapons_in_a_recipe_keep_the_rest(text, out):
    assert R.with_weapons(text, ["X", "Y Z"]) == out


def test_a_list_written_some_other_way_still_changes():
    got = R.with_weapons("a: 1\nweapons: [P90,\n  SCW]\nb: '# no note'\n", ["X"])
    assert json.loads(json.dumps(R.parse_yaml(got))) == {"a": 1, "weapons": ["X"], "b": "# no note"}


def test_the_note_of_the_last_rename_is_small(lib):
    RN.rename("SCW", "SCW-10")
    assert set(read_json(RN.LAST)) == {"at", "old", "new", "merge", "kills", "were", "had_icons", "icons", "recipes"}


# ---------------------------------------------------------------- the page's server
@pytest.fixture
def jobs(monkeypatch):
    monkeypatch.setattr(H, "JOBS", H.Jobs())
    return H.JOBS


def test_renaming_waits_for_an_automation_that_makes_a_short(lib, jobs):
    """The recipe it copies could still pick the old name."""
    before, got = everything(), []
    with H.AU.resting():
        t = threading.Thread(target=lambda: got.append(H.change_weapon(lambda: RN.rename("SCW", "SCW-10", 2))))
        t.start()
        t.join(0.5)
        assert t.is_alive() and everything() == before
    t.join(20)
    assert got[0]["done"]["kills"] == 2


def test_the_page_doesnt_rename_while_a_build_runs(lib, jobs):
    before, done = everything(), threading.Event()
    job = jobs.start("build", "Building s", lambda j: done.wait(10), short="s")
    for do in (lambda: RN.rename("SCW", "SCW-10", 2), RN.undo):
        with pytest.raises(H.Refused, match="Wait until analysis and builds have finished"):
            H.change_weapon(do)
    assert everything() == before
    done.set()
    wait_until(lambda: job.state == "done", what="the build")
    H._kill_states[("SCW", None)] = object()                  # the kill page's list of SCW kills
    got = H.change_weapon(lambda: RN.rename("SCW", "SCW-10", 2))
    assert got["done"]["kills"] == 2 and got["last"]["old"] == "SCW" and not H._kill_states


def test_going_back_to_a_backup_leaves_no_rename_to_undo(lib, jobs):
    before = everything()
    H.change_weapon(lambda: RN.rename("SCW", "SCW-10", 2))
    H.restore_backup(BK.listing()[0]["name"])
    assert everything() == before and RN.last() is None


def test_rename_on_the_command_line(lib, capsys):
    import run
    run.cmd_rename(["SCW", "SCW-10"])
    assert "SCW -> SCW-10: 2 kill(s), 2 icon(s), 2 recipe(s) that pick it" in capsys.readouterr().out
    assert len(BK.listing()) == 1 and RN.last()["merge"]
