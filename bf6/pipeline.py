"""Analysis stages 1-6 with incremental, resumable bookkeeping."""
from __future__ import annotations

import shutil
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta

from . import kills as K
from .detect import detect_clip, snapshot
from .inventory import run_inventory, save_clips
from .util import CMD, DATA_LOCK, WORK, Progress, atomic_imwrite, log


def _rec_plus(rec: str, t: float) -> str:
    try:
        return (datetime.fromisoformat(rec) + timedelta(seconds=float(t))).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return rec or ""


def detect_one(cid: str, entry: dict, cfg: dict) -> dict:
    """Run kill detection for one clip and write its crops. Returns rows (not yet saved)."""
    path = entry["path"]
    for sub in ("crops", "lines", "snaps"):
        shutil.rmtree(WORK / sub / cid, ignore_errors=True)

    def save_media(k):
        if k.get("icon") is not None and k["icon"].size:
            atomic_imwrite(K.crop_path(cid, k["timestamp"]), k["icon"])
        atomic_imwrite(K.line_path(cid, k["timestamp"]), k["line"])
        snapshot(path, k["timestamp"] + 0.5, K.snap_path(cid, k["timestamp"]))

    t0 = time.time()
    res = detect_clip(path, entry, cfg, save_media)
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
    return {"rows": rows, "preexisting": res["preexisting"], "secs": round(time.time() - t0, 1)}


def keep_manual(old: list[dict], new: list[dict]) -> list[dict]:
    """When redoing, carry over weapon names you corrected (manual=true) to kills within ±1 s."""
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
        if d > 1.0:
            break
        if i in used_new or j in used_old:
            continue
        used_new.add(i)
        used_old.add(j)
        new[i].update(weapon=manual[j]["weapon"], method="manual", confidence="1.00", manual="true")
    return new


def run_detection(clips: dict, todo: list[str], cfg: dict, workers: int = 2) -> dict:
    log(f"Stage 2: kill detection ({len(todo)} clip{'s' if len(todo) != 1 else ''} to process)")
    results = {}
    if not todo:
        return results
    # Time left goes by clip length (decoding time is about proportional to it).
    length = {cid: float(clips[cid].get("duration") or 0) or 60.0 for cid in todo}
    prog = Progress(sum(length.values()))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(detect_one, cid, clips[cid], cfg): cid for cid in todo}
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
                old = [r for r in K.load() if r["clip"] == cid]
                rows = keep_manual(old, res["rows"])
                K.replace_clip_rows(cid, rows)            # kills first ...
                st = clips[cid].setdefault("stages", {})
                st.pop("weapons", None)
                st["detect"] = {"done": datetime.now().isoformat(timespec="seconds"), "kills": len(rows),
                                "preexisting_lines": res["preexisting"]}
                save_clips(clips)                         # ... then mark the clip done
            results[cid] = res
            log(f"  [{n}/{len(todo)}] {name}: {len(rows)} kill(s) in {res['secs']}s{left}")
    return results


def plan(clips: dict, active: list[str], redo: str | None, stage: int | None) -> dict:
    """Decide which clips stages 2/3 must process."""
    redo_ids: set[str] = set()
    if redo:
        if redo == "all":
            redo_ids = set(active)
        else:
            redo_ids = {c for c in active if c == redo or c.startswith(redo)
                        or clips[c]["name"] == redo or clips[c]["path"] == redo
                        or redo.lower() in clips[c]["name"].lower()}
            if not redo_ids:
                raise SystemExit(f"--redo: no clip matches {redo!r}")
    det, wep, skipped, new = [], [], [], []
    for cid in active:
        st = clips[cid].get("stages", {})
        redo_det = cid in redo_ids and stage in (None, 2)
        redo_wep = cid in redo_ids and stage == 3
        if redo_det or not st.get("detect"):
            det.append(cid)
            (new if cid not in redo_ids else []).append(cid)
        if redo_det or redo_wep or not st.get("weapons"):
            wep.append(cid)
        if cid not in redo_ids and st.get("detect") and st.get("weapons"):
            skipped.append(cid)
    return {"detect": det, "weapons": wep, "redo": sorted(redo_ids), "skipped": skipped, "new": new}


def unnamed_kills() -> int:
    """Kills with no weapon name yet (named ones include "unknown" and "not a kill")."""
    return sum(1 for r in K.load() if not (r.get("weapon") or "").strip() and not K.is_true(r["manual"]))


def run_all(cfg: dict, sources=None, stage: int | None = None, redo: str | None = None, workers: int = 2,
            hint: str | None = None):
    """hint: where to name kills that need a weapon name (default: the review-kills command)."""
    from .weapons import run_weapons

    inv = run_inventory(cfg, sources)
    clips, active = inv["clips"], inv["active"]
    p = plan(clips, active, redo, stage)
    if stage == 3 and redo:
        # Redoing weapon labels only: clear automatic labels (manual ones are kept).
        with DATA_LOCK:
            rows = K.load()
            for r in rows:
                if r["clip"] in p["redo"] and not K.is_true(r["manual"]):
                    r.update(weapon="", method="", confidence=r.get("detect_conf", r["confidence"]))
            K.save(rows)
    if stage in (None, 2) and p["detect"]:
        from .names import ensure
        if not ensure(cfg, clips, p["detect"]):
            raise SystemExit(1)
    if stage in (None, 2):
        run_detection(clips, p["detect"], cfg, workers)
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
