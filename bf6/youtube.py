"""Uploading a built short to your own YouTube channel: *Upload to YouTube* in the review page's Video tab.

It is hidden unless there is a google-client.json next to run.py: the file that says to Google which program this is
(google-review/README.md). It isn't in the repository, which is public, nor in a release yet.

Signing in is Google's way for programs on a PC: your own browser, on Google's page, which then goes to an address on
127.0.0.1 with a code. The code is of use only with a secret that never left this process (PKCE), and only for the
sign-in it was asked for (`state`). What is kept is one token, in google-token.dat next to your other data, encrypted for
your Windows account; it isn't in a backup or a log. Signing out withdraws it at Google and deletes it.

An upload starts only with `Account.upload`, which only the review page's dialog calls (home.start_upload): not the
phone page, not an automation. It goes in pieces: after a lost connection YouTube is asked how much it has, and the rest
follows. That question is also what keeps a video from being uploaded twice, as the upload may have been complete when
the answer got lost. What was uploaded is in the short's youtube.json, by what the file contains (`digest`).

A scheduled video goes up as private, with the time YouTube makes it public (`publish_at`). Once that time is over, YouTube
is asked whether it did (`Account.went_public`): only then does the short count as posted.

The addresses, limits and errors are those of Google's documentation, December 2026:
  https://developers.google.com/identity/protocols/oauth2/native-app
  https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol
  https://developers.google.com/youtube/v3/docs/videos/insert and .../thumbnails/set
Nothing that Google answers is shown or logged as it is, nor an address that was asked: both can hold a secret.
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import html
import http.client
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlencode, urlparse

from . import review as RV
from . import shorts as R
from . import upload as UP
from .serving import Refused
from .util import (ROOT, SHORTS, WORK, Stopped, atomic_write_json, delete_file, finishing, fmt_duration, log, read_made,
                   replace_file, working)

CLIENT_JSON = ROOT / "google-client.json"
TOKEN_FILE = ROOT / "google-token.dat"
SESSIONS = WORK / "youtube-sessions.dat"      # uploads that were cut off: where to go on (their addresses are secret too)
RECORD = "youtube.json"                       # in a short's folder

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
API = "https://youtube.googleapis.com/youtube/v3/"
SEND = "https://youtube.googleapis.com/upload/youtube/v3/"
SCOPES = {"https://www.googleapis.com/auth/youtube.upload": "upload videos",
          "https://www.googleapis.com/auth/youtube.readonly": "see your channel"}
SITE = "https://bf6.rats3g.net/"         # docs/: the homepage and the privacy policy (docs/CNAME says the same)
VISIBILITY = ("private", "unlisted", "public")
GAMING = "20"                    # YouTube's category
A_DAY = 100                      # uploads of everyone who uses the tool, together
PIECE = 8 << 20                  # a multiple of 256 KB
TIMEOUT = 30
SIGN_IN_WITHIN = 15 * 60
TRIES = 60                       # without getting any further: about half an hour
LONGEST_WAIT = 30.0
# Asking whether YouTube has processed the video, for half an hour (each costs one of the day's 10,000 units).
LOOKS = [10, 15, 20, 30, 45, 60, *[90] * 18]
THUMB_MAX = 50 << 20
# Whether a scheduled video is public: how often to look for one whose time is over, and how long to leave YouTube alone after
# asking (twice as long each time, up to the second).
DUE_EVERY = 20
ASK_AGAIN = (120, 3600)
# After sending a thumbnail: when to look whether the video has it (seconds). In vain all these times: it's sent again, once for each list.
THUMB_LOOKS = [(10, 30), (45, 60), (90, 120)]

WITHDRAWN = "YouTube no longer lets bf6-shorts into your account: you withdrew access, or it has expired. Sign in again."
SIGN_IN_FIRST = "Sign in to YouTube first."
NO_CHANNEL = ("This Google account has no YouTube channel yet. Make one on youtube.com (your picture at the top right, "
              "Create a channel), or sign out here and in again with another account.")
UNREACHABLE = "Google can't be reached. Check the internet connection and try again."
LOST = "The connection was lost for too long. Press Upload to YouTube again: it goes on from where it was."
PARTLY = "bf6-shorts needs both boxes on Google's page: to upload videos, and to see which channel is yours. Sign in again and tick both."
NOT_SCHEDULED = "It isn't scheduled: YouTube has no time at which it goes public. Set one in YouTube Studio."
BY_HAND = "Set the thumbnail by hand, in YouTube Studio."
UNSEEN = ("YouTube took the thumbnail, but doesn't show it for the video. Look in YouTube Studio, and set it by hand there if it's "
          "missing.")
MAYBE = ("The connection was lost at the very end of the last upload, so this build may be on YouTube already. "
         "Look in YouTube Studio first.")
# What YouTube says is wrong, by its own names for it.
REFUSED = {
    "uploadLimitExceeded": "Your channel has reached YouTube's own limit for uploads. Try again tomorrow.",
    "youtubeSignupRequired": NO_CHANNEL,
    "authenticatedUserNotChannel": NO_CHANNEL,
    "authenticatedUserAccountClosed": "YouTube says this account is closed.",
    "authenticatedUserAccountSuspended": "YouTube has suspended this account, so it takes no uploads.",
    "channelClosed": "YouTube says this channel is closed.",
    "channelSuspended": "YouTube has suspended this channel, so it takes no uploads.",
    "insufficientPermissions": PARTLY,
    "ACCESS_TOKEN_SCOPE_INSUFFICIENT": PARTLY,
    "accessNotConfigured": "The Google project of google-client.json can't use YouTube yet: enable YouTube Data API v3 there.",
    "SERVICE_DISABLED": "The Google project of google-client.json can't use YouTube yet: enable YouTube Data API v3 there.",
    "invalidTitle": "YouTube refused the title. Change it and try again.",
    "invalidDescription": "YouTube refused the description. It may be too long (letters with accents and emoji count for more), or hold < or >.",
    "invalidTags": "YouTube refused the tags. Change them and try again.",
    "invalidVideoMetadata": "YouTube refused the title, description or tags. Change them and try again.",
    "invalidPublishAt": "YouTube refused the time to publish. Choose another one and try again.",
    "mediaBodyRequired": "YouTube got no video. Try again.",
}
# Of a video it has: videos.list's status.rejectionReason and failureReason.
NOT_TAKEN = {
    "copyright": "it says it infringes a copyright", "claim": "someone claims its content", "trademark": "it says it infringes a trademark",
    "inappropriate": "it says it breaks the Community Guidelines", "termsOfUse": "it says it breaks the Terms of Service",
    "duplicate": "it has that video already", "length": "it is too long for your channel", "legal": "for a legal reason",
    "uploaderAccountClosed": "the account is closed", "uploaderAccountSuspended": "the account is suspended",
    "conversion": "it couldn't convert it", "invalidFile": "it couldn't read the file", "emptyFile": "the file was empty",
    "tooSmall": "the file was too small", "codec": "it doesn't know the video's format", "uploadAborted": "the upload was cut off",
}


class Trouble(Refused):
    """What went wrong, in words for the page. Never holds what Google answered, a token or an address."""


class Unreachable(Trouble):
    """No connection, or Google's servers are busy: worth trying again."""

    def __init__(self, after: float = 0):
        super().__init__(UNREACHABLE)
        self.after = after


class Again(Refused):
    """This build was uploaded already, and that isn't confirmed."""


# ---------------------------------------------------------------- asking Google
class Answer(NamedTuple):
    status: int
    headers: object
    body: bytes

    def json(self) -> dict:
        try:
            d = json.loads(self.body or b"{}")
        except ValueError:
            return {}
        return d if isinstance(d, dict) else {}

    def why(self) -> str:
        """Google's name for what is wrong ("quotaExceeded"), "" when it gives none."""
        e = self.json().get("error")
        if isinstance(e, dict):
            named = [d for k in ("errors", "details") if isinstance(e.get(k), list) for d in e[k] if isinstance(d, dict)]
            e = next((d["reason"] for d in named if d.get("reason")), e.get("status"))
        return e if isinstance(e, str) and re.fullmatch(r"\w{1,60}", e) else ""


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):      # a token goes only where it was sent; 308 means "go on" here
        return None


_opener = urllib.request.build_opener(_Stay)


def _fake() -> str:
    """The tests' stand-in for Google (dev/fake_google.py), always on this PC."""
    at = os.environ.get("BF6_GOOGLE", "")
    return at.rstrip("/") if re.fullmatch(r"http://127\.0\.0\.1:\d+/?", at) else ""


def _at(url: str) -> str:
    fake = _fake()
    return f"{fake}/{url[len('https://'):]}" if fake and url.startswith("https://") else url


def _is_googles(url: str) -> bool:
    if _fake():
        return url.startswith(_fake() + "/")
    u = urlparse(url)
    return u.scheme == "https" and (u.hostname or "").endswith(".googleapis.com")


def _ask(method: str, url: str, data=None, headers: dict | None = None, timeout: float = TIMEOUT) -> Answer:
    req = urllib.request.Request(_at(url), data=data, method=method, headers={"User-Agent": "bf6-shorts", **(headers or {})})
    try:
        try:
            with _opener.open(req, timeout=timeout) as r:
                return Answer(r.status, r.headers, r.read())
        except urllib.error.HTTPError as e:
            with e:
                return Answer(e.code, e.headers, e.read())
    except (OSError, http.client.HTTPException):
        raise Unreachable from None


def _form(url: str, **fields) -> Answer:
    return _ask("POST", url, urlencode(fields).encode(), {"Content-Type": "application/x-www-form-urlencoded"})


def _busy(a: Answer) -> bool:
    return a.status >= 500 or a.status == 408


def _unreachable(a: Answer) -> Unreachable:
    after = str(a.headers.get("Retry-After") or "") if a.headers else ""
    return Unreachable(min(int(after), 600) if after.isdigit() else 0)


def _pacific_midnight(now: datetime) -> datetime:
    """When the day's uploads start again: midnight in California (whose clocks Windows' Python doesn't know)."""
    def sunday(month: int, nth: int) -> datetime:
        first = datetime(now.year, month, 1, 10 if month == 3 else 9, tzinfo=timezone.utc)      # 2:00 there
        return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (nth - 1))
    for day in range(3):
        at = datetime(now.year, now.month, now.day, tzinfo=timezone.utc) + timedelta(days=day)
        at += timedelta(hours=7 if sunday(3, 2) <= at < sunday(11, 1) else 8)
        if at > now:
            return at
    raise AssertionError


def quota_used_up(now: datetime | None = None) -> str:
    at = _pacific_midnight(now or datetime.now(timezone.utc)).astimezone()
    return (f"Today's uploads are used up: YouTube allows {A_DAY} a day for everyone who uses bf6-shorts, together. "
            f"It counts from zero again at {at:%H:%M}. Until then: the upload help and YouTube Studio.")


def _trouble(a: Answer, what: str = "the video") -> Trouble:
    """Of an answer that isn't what was asked for."""
    why = a.why()
    if _busy(a):
        return _unreachable(a)
    if why in ("quotaExceeded", "dailyLimitExceeded") or (why or a.status == 429) and b"per day" in a.body.lower():
        return Trouble(quota_used_up())
    if a.status == 429 or "ateLimitExceeded" in why:
        return Trouble("YouTube got too many requests from bf6-shorts at once. Try again in a few minutes.")
    if why in REFUSED:
        return Trouble(REFUSED[why])
    if a.status == 401:
        return Trouble(WITHDRAWN)
    return Trouble(f"YouTube refused {what} ({', '.join(str(x) for x in (a.status, why) if x)}).")


# ---------------------------------------------------------------- what is secret on this PC
class _Blob(ctypes.Structure):       # DATA_BLOB
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _windows(do: str, data: bytes) -> bytes:
    """CryptProtectData or CryptUnprotectData: only this Windows account, on this PC, can read what the first makes."""
    fn = getattr(ctypes.WinDLL("crypt32"), do)
    fn.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_Blob)]
    fn.restype = ctypes.c_int
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes, free.restype = [ctypes.c_void_p], ctypes.c_void_p
    given, out = ctypes.create_string_buffer(data, len(data)), _Blob()
    if not fn(ctypes.byref(_Blob(len(data), ctypes.addressof(given))), None, None, None, None, 1, ctypes.byref(out)):   # 1: ask nothing
        raise OSError(f"{do} failed")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        free(out.data)


def _keep(path: Path, what: dict):
    """Writes a secret: encrypted on Windows, elsewhere (only for developing) in a file that no one else can read."""
    data = json.dumps(what).encode()
    if sys.platform == "win32":
        data = _windows("CryptProtectData", data)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
        f.write(data)
    replace_file(tmp, path)


def _kept(path: Path) -> dict:
    """{} when there is none, or it isn't this Windows account's."""
    try:
        data = path.read_bytes()
        got = json.loads(_windows("CryptUnprotectData", data) if sys.platform == "win32" else data)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


# ---------------------------------------------------------------- which program this is
def there() -> bool:
    """Is there anything about uploading to show?"""
    return CLIENT_JSON.is_file()


def client() -> dict:
    """{"client_id", "client_secret"} of google-client.json, as Google's console gives it. Its addresses aren't used."""
    try:
        d = json.loads(CLIENT_JSON.read_text(encoding="utf-8-sig"))
        if "web" in d:
            raise Trouble("google-client.json is of a web application. Make a client of the type Desktop app in Google's console.")
        d = d["installed"]
        out = {"client_id": d["client_id"], "client_secret": d.get("client_secret") or ""}
        if not re.fullmatch(r"[\w.-]+\.apps\.googleusercontent\.com", out["client_id"]) or not isinstance(out["client_secret"], str):
            raise ValueError
        return out
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise Trouble("google-client.json can't be used. Download the file of the Desktop app client in Google's console again.") from None


# ---------------------------------------------------------------- what was uploaded
def _record(name: str) -> dict:
    """{"uploads": [...], "unfinished": {...} or None} of a short."""
    d = read_made(R.short_dir(name) / RECORD, {})
    d = d if isinstance(d, dict) else {}
    un = d.get("unfinished")
    return {"uploads": [u for u in d.get("uploads") or [] if isinstance(u, dict) and u.get("id")], "unfinished": un if isinstance(un, dict) else None}


def _save_record(name: str, rec: dict):
    f = R.short_dir(name) / RECORD
    rec = {k: v for k, v in rec.items() if v}
    if rec:
        atomic_write_json(f, rec)
    else:
        delete_file(f)


def _all_records() -> dict[str, dict]:
    return {f.parent.name: _record(f.parent.name) for f in sorted(SHORTS.glob(f"*/{RECORD}"))}


def _change(video: str, **what):
    """Something new about a video, in the record of its short, whatever that is called by now."""
    with RV.changing():
        for name, rec in _all_records().items():
            for u in rec["uploads"]:
                if u["id"] == video:
                    u.update(what)
                    _save_record(name, rec)
                    return


def _time(text) -> datetime | None:
    """A moment as YouTube and the page write it (ISO 8601, with its time zone)."""
    try:
        at = datetime.fromisoformat(text)
        return at.astimezone(timezone.utc) if at.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def _utc(at: datetime) -> str:
    return f"{at.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}"


def link(video: str) -> str:
    return f"https://www.youtube.com/shorts/{video}"


_digests: dict[tuple, str] = {}


def digest(name: str) -> str:
    """Of what the short's built video contains: the same after a rename, another after a build. "" without a video."""
    f = R.video(name)
    try:
        st = f.stat()
        key = (str(f), st.st_size, st.st_mtime_ns)
        if key not in _digests:
            with open(f, "rb") as fh:
                got = hashlib.file_digest(fh, "sha256").hexdigest()
            _digests[key] = got
        return _digests[key]
    except OSError:
        return ""


def uploads_of(what: str) -> list[dict]:
    """The uploads of a build, in whatever short, that YouTube didn't refuse."""
    return [{**u, "short": name} for name, rec in _all_records().items() for u in rec["uploads"]
            if what and u.get("digest") == what and not u.get("refused")]


def last_link(name: str) -> dict | None:
    """{"link", "visibility", "publish_at"} of the short's last upload (for the home page's cards)."""
    ups = _record(name)["uploads"]
    return {k: ups[-1].get(k) or "" for k in ("link", "visibility", "publish_at")} if ups else None


# ---------------------------------------------------------------- what to upload
def checked(data: dict) -> dict:
    """What the dialog sent, or Trouble. Nothing is cut short or changed: it's your text."""
    text = {k: data.get(k) for k in ("title", "description", "tags")}
    if not all(isinstance(v, str) for v in text.values()):
        raise Trouble("send a title, a description and tags")
    tags = [t.strip() for t in text["tags"].split(",") if t.strip()]
    if not text["title"].strip():
        raise Trouble("Give the video a title first.")
    if "\n" in text["title"].strip():
        raise Trouble("The title has more than one line.")
    for what, n, most in (("title", len(text["title"]), UP.TITLE_MAX), ("description", len(text["description"]), UP.DESCRIPTION_MAX),
                          ("tags", UP.tags_length(tags), UP.TAGS_MAX)):
        if n > most:
            raise Trouble(f"The {what} {'are' if what == 'tags' else 'is'} too long for YouTube: {n} characters, {most} at most.")
    for what, v in text.items():
        if re.search(r"[<>]", v):
            raise Trouble(f"YouTube takes no < or > in the {what}.")
    if data.get("visibility") not in VISIBILITY:
        raise Trouble("Choose who can see the video.")
    at = None
    if data.get("publish_at"):
        at = _time(data["publish_at"])
        if not at or data["visibility"] != "private":        # YouTube schedules private videos only
            raise Trouble("Choose the day and time at which the video goes public.")
        if at <= datetime.now(timezone.utc):
            raise Trouble("The time to publish is over already. Choose a later one.")
    if not isinstance(data.get("kids"), bool):
        raise Trouble("Say whether the video is made for kids.")
    return {"title": text["title"].strip(), "description": text["description"], "tags": tags, "visibility": data["visibility"], "kids": data["kids"],
            "publish_at": _utc(at) if at else ""}


def picture(data) -> bytes | None:
    """The thumbnail that the page drew (base64), if it's a JPEG that YouTube takes."""
    try:
        got = base64.b64decode(data, validate=True) if isinstance(data, str) and data else b""
    except ValueError:
        got = b""
    return got if got.startswith(b"\xff\xd8") and len(got) <= THUMB_MAX else None


def _upright(jpeg: bytes) -> bool:
    """Is the picture higher than wide, as only a Short's is? Yes when it doesn't say."""
    at = 2
    while at + 9 <= len(jpeg) and jpeg[at] == 0xFF:
        if 0xC0 <= jpeg[at + 1] <= 0xCF and jpeg[at + 1] not in (0xC4, 0xC8, 0xCC):
            high, wide = (int.from_bytes(jpeg[at + k:at + k + 2]) for k in (5, 7))
            return high > wide
        at += 2 + int.from_bytes(jpeg[at + 2:at + 4])
    return True


class _Piece:
    """A part of the file as http.client reads it to send, a little at a time: that's when to stop, and how far it is."""

    def __init__(self, f, start: int, end: int, size: int, on):
        self.f, self.at, self.end, self.size, self.on = f, start, end, size, on

    def read(self, n: int = 1 << 16) -> bytes:
        _stop_here()
        self.f.seek(self.at)
        got = self.f.read(min(n, self.end - self.at))
        self.at += len(got)
        if self.at == self.size and got:
            finishing()          # with its last bytes the video is there: nothing to cancel any more
        self.on(self.at)
        return got


def _stop_here():
    stop = getattr(working, "stop", None)
    if stop and stop.asked:
        raise Stopped


def _can_stop_again():
    stop = getattr(working, "stop", None)
    if stop:
        with stop.lock:
            stop.too_late = False


def _wait(seconds: float):
    end = time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        _stop_here()
        time.sleep(min(left, 0.2))
    _stop_here()


# ---------------------------------------------------------------- the account
class Account:
    """The one YouTube account that is signed in, if any."""

    def __init__(self):
        self.lock = threading.RLock()        # held while asking Google for a token
        self.access, self.until = "", 0.0    # the short-lived token, never written down
        self.asked: dict | None = None       # the sign-in that Google's page is open for
        self.problem = ""                    # why you are signed out
        self.said = (False, "")              # how the last sign-in went, for the page Google sends you to
        self.following: set[str] = set()     # videos that YouTube still processes
        self.asked_of: dict[str, tuple[float, float]] = {}       # scheduled videos: when to ask again, and how long after that
        self._read: tuple = (None, "")

    # -- signing in and out
    def _token(self) -> str:
        """The token that is kept, "" when signed out."""
        try:
            st = TOKEN_FILE.stat()
        except OSError:
            return ""
        key = (st.st_size, st.st_mtime_ns)
        if self._read[0] != key:
            got = _kept(TOKEN_FILE).get("token")
            self._read = (key, got if isinstance(got, str) else "")
        return self._read[1]

    @property
    def signed_in(self) -> bool:
        return bool(self._token())

    @property
    def signing_in(self) -> bool:
        return bool(self.asked) and time.time() < self.asked["until"]

    def sign_in(self, home: str) -> str:
        """Starts one: the address of Google's page. `home` is this tool's own (http://127.0.0.1:<port>/), where that
        page goes to when you are done there."""
        verifier = secrets.token_urlsafe(64)
        c = client()
        asked = {"state": secrets.token_urlsafe(32), "verifier": verifier, "home": home, "until": time.time() + SIGN_IN_WITHIN, **c}
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        self.asked, self.problem = asked, ""
        return _at(AUTH) + "?" + urlencode({
            "client_id": c["client_id"], "redirect_uri": home, "response_type": "code", "scope": " ".join(SCOPES), "state": asked["state"],
            "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account"})

    def not_now(self):
        self.asked = None

    def answered(self, q: dict):
        """Google's page sent the browser back, with a code or an error. How it went is in `said`."""
        try:
            self._answered(q)
            self.said = (True, "You're signed in to YouTube. Close this tab and go back to bf6-shorts.")
        except Trouble as e:
            self.said = (False, str(e))

    def _answered(self, q: dict):
        asked = self.asked
        if not asked or not self.signing_in or not hmac.compare_digest(asked["state"].encode(), str(q.get("state", "")).encode()):
            raise Trouble("bf6-shorts isn't waiting for this sign-in. Start it again on the Video tab.")
        self.asked = None        # a code works once
        if not q.get("code"):
            self.problem = "You didn't allow it on Google's page, so nothing was changed." if q.get("error") == "access_denied" \
                else "Google didn't sign you in. Try again."
            raise Trouble(self.problem)
        try:
            with self.lock:
                a = _form(TOKEN, grant_type="authorization_code", code=q["code"], code_verifier=asked["verifier"], redirect_uri=asked["home"],
                          **{k: asked[k] for k in ("client_id", "client_secret") if asked[k]})
                got = a.json()
                if a.status != 200 or not isinstance(got.get("refresh_token"), str) or not isinstance(got.get("access_token"), str):
                    raise self._no_token(a)
                if not set(SCOPES) <= set(str(got.get("scope", "")).split()):       # you can untick them on Google's page
                    self._revoke(got["refresh_token"])
                    raise Trouble(PARTLY)
                _keep(TOKEN_FILE, {"token": got["refresh_token"]})
                self._fresh(got)
                self.problem = ""
        except Trouble as e:
            self.problem = str(e)
            raise
        log("Signed in to YouTube")

    def _no_token(self, a: Answer) -> Trouble:
        if _busy(a) or a.status == 429:
            return _unreachable(a)
        if a.why() in ("invalid_client", "unauthorized_client", "deleted_client", "disabled_client"):
            return Trouble("Google doesn't know the client of google-client.json (any more). Download it again in Google's console.")
        return Trouble("Google didn't sign you in. Try again.")

    def _fresh(self, got: dict):
        lasts = got.get("expires_in")
        self.access, self.until = got["access_token"], time.time() + (lasts if isinstance(lasts, (int, float)) else 3600) - 60

    def _forget(self):
        self.access, self.until = "", 0.0
        delete_file(TOKEN_FILE)
        delete_file(SESSIONS)

    @staticmethod
    def _revoke(token: str) -> bool:
        """Withdraws the access at Google. False when it couldn't be asked."""
        try:
            a = _form(REVOKE, token=token)
        except Unreachable:
            return False
        return a.status == 200 or a.why() == "invalid_token"       # (that: it was withdrawn already)

    def sign_out(self) -> str:
        """Withdraws the token at Google and deletes it here, which happens whatever Google says. What to tell."""
        with self.lock:
            token = self._token()
            self.asked, self.problem = None, ""
            self._forget()
            done = not token or self._revoke(token)
        log("Signed out of YouTube")
        return "Signed out" if done else ("Signed out on this PC, but Google couldn't be reached. To withdraw the access there too, remove "
                                          "bf6-shorts on myaccount.google.com/connections.")

    # -- asking for the account
    def token(self) -> str:
        with self.lock:
            if self.access and time.time() < self.until:
                return self.access
            kept = self._token()
            if not kept:
                raise Trouble(self.problem or SIGN_IN_FIRST)
            c = client()
            a = _form(TOKEN, grant_type="refresh_token", refresh_token=kept, **{k: v for k, v in c.items() if v})
            got = a.json()
            if a.status == 200 and isinstance(got.get("access_token"), str):
                self._fresh(got)
                return self.access
            if a.why() == "invalid_grant":
                self._forget()
                self.problem = WITHDRAWN
                raise Trouble(WITHDRAWN)
            raise self._no_token(a)

    def _call(self, method: str, url: str, data=None, headers: dict | None = None, timeout: float = TIMEOUT) -> Answer:
        """Asks as the account; `data` may be a function that makes it (it's read once for each try)."""
        for last in (False, True):
            token = self.token()
            a = _ask(method, url, data() if callable(data) else data, {**(headers or {}), "Authorization": f"Bearer {token}"}, timeout)
            if a.status != 401 or a.why() in REFUSED or last:
                return a
            with self.lock:
                if self.access == token:       # it's no good (any more): a new one, or signed out
                    self.access = ""
        raise AssertionError

    def channel(self) -> dict:
        """{"id", "title"} of the channel that uploads go to. Never written down."""
        a = self._call("GET", API + "channels?" + urlencode({"part": "snippet", "mine": "true"}))
        if a.status != 200:
            raise _trouble(a, "to say which channel is yours")
        items = a.json().get("items") or []
        if not items:
            raise Trouble(NO_CHANNEL)
        return {"id": str(items[0].get("id") or ""), "title": str((items[0].get("snippet") or {}).get("title") or "Your channel")}

    # -- what the page shows
    def view(self, name: str) -> dict | None:
        """Of the account and a short, for its review page, which asks often; None: show nothing of all this."""
        if not there():
            return None
        problem = self.problem
        try:
            client()
        except Trouble as e:
            problem = str(e)
        rec = _record(name)
        now = digest(name) if rec["uploads"] else ""
        un = rec["unfinished"]
        return {"signed_in": self.signed_in, "signing_in": self.signing_in, "problem": problem, "site": SITE,
                "cut_off": un and {"when": un.get("when") or "", "whole": bool(un.get("whole"))},
                "uploads": [self._shown(u, now) for u in reversed(rec["uploads"])]}

    def _shown(self, u: dict, now: str) -> dict:
        thumb = u.get("thumbnail") or ""
        if thumb == "waiting" and u["id"] not in self.following:
            thumb = f"bf6-shorts was closed before YouTube was ready for the thumbnail. {BY_HAND}"
        return {**{k: u.get(k) or "" for k in ("id", "link", "visibility", "when", "title", "refused", "publish_at", "trouble")}, "thumbnail": thumb,
                "studio": f"https://studio.youtube.com/video/{u['id']}/edit", "this_build": bool(now) and u.get("digest") == now}

    def look(self, name: str) -> dict:
        """What the dialog says before an upload: the channel, and whether this build was uploaded already."""
        got = self.channel()
        built = R.built(name)
        if not built:
            raise Trouble("Build the short first.")
        self._was_it_finished(name)
        what = digest(name)
        before = uploads_of(what)
        return {"channel": got, "before": [{k: u.get(k) or "" for k in ("short", "link", "visibility", "when", "publish_at")} for u in before],
                "maybe": MAYBE if not before and self._maybe(name, what) else "",
                "stale": bool(built.get("stale"))}

    @staticmethod
    def _maybe(name: str, what: str) -> bool:
        un = _record(name)["unfinished"]
        return bool(un and un.get("whole") and un.get("digest") == what)

    # -- uploading
    def _was_it_finished(self, name: str):
        """After an upload that was cut off at the very end: did YouTube get all of it? Then it's in the record from here on."""
        un = _record(name)["unfinished"]
        kept = _kept(SESSIONS).get(str(un.get("digest"))) if un and un.get("whole") else None
        if not kept:
            return
        try:
            a = self._where(kept["at"], kept["size"])
        except Unreachable:
            return
        if a.status in (200, 201):
            self._uploaded(name, un, a.json())
        elif a.status == 308:
            _unfinished(name, {**un, "whole": False})

    def _where(self, at: str, size: int) -> Answer:
        """How much of an upload YouTube has: 308 and a Range, or the answer to the whole of it once more."""
        return self._call("PUT", at, b"", {"Content-Range": f"bytes */{size}"})

    def _begin(self, what: dict, size: int) -> str:
        """The address to send the video to."""
        about = {"snippet": {"title": what["title"], "description": what["description"], "tags": what["tags"], "categoryId": GAMING},
                 # Always said: left out, YouTube makes a video public.
                 "status": {"privacyStatus": what["visibility"], "selfDeclaredMadeForKids": what["kids"]}}
        if what["publish_at"]:
            about["status"]["publishAt"] = what["publish_at"]
        a = self._call("POST", SEND + "videos?uploadType=resumable&part=snippet,status", json.dumps(about).encode(),
                       {"Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)})
        at = a.headers.get("Location") or "" if a.headers else ""
        if a.status != 200:
            raise _trouble(a)
        if not _is_googles(at):
            raise Trouble("YouTube gave no place to send the video to. Try again.")
        return at

    def confirm(self, name: str, data: dict) -> dict:
        """Everything that is checked before an upload starts; what to upload."""
        what = checked(data)
        if not R.built(name):
            raise Trouble("Build the short first.")
        got = self.channel()
        if got["id"] != data.get("channel"):
            raise Trouble(f"You are signed in as {got['title']} now, not the channel you saw. Open the dialog again.")
        self._was_it_finished(name)
        d = digest(name)
        if data.get("again") is not True and (uploads_of(d) or self._maybe(name, d)):
            raise Again("This build was uploaded already")
        return {**what, "channel": got["id"], "digest": d}

    def upload(self, name: str, what: dict, tell=lambda phase: None, progress=lambda done, total, left: None) -> dict:
        """Uploads the short's video (`what` of confirm). For a job: `tell` and `progress` say how far it is, and it can be
        stopped until the last bytes are out. Returns what the record says of the video."""
        # Open all along: Windows then lets nothing replace or move it, and elsewhere what is read stays the same.
        with open(R.video(name), "rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != what["digest"]:
                raise Trouble("The video was built again meanwhile. Look at it, and upload that one.")
            up = _Upload(self, name, f, what, tell, progress)
            _unfinished(name, up.un)
            try:
                video = up.run()
            except Unreachable:
                raise Trouble(LOST) from None        # where it was is kept: it goes on from there
            except (Trouble, Stopped):
                if not up.un["whole"]:
                    _unfinished(name, None)
                    _forget_session(what["digest"])
                raise
        return self._uploaded(name, up.un, video)

    def _uploaded(self, name: str, un: dict, video: dict) -> dict:
        """YouTube has it: keeps its link, and marks the short as posted when others can see the video."""
        vid = video.get("id")
        if not isinstance(vid, str) or not re.fullmatch(r"[\w-]{5,30}", vid):
            raise Trouble("YouTube took the video but didn't say where it is. Look in YouTube Studio.")
        st = video.get("status") or {}
        seen = st.get("privacyStatus")       # YouTube may make it private, whatever was asked
        seen = seen if seen in VISIBILITY else un["visibility"]
        entry = {"id": vid, "link": link(vid), "visibility": seen, "when": _now(), "title": un["title"], "digest": un["digest"], "thumbnail": BY_HAND}
        at = _time(st.get("publishAt")) or _time(un.get("publish_at"))
        if at and seen == "private":
            entry["publish_at"] = _utc(at)
        with RV.changing():
            rec = _record(name)
            if not any(u["id"] == vid for u in rec["uploads"]):
                rec["uploads"].append(entry)
            _save_record(name, {**rec, "unfinished": None})
            _forget_session(un["digest"])
            if seen != "private":
                RV.set_posted(name, "", entry["link"])
        log(f"Uploaded {name} to YouTube ({seen}{f', public from {at.astimezone():%Y-%m-%d %H:%M}' if 'publish_at' in entry else ''}): {entry['link']}")
        return entry

    # -- afterwards: the thumbnail, and whether YouTube takes the video after all
    def follow(self, video: str, jpeg: bytes | None):
        """Sets the thumbnail once YouTube has processed the video: before that, it may not be applied to a Short."""
        self.following.add(video)
        _change(video, thumbnail="waiting" if jpeg else BY_HAND)
        threading.Thread(target=self._follow, args=(video, jpeg), name="youtube-follow", daemon=True).start()

    def _follow(self, video: str, jpeg: bytes | None):
        said = {"thumbnail": BY_HAND}
        try:
            said = self._processed(video, jpeg)
        except Trouble as e:
            said = {"thumbnail": f"{e} {BY_HAND}"} if jpeg else {}
        except Exception as e:
            log(f"The thumbnail of a video on YouTube couldn't be set ({type(e).__name__})")
        finally:
            try:
                _change(video, **said)
            finally:
                self.following.discard(video)

    def _status(self, video: str) -> dict:
        """What videos.list says of a video, {} when there is none (any more)."""
        a = self._call("GET", API + "videos?" + urlencode({"part": "status,processingDetails", "id": video}))
        if a.status != 200:
            raise _trouble(a, "to say how the video is doing")
        return next(iter(a.json().get("items") or []), {})

    def _processed(self, video: str, jpeg: bytes | None) -> dict:
        for seconds in LOOKS:
            time.sleep(_seconds(seconds))
            try:
                got = self._status(video)
            except Unreachable:
                continue
            if not got:
                raise Trouble("The video isn't on YouTube any more.")
            st, how = got.get("status") or {}, (got.get("processingDetails") or {}).get("processingStatus")
            if st.get("uploadStatus") in ("rejected", "failed") or how == "failed":
                why = NOT_TAKEN.get(st.get("rejectionReason") or st.get("failureReason"), "YouTube Studio says why")
                self._not_taken(video)
                return {"refused": f"YouTube refused the video: {why}.", "thumbnail": "", "publish_at": ""}
            # Not uploadStatus "processed": what a Short's thumbnail has to wait for is this one, as thumbnails.set says.
            if how in ("succeeded", "terminated"):
                self._scheduled(video, st)
                return {"thumbnail": self._set_thumbnail(video, jpeg) if jpeg else BY_HAND}
        raise Trouble("YouTube took long to process the video.")

    # -- a scheduled video
    @staticmethod
    def _scheduled(video: str, st: dict):
        """What YouTube says of a video that has a time to go public: still to come (maybe another time by now), public, which
        makes its short posted, or not scheduled (any more)."""
        with RV.changing():
            for name, rec in _all_records().items():
                for u in rec["uploads"]:
                    if u["id"] != video or not u.get("publish_at"):
                        continue
                    seen, at = st.get("privacyStatus"), _time(st.get("publishAt"))
                    if seen in VISIBILITY and seen != "private":
                        day = (_time(u["publish_at"]) or datetime.now(timezone.utc)).astimezone().date()
                        u.update(visibility=seen, publish_at="")
                        if not R.posted(name):
                            RV.set_posted(name, min(day, datetime.now().date()).isoformat(), u["link"])
                        log(f"{name} is {seen} on YouTube: {u['link']}")
                    elif at:
                        u["publish_at"] = _utc(at)
                    else:
                        u.update(publish_at="", trouble=NOT_SCHEDULED)
                    _save_record(name, rec)
                    return

    def went_public(self):
        """Asks YouTube about the scheduled videos whose time is over."""
        if not there() or not self.signed_in:
            return
        now = time.monotonic()
        due = [u["id"] for rec in _all_records().values() for u in rec["uploads"] if not u.get("refused") and u["id"] not in self.following
               and (at := _time(u.get("publish_at"))) and at <= datetime.now(timezone.utc)]
        for video in due:
            at, wait = self.asked_of.get(video, (0.0, ASK_AGAIN[0]))
            if now < at:
                continue
            self.asked_of[video] = (now + _seconds(wait), min(wait * 2, ASK_AGAIN[1]))
            got = self._status(video)
            if got:
                self._scheduled(video, got.get("status") or {})
            else:
                _change(video, publish_at="", trouble="The video isn't on YouTube any more.")

    def keep(self, over):
        """Looks for scheduled videos that went public until over()."""
        trouble = ""
        while not over():
            try:
                self.went_public()
                trouble = ""
            except (Exception, SystemExit) as e:
                said = str(e) if isinstance(e, Trouble) else type(e).__name__         # (another error's text could hold an answer)
                if said != trouble:
                    trouble = said
                    log(f"Could not see whether a scheduled video is public: {said}")
            time.sleep(DUE_EVERY)

    @staticmethod
    def _not_taken(video: str):
        """It isn't to be seen after all: not posted."""
        with RV.changing():
            for name, rec in _all_records().items():
                if any(u["id"] == video for u in rec["uploads"]) and (R.posted(name) or {}).get("link") == link(video):
                    RV.not_posted(name)

    def _set_thumbnail(self, video: str, jpeg: bytes) -> str:
        """Sends it until YouTube says that the video has it: "set", or what to do. The answer to sending it says nothing. The first
        real upload (2026-12-26) got a 200, and the Short had no thumbnail. Why isn't known: maybe it came too early, which YouTube's documentation warns of."""
        for looks in THUMB_LOOKS:
            self._send_thumbnail(video, jpeg)
            for seconds in looks:
                time.sleep(_seconds(seconds))
                try:
                    if self._has_thumbnail(video, _upright(jpeg)):
                        return "set"
                except Trouble:          # it can't say: no reason to send it again, but maybe the next look
                    continue
        return UNSEEN

    def _has_thumbnail(self, video: str, a_short: bool) -> bool:
        """Does YouTube show a thumbnail of your own for it (also one you set by hand meanwhile, which then stays)? A Short has a
        picture of this name only then; whether `hasCustomThumbnail` is also true for one that was dropped isn't documented."""
        a = self._call("GET", API + "videos?" + urlencode({"part": "snippet,contentDetails", "id": video}))
        if a.status != 200:
            raise _trouble(a, "to say how the video is doing")
        got = next(iter(a.json().get("items") or []), {})
        pictures = (got.get("snippet") or {}).get("thumbnails") or {}
        own = (got.get("contentDetails") or {}).get("hasCustomThumbnail") is True
        has = "shortsAspectRatio" in pictures or own and not a_short
        if not has:
            log(f"YouTube doesn't show the thumbnail yet (own thumbnail: {'yes' if own else 'no'}, "
                f"sizes: {', '.join(k for k in pictures if re.fullmatch(r'[A-Za-z]{1,30}', k)) or 'none'})")
        return has

    def _send_thumbnail(self, video: str, jpeg: bytes):
        for more in (2, 1, 0):
            try:
                a = self._call("POST", SEND + "thumbnails/set?" + urlencode({"videoId": video}), jpeg, {"Content-Type": "image/jpeg"})
                if a.status == 403 and a.why() == "forbidden":
                    raise Trouble("YouTube lets this channel have no thumbnails of its own yet: verify it on youtube.com/verify.")
                if a.status != 200:
                    raise _trouble(a, "the thumbnail")
                return
            except Unreachable:
                if not more:
                    raise
                time.sleep(_seconds(10))
        raise AssertionError


class _Upload:
    """One upload, from its start or from where it was cut off."""

    def __init__(self, account: Account, name: str, f, what: dict, tell, progress):
        self.account, self.name, self.f, self.what, self.tell, self.on_progress = account, name, f, what, tell, progress
        self.size = f.seek(0, os.SEEK_END)
        # It goes on with one that was cut off only when that was of this video, with this text, to this channel.
        self.same = hashlib.sha256(json.dumps([what, self.size], sort_keys=True).encode()).hexdigest()
        kept = _kept(SESSIONS).get(what["digest"]) or {}
        self.at = kept.get("at", "") if kept.get("same") == self.same else ""
        # whole: all of the video may be there, though YouTube didn't say so
        was = _record(name)["unfinished"] or {}
        self.un = {"digest": what["digest"], "title": what["title"], "visibility": what["visibility"], "when": _now(),
                   "publish_at": what["publish_at"],
                   "whole": bool(self.at and was.get("whole") and was.get("digest") == what["digest"])}
        self.sent, self.began = 0, None

    def whole(self, yes: bool):
        if self.un["whole"] != yes:
            self.un["whole"] = yes
            _unfinished(self.name, self.un)

    def how_far(self, at: int):
        now = time.monotonic()
        if self.began is None or at < self.began[1]:
            self.began = (now, at)
        took, done = now - self.began[0], at - self.began[1]
        left = f"about {fmt_duration(took / done * (self.size - at))} left" if took > 2 and done and at < self.size else ""
        self.on_progress(at, self.size, left)

    def run(self) -> dict:
        """What YouTube says of the video. Unreachable: the connection was gone for too long."""
        tries, begun, ask = 0, 0, bool(self.at)
        while True:
            _stop_here()
            before = self.sent
            try:
                if not self.at:
                    self.tell("Uploading")
                    self.at, self.sent, ask, begun = self.account._begin(self.what, self.size), 0, False, begun + 1
                    _keep_session(self.what["digest"], {"at": self.at, "same": self.same, "size": self.size})
                a = self.account._where(self.at, self.size) if ask else self.piece()
                if _busy(a) or a.status == 429 and not a.why():
                    raise _unreachable(a)
            except Unreachable as e:
                tries, ask, self.began = tries + 1, True, None
                if tries > TRIES:
                    raise
                _can_stop_again()
                self.tell("No connection to YouTube: trying again")
                _wait(_seconds(max(e.after, min(2 ** tries / 2, LONGEST_WAIT))))
                continue
            if a.status in (200, 201):
                return a.json()
            if a.status == 308:         # it has this much
                _can_stop_again()
                self.sent, ask = min(_has(a), self.size), False
                self.whole(self.sent == self.size)
                self.tell("Uploading")
                self.how_far(self.sent)
                tries = 0 if self.sent > before else tries + 1
                if tries > TRIES:
                    raise Unreachable
                if self.sent == self.size:       # all of it, but it isn't a video yet
                    ask = True
                    _wait(_seconds(2))
                elif tries > 2:
                    _wait(_seconds(5))
            elif a.status in (404, 410) and begun < 3:         # too long ago: it doesn't know this upload any more
                if self.un["whole"]:
                    _forget_session(self.what["digest"])
                    raise Trouble(MAYBE)
                self.at = ""
            else:
                raise _trouble(a)

    def piece(self) -> Answer:
        start, end = self.sent, min(self.sent + PIECE, self.size)
        self.whole(end == self.size)
        try:
            return self.account._call("PUT", self.at, lambda: _Piece(self.f, start, end, self.size, self.how_far), {
                "Content-Type": "video/mp4", "Content-Length": str(end - start), "Content-Range": f"bytes {start}-{end - 1}/{self.size}"}, 120)
        except Stopped:
            self.un["whole"] = False       # stopped before its last bytes were out
            raise


def _has(a: Answer) -> int:
    m = re.fullmatch(r"bytes=0-(\d+)", str(a.headers.get("Range") or ""))
    return int(m.group(1)) + 1 if m else 0


def _seconds(n: float) -> float:
    return n / 50 if _fake() else n


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _unfinished(name: str, un: dict | None):
    with RV.changing():
        _save_record(name, {**_record(name), "unfinished": dict(un) if un else None})


def _keep_session(what: str, session: dict):
    _keep(SESSIONS, {**_kept(SESSIONS), what: session})


def _forget_session(what: str):
    left = _kept(SESSIONS)
    if left.pop(what, None) is not None:
        _keep(SESSIONS, left) if left else delete_file(SESSIONS)


def page(ok: bool, text: str) -> bytes:
    """What the browser shows once Google's page is done with."""
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>bf6-shorts: YouTube</title><link rel="icon" href="/favicon.svg">
<style>body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; background: #111317; color: #e6e8eb; font: 16px/1.5 system-ui, "Segoe UI", sans-serif }}
main {{ max-width: 460px; padding: 24px; text-align: center }} h1 {{ font-size: 20px }}</style>
<main><h1>{"Signed in" if ok else "Not signed in"}</h1><p id="said">{html.escape(text)}</p></main></html>""".encode()
