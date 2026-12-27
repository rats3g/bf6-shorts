"""A stand-in for Google on this PC, for trying and testing uploads (bf6/youtube.py): its sign-in page, its tokens and the
parts of YouTube's API that the tool uses, as strict as Google's documentation says they are. Nothing leaves the PC.

  .venv\\Scripts\\python dev\\fake_google.py            starts it and prints what to set to use it
  BF6_GOOGLE=http://127.0.0.1:<port>                  makes the tool ask it instead of Google

Tests start one in their own process (`FakeGoogle()`), look at what it got (`videos`, `asked`) and make it fail:
  g.fail("videos.insert", 403, "quotaExceeded")       the next answer (times=n: the next n) of that kind
  g.cut(after=n)                                      the connection breaks once n bytes of the video are in
  g.lose_answer()                                     the video is complete, but the answer to it never comes
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import socket
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

CLIENT = {"installed": {"client_id": "1234567890-fake.apps.googleusercontent.com", "project_id": "fake-project", "client_secret": "fake-secret-of-the-tests",
                        "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": "https://oauth2.googleapis.com/token",
                        "redirect_uris": ["http://localhost"]}}
SCOPES = {"https://www.googleapis.com/auth/youtube.upload": "Manage your YouTube videos",
          "https://www.googleapis.com/auth/youtube.readonly": "View your YouTube account"}
STEP = 256 << 10


class FakeGoogle:
    def __init__(self, port: int = 0):
        self.lock = threading.RLock()
        self.channel = {"id": "UCfakefakefakefakefakefa", "title": "Fake Channel"}       # None: the account has none
        self.codes: dict[str, dict] = {}          # code -> what it was given for
        self.grants: dict[str, dict] = {}         # refresh token -> {"scope"}
        self.access: dict[str, dict] = {}         # access token -> {"grant", "until"}
        self.sessions: dict[str, dict] = {}       # uploads under way
        self.videos: dict[str, dict] = {}         # id -> {"about", "data", "thumbnail", "looks"}
        self.asked: list[str] = []                # the kinds of requests, in order
        self.pieces: list[tuple[int, int]] = []   # of videos: from, to
        self.secrets: set[str] = {CLIENT["installed"]["client_secret"]}      # every one it gave away or was told
        self.processing = 1                       # how often videos.list says "processing" first
        self.refuse: dict = {}                    # what videos.list's status says instead, such as {"uploadStatus": "rejected"}
        self.refuse_early: dict = {}              # the same while it still processes
        self.short = True                         # the videos are Shorts, whose own thumbnail has a size by another name
        self.drop = 0                             # so many thumbnails are taken (200), and the video doesn't get them
        self.slow = 0.0                           # seconds for each 64 KB of a video
        self.down = False                         # no answer to anything
        self._fails: dict[str, list] = {}
        self._cut: int | None = None
        self._lose = False
        self.server = ThreadingHTTPServer(("127.0.0.1", port), type("H", (_Handler,), {"g": self}))
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    # -- what goes wrong
    def fail(self, kind: str, status: int, reason: str = "", times: int = 1, headers: dict | None = None, message: str = ""):
        self._fails.setdefault(kind, []).extend([(status, reason, headers or {}, message)] * times)

    def cut(self, after: int):
        self._cut = after

    def lose_answer(self):
        self._lose = True

    def withdraw(self):
        """As the user can on their Google account's page."""
        with self.lock:
            self.grants.clear()
            self.access.clear()

    def expire(self):
        """The short-lived tokens are over."""
        with self.lock:
            self.access.clear()

    # -- signing in
    def secret(self, n: int = 24) -> str:
        s = secrets.token_urlsafe(n)
        self.secrets.add(s)
        return s

    def code(self, q: dict, scopes: list[str]) -> str:
        """What Allow on the sign-in page gives."""
        code = "4/" + self.secret()
        self.secrets.add(code)
        with self.lock:
            self.codes[code] = {**q, "granted": " ".join(scopes)}
        return code

    def allow(self, url: str, scopes=tuple(SCOPES)) -> str:
        """Presses Allow for tests without a browser: the address that the browser is sent to."""
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        check_ask(q)
        return q["redirect_uri"] + "?" + urlencode({"state": q["state"], "code": self.code(q, list(scopes)), "scope": " ".join(scopes)})

    def give(self, grant: str) -> dict:
        token = "ya29." + self.secret()
        self.secrets.add(token)
        self.access[token] = {"grant": grant, "until": time.time() + 3600}
        return {"access_token": token, "expires_in": 3599, "scope": self.grants[grant]["scope"], "token_type": "Bearer"}


def check_ask(q: dict):
    """The sign-in address as Google wants it from a program on a PC."""
    assert q["client_id"] == CLIENT["installed"]["client_id"] and q["response_type"] == "code"
    assert re.fullmatch(r"http://127\.0\.0\.1:\d+/", q["redirect_uri"])
    assert q["code_challenge_method"] == "S256" and re.fullmatch(r"[\w-]{43}", q["code_challenge"])
    assert len(q["state"]) >= 32 and set(q["scope"].split()) == set(SCOPES)


class _Handler(BaseHTTPRequestHandler):
    g: FakeGoogle
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.handle_it("GET")

    def do_POST(self):
        self.handle_it("POST")

    def do_PUT(self):
        self.handle_it("PUT")

    def hang_up(self):
        self.close_connection = True
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def say(self, status: int, what=None, headers: dict | None = None, ctype: str = "application/json; charset=UTF-8"):
        body = b"" if what is None else what if isinstance(what, bytes) else json.dumps(what).encode()
        self.send_response(status)
        for k, v in {"Content-Type": ctype, "Content-Length": str(len(body)), **(headers or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def error(self, status: int, reason: str, message: str = "", headers: dict | None = None):
        """As the YouTube API says it. The message repeats the token, which Google doesn't: none of it may get out of the tool."""
        said = message or f"{reason} for {self.headers.get('Authorization')}"
        self.say(status, {"error": {"code": status, "message": said, "errors": [{"message": said, "domain": "youtube", "reason": reason}] if reason else []}}, headers)

    def failed(self, kind: str) -> bool:
        with self.g.lock:
            left = self.g._fails.get(kind)
            got = left.pop(0) if left else None
        if got:
            self.error(got[0], got[1], got[3], got[2])
        return bool(got)

    def handle_it(self, method: str):
        g, u = self.g, urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
        if g.down:
            return self.hang_up()
        kind = {("GET", "/accounts.google.com/o/oauth2/v2/auth"): "page", ("GET", "/allow"): "allow", ("POST", "/oauth2.googleapis.com/token"): "token",
                ("POST", "/oauth2.googleapis.com/revoke"): "revoke", ("GET", "/youtube.googleapis.com/youtube/v3/channels"): "channels.list",
                ("GET", "/youtube.googleapis.com/youtube/v3/videos"): "videos.list", ("POST", "/youtube.googleapis.com/upload/youtube/v3/videos"): "videos.insert",
                ("PUT", "/youtube.googleapis.com/upload/youtube/v3/videos"): "piece",
                ("POST", "/youtube.googleapis.com/upload/youtube/v3/thumbnails/set"): "thumbnails.set"}.get((method, u.path))
        if not kind:
            g.asked.append(f"unknown {method} {u.path}")
            return self.say(404)
        g.asked.append(kind)
        if kind == "piece":
            return self.piece(q)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if kind in ("page", "allow"):
            return getattr(self, kind)(q, u)
        if kind in ("token", "revoke"):
            assert self.headers["Content-Type"] == "application/x-www-form-urlencoded"
            return getattr(self, kind)({k: v[0] for k, v in parse_qs(body.decode()).items()})
        if self.failed(kind) or not self.signed_in():
            return
        if kind == "channels.list":
            assert q == {"part": "snippet", "mine": "true"}
            return self.say(200, {"items": [{"id": g.channel["id"], "snippet": {"title": g.channel["title"]}}]} if g.channel else {"pageInfo": {"totalResults": 0}})
        if kind == "videos.insert":
            return self.insert(q, body)
        if kind == "videos.list":
            return self.look(q)
        self.thumbnail(q, body)

    def signed_in(self) -> bool:
        token = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        with self.g.lock:
            got = self.g.access.get(token)
        if not got or got["until"] < time.time() or got["grant"] not in self.g.grants:
            self.error(401, "authError")
            return False
        return True

    # -- signing in
    def page(self, q, u):
        check_ask(q)
        boxes = "".join(f'<p><label><input type="checkbox" name="scope" value="{s}" checked> {what}</label></p>' for s, what in SCOPES.items())
        hidden = "".join(f'<input type="hidden" name="{k}" value="{v}">' for k, v in q.items() if k != "scope")
        self.say(200, f"""<!doctype html><meta charset="utf-8"><title>Sign in (stand-in for Google)</title>
<style>body {{ font: 16px/1.5 system-ui; max-width: 460px; margin: 60px auto; color: #1f1f1f }} button {{ font: inherit; padding: 8px 22px }}</style>
<p><b>This is a stand-in for Google's page, for testing.</b></p><h1>bf6-shorts wants access to your account</h1>
<form action="/allow">{boxes}{hidden}<button name="do" value="cancel">Cancel</button> <button name="do" value="allow" id="allow">Allow</button></form>""".encode(),
                 ctype="text/html; charset=utf-8")

    def allow(self, q, u):
        scopes = parse_qs(u.query).get("scope", [])
        back = {"state": q["state"], "error": "access_denied"} if q["do"] == "cancel" else {"state": q["state"], "code": self.g.code(q, scopes), "scope": " ".join(scopes)}
        self.say(302, None, {"Location": q["redirect_uri"] + "?" + urlencode(back)})

    def token(self, f):
        g = self.g
        self.g.secrets |= {f[k] for k in ("code_verifier", "refresh_token") if k in f}
        with g.lock:
            left = g._fails.get("token")
            if left:
                status, reason, headers, message = left.pop(0)
                return self.say(status, {"error": reason, "error_description": message or f"no good: {f.get('refresh_token')}"}, headers)
            if (f.get("client_id"), f.get("client_secret")) != (CLIENT["installed"]["client_id"], CLIENT["installed"]["client_secret"]):
                return self.say(401, {"error": "invalid_client"})
            if f["grant_type"] == "authorization_code":
                was = g.codes.pop(f["code"], None)
                challenge = base64.urlsafe_b64encode(hashlib.sha256(f.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode()
                if not was or was["code_challenge"] != challenge or was["redirect_uri"] != f["redirect_uri"]:
                    return self.say(400, {"error": "invalid_grant"})
                grant = "1//" + g.secret()
                g.secrets.add(grant)
                g.grants[grant] = {"scope": was["granted"]}
                return self.say(200, {**g.give(grant), "refresh_token": grant})
            if f["grant_type"] == "refresh_token" and f["refresh_token"] in g.grants:
                return self.say(200, g.give(f["refresh_token"]))
        self.say(400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."})

    def revoke(self, f):
        with self.g.lock:
            if self.g._fails.get("revoke"):
                return self.say(self.g._fails["revoke"].pop(0)[0], {"error": "server_error"})
            if self.g.grants.pop(f["token"], None) is None:
                return self.say(400, {"error": "invalid_token"})
        self.say(200, {})

    # -- uploading
    def insert(self, q, body):
        about = json.loads(body)
        sn, st = about["snippet"], about["status"]
        assert q == {"uploadType": "resumable", "part": "snippet,status"} and self.headers["X-Upload-Content-Type"] == "video/mp4"
        assert {"privacyStatus", "selfDeclaredMadeForKids"} <= set(st) <= {"privacyStatus", "selfDeclaredMadeForKids", "publishAt"} and isinstance(st["selfDeclaredMadeForKids"], bool)
        assert st["privacyStatus"] in ("private", "unlisted", "public") and sn["categoryId"] == "20"
        if "publishAt" in st and (st["privacyStatus"] != "private" or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", st["publishAt"])):
            return self.error(400, "invalidPublishAt")
        if not self.g.channel:
            return self.error(401, "youtubeSignupRequired")
        for k, most in (("title", 100), ("description", 5000)):
            if len(sn[k]) > most or re.search("[<>]", sn[k]) or (k == "title" and not sn[k]):
                return self.error(400, f"invalid{k.capitalize()}")
        sid = self.g.secret()
        with self.g.lock:
            self.g.sessions[sid] = {"about": about, "size": int(self.headers["X-Upload-Content-Length"]), "data": bytearray(), "video": None}
        self.say(200, None, {"Location": f"{self.g.url}/youtube.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id={sid}"})

    def piece(self, q):
        g, n = self.g, int(self.headers["Content-Length"])
        m = re.fullmatch(r"bytes (?:(\d+)-(\d+)|\*)/(\d+)", self.headers["Content-Range"])
        s = g.sessions.get(q["upload_id"])
        if n and s and g._cut is None:
            assert int(m[2]) - int(m[1]) + 1 == n and int(m[3]) == s["size"] and (n % STEP == 0 or int(m[2]) + 1 == s["size"])
        got, start = bytearray(), int(m[1] or 0)
        while len(got) < n:
            block = self.rfile.read(min(1 << 16, n - len(got)))
            if not block:
                break
            got += block
            if g.slow:
                time.sleep(g.slow)
            if s and g._cut is not None and start + len(got) >= g._cut:        # it keeps whole steps of what came
                keep = (min(g._cut, start + len(got)) // STEP) * STEP
                with g.lock:
                    g._cut = None
                    s["data"][start:] = got[:max(0, keep - start)]
                return self.hang_up()
        if len(got) < n:
            return self.hang_up()
        if self.failed("status" if not n else "piece") or not self.signed_in():
            return
        if not s:
            return self.error(404, "notFound")
        with g.lock:
            if n and start == len(s["data"]):
                s["data"] += got
                g.pieces.append((start, start + n))
            elif n:
                return self.error(400, "badRequest")
            if len(s["data"]) < s["size"]:
                return self.say(308, None, {"Range": f"bytes=0-{len(s['data']) - 1}"} if s["data"] else {})
            if not s["video"]:
                s["video"] = "vid" + secrets.token_urlsafe(6)
                g.videos[s["video"]] = {"about": s["about"], "data": bytes(s["data"]), "thumbnail": None, "looks": 0}
            if g._lose:
                g._lose = False
                return self.hang_up()
        self.say(201 if n else 200, {"kind": "youtube#video", "id": s["video"], **s["about"]})

    # -- afterwards
    @staticmethod
    def seen(st: dict) -> dict:
        """A scheduled video is private until its time, and public from then on."""
        at = st.get("publishAt")
        if at and datetime.fromisoformat(at) <= datetime.now(timezone.utc):
            return {"privacyStatus": "public"}
        return {"privacyStatus": st["privacyStatus"], **({"publishAt": at} if at else {})}

    def look(self, q):
        assert q["part"] in ("status,processingDetails", "snippet,contentDetails")
        v = self.g.videos.get(q["id"])
        if not v:
            return self.say(200, {"items": []})
        if q["part"] == "snippet,contentDetails":
            sizes = ["default", "medium", "high"] + ["shortsAspectRatio"] * (v["thumbnail"] is not None and self.g.short)
            return self.say(200, {"items": [{"id": q["id"], "snippet": {**v["about"]["snippet"], "thumbnails": {k: {"url": "https://i.ytimg.com/x.jpg"} for k in sizes}},
                                             "contentDetails": {"hasCustomThumbnail": v["thumbnail"] is not None}}]})
        v["looks"] += 1
        ready = v["looks"] > self.g.processing
        status = {"uploadStatus": "processed" if ready else "uploaded", **self.seen(v["about"]["status"]), **(self.g.refuse if ready else self.g.refuse_early)}
        self.say(200, {"items": [{"id": q["id"], "status": status, "processingDetails": {"processingStatus": "succeeded" if ready else "processing"}}]})

    def thumbnail(self, q, body):
        v = self.g.videos.get(q["videoId"])
        assert self.headers["Content-Type"] == "image/jpeg" and body.startswith(b"\xff\xd8")
        if not v:
            return self.error(404, "videoNotFound")
        assert v["looks"] > self.g.processing, "a Short's thumbnail before the video was processed"
        if self.g.drop:
            self.g.drop -= 1
        else:
            v["thumbnail"] = body
        self.say(200, {"kind": "youtube#thumbnailSetResponse", "items": [{}]})


def main():
    g = FakeGoogle(int(sys.argv[1]) if len(sys.argv) > 1 else 0)
    print(f"A stand-in for Google at {g.url}\n\nIn a sandbox (BF6_ROOT), put this in google-client.json and start the tool with BF6_GOOGLE={g.url}:\n\n{json.dumps(CLIENT)}\n\nCtrl+C stops it.")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        g.close()


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    main()
