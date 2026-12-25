"""`run.py review-kills`: a local page for checking kills one by one (web/kills.html, served
by the home page's server at /kills/).

By default it lists kills without a weapon name, look-alike icons together (the groups stage 3
made), then the low-confidence ones (stage 5). With --weapon or --clip it lists every kill of
that weapon or clip instead, e.g. to check a weapon that is easy to confuse.
Each decision is saved as a manual correction in kills.csv, moments.csv is rebuilt, and a
confirmed icon that would help future matching is added to icons/. Unnamed kills that then
match a saved icon are named straight away (and unnamed again if that decision is changed). So are
the kills whose feed line has the same weapon text as the one you named.
The last decision can be undone: undo() puts everything it changed back as it was.
"""
from __future__ import annotations

from urllib.parse import quote

from . import kills as K
from . import weapon_text as WT
from . import weapons as W
from .inventory import load_clips
from .moments import FIELDS as MOMENT_FIELDS, NOT_KILLS, build as build_moments
from .util import MOMENTS_CSV, ROOT, delete_file, imread, locked, low_confidence, read_made, write_csv


class State:
    def __init__(self, cfg: dict, weapon: str | None, clip: str | None):
        self.cfg, self.weapon, self.clip = cfg, weapon, clip
        self.low = low_confidence(cfg)
        self.templates = W.load_templates()
        self.reviewed: dict[str, str] = {}      # key -> decision made in this session
        self.added_icon: dict[str, object] = {} # key -> icon file saved for that decision
        self.auto: dict[str, list[str]] = {}    # key -> kills named by the icon (or text) of that decision
        self.texts: dict[str, dict] = {}        # key -> those named by its text: {key: row as it was}
        self.undo: dict | None = None           # the last decision, for undo()
        self.group: dict[str, str] = {}         # key -> icon group id (stage 3), unnamed kills only
        self.rows: dict[str, dict] = {}         # key -> kills.csv row, of the kills payload() listed
        self.icons_sig: tuple = (None, ())      # (templates, their files' names and times)
        self.queue = self._queue()

    def _queue(self) -> list[str]:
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
                    and (not (r.get("weapon") or "").strip() or float(r.get("confidence") or 0) < self.low)
                    and (r.get("weapon") or "").lower() not in NOT_KILLS]
            # Unnamed kills first, look-alike icons together, so a run of them is Enter, Enter, ...
            groups = read_made(W.GROUPS_JSON, []) or []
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


# Candidates worked out so far, per kill, while the saved icons stay the same (kept across
# page reloads; a decision that saves or removes an icon starts them over).
_cands: dict = {"icons": None, "kills": {}}


def clear_candidates():
    _cands.update(icons=None, kills={})


def _mtime(p) -> int:
    try:
        return p.stat().st_mtime_ns
    except OSError:
        return -1


def candidates(st: State, key: str) -> list[dict] | None:
    """The weapons to offer for one kill (None: not a kill on the list): what was read for a
    kill whose weapon was written in the feed, else the three closest saved icons. Worked out
    when the page shows the kill (comparing a crop with every saved icon takes ~20 ms; doing
    it for a whole list up front took seconds), against the icons as they are now."""
    r = st.rows.get(key) or next((r for r in K.load() if K.key(r) == key), None)
    if r is None:
        return None
    if K.is_text(r):        # no icons to compare, and what is read changes with the names you confirm
        return _text_candidates(r)
    if st.icons_sig[0] is not st.templates:   # decide() loads them again when it saves an icon
        st.icons_sig = (st.templates, tuple((p.name, _mtime(p)) for *_, p in st.templates))
    if _cands["icons"] != st.icons_sig[1]:
        _cands.update(icons=st.icons_sig[1], kills={})
    ck = (key, _mtime(K.crop_path(r["clip"], r["timestamp"])))
    if ck not in _cands["kills"]:
        _cands["kills"][ck] = _candidates(st, r)
    return _cands["kills"][ck]


def _text_candidates(r: dict) -> list[dict]:
    """The weapon was written in the feed: what was read, and if that is only close to a known name,
    both (what the kill is called now first)."""
    txt = r.get("weapon_text") or ""
    if not txt or txt == "?":
        return []
    name, q = WT.snap(txt)
    out = [{"weapon": name, "sim": q, "icon": None, "text": f"read: [{txt}]"}]
    if WT.UNLISTED < q < WT.SURE:
        out[0]["text"] = f"close to [{txt}]"
        out.append({"weapon": txt, "sim": WT.UNLISTED, "icon": None, "text": "as written"})
        out.sort(key=lambda c: c["weapon"] != r.get("weapon"))
    return out


def _candidates(st: State, r: dict) -> list[dict]:
    img = imread(K.crop_path(r["clip"], r["timestamp"]))
    if img is None:
        return []
    f = W.feature(img)
    best: dict[str, tuple[float, str]] = {}
    for name, tf, _, path in st.templates:
        s = W.similarity(f, tf)
        if s > best.get(name, (-1.0, ""))[0]:
            best[name] = (s, path.name)
    return [{"weapon": n, "sim": round(s, 3), "icon": "/media/icons/" + quote(p)}
            for n, (s, p) in sorted(best.items(), key=lambda kv: -kv[1][0])[:3]]


def kill_view(st: State, r: dict, clips: dict, moments: list[dict]) -> dict:
    """One kill on the list (its weapon candidates come separately: candidates())."""
    cid, ts = r["clip"], float(r["timestamp"])
    info = clips.get(cid, {})
    crop = K.crop_path(cid, ts)
    m = next((m for m in moments if m["clip"] == cid
              and any(abs(float(t) - ts) < 0.02 for t in m["kill_times"].split(";"))), None)
    rel = lambda p: "/media/" + p.relative_to(ROOT).as_posix()
    return {
        "key": K.key(r), "clip": cid, "clip_name": info.get("name", cid), "timestamp": ts,
        "recorded_at": r.get("recorded_at", ""), "weapon": r.get("weapon") or "", "method": r.get("method", ""),
        "confidence": float(r.get("confidence") or 0), "detect_conf": float(r.get("detect_conf") or 0),
        "manual": K.is_true(r["manual"]), "victim": r.get("victim", ""),
        "snapshot": rel(K.snap_path(cid, ts)), "line": rel(K.line_path(cid, ts)),
        "crop": rel(crop) if crop.exists() else None,
        "decision": st.reviewed.get(K.key(r)),
        "auto": K.key(r) in st.auto_named() and K.key(r) not in st.reviewed,
        "group": st.group.get(K.key(r), ""),
        "weapon_text": r.get("weapon_text") or "",
        "preview": f"/media/{m['preview']}" if m else None,
        "preview_start": float(m["preview_start"]) if m else 0.0,
        "moment": f"{m['label']} ({m['kills']} kill{'' if int(m['kills']) == 1 else 's'})" if m else "",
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
    if not not_a_kill:
        if not (weapon or "").strip():
            return {"error": "no weapon given"}
        try:
            weapon = W.weapon_name(weapon, W.names_there(rows))
        except SystemExit as e:
            return {"error": str(e)}
        not_a_kill = weapon.lower() in NOT_KILLS      # typed
    if not_a_kill:
        weapon = "not a kill"
    # As it was, for undo().
    before = {K.key(x): dict(x) for x in rows}
    groups = read_made(W.GROUPS_JSON, []) or []
    session = [(d, d.get(key)) for d in (st.reviewed, st.added_icon, st.auto, st.texts)]
    old_bytes = None
    was_named = {r.get("weapon") or ""}
    r.update(weapon=weapon, method="manual", confidence="1.00", manual="true")
    K.save(rows)
    # Changing your mind: drop the icon the earlier decision on this kill added, and unname the
    # kills that icon named.
    old_icon = st.added_icon.pop(key, None)
    if old_icon is not None and old_icon.exists():
        old_bytes = old_icon.read_bytes()
        delete_file(old_icon)
        st.templates = W.load_templates()
    reverted = unname(st.auto.pop(key, []))
    restored = put_back(st.texts.pop(key, {}))
    added = False
    # Only icon lines teach icons/: a text line's crop shows "[weapon]" text.
    if not not_a_kill and weapon != "unknown" and not K.is_text(r):
        img = imread(K.crop_path(r["clip"], r["timestamp"]))
        # A faint icon (over a bright background) would match other weapons: never saved.
        if img is not None and W.icon_quality(img) >= W.ICON_CONTRAST_MIN:
            f = W.feature(img)
            own = [W.similarity(f, tf) for n, tf, _, _ in st.templates if n == weapon]
            best_own = max(own) if own else 0.0
            best_other = max((W.similarity(f, tf) for n, tf, _, _ in st.templates if n != weapon), default=0.0)
            # Saved icons would name it as another weapon: keep it, or that mistake repeats.
            misnamed = best_other >= W.MATCH_OK and best_other >= best_own
            # Its weapon's icons don't match it yet (however unlike them it looks: one bad icon
            # must not stop every later decision from teaching icons/), or it would be misnamed.
            if best_own < W.MATCH_OK or misnamed:
                st.added_icon[key] = W.save_template(weapon, img)
                st.templates = W.load_templates()
                added = True
    # A new icon names the unnamed kills on the list that match it now (no new icon: nothing new
    # can match, only the groups are tidied).
    waiting = [k for k in st.queue if k != key and k not in st.reviewed] if added else []
    also = W.match_saved_icons(waiting, st.templates)
    if also:
        st.auto[key] = [k for k, _ in also]
    # Text lines: the others that say the same (those just put back too, if another kill you named
    # says what their text is).
    rows = K.load()
    texts = WT.name_same_text(rows, {weapon, *was_named}) if K.is_text(r) else {}
    if texts:
        K.save(rows)
        st.texts[key], st.auto[key] = texts, list(texts)
    same = [{f: x[f] for f in ("weapon", "method", "confidence")} | {"key": K.key(x)}
            for x in rows if K.key(x) in texts]
    refresh(st, [key, *reverted, *restored, *(k for k, _ in also), *texts])
    st.reviewed[key] = weapon
    after = {K.key(x): x for x in K.load()}
    icon = st.added_icon.get(key)
    st.undo = {"key": key, "session": session, "groups": groups,
               "rows": {k: (before[k], x) for k, x in after.items()
                        if k in before and (k == key or label(x) != label(before[k]))},
               "icon": (icon, icon.read_bytes()) if icon else None,
               "old_icon": (old_icon, old_bytes) if old_bytes is not None else None,
               "matched": icon_matched(after.values(), icon), "had": set(before)}
    return {"ok": True, "weapon": weapon, "icon_added": added,
            "also_named": [{"key": k, "weapon": w} for k, w in also] + same, "reverted": reverted,
            "restored": restored}


def refresh(st: State, keys: list[str]):
    """Weapons stage bookkeeping (of these kills' clips) and moments (cheap) follow every change."""
    W.mark_weapon_stage(load_clips(), sorted({k.rsplit("@", 1)[0] for k in keys}))
    write_csv(MOMENTS_CSV, build_moments(st.cfg), MOMENT_FIELDS)


LABEL = ("weapon", "method", "confidence", "manual")      # what a decision writes in a kill's row


def label(r: dict) -> tuple:
    return tuple(r.get(f) or "" for f in LABEL)


def icon_matched(rows, icon) -> set[str]:
    """The kills named, not by hand, from saved icons of the weapon `icon` (a file) is of."""
    if icon is None:
        return set()
    name = W.icon_name(icon.stem)[0]
    return {K.key(r) for r in rows if r.get("method") == "icon-match" and r.get("weapon") == name
            and not K.is_true(r["manual"])}


def undo(st: State, key: str) -> dict:
    """Takes back the last decision, if it was on kill `key`: the kill, the icons, the kills those
    icons named and the icon groups are as they were before it. A kill that changed since (decided
    by hand in another tab, on the command line or in kills.csv) stays as it is now."""
    u = st.undo
    if u is None or u["key"] != key:
        return {"error": "Can't undo: that isn't the last decision any more"}
    now = {K.key(r): r for r in K.load()}
    if key not in now or label(now[key]) != label(u["rows"][key][1]):
        st.undo = None
        return {"error": "Not undone: that kill was changed again since"}
    # Icons first: if Windows refuses (a file in use), nothing has changed yet.
    icon, data = u["icon"] or (None, None)
    if icon is not None and icon.exists() and icon.read_bytes() == data:
        delete_file(icon)
    old_icon = W.restore_icon(*u["old_icon"]) if u["old_icon"] else None
    if u["icon"] or u["old_icon"]:
        st.templates = W.load_templates()
    kept = []
    for k, (was, then) in u["rows"].items():
        r = now.get(k)
        if r is not None and label(r) == label(then):
            r.update({f: was.get(f, "") for f in LABEL})
        elif r is not None and K.is_true(r["manual"]):
            kept.append(k)
    K.save(list(now.values()))
    # Kills an analysis (or another tab) named since, perhaps from the icon that's gone: matched
    # again with the icons there are.
    later = unname(sorted(icon_matched(now.values(), icon) - u["matched"] - set(u["rows"])))
    if later:
        W.match_saved_icons(later, st.templates)
    if K.is_text(now[key]):
        later += forget_text(u["rows"][key][1]["weapon"], u["had"])
    W.restore_groups(u["groups"])
    refresh(st, [*u["rows"], *later])
    for d, was in u["session"]:
        d.pop(key, None)
        if was is not None:
            d[key] = was
    if old_icon:
        st.added_icon[key] = old_icon
    st.undo = None
    return {"ok": True, "kept": kept, "kills": views(st, [*u["rows"], *later])}


def forget_text(weapon: str, had: set[str]) -> list[str]:
    """Kills an analysis found since (not in `had`) and named from a text you confirmed as `weapon`,
    which was taken back: labeled as if it never was. Returns their keys."""
    rows = K.load()
    out = []
    for r in rows:
        if (K.is_text(r) and r.get("weapon") == weapon and K.key(r) not in had and not K.is_true(r["manual"])
                and WT.snap(r["weapon_text"])[1] < WT.SURE):
            WT.unlearn(r)
            out.append(K.key(r))
    if out:
        K.save(rows)
    return out


def put_back(was: dict[str, dict]) -> dict[str, dict]:
    """The kills a text decision named (`was`: their rows before it) get their earlier label back,
    not those you decided since. Returns {key: that label}."""
    rows = K.load() if was else []
    out = {}
    for r in rows:
        k = K.key(r)
        if k in was and not K.is_true(r["manual"]):
            r.update({f: was[k].get(f) or "" for f in LABEL})
            out[k] = {f: r[f] for f in ("weapon", "method", "confidence")}
    if out:
        K.save(rows)
    return out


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


def payload(st: State) -> dict:
    """What the page shows: the kills on the list, in order, and the weapon names to pick from."""
    rows = {K.key(r): r for r in K.load()}
    st.rows = {k: rows[k] for k in st.queue if k in rows}
    return {"title": st.title(), "kills": views(st, st.rows), "weapons": weapon_names(),
            "low_confidence": st.low}


def views(st: State, keys) -> list[dict]:
    """kill_view of these kills as they are now (those on the list), in the list's order."""
    from .moments import load as load_moments
    clips, moments, keys = load_clips(), load_moments(), set(keys)
    rows = {K.key(r): r for r in K.load()}
    return [kill_view(st, rows[k], clips, moments) for k in st.queue if k in keys and k in rows]


@locked
def decide_locked(st: State, key: str, weapon: str | None, not_a_kill: bool) -> dict:
    """decide(), holding the data lock (the home page may be analysing at the same time)."""
    return decide(st, key, weapon, not_a_kill)


@locked
def undo_locked(st: State, key: str) -> dict:
    """undo(), holding the data lock."""
    return undo(st, key)


def serve(port: int = 8765, weapon: str | None = None, clip: str | None = None, open_browser: bool = True):
    """`review-kills`: the home page's server, opened at the kill review page."""
    from urllib.parse import urlencode

    from .home import serve as serve_home
    q = urlencode({k: v for k, v in (("weapon", weapon), ("clip", clip)) if v})
    serve_home(port, path="/kills/" + (f"?{q}" if q else ""), open_browser=open_browser, analyse=False)
