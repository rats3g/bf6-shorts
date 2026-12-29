"""The phone page: a server of its own for a phone on the home network (web/phone.html).

The home page's server (bf6/home.py) stays on 127.0.0.1. This one is started by "Use my phone" there and
stopped by its off button or when the tool closes; nothing about it is saved. It has only the actions
in Handler.GET and Handler.POST below: a new one is added there or it doesn't exist.

Signing in: the PC shows a QR code with a link that has a code in it. The page behind the link (the only
thing a phone sees without signing in) sends the code and gets a cookie. A code works once, for a few minutes,
and only while the PC shows it; a sign-in works only from the address it was made from. All of it is plain
http, so whoever can listen in on the network could read along: see "Is it safe?" in the README.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import secrets
import socket
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

import cv2

from . import looks as L
from . import presets as PR
from . import review as RV
from . import shorts as R
from . import stats as ST
from . import upload as UP
from .inventory import load_clips
from .moments import used_weapons, whole, with_streaks
from .serving import Refused, Replies
from .shorts import merged
from .util import ROOT, SHORTS, WORK, atomic_write_json, delete_file, log, parse_since, read_json

WEB = RV.WEB
PORT = 8790
COOKIE = "bf6phone"
CODE_SECONDS = 600           # a code that nobody scanned stops working
UNDO_MAX = 50                # changes a phone can take back, per short
BODY_MAX = 64 * 1024
HOME_NETS = [ipaddress.ip_network(n) for n in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")]


class Sorry(Refused):
    """What can't be done, as the phone shows it."""

    def __init__(self, text: str, code: int = 409):
        super().__init__(text)
        self.code = code


# ---------------------------------------------------------------- the network
def is_home(address: str) -> bool:
    """An address of a home network: never reachable from the internet, nor used by it."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.version == 4 and any(ip in n for n in HOME_NETS)


def addresses() -> list[str]:
    """This PC's home network addresses, the one it reaches the internet with first (others are often of
    virtual machines)."""
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))      # sends nothing: only picks the way out
            found.append(s.getsockname()[0])
        except OSError:
            pass
    try:
        found += sorted({i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)},
                        key=lambda a: (not a.startswith("192.168."), a))
    except OSError:
        pass
    return [a for a in dict.fromkeys(found) if is_home(a)]


def qr_path(text: str) -> tuple[int, str]:
    """A QR code as (its size in modules, the SVG path of the dark ones)."""
    p = cv2.QRCodeEncoder_Params()
    p.mode, p.correction_level = cv2.QRCodeEncoder_MODE_BYTE, cv2.QRCodeEncoder_CORRECT_LEVEL_M
    m = cv2.QRCodeEncoder_create(p).encode(text)
    return len(m), "".join(f"M{x} {y}h1v1h-1z" for y, row in enumerate(m) for x, v in enumerate(row) if v < 128)


# ---------------------------------------------------------------- who is signed in
@dataclass
class SignedIn:
    id: int
    kind: str                # "iPhone", ...: from what its browser says
    address: str
    since: float = field(default_factory=time.time)
    undo: dict[str, list[dict]] = field(default_factory=dict)      # short -> its changes, the last one last


def kind_of(agent: str) -> str:
    return next((k for k in ("iPhone", "iPad", "Android") if k in agent), "Phone") + (" phone" if "Android" in agent else "")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"       # as home.Server
    request_queue_size = 64

    def handle_error(self, request, client_address):
        pass                          # a phone that went away


class Phone:
    """Phone access: off until `on`. The functions are what the home page's server does for it:
    build(name), cancel(name), job(name) -> the short's build as home.Job.view gives it, rename(name, new)
    -> {"name": the new one}, titles(name, do) -> the dice beside its title, as home.titles_by_phone gives it."""

    def __init__(self, build, cancel, job, rename, titles):
        self.build, self.cancel, self.job, self.rename, self.titles = build, cancel, job, rename, titles
        self.lock = threading.RLock()
        self.server: Server | None = None
        self.signed_in: dict[str, SignedIn] = {}       # by what the cookie holds
        self.code, self.code_until, self.codes = "", 0.0, 0
        self.count = 0

    # -- the PC's side
    def on(self, address: str | None = None) -> dict:
        with self.lock:
            found = addresses()
            if not found:
                raise Sorry("This PC isn't on a home network. Connect it to the same Wi-Fi or router as your phone, then try again.")
            address = address or (self.server.server_address[0] if self.server else found[0])
            if address not in found:
                raise Sorry(f"{address} isn't an address of this PC on a home network")
            if self.server and self.server.server_address[0] == address:
                return self.status()
            self.off()
            for port in range(PORT, PORT + 20):
                try:
                    self.server = Server((address, port), Handler)
                    break
                except OSError:
                    continue
            else:
                raise Sorry(f"No free port from {PORT} to {PORT + 19}: close other programs using them.")
            self.server.phone = self
            threading.Thread(target=self.server.serve_forever, name="phone", daemon=True).start()
            log(f"Phone access is on, at {self.url} (only for phones that scanned a code)")
            return self.status()

    def off(self):
        with self.lock:
            srv, self.server = self.server, None
            self.signed_in.clear()
            self.cancel_code()
        if srv:
            srv.shutdown()
            srv.server_close()
            log("Phone access is off")

    @property
    def url(self) -> str:
        return "http://{}:{}/".format(*self.server.server_address) if self.server else ""

    def new_code(self) -> dict:
        """A code for one more phone, in place of one not used yet."""
        with self.lock:
            if not self.server:
                raise Sorry("Phone access is off")
            self.code, self.code_until = secrets.token_urlsafe(16), time.time() + CODE_SECONDS
            self.codes += 1
            size, path = qr_path(f"{self.url}#{self.code}")
            return {"code": self.codes, "size": size, "path": path}

    def cancel_code(self):
        with self.lock:
            self.code = ""

    def sign_out(self, id):
        with self.lock:
            self.signed_in = {k: s for k, s in self.signed_in.items() if s.id != id}

    def status(self) -> dict:
        with self.lock:
            return {"on": bool(self.server), "url": self.url, "addresses": addresses(),
                    "address": self.server.server_address[0] if self.server else None,
                    "waiting": self.codes if self.code and time.time() < self.code_until else None,      # the code that works now
                    "phones": [{"id": s.id, "kind": s.kind, "address": s.address, "since": s.since}
                               for s in self.signed_in.values()]}

    # -- the phone's side
    def sign_in(self, code, address: str, agent: str, was: str = "") -> str | None:
        """What the phone's cookie gets, for a code that works now; the code is used up. was: what its
        cookie has, if it was signed in before."""
        with self.lock:
            good = (self.server and self.code and time.time() < self.code_until and isinstance(code, str)
                    and secrets.compare_digest(code.encode(), self.code.encode()))
            if not good:
                return None
            self.cancel_code()
            self.count += 1
            self.signed_in.pop(was, None)
            key = secrets.token_urlsafe(32)
            s = self.signed_in[key] = SignedIn(self.count, kind_of(agent), address)
        log(f"{s.kind} at {address} signed in")
        return key

    def who(self, key: str, address: str) -> SignedIn | None:
        with self.lock:
            s = self.signed_in.get(key) if self.server else None
            return s if s and s.address == address else None


# ---------------------------------------------------------------- what the phone sees
def short_named(name) -> str:
    """name, when a short's folder is called exactly that."""
    if isinstance(name, str) and SHORTS.is_dir() and any(d.name == name and (d / "recipe.yaml").is_file() for d in SHORTS.iterdir()):
        return name
    raise Sorry("That short is gone: renamed or deleted on the PC", 404)


def rev(cuts: list[dict]) -> str:
    """What a cut list (shorts.cards) holds, to notice a change made on the PC meanwhile."""
    return hashlib.sha1(json.dumps([[r.get(k) or "" for k in (*R.CUT_FIELDS[1:], R.QUIET)] for r in R.rows_of(cuts)]).encode()).hexdigest()[:12]


def _cuts(name: str) -> list[dict]:
    """A short's cut list as the page shows it: one card for a cut whose quiet parts are left out."""
    return R.cards(R.load_short(name)["cutlist"])


def _built(name: str) -> dict | None:
    b = R.built(name)
    if not b:
        return None
    return {"video": f"/video/{quote(name)}.mp4?v={int(b['mtime'] * 1000)}", "save": f"/save/{quote(name)}.mp4?v={int(b['mtime'] * 1000)}",
            "stale": b["stale"], "built": b["built"], "size": b["size"]}


def _job(ph: Phone, name: str) -> dict | None:
    j = ph.job(name)
    return {k: j[k] for k in ("id", "state", "position", "progress", "left", "error")} if j else None


def build_view(ph: Phone, name: str) -> dict:
    return {"job": _job(ph, name), "built": _built(name)}


def shorts_view(ph: Phone, who, q) -> dict:
    (good, bad), sequels = R.read_shorts(), R.sequels()
    return {"shorts": [{"name": s["name"], "cuts": s["cuts"], "left": s["candidates"], "length": s["length"],
                        "thumb": f"/thumb/{quote(s['thumb'].rsplit('/', 1)[1])}" if s["thumb"] else None,
                        "posted": bool(s["posted"]), "sequels": sequels.get(s["name"], []), **build_view(ph, s["name"])} for s in good],
            "unreadable": [s["name"] for s in bad]}


def _moment(m: dict) -> dict:
    """A moment for the page: its preview plays from `from` to `to` (seconds in the preview); its `parts` when quiet ones
    between them are left out."""
    a, b = m.get("in", m["default_in"]), m.get("out", m["default_out"])
    t0, end = m["preview_start"], m["preview_end"]
    parts = (m.get("parts") if "in" in m else m.get("default_parts")) or [(a, b)]
    return {"label": m["label"], "multi": m.get("multi") or None, "kills": m["kills"], "weapons": m["weapons"], "recorded_at": m["recorded_at"],
            "seconds": round(sum(y - x for x, y in parts), 1), "parts": [[round(max(0.0, x - t0), 2), round(min(y, end) - t0, 2)] for x, y in parts],
            "from": round(max(0.0, a - t0), 2), "to": round(min(b, end) - t0, 2),
            "kill_times": [round(t - t0, 2) for t in m["kill_times"] if any(x <= t <= y for x, y in parts)],
            "thumb": f"/thumb/{quote(m['id'])}.jpg", "preview": f"/preview/{quote(m['id'])}.mp4",
            "unsure": m["min_confidence"] < m["low_confidence"]}


def short_view(ph: Phone, who: SignedIn, q: dict) -> dict:
    name = short_named(q.get("name"))
    with RV.changing():
        s, listed = RV.state(name), _cuts(name)
        low = {"low_confidence": s["low_confidence"]}
        undo = (who.undo.get(name) or [None])[-1]
        cuts = [{"missing": True, "seconds": round(sum(b - a for a, b in c["parts"] or [(c["in"], c["out"])]), 1)} if c["missing"] else
                {**_moment({**c, **low}), "text": c["text"], "gone": c["clip_gone"]} for c in s["cutlist"]]
        try:
            style = R.short_style(name, s["recipe"])
            seconds = R.length(R.rows_of(listed), style, with_streaks())
        except (Exception, SystemExit):      # the home page says what is wrong with the style
            seconds = sum(c["seconds"] for c in cuts if not c["missing"])
    return {"name": name, "rev": rev(listed), "length": round(seconds, 1), "skipped": s["skipped"],
            "moments": [{"id": c["id"], **_moment({**c, **low}), "starred": c["starred"],
                         "streak": c["streak"] if (c["streak"] or 0) > c["kills"] else None,       # of a longer one
                         "posted_in": [n for n in c["used_in"] if n in s["posted"]],
                         "used_in": [n for n in c["used_in"] if n not in s["posted"]]} for c in s["candidates"]],
            "cuts": cuts, "undo": {"id": undo["id"], "text": undo["text"], "what": undo["what"]} if undo else None,
            "sequels": R.sequels().get(name, []), **build_view(ph, name)}


TEXTS = ("title", "description")        # the PC's page has the tags too
THUMBNAIL = ("text", "font", "size", "color", "background", "opacity", "position")


def text_view(ph: Phone, who, q) -> dict:
    """The title and description to copy: suggested, or what was made of them (own: which of the two). ideas: the
    dice beside the title; there: the language model was downloaded, which is done on the PC."""
    name = short_named(q.get("name"))
    ideas = ph.titles(name)              # first: what it says is done is in the texts then
    t, own = UP.for_short(name), UP.own_text(name)
    return {**{k: t[k] for k in TEXTS}, "own": [k for k in TEXTS if k in own], "limits": {k: t["limits"][k] for k in TEXTS}, "ideas": ideas}


def thumbnail_view(ph: Phone, who, q) -> dict:
    """The thumbnail: its frame, the text and look that the page draws over it, and the strip to pick another
    frame on (web/thumb.js)."""
    name = short_named(q.get("name"))
    t = UP.for_short(name)
    return {"frame": f"/frame/{quote(name)}.jpg?{t['thumbnail'].partition('?')[2]}" if t["thumbnail"] else None, "from": t["thumbnail_from"],
            "file": t["thumbnail_name"], "look": {k: t["thumbnail_text"][k] for k in THUMBNAIL}, "fonts": t["fonts"], "frames": t["frames"],
            "strip": f"/strip/{quote(name)}.jpg?v={t['frames']['v']}" if t["frames"] else None}


# ---------------------------------------------------------------- what the phone changes
def _remember(who: SignedIn, name: str, what: str, text: str, **more):
    mine = who.undo.setdefault(name, [])
    mine.append({"id": secrets.token_hex(4), "what": what, "text": text, **more})
    del mine[:-UNDO_MAX]


def _save(name: str, cuts: list[dict]):
    R.save_cutlist(name, cuts)
    RV.changed_by_phone(name)


def _about(m: dict | None) -> str:
    return " · ".join(x for x in ((m or {}).get("label", "").capitalize(), (m or {}).get("weapons", "").replace("; ", ", ")) if x) or "cut"


def accept(ph, who, data) -> dict:
    name, mid = short_named(data.get("name")), data.get("id")
    with RV.changing():
        before = _cuts(name)
        if not isinstance(mid, str) or "error" in RV.post(name, "accept", {"id": mid}):
            raise Sorry("That moment is gone: its clip was analyzed again")
        cuts = _cuts(name)
        new = cuts[len(before):]             # several of a multi-kill that goes on in the next recording
        if new:                              # else it was in there already (accepted on the PC)
            RV.changed_by_phone(name)
            by_id = with_streaks()
            _remember(who, name, "accept", "Accepted " + _about(whole([by_id[c["moment_id"]] for c in new])), cuts=new)
        return short_view(ph, who, data)


def skip(ph, who, data) -> dict:
    name, mid = short_named(data.get("name")), data.get("id")
    with RV.changing():
        m = with_streaks().get(mid) if isinstance(mid, str) else None
        if not m:
            raise Sorry("That moment is gone: its clip was analyzed again")
        if mid not in R.load_short(name)["skipped"]:
            RV.post(name, "skip", {"id": mid})
            RV.changed_by_phone(name)
            _remember(who, name, "skip", "Skipped " + _about(m), moment=mid)
        return short_view(ph, who, data)


def star(ph, who, data) -> dict:
    """Stars a moment (on: true) or takes its star away: the PC's stars, for every short. Not in this phone's
    undo, as on the PC: tapping it again is that."""
    name, mid, on = short_named(data.get("name")), data.get("id"), data.get("on")
    if type(on) is not bool:
        raise Sorry("Send on: true or false", 400)
    with RV.changing():
        if not isinstance(mid, str) or mid not in with_streaks():
            raise Sorry("That moment is gone: its clip was analyzed again")
        if "error" in RV.post(name, "star", {"id": mid, "on": on}):
            raise Sorry("That moment can't have a star", 400)
        RV.starred_by_phone()
        return short_view(ph, who, data)


def _as_shown(name: str, data: dict) -> list[dict]:
    cuts = _cuts(name)
    if data.get("rev") != rev(cuts):
        raise Sorry("The cut list was changed on the PC. This is how it is now; try again.")
    return cuts


def order(ph, who, data) -> dict:
    """order: the cuts' places in the list as it was shown, in their new order."""
    name, want = short_named(data.get("name")), data.get("order")
    with RV.changing():
        cuts = _as_shown(name, data)
        if not isinstance(want, list) or any(type(i) is not int for i in want) or sorted(want) != list(range(len(cuts))):
            raise Sorry("That isn't an order of these cuts", 400)
        new = [cuts[i] for i in want]
        if new != cuts:
            _save(name, new)
            _remember(who, name, "order", "Changed the order", cuts=cuts, after=rev(new))
        return short_view(ph, who, data)


def remove(ph, who, data) -> dict:
    name, i = short_named(data.get("name")), data.get("cut")
    with RV.changing():
        cuts = _as_shown(name, data)
        if type(i) is not int or not 0 <= i < len(cuts):
            raise Sorry("There is no such cut", 400)
        cut, left = cuts[i], cuts[:i] + cuts[i + 1:]
        _save(name, left)
        _remember(who, name, "remove", "Removed " + _about(with_streaks().get(cut["moment_id"])), cut=cut, at=i,
                  after=rev(left), same=sum(c["moment_id"] == cut["moment_id"] for c in left))
        return short_view(ph, who, data)


def set_text(ph, who, data) -> dict:
    """Keeps a changed title or description with the short, as the review page does, or goes back to the
    suggested one (again: which). Too long for YouTube is kept too: the page says so, as on the PC."""
    name, again = short_named(data.get("name")), data.get("again")
    got = {k: data[k] for k in TEXTS if k in data}
    if any(not isinstance(v, str) for v in got.values()) or again not in (None, *TEXTS):
        raise Sorry("Send the title or description as text", 400)
    if "title" in got:
        got["title"] = " ".join(got["title"].splitlines())
    with RV.changing():
        UP.save_text(name, {**got, "again": again})
        RV.text_by_phone(name)
        return text_view(ph, who, data)


def another_title(ph, who, data) -> dict:
    """The dice (do: roll), or the title before (back). Not holding `changing`: a new job takes the jobs' lock first."""
    name, do = short_named(data.get("name")), data.get("do")
    if do not in ("roll", "back"):
        raise Sorry("Unknown action", 400)
    ph.titles(name, do)
    return text_view(ph, who, data)


def set_thumbnail(ph, who, data) -> dict:
    """Keeps the changed ones of the thumbnail's text, look and frame with the short only: new shorts start with the
    look last used on the PC. Only the included fonts: a phone doesn't have the PC's own."""
    name = short_named(data.get("name"))
    got = {k: data[k] for k in THUMBNAIL if k in data}
    good = UP.checked_look({k: v for k, v in got.items() if k != "text"})
    if not isinstance(got.get("text", ""), str) or any(k not in good for k in got if k != "text") or got.get("font", UP.FONTS[0]) not in UP.FONTS:
        raise Sorry("Unknown setting", 400)
    if data.get("frame") is not None and not UP.checked_frame(data["frame"]):
        raise Sorry("Unknown setting", 400)
    with RV.changing():
        if "frame" in data:
            got["frame"] = UP.checked_frame(data["frame"])
            if got["frame"] and not UP.in_short(name, got["frame"]):
                raise Sorry("The short has changed: that frame isn't in it any more.")
        UP.save_thumbnail_text(name, got, for_new=False)
        RV.text_by_phone(name)
        return thumbnail_view(ph, who, data)


def undo(ph, who, data) -> dict:
    """Takes back this phone's last change to the short. What the PC changed since stays: when the two
    don't go together, nothing is undone."""
    name = short_named(data.get("name"))
    with RV.changing():
        mine = who.undo.get(name) or []
        if not mine or mine[-1]["id"] != data.get("undo"):      # tapped twice
            return short_view(ph, who, data)
        u, cuts = mine.pop(), _cuts(name)
        changed = Sorry("Not undone: that was changed on the PC meanwhile")
        same = lambda a, b: rev([a]) == rev([b])  # noqa: E731
        if u["what"] == "skip":
            RV.post(name, "unskip", {"id": u["moment"]})
            RV.changed_by_phone(name)
        elif u["what"] == "accept":
            for cut in reversed(u["cuts"]):
                at = next((i for i in reversed(range(len(cuts))) if same(cuts[i], cut)), None)
                if at is None:
                    raise changed
                cuts = cuts[:at] + cuts[at + 1:]
            _save(name, cuts)
        elif u["what"] == "order":
            if rev(cuts) != u["after"]:
                raise changed
            _save(name, u["cuts"])
        else:
            if rev(cuts) != u["after"] and sum(c["moment_id"] == u["cut"]["moment_id"] for c in cuts) > u["same"]:
                raise changed          # it is in there again
            _save(name, cuts[:u["at"]] + [u["cut"]] + cuts[u["at"]:])
        return short_view(ph, who, data)


def build(ph, who, data) -> dict:
    name = short_named(data.get("name"))
    if not R.load_short(name)["cutlist"]:
        raise Sorry("Accept some moments first")
    ph.build(name)
    return build_view(ph, name)


def cancel(ph, who, data) -> dict:
    name = short_named(data.get("name"))
    ph.cancel(name)
    return build_view(ph, name)


def rename(ph, who, data) -> dict:
    """Gives a short another name (to), as the PC does: its folder and video too. What the phones can undo goes along."""
    name, to = short_named(data.get("name")), data.get("to")
    if not isinstance(to, str) or not to.strip():
        raise Sorry("Give the short a name", 400)
    if (ph.job(name) or {}).get("state") in ("running", "waiting"):
        raise Sorry("Wait until the build is done, or cancel it, then rename")
    try:
        new = ph.rename(name, to)["name"]       # not holding `changing`: it takes the builds' lock first
    except LookupError:
        raise Sorry("That short is gone: renamed or deleted on the PC", 404) from None
    if new != name:
        with ph.lock:
            for s in ph.signed_in.values():
                s.undo[new] = s.undo.pop(name, [])
        with RV.changing():
            RV.changed_by_phone(new)
    return short_view(ph, who, {"name": new})


# ---------------------------------------------------------------- a new short, and how a short looks
# Both change the short's own folder only: its copy of the recipe (recipe.yaml) and its own changes to the
# style (style.yaml). recipes/ and styles/ are only read, and only by the names in their lists: the tool's own
# finders (shorts.find_recipe, style_path) take a path too.
LAST = {"7d": "7d", "30d": "30d"}
_CARD_FIELDS = re.compile(r"\{\{|\}\}|\{(label|kills|weapons)\}")
CARD_TEXT_MAX = 200


def _listed(kind: str, name) -> str:
    """name, when a recipe or style that can be read is called exactly that."""
    if isinstance(name, str) and any(x["name"] == name for x in (R.recipes() if kind == "recipe" else R.styles())):
        return name
    raise Sorry(f"That {kind} is gone, or can't be read: see the PC", 404)


def _last_session() -> dict | None:
    """The last session (as the stats page counts them) that has moments: from its first to its last."""
    spans, moments = ST.session_spans(load_clips()), R.select({})
    begun = {m["clip"]: spans[m["clip"]][0] for m in moments if m["clip"] in spans}
    if not begun:
        return None
    last = max(begun.values())
    times = [datetime.fromisoformat(m["recorded_at"]) for m in moments if begun.get(m["clip"]) == last]
    return {"from": min(times).replace(microsecond=0).isoformat(), "to": (max(times).replace(microsecond=0) + timedelta(seconds=1)).isoformat()}


def _suggested(recipe: str) -> str:
    """A name for a new short, as the PC's home page suggests it."""
    base = f"{re.sub(r'[^\w .-]', '', recipe).strip(' .-')[:60] or 'short'}-{datetime.now():%Y-%m-%d}"
    n, i = base, 2
    while R.short_dir(n).exists():
        n, i = f"{base}-{i}", i + 1
    return n


def start_view(ph, who, q) -> dict:
    """What a new short can be made of."""
    (recipes, bad), styles = R.read_recipes(), R.styles()
    names = {s["name"].lower(): s["name"] for s in styles}
    usual = names.get(R.DEFAULT_STYLE) or next(iter(names.values()), None)
    return {"recipes": [{"name": r["name"], "about": r["about"], "kills": r["kills_min"], "streak": r["streak_min"],
                         "weapons": [] if r["weapons"] == "any" else r["weapons"], "own_time": bool(r["recorded"]),
                         "style": names.get(R.style_of(r).lower(), usual), "suggest": _suggested(r["name"])} for r in recipes],
            "unreadable": [b["name"] for b in bad], "weapons": used_weapons(), "session": _last_session()}


def _picks(d: dict) -> tuple[str, dict, dict]:
    """What the first screen picks: (the recipe's file, the settings in place of its own, the two together)."""
    path = PR.path_of("recipe", _listed("recipe", d.get("recipe")))
    recipe, when, weapons = R.load_yaml(path), d.get("when") or "recipe", d.get("weapons")
    want = {}
    if "kills" in d:
        want["kills_min"] = d["kills"]
    if weapons is not None:
        if not isinstance(weapons, str):
            raise Sorry("Send the weapons as one text", 400)
        want["weapons"] = "any" if weapons == "any" else weapons.split(";")
    if when == "session":
        want["recorded"] = _last_session()
        if not want["recorded"]:
            raise Sorry("There is no last session: no clip with moments has a date")
    elif when in LAST:              # fixed from now on, as on the PC: what the short picks doesn't change by the day
        want["recorded"] = {"from": (datetime.now() - parse_since(LAST[when])).replace(microsecond=0).isoformat()}
    elif when == "all":
        want["recorded"] = {}
    elif when != "recipe":
        raise Sorry("Unknown time range", 400)
    full = PR.with_picks(recipe, want)
    return str(path), {k: full[k] for k in want}, full


def _sample(m: dict, recipe: dict) -> dict:
    """A moment to show a style on."""
    (a, b), times = R.default_in_out(recipe, m), [float(t) for t in m["kill_times"].split(";")]
    return _moment({**m, "default_in": a, "default_out": b, "default_parts": R.default_parts(recipe, a, b, times), "kills": int(m["kills"]), "kill_times": times,
                    "preview_start": float(m["preview_start"]), "preview_end": float(m["preview_end"]), "min_confidence": 1, "low_confidence": 0})


def count_view(ph, who, q) -> dict:
    """How many moments the first screen's choices match, and one of them."""
    recipe = _picks(q)[2]
    found = R.select(recipe)
    return {"moments": len(found), "sample": _sample(found[0], recipe) if found else None}


# -- the look: the short's style, and its own changes to it
def _switched_off(name: str) -> dict:
    """What the phone switched off of the short's own changes: {setting: what it was}."""
    try:
        got = read_json(R.switched_off_file(name), {})
    except ValueError:
        got = {}
    got = got if isinstance(got, dict) else {}
    return {k: v for k, v in got.items() if k in PR.FILES and isinstance(v, str) or k == PR.WATERMARK and isinstance(v, dict)}


def _at(settings: dict, path: str):
    """A setting of a style; None too when its section isn't there (no watermark)."""
    for k in path.split("."):
        settings = settings.get(k) if isinstance(settings, dict) else None
    return settings


def _files(base: dict, now: dict, off: dict) -> dict:
    """The files on the PC the look has, on or switched off: {setting: (path or None, whether it's on)}. They
    are the style's or the short's own; the phone switches them, and can't name another."""
    out = {k: (now[k], True) if k in now and now[k] else (off.get(k) or base[k], False) for k in ("intro", "outro")}
    music = _at(now, "audio.music")
    out["audio.music"] = (music or off.get("audio.music") or _at(base, "audio.music"), bool(music))
    wm = _at(now, PR.WATERMARK) or _start_watermark(base, off)
    out[PR.PICTURE] = (wm.get("picture") or off.get(PR.PICTURE) or _at(off.get(PR.WATERMARK), "picture") or _at(base, PR.PICTURE),
                       bool(wm.get("picture")))
    return out


def _start_watermark(base: dict, off: dict) -> dict:
    """The watermark that comes when it's switched on: the one that was switched off, or the style's."""
    return merged(PR.WATERMARK_DEFAULTS, off.get(PR.WATERMARK) or _at(base, PR.WATERMARK) or {})


def _plain(settings: dict) -> dict:
    """The settings of a style (or some of them) that the phone gets and can set: no files, and nothing this version doesn't know."""
    return PR.nested({k: v for k, v in PR.flat(settings).items() if k in PR.STYLE_PATHS and k not in PR.FILES})


def _look_of(name: str) -> tuple[dict, dict, dict, str]:
    """A short's look: (its recipe, its own changes to the style, what was switched off, a stamp to notice a
    change made on the PC meanwhile)."""
    recipe = R.load_short(name)["recipe"]
    got = PR.for_short(name, recipe)
    if got["problem"]:
        raise Sorry("This short's style can't be read. Put that right on the PC first.")
    own = PR.diff(got["base"], got["data"])
    stamp = hashlib.sha1(json.dumps([R.style_of(recipe), own], sort_keys=True, default=str).encode()).hexdigest()[:12]
    return recipe, own, _switched_off(name), stamp


def look_view(ph, who, q) -> dict:
    """A style as the second screen shows it; with a short's name, with that short's own changes."""
    name, style, own, off, more = q.get("name"), q.get("style"), {}, {}, {}
    if name is not None:
        with RV.changing():
            recipe, own, off, stamp = _look_of(short_named(name))
            s = RV.state(name)
        style = style or R.style_of(recipe)
        shown = next((c for c in s["cutlist"] if not c["missing"]), None) or next(iter(s["candidates"]), None)
        more = {"stamp": stamp, "sample": {**_moment({**shown, "low_confidence": 0}), "text": shown.get("text", "")} if shown else None}
    style = _listed("style", style)
    base, now = PR.look(style, own)
    files = {}
    for k, (path, on) in _files(base, now, off).items():
        if path:
            files[k] = {"name": re.split(r"[\\/]", path)[-1], "on": on, "works": PR.file_works(k, path)}
    return {"style": style, "base": _plain(base), "changes": _plain(PR.diff(base, now)), "watermark": _plain({"overlays": {"watermark": _start_watermark(base, off)}})["overlays"]["watermark"],
            "files": files, "styles": R.styles(), "choices": PR.choices(), "tracks": PR.track_names(), **more}


def _from_phone(sent) -> dict:
    """The changes a phone sent, {path: value}. Only settings the style form has, and never a file."""
    if not isinstance(sent, dict):
        raise Sorry("Send the changes as settings", 400)
    got = PR.flat(sent)
    for k, v in got.items():
        if any(k == f or k.startswith(f + ".") for f in PR.FILES):
            raise Sorry("A file on the PC can't be picked from the phone", 400)
        if k not in PR.STYLE_PATHS or (k == PR.WATERMARK and v is not None):
            raise Sorry("Unknown setting", 400)
        if k.endswith(".margin"):
            if not isinstance(v, dict) or set(v) != {"x", "y"} or any(isinstance(x, (dict, list)) for x in v.values()):
                raise Sorry("A margin is an x and a y", 400)
        elif isinstance(v, (dict, list)):
            raise Sorry("Unknown setting", 400)
    text = str(got.get("title_cards.text") or "")
    if re.search(r"[{}]", _CARD_FIELDS.sub("", text)):
        raise Sorry("Title card text: write { and } only around label, kills or weapons", 400)
    if max(len(text), len(str(got.get("overlays.watermark.text") or ""))) > CARD_TEXT_MAX:
        raise Sorry(f"A text can have {CARD_TEXT_MAX} characters at most", 400)
    return got


def _new_look(style: str, data: dict, own: dict, off: dict) -> dict:
    """The style's settings with the phone's changes (`changes`: all the short's, in place of the ones it had) and
    its switches (`files`: {setting: on}), checked as the PC's form is."""
    changes, switches = _from_phone(data.get("changes", {})), data.get("files", {})
    if not isinstance(switches, dict) or any(k not in PR.FILES or not isinstance(v, bool) for k, v in switches.items()):
        raise Sorry("A file on the PC can only be switched on or off here", 400)
    base, now = PR.look(style, own)
    kept = {k: v for k, v in PR.flat(own).items() if k not in PR.STYLE_PATHS}       # settings this version doesn't know
    new = merged(base, PR.nested({**kept, **changes}))
    for k, (path, on) in _files(base, now, off).items():
        if k == PR.PICTURE and not isinstance(_at(new, PR.WATERMARK), dict):
            continue
        on = switches.get(k, on)
        if on and not path:
            raise Sorry(f"{PR.FILES[k]}: there is none to switch on. It may have been changed on the PC.")
        if on and not PR.file_works(k, path):
            raise Sorry(f"{PR.FILES[k]}: the PC can't find or read that file any more. Switch it off here, or pick another one on the PC.")
        PR.put(new, k, path if on else None)
    return PR.check_style(PR.complete(new))


def _now_off(own: dict, now: dict, new: dict, off: dict) -> dict:
    """What to remember as switched off once `now` has become `new`: only what was the short's own (its style's
    is in the style)."""
    out = {}
    for k in ("intro", "outro", "audio.music"):
        if not _at(new, k) and (was := _at(own, k) or off.get(k)):
            out[k] = was
    wm, had = _at(new, PR.WATERMARK), _at(now, PR.WATERMARK)
    whole = had if _at(own, PR.WATERMARK) else off.get(PR.WATERMARK)
    if not wm and whole:
        out[PR.WATERMARK] = whole
    if not _at(wm, "picture") and (was := _at(own, PR.PICTURE) or off.get(PR.PICTURE) or _at(whole, "picture")):
        out[PR.PICTURE] = was
    return out


def make(ph, who, data) -> dict:
    """A new short from the two screens. Everything is checked before the first file is written."""
    with RV.changing():
        recipe, picks, _ = _picks(data)
        style = _listed("style", data.get("style"))
        look = _new_look(style, data, {}, {})
        name = R.check_name(data["name"] if isinstance(data.get("name"), str) else "")
        if R.short_dir(name).exists():
            raise Sorry(f"There is already a short called {name}")
        R.new_short(name, recipe, style=style, hint=False, picks=picks)
        PR.save_for_short(name, {"style": style}, look)
        RV.changed_by_phone(name)
    return {"name": name}


def sequel(ph, who, data) -> dict:
    """A new short from the moments this one left over, as on the PC, but one that keeps this one's look: what was
    changed of it on a phone is nowhere else, as a phone can't make a style."""
    name = short_named(data.get("name"))
    with RV.changing():
        if not R.built(name):               # as on the PC
            raise Sorry("Build this short first, then start its sequel")
        new, _ = RV.sequel(name, keep_look=True)
        RV.changed_by_phone(new)
    return {"name": new}


def set_look(ph, who, data) -> dict:
    """Changes how a short looks: its style, and its own changes to that."""
    name = short_named(data.get("name"))
    style = _listed("style", data.get("style"))
    if (ph.job(name) or {}).get("state") == "running":           # as on the PC
        raise Sorry("Wait until the build is done, then save")
    with RV.changing():
        recipe, own, off, stamp = _look_of(name)
        if data.get("stamp") != stamp:
            raise Sorry("The style was changed on the PC meanwhile. Go back and open it again.")
        new, now = _new_look(style, data, own, off), PR.look(R.style_of(recipe), own)[1]
        rest, f = _now_off(own, now, new, off), R.switched_off_file(name)
        if rest:             # first: nothing is lost if the next step fails
            atomic_write_json(f, rest)
        if style != R.style_of(recipe):
            R.set_style(name, style)
        PR.save_for_short(name, {**recipe, "style": style}, new)
        if not rest:
            delete_file(f)
        RV.changed_by_phone(name)
        return short_view(ph, who, data)


# ---------------------------------------------------------------- HTTP
class Handler(Replies):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "bf6-shorts", ""
    timeout = 20                 # a connection that says nothing for this long is closed
    # All there is, and all of it only when signed in. Each gets (phone access, who asks, what was sent).
    GET = {"/api/shorts": shorts_view, "/api/short": short_view, "/api/text": text_view, "/api/thumbnail": thumbnail_view, "/api/start": start_view,
           "/api/count": count_view, "/api/look": look_view,
           "/api/build": lambda ph, who, q: build_view(ph, short_named(q.get("name")))}
    POST = {"/api/accept": accept, "/api/skip": skip, "/api/star": star, "/api/order": order, "/api/remove": remove, "/api/undo": undo,
            "/api/build": build, "/api/cancel": cancel, "/api/make": make, "/api/make-sequel": sequel, "/api/look": set_look, "/api/text": set_text,
            "/api/another-title": another_title,
            "/api/thumbnail": set_thumbnail, "/api/rename": rename}
    # Its pages' files. The last ones are the PC's too: what every page has, the style form with its preview, the thumbnail, the quiet parts, the fonts and the icons.
    PAGES = {"/": "phone.html", "/phone.js": "phone.js", "/phone-new.js": "phone-new.js", "/phone-thumb.js": "phone-thumb.js",
             "/favicon.ico": "favicon.svg", "/common.js": "common.js", "/style.js": "style.js", "/thumb.js": "thumb.js", "/quiet.js": "quiet.js",
             "/fonts.css": "fonts.css", "/icons.css": "icons.css"}
    FONT = re.compile(r"/fonts/([a-z-]+\.woff2)")
    MEDIA = re.compile(r"/(thumb|preview|frame|strip|video|save)/([^/]+)\.(jpg|mp4)")
    PICTURE = re.compile(r"/picture/([^/]+)\.png")          # the watermark's of a style (?short=: with that short's changes)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def end_headers(self):
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; font-src 'self'; media-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    @property
    def phone(self) -> Phone:
        return self.server.phone

    def _who(self) -> SignedIn | None:
        return self.phone.who(self._cookie(), self.client_address[0])

    def _cookie(self) -> str:
        m = re.search(rf"(?:^|;)\s*{COOKIE}=([\w-]+)", self.headers.get("Cookie") or "")
        return m[1] if m else ""

    def _allowed(self) -> bool:          # switched off or signed out: a video on its way stops too
        return self._who() is not None

    def _refuse(self, text: str, code: int):
        self.close_connection = True
        self._json({"error": text}, code)

    def _handle(self, method: str):
        if self.phone.server is not self.server:      # switched off: a connection kept open ends too
            self.close_connection = True
            return
        # Only home network addresses, whatever a router lets through; only by this address (a name for it
        # is DNS rebinding); changes only from the page itself.
        origin = "{}:{}".format(*self.server.server_address)
        if not is_home(self.client_address[0]) or self.headers.get("Host") != origin:
            return self._refuse("Not from here", 403)
        data = {}
        if method == "POST":
            size = self.headers.get("Content-Length") or ""
            if not size.isascii() or not size.isdigit() or int(size) > BODY_MAX:
                return self._refuse("Too much, or no telling how much", 413)
            body = self.rfile.read(int(size))
            if self.headers.get("Origin", f"http://{origin}") != f"http://{origin}":
                return self._refuse("Not from here", 403)
            if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
                return self._refuse("Send JSON", 415)
            try:
                data = json.loads(body)
            except ValueError:
                data = None
            if not isinstance(data, dict):
                return self._refuse("Send JSON", 400)
        try:
            self._route(method, urlparse(self.path), data)
        except Refused as e:
            self._json({"error": str(e)}, getattr(e, "code", 409))
        except PR.Invalid as e:           # a setting outside its limits
            self._json({"error": str(e)}, 400)
        except SystemExit as e:           # the tool's own "can't do that"
            self._json({"error": e.code if isinstance(e.code, str) else "That didn't work"}, 409)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception:                 # the details are for the PC's window
            log(traceback.format_exc().rstrip())
            self._json({"error": "That didn't work. bf6-shorts' window on the PC says why."}, 500)

    def _route(self, method: str, u, data: dict):
        path, who = u.path, self._who()
        if method == "POST" and path == "/api/sign-in":
            return self._sign_in(data)
        if not who:
            if method == "GET" and path == "/":
                return self._page("phone-sign-in.html")
            if method == "GET" and path == "/sign-in.js":
                return self._page("phone-sign-in.js")
            return self._json({"error": "Not signed in"}, 401)
        if method == "GET" and path in self.PAGES:
            return self._page(self.PAGES[path])
        if method == "GET" and (m := self.FONT.fullmatch(path)) and (WEB / "fonts" / m[1]).is_file():
            return self._file(WEB / "fonts" / m[1], "font/woff2")
        do, q = (self.GET if method == "GET" else self.POST).get(path), {k: v[0] for k, v in parse_qs(u.query).items()}
        if do:
            return self._json(do(self.phone, who, data if method == "POST" else q))
        m = self.MEDIA.fullmatch(path) if method == "GET" else None
        if m:
            return self._media(m[1], unquote(m[2]))
        m = self.PICTURE.fullmatch(path) if method == "GET" else None
        if m:
            return self._picture(unquote(m[1]), q.get("short"))
        self._json({"error": "Not found"}, 404)

    def _sign_in(self, data: dict):
        key = self.phone.sign_in(data.get("code"), self.client_address[0], self.headers.get("User-Agent") or "", self._cookie())
        if not key:
            return self._json({"error": "This code was used already, or is too old."}, 403)
        body = b'{"ok": true}'
        self.send_response(200)
        # Lax: as other sites do it that show videos behind a sign-in. Secure needs https.
        self.send_header("Set-Cookie", f"{COOKIE}={key}; Path=/; HttpOnly; SameSite=Lax")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _page(self, file: str):
        types = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}
        f = WEB / file
        self._bytes(f.read_bytes(), types[f.suffix])

    def _picture(self, style: str, short: str | None):
        """The watermark's picture, asked for by what has it, never by its path."""
        own, off = _look_of(short_named(short))[1:3] if short is not None else ({}, {})
        base, now = PR.look(_listed("style", style), own)
        try:
            png = L.picture_png(_files(base, now, off)[PR.PICTURE][0] or "")
        except L.NoPicture:
            raise Sorry("Not found", 404) from None
        self._bytes(png, "image/png")

    def _media(self, kind: str, name: str):
        """A moment's thumbnail or preview by the moment's id, a short's built video or its thumbnail's frame
        or strip of frames by its name."""
        headers = {}
        if kind in ("thumb", "preview"):
            m = with_streaks().get(name) or {}
            f = (ROOT / (m.get("thumbnail" if kind == "thumb" else "preview") or "-")).resolve()
            if not f.is_relative_to(WORK.resolve()):
                raise Sorry("Not found", 404)
        elif kind == "frame":
            f = (UP.thumbnail(short_named(name)) or [Path("-")])[0]
        elif kind == "strip":
            f = UP.strip(short_named(name)) or Path("-")
        else:
            f = R.video(short_named(name))
            if kind == "save":
                plain = re.sub(r'[^\w .-]', "_", name, flags=re.ASCII)
                headers = {"Content-Disposition": f"attachment; filename=\"{plain}.mp4\"; filename*=UTF-8''{quote(name)}.mp4"}
        if not f.is_file():
            raise Sorry("Not found", 404)
        # A phone reads on as it plays, however long that is paused.
        self.connection.settimeout(None)
        try:
            self._file(Path(f), "image/jpeg" if kind in ("thumb", "frame", "strip") else "video/mp4", headers)
        finally:
            self.connection.settimeout(self.timeout)
