"""Analysis stages 1-6 with incremental, resumable bookkeeping."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import suppress
from datetime import datetime, timedelta

from . import backup as BK
from . import deaths as DT
from . import kills as K
from .detect import detect_clip, snapshot
from .inventory import matching, run_inventory, save_clips
from .moments import NOT_KILLS
from .util import CMD, DATA_LOCK, WORK, Progress, as_here, atomic_imwrite, busy_clock, log


def _rec_plus(rec: str, t: float) -> str:
    try:
        return (datetime.fromisoformat(rec) + timedelta(seconds=float(t))).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return rec or ""


def detect_one(cid: str, entry: dict, cfg: dict, kills_too: bool = True) -> dict:
    """Run kill and death detection for one clip and write its crops. Returns rows (not yet
    saved). kills_too=False only looks for deaths and spawns, leaving the clip's kills and
    crops alone."""
    path = entry["path"]
    saved = set()

    def save_media(k):
        saved.update(f(cid, k["timestamp"]) for f in (K.crop_path, K.line_path, K.snap_path))
        if k.get("icon") is not None and k["icon"].size:
            atomic_imwrite(K.crop_path(cid, k["timestamp"]), k["icon"])
        atomic_imwrite(K.line_path(cid, k["timestamp"]), k["line"])
        snapshot(path, k["timestamp"] + 0.5, K.snap_path(cid, k["timestamp"]))

    t0 = busy_clock()
    res = detect_clip(path, entry, cfg, save_media, kills_too=kills_too)
    if kills_too:       # only now: had it failed, the kills found before would stay, and need theirs
        for sub in ("crops", "lines", "snaps"):
            for p in (WORK / sub / cid).glob("*"):
                if p not in saved:
                    with suppress(OSError):         # Windows: a page has it open
                        p.unlink()
    deaths = [{"clip": cid, "timestamp": f"{d['timestamp']:.2f}",
               "recorded_at": _rec_plus(entry.get("recorded_at"), d["timestamp"]),
               "respawn": "" if d["respawn"] is None else f"{d['respawn']:.2f}",
               "detect_conf": f"{d['detect_conf']:.2f}"} for d in res["deaths"]]
    rows = []
    for k in res["kills"]:
        wt = k.get("wtext")
        rows.append({
            "clip": cid, "timestamp": f"{k['timestamp']:.2f}",
            "recorded_at": _rec_plus(entry.get("recorded_at"), k["timestamp"]),
            # Weapons written as text are known now; icons are matched in stage 3.
            "weapon": wt["weapon"] if wt else "", "method": "text" if wt else "",
            "confidence": f"{min(k['detect_conf'], wt['conf']) if wt else k['detect_conf']:.2f}",
            "manual": "false", "victim": k["victim"], "detect_conf": f"{k['detect_conf']:.2f}",
            "weapon_text": wt["text"] if wt else "",
        })
    return {"rows": rows, "deaths": deaths, "spawns": res["spawns"], "preexisting": res["preexisting"],
            "secs": round(busy_clock() - t0, 1)}


def keep_manual(old: list[dict], new: list[dict], keep_all: bool = False) -> list[dict]:
    """When redoing, carry over weapon names you corrected (manual=true) to kills within ±1 s.
    keep_all: kills you named that weren't found again stay too (those that are no kill needn't)."""
    manual = [r for r in old if K.is_true(r.get("manual"))]
    # Closest pairs first, so each correction goes to the kill nearest to it. Where an old
    # duplicate was marked "not a kill" next to the real kill (same moment, a tenth of a
    # second apart), a single new kill there is the real one: weapon names go first.
    pairs = sorted((round(abs(float(m["timestamp"]) - float(r["timestamp"])), 1),
                    m["weapon"].strip().lower() == "not a kill",
                    abs(float(m["timestamp"]) - float(r["timestamp"])), i, j)
                   for i, r in enumerate(new) for j, m in enumerate(manual))
    used_new, used_old = set(), set()
    for _, _, d, i, j in pairs:
        if d > 1.0 or i in used_new or j in used_old:
            continue
        used_new.add(i)
        used_old.add(j)
        new[i].update(weapon=manual[j]["weapon"], method="manual", confidence="1.00", manual="true")
    if keep_all:
        new = new + [m for j, m in enumerate(manual)
                     if j not in used_old and m["weapon"].strip().lower() not in NOT_KILLS]
    return new


def run_detection(clips: dict, todo: list[str], cfg: dict, workers: int = 2, deaths_only: bool = False) -> dict:
    """deaths_only: clips analysed before deaths and spawns were looked for; their kills stay
    as they are."""
    n_clips = f"{len(todo)} clip{'s' if len(todo) != 1 else ''}"
    if deaths_only:
        if not todo:
            return {}
        log(f"Stage 2: deaths and spawns ({n_clips} analysed before they were looked for; once)")
    else:
        log(f"Stage 2: kill detection ({n_clips} to process)")
    results = {}
    if not todo:
        return results
    # Time left goes by clip length (decoding time is about proportional to it).
    length = {cid: float(clips[cid].get("duration") or 0) or 60.0 for cid in todo}
    prog = Progress(sum(length.values()))
    with ThreadPoolExecutor(max_workers=workers, initializer=as_here()) as ex:
        futs = {ex.submit(detect_one, cid, clips[cid], cfg, not deaths_only): cid for cid in todo}
        for n, fut in enumerate(as_completed(futs), 1):
            cid = futs[fut]
            name = clips[cid]["name"]
            left = prog.step(length[cid])
            left = f", {left}" if left else ""
            try:
                res = fut.result()
            except Exception as e:  # keep going; the clip stays unfinished and is retried next run
                log(f"  [{n}/{len(todo)}] {name}: FAILED ({e}){left}")
                continue
            with DATA_LOCK:
                st = clips[cid].setdefault("stages", {})
                DT.replace_clip_rows(cid, res["deaths"])   # kills and deaths first ...
                if deaths_only:
                    st["detect"].update(deaths=len(res["deaths"]), spawns=res["spawns"])
                else:
                    old = [r for r in K.load() if r["clip"] == cid]
                    # Not asked to be redone, but it has kills: the clip has grown (inventory).
                    rows = keep_manual(old, res["rows"], keep_all=not st.get("detect"))
                    K.replace_clip_rows(cid, rows)
                    st.pop("weapons", None)
                    st["detect"] = {"done": datetime.now().isoformat(timespec="seconds"), "kills": len(rows),
                                    "preexisting_lines": res["preexisting"], "deaths": len(res["deaths"]),
                                    "spawns": res["spawns"]}
                save_clips(clips)                         # ... then mark the clip done
            results[cid] = res
            found = f"{len(res['deaths'])} death(s)" if deaths_only else \
                f"{len(rows)} kill(s), {len(res['deaths'])} death(s)"
            log(f"  [{n}/{len(todo)}] {name}: {found} in {res['secs']}s{left}")
    return results


def plan(clips: dict, active: list[str], redo: str | None, stage: int | None) -> dict:
    """Decide which clips stages 2/3 must process."""
    redo_ids: set[str] = set()
    if redo:
        if redo == "all":
            redo_ids = set(active)
        else:
            redo_ids = set(matching({c: clips[c] for c in active}, redo))
            if not redo_ids:
                bad = next((e for c, e in clips.items() if e.get("unreadable")
                            and (redo in (c, e["path"]) or redo.lower() in e["name"].lower())), None)
                if bad:
                    raise SystemExit(f"--redo: {bad['name']} can't be read ({bad['unreadable']})")
                raise SystemExit(f"--redo: no clip matches {redo!r}")
    det, wep, skipped, new, deaths = [], [], [], [], []
    for cid in active:
        st = clips[cid].get("stages", {})
        redo_det = cid in redo_ids and stage in (None, 2)
        redo_wep = cid in redo_ids and stage == 3
        if redo_det or not st.get("detect"):
            det.append(cid)
            (new if cid not in redo_ids else []).append(cid)
        elif "spawns" not in st["detect"] and st["detect"].get("kills"):
            deaths.append(cid)      # analysed before deaths and spawns were (no kills: no streaks)
        if redo_det or redo_wep or not st.get("weapons"):
            wep.append(cid)
        if cid not in redo_ids and st.get("detect") and st.get("weapons"):
            skipped.append(cid)
    return {"detect": det, "deaths": deaths, "weapons": wep, "redo": sorted(redo_ids), "skipped": skipped,
            "new": new}


def what_changes(p: dict, redo: str | None, stage: int | None) -> str | None:
    """What a planned analysis does to the data, as its backup says it; None when it adds no
    kills and redoes nothing."""
    clips = lambda ids, kind="": f"{len(ids)} {kind}clip{'s' if len(ids) != 1 else ''}"
    if p["redo"] and stage in (None, 2):
        return f"before finding the kills in {clips(p['redo'])} again"
    if p["redo"] and stage == 3:
        return f"before identifying the weapons in {clips(p['redo'])} again"
    if p["detect"] and stage in (None, 2):
        return f"before analyzing {clips(p['detect'], 'new ')}"
    if p["deaths"] and stage in (None, 2):
        return f"before looking for deaths in {clips(p['deaths'])}"
    return None


def unnamed_kills() -> int:
    """Kills with no weapon name yet (named ones include "unknown" and "not a kill")."""
    return sum(1 for r in K.load() if not (r.get("weapon") or "").strip() and not K.is_true(r["manual"]))


def run_all(cfg: dict, sources=None, stage: int | None = None, redo: str | None = None, workers: int = 2,
            hint: str | None = None):
    """hint: where to name kills that need a weapon name (default: the review-kills command).
    Returns the names of recordings left for the next run: they're still being written."""
    from .weapons import run_weapons

    inv = run_inventory(cfg, sources)
    clips, active = inv["clips"], inv["active"]
    p = plan(clips, active, redo, stage)
    BK.before_analysis(what_changes(p, redo, stage))
    if stage == 3 and redo:
        # Redoing weapon labels only: clear automatic labels (manual ones are kept, and those the
        # kill feed gave as text, which only finding the kills reads).
        with DATA_LOCK:
            rows = K.load()
            for r in rows:
                if r["clip"] in p["redo"] and not K.is_true(r["manual"]) and not K.is_text(r):
                    r.update(weapon="", method="", confidence=r.get("detect_conf", r["confidence"]))
            K.save(rows)
    if stage in (None, 2) and (p["detect"] or p["deaths"]):
        from .names import ensure, not_found
        if not ensure(cfg, clips, p["detect"] + p["deaths"]):
            raise SystemExit(not_found(cfg["player_name"]))
    if stage in (None, 2):
        run_detection(clips, p["detect"], cfg, workers)
        run_detection(clips, p["deaths"], cfg, workers, deaths_only=True)
    if stage in (None, 2, 3):
        todo = sorted(set(p["weapons"]) | set(p["detect"]))
        todo = [c for c in todo if clips[c].get("stages", {}).get("detect")]
        run_weapons(clips, todo, hint)
    if stage in (None, 4):
        from .moments import run_moments
        run_moments(cfg)
    if stage in (None, 5):
        from .lowconf import run_lowconf
        run_lowconf(cfg)
    if stage in (None, 6):
        from .previews import run_previews
        run_previews(cfg)
    unnamed = unnamed_kills()
    if unnamed:
        log(f"\n{unnamed} kill(s) still need a weapon name: {hint or f'{CMD} review-kills'}")
    log(f"\nClips: {len(p['new'])} new, {len(p['skipped'])} skipped, {len(p['redo'])} redone"
        f" ({len(active)} in sources, {sum(1 for e in clips.values() if e.get('missing'))} missing)")
    return inv["writing"]
