"""`run.py review-kills`: a local page for checking kills one by one.

By default it lists kills without a weapon name, look-alike icons together (the groups stage 3
made), then the low-confidence ones (stage 5). With --weapon or --clip it lists every kill of
that weapon or clip instead, e.g. to check a weapon that is easy to confuse.
Each decision is saved as a manual correction in kills.csv, moments.csv is rebuilt, and a
confirmed icon that would help future matching is added to icons/. Unnamed kills that then
match a saved icon are named straight away (and unnamed again if that decision is changed).
"""
from __future__ import annotations

import json
import threading
import webbrowser
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from . import kills as K
from . import weapons as W
from .inventory import load_clips
from .moments import FIELDS as MOMENT_FIELDS, NOT_KILLS, build as build_moments
from .review import WEB, Handler as BaseHandler
from .util import CMD, ICONS, MOMENTS_CSV, ROOT, imread, load_config, log, read_json, write_csv

_lock = threading.Lock()
TEMPLATE_HELPS = (0.75, 0.93)   # add a confirmed icon if it resembles the weapon but isn't matched yet


class State:
    def __init__(self, cfg: dict, weapon: str | None, clip: str | None):
        self.cfg, self.weapon, self.clip = cfg, weapon, clip
        self.templates = W.load_templates()
        self.reviewed: dict[str, str] = {}      # key -> decision made in this session
        self.added_icon: dict[str, object] = {} # key -> icon file saved for that decision
        self.auto: dict[str, list[str]] = {}    # key -> kills named by the icon that decision saved
        self.group: dict[str, str] = {}         # key -> icon group id (stage 3), unnamed kills only
        self.queue = self._queue()

    def _queue(self) -> list[str]:
        th = float(self.cfg.get("low_confidence", 0.7))
        clips = load_clips()
        rows = K.load()
        if self.weapon:
            pick = [r for r in rows if (r.get("weapon") or "").lower() == self.weapon.lower()]
        elif self.clip:
            ids = {c for c, v in clips.items() if c.startswith(self.clip) or self.clip.lower() in v["name"].lower()}
            pick = [r for r in rows if r["clip"] in ids]
        else:
            # Kills without a weapon name (icons no saved icon matches) and low-confidence ones.
            pick = [r for r in rows if not K.is_true(r["manual"])
                    and (not (r.get("weapon") or "").strip() or float(r.get("confidence") or 0) < th)
                    and (r.get("weapon") or "").lower() not in NOT_KILLS]
            # Unnamed kills first, look-alike icons together, so a run of them is Enter, Enter, ...
            groups = read_json(W.GROUPS_JSON, []) or []
            order = {k: i for i, g in enumerate(groups) for k in g["members"]}
            self.group = {k: g["id"] for g in groups for k in g["members"]}
            unnamed = lambda r: not (r.get("weapon") or "").strip()
            pick.sort(key=lambda r: (not unnamed(r), order.get(K.key(r), len(groups)) if unnamed(r) else 0,
                                     r.get("recorded_at", ""), float(r["timestamp"])))
            return [K.key(r) for r in pick]
        pick.sort(key=lambda r: (r.get("recorded_at", ""), float(r["timestamp"])))
        return [K.key(r) for r in pick]

    def auto_named(self) -> set[str]:
        return {k for ks in self.auto.values() for k in ks}

    def title(self) -> str:
        if self.weapon:
            return f"All {self.weapon} kills"
        if self.clip:
            return f"Kills in clips matching '{self.clip}'"
        return "Kills to check (no weapon name, or low confidence)"


def kill_view(st: State, r: dict, clips: dict, moments: list[dict]) -> dict:
    cid, ts = r["clip"], float(r["timestamp"])
    info = clips.get(cid, {})
    img = imread(K.crop_path(cid, ts))
    cands = []
    if K.is_text(r):
        # The weapon was written in the feed: offer what was read (snapped to the list).
        from .weapon_text import snap
        txt = r.get("weapon_text") or ""
        if txt and txt != "?":
            name, q = snap(txt)
            cands = [{"weapon": name, "sim": q, "icon": None, "text": f"read: [{txt}]"}]
    elif img is not None:
        f = W.feature(img)
        best: dict[str, tuple[float, str]] = {}
        for name, tf, _, path in st.templates:
            s = W.similarity(f, tf)
            if s > best.get(name, (-1.0, ""))[0]:
                best[name] = (s, path.name)
        cands = [{"weapon": n, "sim": round(s, 3), "icon": f"/media/icons/{p}"}
                 for n, (s, p) in sorted(best.items(), key=lambda kv: -kv[1][0])[:3]]
    m = next((m for m in moments if m["clip"] == cid
              and any(abs(float(t) - ts) < 0.02 for t in m["kill_times"].split(";"))), None)
    rel = lambda p: "/media/" + p.relative_to(ROOT).as_posix()
    return {
        "key": K.key(r), "clip": cid, "clip_name": info.get("name", cid), "timestamp": ts,
        "recorded_at": r.get("recorded_at", ""), "weapon": r.get("weapon") or "", "method": r.get("method", ""),
        "confidence": float(r.get("confidence") or 0), "detect_conf": float(r.get("detect_conf") or 0),
        "manual": K.is_true(r["manual"]), "victim": r.get("victim", ""),
        "snapshot": rel(K.snap_path(cid, ts)), "line": rel(K.line_path(cid, ts)),
        "crop": rel(K.crop_path(cid, ts)) if img is not None else None,
        "candidates": cands, "decision": st.reviewed.get(K.key(r)),
        "auto": K.key(r) in st.auto_named() and K.key(r) not in st.reviewed,
        "group": st.group.get(K.key(r), ""),
        "weapon_text": r.get("weapon_text") or "",
        "preview": f"/media/{m['preview']}" if m else None,
        "preview_start": float(m["preview_start"]) if m else 0.0,
        "moment": f"{m['label']} ({m['kills']} kills)" if m else "",
    }


def weapon_names() -> list[str]:
    """Weapons you already have kills for (most used first), then the rest of the list."""
    counts: dict[str, int] = {}
    for r in K.load():
        w = r.get("weapon") or ""
        if w and w.lower() not in NOT_KILLS and w != "unknown":
            counts[w] = counts.get(w, 0) + 1
    used = sorted(counts, key=lambda w: -counts[w])
    rest = [w for w in W.weapon_list() if w not in counts and w.lower() not in NOT_KILLS and w != "unknown"]
    return used + rest


def decide(st: State, key: str, weapon: str | None, not_a_kill: bool) -> dict:
    rows = K.load()
    r = next((r for r in rows if K.key(r) == key), None)
    if r is None:
        return {"error": "unknown kill"}
    weapon = "not a kill" if not_a_kill else (weapon or "").strip()
    if not weapon:
        return {"error": "no weapon given"}
    r.update(weapon=weapon, method="manual", confidence="1.00", manual="true")
    K.save(rows)
    # Changing your mind: drop the icon the earlier decision on this kill added, and unname the
    # kills that icon named.
    old_icon = st.added_icon.pop(key, None)
    if old_icon is not None and old_icon.exists():
        old_icon.unlink()
        st.templates = W.load_templates()
    reverted = unname(st.auto.pop(key, []))
    added = False
    # Only icon lines teach icons/: a text line's crop shows "[weapon]" text.
    if not not_a_kill and weapon != "unknown" and not K.is_text(r):
        img = imread(K.crop_path(r["clip"], r["timestamp"]))
        if img is not None:
            f = W.feature(img)
            own = [W.similarity(f, tf) for n, tf, _, _ in st.templates if n == weapon]
            best_own = max(own) if own else 0.0
            if not own or TEMPLATE_HELPS[0] <= best_own < TEMPLATE_HELPS[1]:
                st.added_icon[key] = W.save_template(weapon, img)
                st.templates = W.load_templates()
                added = True
    # A new icon names the unnamed kills on the list that match it now (no new icon: nothing new
    # can match, only the groups are tidied).
    waiting = [k for k in st.queue if k != key and k not in st.reviewed] if added else []
    also = W.match_saved_icons(waiting, st.templates)
    if also:
        st.auto[key] = [k for k, _ in also]
    # Weapons stage bookkeeping and moments (cheap) follow every change.
    clips = load_clips()
    W.mark_weapon_stage(clips, sorted({r["clip"]} | {k.rsplit("@", 1)[0] for k in reverted + [k for k, _ in also]}))
    write_csv(MOMENTS_CSV, build_moments(st.cfg), MOMENT_FIELDS)
    st.reviewed[key] = weapon
    return {"ok": True, "weapon": weapon, "icon_added": added,
            "also_named": [{"key": k, "weapon": w} for k, w in also], "reverted": reverted}


def unname(keys: list[str]) -> list[str]:
    """Clear the weapon of kills named automatically from an icon that was taken back (not
    ones decided by hand since). Returns the keys cleared."""
    if not keys:
        return []
    want = set(keys)
    rows = K.load()
    out = []
    for r in rows:
        if K.key(r) in want and not K.is_true(r["manual"]) and r.get("method") == "icon-match":
            r.update(weapon="", method="", confidence=r.get("detect_conf") or r["confidence"])
            out.append(K.key(r))
    K.save(rows)
    return out


class KillHandler(BaseHandler):
    st: State = None

    def do_GET(self):
        u = urlparse(self.path)
        path = unquote(u.path)
        try:
            if path in ("/", "/index.html"):
                return self._file(WEB / "kills.html")
            if path == "/api/kills":
                clips = load_clips()
                from .moments import load as load_moments
                moments = load_moments()
                rows = {K.key(r): r for r in K.load()}
                items = [kill_view(self.st, rows[k], clips, moments) for k in self.st.queue if k in rows]
                return self._json({"title": self.st.title(), "kills": items, "weapons": weapon_names()})
            if path.startswith("/media/icons/"):
                f = (ICONS / path[len("/media/icons/"):]).resolve()
                if not str(f).startswith(str(ICONS.resolve())):
                    return self.send_error(403)
                return self._file(f)
            if path.startswith("/media/work/"):
                f = (ROOT / path[len("/media/"):]).resolve()
                if not str(f).startswith(str((ROOT / "work").resolve())):
                    return self.send_error(403)
                return self._file(f)
            self.send_error(404)
        except (ConnectionError, BrokenPipeError):
            pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        data = json.loads(self.rfile.read(n) or b"{}")
        if urlparse(self.path).path != "/api/decide":
            return self._json({"error": "not found"}, 404)
        with _lock:
            res = decide(self.st, data.get("key", ""), data.get("weapon"), bool(data.get("not_a_kill")))
        return self._json(res, 400 if "error" in res else 200)


def serve(port: int = 8766, weapon: str | None = None, clip: str | None = None, open_browser: bool = True):
    st = State(load_config(), weapon, clip)
    KillHandler.st = st
    srv = ThreadingHTTPServer(("127.0.0.1", port), KillHandler)
    url = f"http://127.0.0.1:{port}/"
    log(f"{st.title()}: {len(st.queue)} to check at {url}  (Ctrl+C to stop)")
    if not st.queue:
        log("Nothing to check.")
    if open_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    if st.reviewed:
        log(f"Saved {len(st.reviewed)} decision(s). Run `{CMD}` to refresh previews and the review list.")
