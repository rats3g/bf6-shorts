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
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

import cv2

from . import review as RV
from . import shorts as R
from . import upload as UP
from .moments import with_streaks
from .serving import Refused, Replies
from .util import ROOT, SHORTS, WORK, log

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
    build(name), cancel(name), job(name) -> the short's build as home.Job.view gives it."""

    def __init__(self, build, cancel, job):
        self.build, self.cancel, self.job = build, cancel, job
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


def rev(rows: list[dict]) -> str:
    """What a cut list holds, to notice a change made on the PC meanwhile."""
    return hashlib.sha1(json.dumps([[r.get(k) or "" for k in R.CUT_FIELDS[1:]] for r in rows]).encode()).hexdigest()[:12]


def _built(name: str) -> dict | None:
    b = R.built(name)
    if not b:
        return None
    return {"video": f"/video/{quote(name)}.mp4?v={int(b['mtime'])}", "save": f"/save/{quote(name)}.mp4?v={int(b['mtime'])}",
            "stale": b["stale"], "built": b["built"], "size": b["size"]}


def _job(ph: Phone, name: str) -> dict | None:
    j = ph.job(name)
    return {k: j[k] for k in ("id", "state", "position", "progress", "left", "error")} if j else None


def build_view(ph: Phone, name: str) -> dict:
    return {"job": _job(ph, name), "built": _built(name)}


def shorts_view(ph: Phone, who, q) -> dict:
    good, bad = R.read_shorts()
    return {"shorts": [{"name": s["name"], "cuts": s["cuts"], "left": s["candidates"], "length": s["length"],
                        "thumb": f"/thumb/{quote(s['thumb'].rsplit('/', 1)[1])}" if s["thumb"] else None,
                        "posted": bool(s["posted"]), **build_view(ph, s["name"])} for s in good],
            "unreadable": [s["name"] for s in bad]}


def _moment(m: dict) -> dict:
    """A moment for the page: its preview plays from `from` to `to` (seconds in the preview)."""
    a, b = m.get("in", m["default_in"]), m.get("out", m["default_out"])
    t0, end = m["preview_start"], m["preview_end"]
    return {"label": m["label"], "kills": m["kills"], "weapons": m["weapons"], "recorded_at": m["recorded_at"],
            "seconds": round(b - a, 1), "from": round(max(0.0, a - t0), 2), "to": round(min(b, end) - t0, 2),
            "kill_times": [round(t - t0, 2) for t in m["kill_times"] if a <= t <= b],
            "thumb": f"/thumb/{quote(m['id'])}.jpg", "preview": f"/preview/{quote(m['id'])}.mp4",
            "unsure": m["min_confidence"] < m["low_confidence"]}


def short_view(ph: Phone, who: SignedIn, q: dict) -> dict:
    name = short_named(q.get("name"))
    with RV.changing():
        s, rows = RV.state(name), R.load_short(name)["cutlist"]
        low = {"low_confidence": s["low_confidence"]}
        undo = (who.undo.get(name) or [None])[-1]
        cuts = [{"missing": True, "seconds": round(c["out"] - c["in"], 1)} if c["missing"] else
                {**_moment({**c, **low}), "text": c["text"], "gone": c["clip_gone"]} for c in s["cutlist"]]
        try:
            style = R.short_style(name, s["recipe"])
            seconds = R.length(rows, style, with_streaks())
        except (Exception, SystemExit):      # the home page says what is wrong with the style
            seconds = sum(c["seconds"] for c in cuts if not c["missing"])
    return {"name": name, "rev": rev(rows), "length": round(seconds, 1), "skipped": s["skipped"],
            "moments": [{"id": c["id"], **_moment({**c, **low}), "used_in": c["used_in"]} for c in s["candidates"]],
            "cuts": cuts, "undo": {"id": undo["id"], "text": undo["text"], "what": undo["what"]} if undo else None,
            **build_view(ph, name)}


def text_view(ph: Phone, who, q) -> dict:
    t = UP.for_short(short_named(q.get("name")))
    return {"title": t["title"], "description": t["description"]}


# ---------------------------------------------------------------- what the phone changes
def _remember(who: SignedIn, name: str, what: str, text: str, **more):
    mine = who.undo.setdefault(name, [])
    mine.append({"id": secrets.token_hex(4), "what": what, "text": text, **more})
    del mine[:-UNDO_MAX]


def _save(name: str, rows: list[dict]):
    R.save_cutlist(name, rows)
    RV.changed_by_phone(name)


def _about(m: dict | None) -> str:
    return " · ".join(x for x in ((m or {}).get("label", "").capitalize(), (m or {}).get("weapons", "").replace("; ", ", ")) if x) or "cut"


def accept(ph, who, data) -> dict:
    name, mid = short_named(data.get("name")), data.get("id")
    with RV.changing():
        before = R.load_short(name)["cutlist"]
        if not isinstance(mid, str) or "error" in RV.post(name, "accept", {"id": mid}):
            raise Sorry("That moment is gone: its clip was analyzed again")
        rows = R.load_short(name)["cutlist"]
        if len(rows) > len(before):          # else it was in there already (accepted on the PC)
            RV.changed_by_phone(name)
            _remember(who, name, "accept", "Accepted " + _about(with_streaks().get(mid)), row=rows[-1])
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


def _rows_as_shown(name: str, data: dict) -> list[dict]:
    rows = R.load_short(name)["cutlist"]
    if data.get("rev") != rev(rows):
        raise Sorry("The cut list was changed on the PC. This is how it is now; try again.")
    return rows


def order(ph, who, data) -> dict:
    """order: the cuts' places in the list as it was shown, in their new order."""
    name, want = short_named(data.get("name")), data.get("order")
    with RV.changing():
        rows = _rows_as_shown(name, data)
        if not isinstance(want, list) or any(type(i) is not int for i in want) or sorted(want) != list(range(len(rows))):
            raise Sorry("That isn't an order of these cuts", 400)
        new = [rows[i] for i in want]
        if new != rows:
            _save(name, new)
            _remember(who, name, "order", "Changed the order", rows=rows, after=rev(new))
        return short_view(ph, who, data)


def remove(ph, who, data) -> dict:
    name, i = short_named(data.get("name")), data.get("cut")
    with RV.changing():
        rows = _rows_as_shown(name, data)
        if type(i) is not int or not 0 <= i < len(rows):
            raise Sorry("There is no such cut", 400)
        row, left = rows[i], rows[:i] + rows[i + 1:]
        _save(name, left)
        _remember(who, name, "remove", "Removed " + _about(with_streaks().get(row["moment_id"])), row=row, at=i,
                  after=rev(left), same=sum(r["moment_id"] == row["moment_id"] for r in left))
        return short_view(ph, who, data)


def undo(ph, who, data) -> dict:
    """Takes back this phone's last change to the short. What the PC changed since stays: when the two
    don't go together, nothing is undone."""
    name = short_named(data.get("name"))
    with RV.changing():
        mine = who.undo.get(name) or []
        if not mine or mine[-1]["id"] != data.get("undo"):      # tapped twice
            return short_view(ph, who, data)
        u, short = mine.pop(), R.load_short(name)
        rows, changed = short["cutlist"], Sorry("Not undone: that was changed on the PC meanwhile")
        same = lambda a, b: rev([a]) == rev([b])  # noqa: E731
        if u["what"] == "skip":
            RV.post(name, "unskip", {"id": u["moment"]})
            RV.changed_by_phone(name)
        elif u["what"] == "accept":
            at = next((i for i in reversed(range(len(rows))) if same(rows[i], u["row"])), None)
            if at is None:
                raise changed
            _save(name, rows[:at] + rows[at + 1:])
        elif u["what"] == "order":
            if rev(rows) != u["after"]:
                raise changed
            _save(name, u["rows"])
        else:
            if rev(rows) != u["after"] and sum(r["moment_id"] == u["row"]["moment_id"] for r in rows) > u["same"]:
                raise changed          # it is in there again
            _save(name, rows[:u["at"]] + [u["row"]] + rows[u["at"]:])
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


# ---------------------------------------------------------------- HTTP
class Handler(Replies):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "bf6-shorts", ""
    timeout = 20                 # a connection that says nothing for this long is closed
    # All there is, and all of it only when signed in. Each gets (phone access, who asks, what was sent).
    GET = {"/api/shorts": shorts_view, "/api/short": short_view, "/api/text": text_view,
           "/api/build": lambda ph, who, q: build_view(ph, short_named(q.get("name")))}
    POST = {"/api/accept": accept, "/api/skip": skip, "/api/order": order, "/api/remove": remove, "/api/undo": undo,
            "/api/build": build, "/api/cancel": cancel}
    MEDIA = re.compile(r"/(thumb|preview|video|save)/([^/]+)\.(jpg|mp4)")

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def end_headers(self):
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self'; media-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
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
        if method == "GET" and path in ("/", "/phone.js", "/favicon.ico"):
            return self._page({"/": "phone.html", "/phone.js": "phone.js", "/favicon.ico": "favicon.svg"}[path])
        do = (self.GET if method == "GET" else self.POST).get(path)
        if do:
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            return self._json(do(self.phone, who, data if method == "POST" else q))
        m = self.MEDIA.fullmatch(path) if method == "GET" else None
        if m:
            return self._media(m[1], unquote(m[2]))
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
        types = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}
        f = WEB / file
        self._bytes(f.read_bytes(), types[f.suffix])

    def _media(self, kind: str, name: str):
        """A moment's thumbnail or preview by the moment's id, a short's built video by its name."""
        headers = {}
        if kind in ("thumb", "preview"):
            m = with_streaks().get(name) or {}
            f = (ROOT / (m.get("thumbnail" if kind == "thumb" else "preview") or "-")).resolve()
            if not f.is_relative_to(WORK.resolve()):
                raise Sorry("Not found", 404)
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
            self._file(Path(f), "image/jpeg" if kind == "thumb" else "video/mp4", headers)
        finally:
            self.connection.settimeout(self.timeout)
