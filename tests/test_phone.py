"""The phone page's server (bf6/phone.py): that nothing is seen or changed without signing in, that a phone
reaches its own few actions and none of the PC's, and what those actions do. On 127.0.0.1, taken for a home
network here (dev/phone_here.py), so no firewall asks and no test needs a network."""
from __future__ import annotations

import http.client
import ipaddress
import json
import re
import socket
import threading
import time

import cv2
import numpy as np
import pytest

from bf6 import home as H
from bf6 import phone as PH
from bf6 import review as RV
from bf6 import shorts as R
from bf6 import stars as ST
from bf6 import titles as TI
from bf6.util import ROOT
from conftest import free_port, wait_until
from dev.synthetic import fake_titles
from test_home import call, data, jobs, server, slow_builds  # noqa: F401  (fixtures)

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 Version/18.5 Mobile/15E148 Safari/604.1"
ANDROID = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 Chrome/143.0.0.0 Mobile Safari/537.36"


class Visitor:
    """Something on the network that talks to the phone server: from an address, with the cookie it got."""

    def __init__(self, url: str, source: str = "127.0.0.1", agent: str = IPHONE):
        self.url, self.host = url, url.split("//")[1].rstrip("/")
        self.source, self.agent, self.cookie = source, agent, ""

    def ask(self, path, body=None, method=None, headers=None, raw=None):
        c = http.client.HTTPConnection(*self.host.split(":"), timeout=10, source_address=(self.source, 0))
        send = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        hd = {"User-Agent": self.agent, **({"Cookie": self.cookie} if self.cookie else {}),
              **({"Content-Type": "application/json"} if send is not None else {}), **(headers or {})}
        c.request(method or ("POST" if send is not None else "GET"), path, send, {k: v for k, v in hd.items() if v is not None})
        r = c.getresponse()
        got = r.read()
        c.close()
        r.body = got
        return r

    def json(self, path, body=None, **kw):
        r = self.ask(path, body, **kw)
        return r.status, json.loads(r.body)

    def sign_in(self, code):
        r = self.ask("/api/sign-in", {"code": code})
        if r.status == 200:
            self.cookie = r.headers["Set-Cookie"].split(";")[0]
        return r


@pytest.fixture
def access(server, monkeypatch):  # noqa: F811
    """The home page's server with a phone access of its own, which counts 127.0.0.1 as home."""
    monkeypatch.setattr(PH, "addresses", lambda: ["127.0.0.1"])
    monkeypatch.setattr(PH, "HOME_NETS", [ipaddress.ip_network("127.0.0.0/8")])
    monkeypatch.setattr(PH, "PORT", free_port())
    monkeypatch.setattr(RV, "_changes", {})
    ph = PH.Phone(build=H.start_build, cancel=lambda n: H.JOBS.stop_build(n), job=H._build_of, rename=H.rename_short, titles=H.titles_by_phone)
    monkeypatch.setattr(H, "PHONE", ph)
    (ROOT / "work" / "thumbs").mkdir(parents=True, exist_ok=True)
    (ROOT / "work" / "previews" / "c1_1000.jpg").write_bytes(b"picture")
    R.new_short("a", "all", hint=False)
    yield server
    ph.off()


def read_code(size: int, path: str) -> str:
    """The link in a QR code as the home page draws it, read from the picture as a phone does."""
    img = np.full((size + 8, size + 8), 255, np.uint8)
    for x, y in re.findall(r"M(\d+) (\d+)h1v1h-1z", path):
        img[int(y) + 4, int(x) + 4] = 0
    return cv2.QRCodeDetector().detectAndDecode(cv2.resize(img, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST))[0]


def new_code(home: str) -> str:
    """The code on the PC's screen. (OpenCV's reader gives up on 3 in 100, whoever drew them: then the next.)"""
    for _ in range(8):
        st, got = call(home + "api/phone", {"do": "code"})
        assert st == 200
        url, _, code = read_code(got["size"], got["path"]).partition("#")
        if url:
            assert url == got["url"] and len(code) >= 20
            return code
    raise AssertionError("no code could be read")


@pytest.fixture
def phone(access) -> Visitor:
    """A phone that is signed in."""
    st, got = call(access + "api/phone", {"do": "on"})
    v = Visitor(got["url"])
    assert v.sign_in(new_code(access)).status == 200
    return v


def files() -> dict:
    return {str(p): (p.stat().st_mtime_ns, p.read_bytes()) for p in ROOT.rglob("*") if p.is_file()}


def pc_routes() -> set[str]:
    """Every address in the PC server's code, also those added after this test."""
    src = (H.WEB.parent / "home.py").read_text(encoding="utf-8")
    tops = {"_home": "", "_short": "/short/a", "_kills": "/kills", "_stats": "/stats", "_disk": "/disk",
            "_weapons": "/weapons", "_presets": "/presets", "_route": ""}
    out = set()
    for fn, top in tops.items():
        body = re.search(rf"    def {fn}\(self.*?(?=\n    def |\n    # -- |\Z)", src, re.S)[0]
        out |= {top + p for p in re.findall(r'"(/[\w./-]*)"', body)}
    return out


PC_ONLY = ["/api/delete-short", "/api/rename-short", "/api/update", "/api/phone", "/api/open", "/disk/api/restore", "/disk/api/clean", "/disk/api/recycle",
           "/disk/api/recordings", "/disk/api/recording",
           "/short/a/api/cutlist", "/short/a/api/style", "/short/a/api/export", "/weapons/api/rename", "/kills/api/decide", "/presets/api/save"]
OTHERS = ["/media/kills.csv", "/media/shorts/a/recipe.yaml", "/media/work/previews/c1_1000.mp4", "/config.yaml", "/../config.yaml", "/%2e%2e/config.yaml",
          "/thumb/..%2f..%2fconfig.jpg", "/preview/..%5c..%5cx.mp4", "/video/..%2fa.mp4", "/video/...mp4", "/save/nope.mp4", "/thumb/nope.jpg", "/frame/nope.jpg", "/frame/..%2fa.jpg", "/strip/nope.jpg", "/strip/..%2fa.jpg",
          "/home.html", "/review.html", "/api/picture?path=C:/x.png"]


# ---------------------------------------------------------------- off by default, and only at home
def test_it_is_off_until_switched_on_and_off_when_the_tool_closes(access, monkeypatch):
    assert call(access + "api/home")[1]["phone"] == {"on": False, "phones": 0}
    st, got = call(access + "api/phone")
    assert (got["on"], got["url"], got["phones"]) == (False, "", [])
    assert call(access + "api/phone", {"do": "code"}) == (409, {"error": "Phone access is off"})
    got = call(access + "api/phone", {"do": "on"})[1]
    v = Visitor(got["url"])
    assert v.ask("/").status == 200 and v.url != access
    v.sign_in(new_code(access))
    assert call(access + "api/home")[1]["phone"] == {"on": True, "phones": 1}
    assert call(access + "api/phone", {"do": "off"})[1]["on"] is False
    with pytest.raises(OSError):
        v.ask("/")
    # On again: whoever was signed in isn't.
    v.host = call(access + "api/phone", {"do": "on"})[1]["url"].split("//")[1].rstrip("/")
    assert v.ask("/api/shorts").status == 401


def test_closing_the_tool_switches_it_off(data, jobs, monkeypatch):  # noqa: F811
    offs = []
    monkeypatch.setattr(H, "PHONE", type("P", (), {"off": lambda self: offs.append(1)})())
    monkeypatch.setattr(H.Server, "serve_forever", lambda self: (_ for _ in ()).throw(KeyboardInterrupt))
    monkeypatch.setattr(H, "SERVER", None)
    assert H.serve(0, open_browser=False, analyse=False) == 0 and offs == [1]


def test_nothing_goes_on_looking_once_the_tool_has_stopped(data, jobs, monkeypatch):  # noqa: F811
    """The looks for a game and new recordings, and for automations to run: each reads config.yaml, and makes one where
    there is none."""
    overs, while_open = [], []
    monkeypatch.setattr(H, "check_update", lambda: None)
    for w in (H.WATCH, H.AUTO):
        monkeypatch.setattr(w, "keep", overs.append)
    monkeypatch.setattr(H.Server, "serve_forever", lambda self: wait_until(lambda: len(overs) == 2, what="both") and while_open.extend(o() for o in overs))
    monkeypatch.setattr(H, "SERVER", None)
    assert H.serve(0, open_browser=False, analyse=False) == 0
    assert while_open == [False, False] and [o() for o in overs] == [True, True]


def test_only_home_network_addresses(monkeypatch):
    for a in ("192.168.1.20", "10.0.0.5", "172.16.3.4", "172.31.255.1"):
        assert PH.is_home(a), a
    for a in ("0.0.0.0", "127.0.0.1", "8.8.8.8", "172.32.0.1", "169.254.3.4", "100.64.0.1", "192.0.2.2", "::1", "fd00::1", "", "localhost"):
        assert not PH.is_home(a), a
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a: [(0, 0, 0, "", (x, 0)) for x in ("127.0.1.1", "172.20.0.1", "84.1.2.3", "192.168.1.20")])
    got = PH.addresses()
    assert {"192.168.1.20", "172.20.0.1"} <= set(got) and all(map(PH.is_home, got))
    monkeypatch.setattr(PH, "addresses", lambda: [])
    with pytest.raises(PH.Sorry, match="isn't on a home network"):
        PH.Phone(None, None, None, None, None).on()
    monkeypatch.setattr(PH, "addresses", lambda: ["192.168.1.20"])
    for a in ("0.0.0.0", "8.8.8.8", "127.0.0.1"):
        with pytest.raises(PH.Sorry, match="isn't an address of this PC"):
            PH.Phone(None, None, None, None, None).on(a)


def test_a_visitor_from_outside_a_home_network_is_refused(phone, monkeypatch):
    """A router that lets the internet through to this PC."""
    monkeypatch.setattr(PH, "HOME_NETS", [ipaddress.ip_network("192.168.0.0/16")])
    assert phone.ask("/").status == 403 and phone.ask("/api/shorts").status == 403


def test_the_whole_tool_stays_on_this_pc(access, monkeypatch):
    """The PC's own server listens on 127.0.0.1 alone, also with phone access on, and answers to no other name."""
    call(access + "api/phone", {"do": "on"})
    srv = H.bind(0)
    try:
        assert srv.server_address[0] == "127.0.0.1"
    finally:
        srv.server_close()
    port = int(access.split(":")[2].rstrip("/"))
    others = [a for a in {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)} if not a.startswith("127.")]
    for a in others + ["127.0.0.2"]:
        with pytest.raises(OSError):
            socket.create_connection((a, port), timeout=2).close()
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("GET", "/api/home", headers={"Host": f"192.168.1.20:{port}"})
    assert c.getresponse().status == 403


# ---------------------------------------------------------------- without signing in
def test_nothing_is_seen_without_signing_in(access, phone):
    v = Visitor(phone.url)
    paths = [*PH.Handler.GET, *PH.Handler.POST, *pc_routes(), *PC_ONLY, *OTHERS, "/phone.js", "/phone-new.js", "/fonts/anton.woff2", "/picture/vertical-1080p.png", "/phone.html", "/favicon.ico", "/api/short?name=a", "/api/build?name=a",
             "/api/text?name=a", "/thumb/c1_1000.jpg", "/preview/c1_1000.mp4", "/video/a.mp4", "/save/a.mp4", "/frame/a.jpg", "/strip/a.jpg", "/nothing"]
    for p in paths:
        if p in ("/", "/index.html"):
            continue
        r = v.ask(p)
        assert (r.status, r.body) == (401, b'{"error": "Not signed in"}'), p       # the same for all: not even what exists
    page = v.ask("/")
    assert page.status == 200 and b"Sign in" in page.body and b"/phone.js" not in page.body and b"/api/" not in page.body
    js = v.ask("/sign-in.js")
    assert js.status == 200 and set(re.findall(rb"/api/[\w-]+", js.body)) == {b"/api/sign-in"}


def test_nothing_is_changed_without_signing_in(access, phone):
    v, before = Visitor(phone.url), files()
    for p in {*PH.Handler.POST, *pc_routes(), *PC_ONLY, *OTHERS}:
        st, got = v.json(p, {"name": "a", "short": "a", "id": "c1_1000", "do": "on", "cut": 0, "order": []})
        assert (st, got) == (401, {"error": "Not signed in"}), p
    v.cookie = "bf6phone=" + "x" * 43
    assert v.json("/api/skip", {"name": "a", "id": "c1_1000"})[0] == 401
    for method in ("PUT", "DELETE", "HEAD", "OPTIONS", "PATCH"):
        assert v.ask("/api/shorts", method=method).status == 501
    assert files() == before and not H.JOBS.builds


# ---------------------------------------------------------------- signing in
def test_a_code_works_once_and_for_one_phone(access):
    url = call(access + "api/phone", {"do": "on"})[1]["url"]
    code = new_code(access)
    a, b = Visitor(url), Visitor(url, agent=ANDROID)
    r = a.sign_in(code)
    assert r.status == 200 and {"HttpOnly", "SameSite=Lax", "Path=/"} <= {x.strip() for x in r.headers["Set-Cookie"].split(";")[1:]}
    assert b.sign_in(code).status == 403 and b.ask("/api/shorts").status == 401
    assert a.ask("/api/shorts").status == 200
    code2 = new_code(access)
    assert code2 != code and b.sign_in(code2).status == 200                       # its own code
    assert a.ask("/api/shorts").status == b.ask("/api/shorts").status == 200
    phones = call(access + "api/phone")[1]["phones"]
    assert [p["kind"] for p in phones] == ["iPhone", "Android phone"]
    assert "code" not in json.dumps(phones) and a.cookie.split("=")[1] not in json.dumps(phones)
    call(access + "api/phone", {"do": "sign-out", "id": phones[0]["id"]})
    assert a.ask("/api/shorts").status == 401 and b.ask("/api/shorts").status == 200


def test_codes_that_do_not_work(access, monkeypatch):
    url = call(access + "api/phone", {"do": "on"})[1]["url"]
    v = Visitor(url)
    for bad in ("", None, 5, [], "é", "x" * 22):
        assert v.sign_in(bad).status == 403, bad                 # also while no code is shown
    first, second = new_code(access), new_code(access)
    assert v.sign_in(first).status == 403                       # another took its place
    call(access + "api/phone", {"do": "no-code"})
    assert v.sign_in(second).status == 403                      # the PC no longer shows it
    late = new_code(access)
    monkeypatch.setattr(PH.time, "time", lambda now=time.time: now() + PH.CODE_SECONDS + 1)
    assert v.sign_in(late).status == 403 and call(access + "api/phone")[1]["waiting"] is None


def test_a_code_used_by_many_at_once_signs_in_one(access):
    url = call(access + "api/phone", {"do": "on"})[1]["url"]
    code, got = new_code(access), []
    ts = [threading.Thread(target=lambda: got.append(Visitor(url).sign_in(code).status)) for _ in range(12)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(got) == [200] + [403] * 11


def test_a_cookie_is_of_no_use_on_another_device(phone):
    other = Visitor(phone.url, source="127.0.0.2")
    other.cookie = phone.cookie
    assert other.ask("/api/shorts").status == 401 and phone.ask("/api/shorts").status == 200


def test_scanning_again_on_the_same_phone_replaces_its_sign_in(access, phone):
    assert phone.sign_in(new_code(access)).status == 200
    assert len(call(access + "api/phone")[1]["phones"]) == 1 and phone.ask("/api/shorts").status == 200


def test_an_open_connection_ends_with_the_sign_in(access, phone):
    """Also for a connection kept open, and in the middle of a video."""
    R.video("a").write_bytes(b"v" * 60_000_000)
    kept = http.client.HTTPConnection(*phone.host.split(":"), timeout=10)
    kept.request("GET", "/api/shorts", headers={"Cookie": phone.cookie})
    assert kept.getresponse().read()
    film = http.client.HTTPConnection(*phone.host.split(":"), timeout=10)
    film.request("GET", "/video/a.mp4", headers={"Cookie": phone.cookie})
    r = film.getresponse()
    assert r.status == 200 and len(r.read(1000)) == 1000
    call(access + "api/phone", {"do": "off"})
    kept.request("GET", "/api/shorts", headers={"Cookie": phone.cookie})
    with pytest.raises((OSError, http.client.HTTPException)):
        kept.getresponse()
    with pytest.raises(http.client.IncompleteRead):
        r.read()


# ---------------------------------------------------------------- what a signed-in phone can't do
def test_a_phone_has_its_own_actions_only():
    """Adding one is a decision: no deleting, trimming, backups, updates or settings here. (make and look: tests/test_phone_new.py.)"""
    assert set(PH.Handler.GET) == {"/api/shorts", "/api/short", "/api/text", "/api/build", "/api/start", "/api/count", "/api/look", "/api/thumbnail"}
    assert set(PH.Handler.POST) == {"/api/accept", "/api/skip", "/api/star", "/api/order", "/api/remove", "/api/undo", "/api/build", "/api/cancel",
                                     "/api/make", "/api/make-sequel", "/api/look", "/api/text", "/api/another-title", "/api/thumbnail", "/api/rename"}


SHARED = {"/common.js", "/style.js", "/thumb.js", "/quiet.js", "/fonts.css", "/icons.css"}        # questions and dates, the style form, the thumbnail, the quiet parts, the fonts and the icons: the program's own files, the same for both


def test_a_phone_does_not_reach_the_pcs_actions(phone):
    routes = pc_routes()
    assert set(PC_ONLY) - {"/short/a/api/cutlist"} <= routes, "pc_routes no longer finds them"
    before = files()
    # What both have a page at, "/", is the phone's own page. /api/build of the PC is of one short.
    for p in {*routes, *PC_ONLY, *OTHERS} - {"/", "/favicon.ico"} - SHARED:
        assert phone.ask(p).status == 404, p
        st, got = phone.json(p, {"short": "a", "name": "b", "do": "off", "backup": "x", "items": []})
        assert (st, got["error"]) == (404, "Not found"), p
    assert b"Name them" not in phone.ask("/").body
    assert files() == before and not H.JOBS.current


def test_requests_that_do_not_come_from_the_page(phone):
    skip = {"name": "a", "id": "c1_1000"}
    assert phone.json("/api/skip", skip, headers={"Origin": "http://evil.example"})[0] == 403
    assert phone.json("/api/skip", skip, headers={"Origin": "null"})[0] == 403
    assert phone.json("/api/skip", skip, headers={"Host": "evil.example"})[0] == 403
    assert phone.json("/api/skip", skip, headers={"Content-Type": "text/plain"})[0] == 415
    assert phone.json("/api/skip", raw=b"[1]")[0] == 400 and phone.json("/api/skip", raw=b"{")[0] == 400
    assert phone.json("/api/skip", raw=b"x" * (PH.BODY_MAX + 1))[0] == 413
    assert phone.json("/api/skip", raw=b"{}", headers={"Content-Length": "-1"})[0] == 413
    assert R.load_short("a")["skipped"] == []
    assert phone.json("/api/skip", skip, headers={"Origin": phone.url.rstrip("/")})[0] == 200
    r = phone.ask("/")
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"] and "script-src 'self'" in r.headers["Content-Security-Policy"]
    assert not any(h.startswith("Access-Control") for h in r.headers)


@pytest.mark.parametrize("name", ["", ".", "..", "../a", "nope", "A ", None, 3, ["a"], "a/../a"])
def test_a_short_only_by_its_own_name(phone, name):
    for p in PH.Handler.POST:
        assert phone.json(p, {"name": name, "id": "c1_1000", "cut": 0, "order": [], "rev": "x"})[0] == 404, p


def test_an_error_does_not_tell_the_phone_about_the_pc(phone, monkeypatch):
    monkeypatch.setattr(PH.RV, "state", lambda n: 1 / 0)
    st, got = phone.json("/api/short?name=a")
    assert st == 500 and "zero" not in got["error"] and "window on the PC" in got["error"]


# ---------------------------------------------------------------- what it can do
def ids(name="a"):
    return [r["moment_id"] for r in R.load_short(name)["cutlist"]]


def undo(phone, got):
    return phone.json("/api/undo", {"name": "a", "undo": got["undo"]["id"]})


def test_the_list_and_a_short(phone):
    st, got = phone.json("/api/shorts")
    s = got["shorts"][0]
    assert (st, s["name"], s["cuts"], s["left"], s["job"], s["built"]) == (200, "a", 0, 3, None, None)
    st, s = phone.json("/api/short?name=a")
    assert [m["id"] for m in s["moments"]] == ["c1_1000", "c1_4000", "c2_1000"] and s["undo"] is None
    m = s["moments"][0]
    assert (m["label"], m["from"], m["to"], m["seconds"], m["kill_times"]) == ("single", 7.0, 12.0, 5.0, [10.0])
    assert str(ROOT) not in json.dumps(s) and "/x/c1.mp4" not in json.dumps(s)             # no paths of the PC
    r = phone.ask(m["preview"], headers={"Range": "bytes=0-1"})                             # how an iPhone starts
    assert (r.status, r.body, r.headers["Content-Range"], r.headers["Content-Type"]) == (206, b"01", "bytes 0-1/10", "video/mp4")
    assert phone.ask(m["thumb"]).body == b"picture"


def test_accept_skip_and_undo(phone):
    st, s = phone.json("/api/accept", {"name": "a", "id": "c1_1000"})
    assert ids() == ["c1_1000"] and s["undo"]["text"] == "Accepted Single · M4A1"
    phone.json("/api/skip", {"name": "a", "id": "c1_4000"})
    st, s = phone.json("/api/accept", {"name": "a", "id": "c2_1000"})
    assert [c["label"] for c in s["cuts"]] == ["single", "penta"] and s["moments"] == [] and s["skipped"] == 1
    st, again = phone.json("/api/accept", {"name": "a", "id": "c2_1000"})               # tapped twice
    assert ids() == ["c1_1000", "c2_1000"] and again["undo"] == s["undo"]
    u = s["undo"]["id"]
    st, s = undo(phone, s)
    assert ids() == ["c1_1000"] and s["undo"]["what"] == "skip"
    phone.json("/api/undo", {"name": "a", "undo": u})                                 # the same Undo again: nothing more
    assert ids() == ["c1_1000"] and R.load_short("a")["skipped"] == ["c1_4000"]
    st, s = undo(phone, s)
    st, s = undo(phone, s)
    assert ids() == [] and R.load_short("a")["skipped"] == [] and s["undo"] is None and len(s["moments"]) == 3
    assert phone.json("/api/accept", {"name": "a", "id": "gone"})[0] == 409
    assert phone.json("/api/skip", {"name": "a", "id": ["x"]})[0] == 409


def test_a_star_is_the_pcs(access, phone):
    page = call(access + "short/a/api/state")[1]
    st, s = phone.json("/api/star", {"name": "a", "id": "c1_4000", "on": True})
    assert st == 200 and [m["starred"] for m in s["moments"]] == [False, True, False] and s["undo"] is None
    assert ST.load() == ["c1_4000"]
    now = call(access + "short/a/api/build")[1]
    assert now["phone_stars"] > page["phone_stars"]                                    # an open review page shows it,
    assert call(access + "short/a/api/cutlist", {"items": [], "seen": page["changes"]})[0] == 200      # and can go on
    phone.json("/api/skip", {"name": "a", "id": "c1_4000"})
    assert ST.load() == ["c1_4000"]
    assert phone.json("/api/star", {"name": "a", "id": "c1_4000", "on": False})[0] == 200 and ST.load() == []
    for bad, want in (({"id": "gone", "on": True}, 409), ({"id": "x\ny", "on": True}, 409), ({"id": ["x"], "on": True}, 409), ({"id": "c1_1000"}, 400),
                      ({"id": "c1_1000", "on": "yes"}, 400)):
        assert phone.json("/api/star", {"name": "a", **bad})[0] == want
    assert ST.load() == []


def test_where_a_moment_was_used_and_its_streak(phone, monkeypatch):
    for n in ("friday", "monday"):
        R.new_short(n, "all")
        RV.post(n, "accept", {"id": "c1_1000"})
    R.set_posted("friday")
    m = phone.json("/api/short?name=a")[1]["moments"]
    assert (m[0]["posted_in"], m[0]["used_in"], m[1]["posted_in"], m[1]["used_in"]) == (["friday"], ["monday"], [], [])
    state = RV.state("a")
    for c, n in zip(state["candidates"], (7, 1, None)):
        c.update(streak=n, kills=1)
    monkeypatch.setattr(RV, "state", lambda name: state)
    assert [x["streak"] for x in phone.json("/api/short?name=a")[1]["moments"]] == [7, None, None]        # only of a longer one


def cut(mid, a=7.0, b=12.0, **more):
    return {"moment_id": mid, "in": a, "out": b, "transition": "", "audio": "", "text": "", **more}


def test_order_and_remove_keep_what_was_done_on_the_pc(phone):
    """Trims, transitions and texts the phone doesn't show come along, also when a cut comes back."""
    R.save_cutlist("a", [cut("c1_1000", 8.5, 11), cut("c1_4000", transition="fade:0.4", audio="2"), cut("c2_1000", text="boom")])
    was = R.load_short("a")["cutlist"]
    s = phone.json("/api/short?name=a")[1]
    st, s = phone.json("/api/order", {"name": "a", "rev": s["rev"], "order": [2, 0, 1]})
    assert ids() == ["c2_1000", "c1_1000", "c1_4000"] and s["undo"]["text"] == "Changed the order"
    st, s = phone.json("/api/remove", {"name": "a", "rev": s["rev"], "cut": 2})
    assert ids() == ["c2_1000", "c1_1000"] and s["undo"]["text"] == "Removed Triple · M4A1"
    s = undo(phone, s)[1]
    s = undo(phone, s)[1]
    assert R.load_short("a")["cutlist"] == was
    for bad in ([0, 1], [0, 0, 1], [0, 1, 3], ["0", 1, 2], None, [0, 1, True]):
        assert phone.json("/api/order", {"name": "a", "rev": s["rev"], "order": bad})[0] == 400, bad
    for bad in (-1, 3, "0", None, True):
        assert phone.json("/api/remove", {"name": "a", "rev": s["rev"], "cut": bad})[0] == 400, bad
    assert R.load_short("a")["cutlist"] == was


def test_what_the_pc_changed_meanwhile_stays(access, phone):
    R.save_cutlist("a", [cut("c1_1000"), cut("c1_4000")])
    s = phone.json("/api/short?name=a")[1]
    R.save_cutlist("a", [cut("c1_4000"), cut("c1_1000")])                        # on the PC
    for path, more in (("remove", {"cut": 0}), ("order", {"order": [1, 0]})):
        st, got = phone.json("/api/" + path, {"name": "a", "rev": s["rev"], **more})
        assert st == 409 and "changed on the PC" in got["error"]
    assert ids() == ["c1_4000", "c1_1000"]
    s = phone.json("/api/short?name=a")[1]
    s = phone.json("/api/remove", {"name": "a", "rev": s["rev"], "cut": 0})[1]
    R.save_cutlist("a", [cut("c1_1000"), cut("c2_1000")])                        # another accepted there
    undo(phone, s)
    assert ids() == ["c1_4000", "c1_1000", "c2_1000"]
    s = phone.json("/api/remove", {"name": "a", "rev": phone.json("/api/short?name=a")[1]["rev"], "cut": 0})[1]
    R.save_cutlist("a", [cut("c1_1000"), cut("c1_4000", 9, 10)])                 # that one accepted again there
    st, got = undo(phone, s)
    assert st == 409 and "Not undone" in got["error"] and ids() == ["c1_1000", "c1_4000"]


def test_a_review_page_left_open_does_not_undo_what_the_phone_did(access, phone):
    page = call(access + "short/a/api/state")[1]
    phone.json("/api/accept", {"name": "a", "id": "c1_1000"})
    old = {"items": [], "seen": page["changes"]}
    st, got = call(access + "short/a/api/cutlist", old)
    assert st == 409 and "phone" in got["error"] and ids() == ["c1_1000"]
    now = call(access + "short/a/api/build")[1]["changed"]
    assert now > page["changes"]
    assert call(access + "short/a/api/cutlist", {"items": [], "seen": now})[0] == 200 and ids() == []


def test_the_text_and_the_video_to_save(phone):
    R.save_cutlist("a", [cut("c2_1000")])
    assert "Battlefield 6" in phone.json("/api/text?name=a")[1]["title"]
    assert phone.ask("/video/a.mp4").status == 404
    R.new_short("naïve cut", "all", hint=False)
    R.video("naïve cut").write_bytes(b"film")
    b = phone.json("/api/build?name=na%C3%AFve%20cut")[1]["built"]
    assert phone.ask(b["video"]).body == b"film" and "Content-Disposition" not in phone.ask(b["video"]).headers
    assert phone.ask(b["save"]).headers["Content-Disposition"] == "attachment; filename=\"na_ve cut.mp4\"; filename*=UTF-8''na%C3%AFve%20cut.mp4"


def test_changing_the_title_and_description(access, phone):
    R.save_cutlist("a", [cut("c2_1000")])
    f = R.short_dir("a") / "upload.json"
    f.write_text('{"tags": "mine"}', encoding="utf-8")            # typed on the PC, where the tags are
    was = phone.json("/api/text?name=a")[1]
    assert was["own"] == [] and was["limits"] == {"title": 100, "description": 5000}
    page = call(access + "short/a/api/upload")[1]
    st, got = phone.json("/api/text", {"name": "a", "title": "My\ntitle", "tags": "not from here"})
    assert st == 200 and (got["title"], got["description"], got["own"]) == ("My title", was["description"], ["title"])
    assert json.loads(f.read_text(encoding="utf-8")) == {"tags": "mine", "title": "My title"}
    assert call(access + "short/a/api/upload")[1]["title"] == "My title"
    now = call(access + "short/a/api/build")[1]
    assert now["phone_texts"] > page["phone_texts"]                          # an open review page shows it,
    assert call(access + "short/a/api/cutlist", {"items": [], "seen": 0})[0] == 200         # and can go on
    R.save_cutlist("a", [cut("c2_1000")])
    phone.json("/api/text", {"name": "a", "description": ""})                # emptied is a change too
    got = phone.json("/api/text", {"name": "a", "again": "title"})[1]
    assert (got["title"], got["description"], got["own"]) == (was["title"], "", ["description"])
    assert json.loads(f.read_text(encoding="utf-8")) == {"tags": "mine", "description": ""}
    before = files()
    for bad in ({"title": 5}, {"description": None}, {"again": True}, {"again": "tags"}, {"again": ["title"]}):
        assert phone.json("/api/text", {"name": "a", **bad})[0] == 400, bad
    assert files() == before


def test_another_title(access, phone, tmp_path, monkeypatch):
    R.save_cutlist("a", [cut("c2_1000")])
    was = phone.json("/api/text?name=a")[1]
    assert was["ideas"] == {"there": False, "back": False, "job": None}
    before = files()
    st, got = phone.json("/api/another-title", {"name": "a", "do": "roll"})            # the download is the PC's
    assert st == 409 and "on the PC" in got["error"] and not H.JOBS.titles
    for bad in (None, "", "enable", "cancel", "pasted", ["roll"]):
        assert phone.json("/api/another-title", {"name": "a", "do": bad, "text": "x"})[0] == 400, bad
    assert files() == before

    monkeypatch.setattr(TI, "HOME", fake_titles(tmp_path / "titles"))
    monkeypatch.setattr(TI, "NOW", tmp_path / "now")
    engine = next((tmp_path / "titles").glob("engine-*"))
    phone.json("/api/text", {"name": "a", "title": "Mine"})
    page = call(access + "short/a/api/upload")[1]

    def roll(do="roll"):
        assert phone.json("/api/another-title", {"name": "a", "do": do})[0] == 200
        wait_until(lambda: (phone.json("/api/text?name=a")[1]["ideas"]["job"] or {}).get("state") != "running", what="the titles")
        return phone.json("/api/text?name=a")[1]
    first = roll()
    assert re.fullmatch(r"Idea [ABC] of Batch \w+", first["title"]) and first["own"] == [] and first["ideas"]["back"]
    assert call(access + "short/a/api/upload")[1]["title"] == first["title"]
    assert call(access + "short/a/api/build")[1]["phone_texts"] > page["phone_texts"]           # an open review page shows it
    assert roll("back")["title"] == "Mine"
    assert roll()["title"] == first["title"]

    (engine / "fails").touch()
    seen = {roll()["title"] for _ in range(3)}                     # the rest of the batch, and then it fails
    end = phone.json("/api/text?name=a")[1]
    assert end["title"] in seen and end["ideas"]["job"]["state"] == "failed" and "program failed" in end["ideas"]["job"]["error"]
    assert str(tmp_path) not in json.dumps(end)


def test_the_thumbnail(access, phone, monkeypatch):
    R.save_cutlist("a", [cut("c2_1000")])
    f = R.short_dir("a") / "thumbnail.json"
    st, got = phone.json("/api/thumbnail?name=a")
    assert st == 200 and got["file"] == "a-thumbnail.jpg" and got["fonts"][0] == "Roboto"
    assert got["look"] == {"text": "a", "font": "Roboto", "size": 130, "color": "#000000", "background": "#ffd92e", "opacity": 100, "position": "top"}
    assert got["frame"] is None and phone.ask("/frame/a.jpg").status == 404                 # its clip is missing
    picture = ROOT / "work" / "frame.jpg"
    picture.write_bytes(b"frame")
    monkeypatch.setattr(PH.UP, "thumbnail_source", lambda name: {"from": "clip", "path": picture, "t": 1.0})
    monkeypatch.setattr(PH.UP, "thumbnail", lambda name: (picture, "clip"))
    r = phone.ask(phone.json("/api/thumbnail?name=a")[1]["frame"])
    assert (r.status, r.body, r.headers["Content-Type"]) == (200, b"frame", "image/jpeg")

    # A font of the PC's own, picked there, stays when something else is changed here.
    call(access + "short/a/api/thumbnail-text", {"font": "Arial", "face": "Arial-BoldMT"})
    page, last = call(access + "short/a/api/upload")[1], PH.UP.LAST_LOOK.read_bytes()
    st, got = phone.json("/api/thumbnail", {"name": "a", "text": "Hi\nthere", "size": 200})
    assert st == 200 and (got["look"]["text"], got["look"]["size"], got["look"]["font"]) == ("Hi\nthere", 200, "Arial")
    kept = json.loads(f.read_text(encoding="utf-8"))
    assert (kept["text"], kept["size"], kept["font"], kept["face"]) == ("Hi\nthere", 200, "Arial", "Arial-BoldMT")
    assert call(access + "short/a/api/build")[1]["phone_texts"] > page["phone_texts"]       # an open review page shows it
    assert phone.json("/api/thumbnail", {"name": "a", "font": "Anton"})[1]["look"]["font"] == "Anton"
    assert json.loads(f.read_text(encoding="utf-8"))["face"] == ""
    assert PH.UP.LAST_LOOK.read_bytes() == last                      # what new shorts start with is the PC's

    before = files()
    for bad in ({"text": 5}, {"text": None}, {"font": "Arial"}, {"font": "Arial", "face": "Arial-BoldMT"}, {"font": ["Anton"]}, {"size": "big"},
                {"color": "red"}, {"background": "url(x)"}, {"position": "left"}, {"opacity": None}):
        assert phone.json("/api/thumbnail", {"name": "a", **bad})[0] == 400, bad
    assert phone.json("/api/thumbnail", {"name": "nope", "text": "x"})[0] == 404
    assert files() == before


def test_picking_the_thumbnails_frame(access, phone):
    R.save_cutlist("a", [cut("c1_1000")])
    m = PH.with_streaks()["c1_1000"]
    clip = ROOT / "work" / "clip.mp4"
    clip.write_bytes(b"clip")
    clips = json.loads((ROOT / "clips.json").read_text(encoding="utf-8"))
    (ROOT / "clips.json").write_text(json.dumps({**clips, m["clip"]: {**clips.get(m["clip"], {}), "path": str(clip)}}), encoding="utf-8")
    f = R.short_dir("a") / "thumbnail.json"
    got = phone.json("/api/thumbnail?name=a")[1]
    row = R.load_short("a")["cutlist"][0]
    assert not got["frames"]["own"] and got["strip"].startswith("/strip/a.jpg?v=") and got["frames"]["cuts"][0]["moment"] == "c1_1000"
    pick = {"moment": "c1_1000", "t": float(row["in"]) + 0.5}
    st, new = phone.json("/api/thumbnail", {"name": "a", "frame": pick})
    assert st == 200 and new["frames"]["own"] and new["frames"]["at"] == 0.5 and new["frame"] != got["frame"]
    assert "frame" not in new["look"] and json.loads(f.read_text(encoding="utf-8"))["frame"] == pick
    assert call(access + "short/a/api/upload")[1]["frames"] == new["frames"]                # the PC has the same
    before = files()
    for bad in ("x", {}, {"moment": "../x", "t": 1}, {"moment": "c1_1000", "t": "1"}, {"moment": "c1_1000", "t": -1}):
        assert phone.json("/api/thumbnail", {"name": "a", "frame": bad})[0] == 400, bad
    st, no = phone.json("/api/thumbnail", {"name": "a", "frame": {"moment": "c2_1000", "t": 10}})
    assert st == 409 and "isn't in it any more" in no["error"] and files() == before
    assert phone.json("/api/thumbnail", {"name": "a", "frame": None})[1]["frame"] == got["frame"]
    assert "frame" not in json.loads(f.read_text(encoding="utf-8"))


def test_renaming_a_short(access, phone, slow_builds):  # noqa: F811
    R.new_short("b", "all", hint=False)
    s = phone.json("/api/accept", {"name": "a", "id": "c1_1000"})[1]
    R.video("a").write_bytes(b"film")
    seen = call(access + "api/home")[1]["phone_changes"]
    st, got = phone.json("/api/rename", {"name": "a", "to": " Friday night "})
    assert st == 200 and got["name"] == "Friday night" and got["cuts"] == s["cuts"] and got["undo"] == s["undo"]
    assert not R.short_dir("a").exists() and ids("Friday night") == ["c1_1000"]
    assert phone.ask(got["built"]["video"]).body == b"film"
    assert call(access + "api/home")[1]["phone_changes"] > seen               # the PC's home page lists them again
    assert phone.json("/api/short?name=a")[0] == 404
    st, got = phone.json("/api/undo", {"name": "Friday night", "undo": got["undo"]["id"]})
    assert st == 200 and ids("Friday night") == []                            # what was done before can still be undone
    before = files()
    for bad, code in ((None, 400), (3, 400), ("", 400), ("  ", 400), ("../x", 409), ("CON", 409), ("b", 409)):
        st, got = phone.json("/api/rename", {"name": "Friday night", "to": bad})
        assert st == code and got["error"], bad
    assert files() == before
    assert phone.json("/api/rename", {"name": "b", "to": "b"})[1]["name"] == "b"
    for n in ("Friday night", "b"):
        R.save_cutlist(n, [cut("c1_1000")])
        phone.json("/api/build", {"name": n})
    for n in ("Friday night", "b"):                                           # one builds, one waits
        st, got = phone.json("/api/rename", {"name": n, "to": "other"})
        assert st == 409 and "cancel" in got["error"] and R.short_dir(n).exists()


def test_build_and_cancel(access, phone, slow_builds):  # noqa: F811
    assert phone.json("/api/build", {"name": "a"}) == (409, {"error": "Accept some moments first"})
    R.new_short("b", "all", hint=False)
    for n in ("a", "b"):
        R.save_cutlist(n, [cut("c1_1000")])
    assert phone.json("/api/build", {"name": "a"})[1]["job"]["state"] == "running"
    st, got = phone.json("/api/build", {"name": "b"})
    assert (got["job"]["state"], got["job"]["position"]) == ("waiting", 1)
    assert set(got["job"]) == {"id", "state", "position", "progress", "left", "error"}
    assert phone.json("/api/cancel", {"name": "b"})[1]["job"] is None               # out of the line
    slow_builds.finish("a")
    assert phone.json("/api/build?name=a")[1]["job"]["state"] == "done"
