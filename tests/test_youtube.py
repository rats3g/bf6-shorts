"""Uploading to YouTube (bf6/youtube.py) against a stand-in for Google on this PC (dev/fake_google.py): signing in, uploads
that are cut off, stopped or refused, that no video goes up twice by accident, and where the secrets don't get to.
Google itself is never asked: without BF6_GOOGLE these tests would fail to sign in, as their client file is made up."""
from __future__ import annotations

import base64
import http.client
import json
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest

from bf6 import auto as AU
from bf6 import backup as BK
from bf6 import home as H
from bf6 import phone as PH
from bf6 import shorts as R
from bf6 import update as U
from bf6 import util
from bf6 import youtube as YT
from bf6.util import ROOT, WORK
from conftest import REPO, delete, wait_until
from dev.fake_google import CLIENT, SCOPES, FakeGoogle
from test_home import call, data, jobs, raw_get, server, slow_builds  # noqa: F401  (fixtures)

KB = 1 << 10
VIDEO = bytes(range(256)) * 4 * 1000 + b"the end"         # 1000 KB and a bit
JPEG = b"\xff\xd8\xff\xe0 a picture"
UPLOAD, READ = SCOPES
TEXT = {"title": "PENTA kill with the M4A1 | Battlefield 6", "description": "Penta kill.\n\n#BF6 é", "tags": "BF6, Battlefield 6"}


@pytest.fixture
def google(monkeypatch):
    g = FakeGoogle()
    monkeypatch.setenv("BF6_GOOGLE", g.url)
    monkeypatch.setattr(YT, "PIECE", 256 * KB)
    yield g
    g.close()


def forget():
    for f in (YT.CLIENT_JSON, YT.TOKEN_FILE):
        delete(f)


@pytest.fixture
def tube(server, google, monkeypatch):  # noqa: F811
    """The home page's server with a Google client file, and short "a" with a built video."""
    forget()
    acc = YT.Account()
    monkeypatch.setattr(H, "YOUTUBE", acc)
    YT.CLIENT_JSON.write_text(json.dumps(CLIENT), encoding="utf-8")
    call(server + "api/new", {"name": "a", "recipe": "all"})
    R.video("a").write_bytes(VIDEO)
    yield Tool(server, google, acc)
    google.down = False
    google.slow = 0
    wait_until(lambda: not acc.following, what="the thumbnails")
    forget()


class Tool:
    """What the review page of short "a" asks for."""

    def __init__(self, url, google, account):
        self.url, self.google, self.account = url, google, account

    def do(self, what, body=None, short="a"):
        return call(f"{self.url}short/{short}/api/youtube-{what}", body or {})

    def account_do(self, what):
        return call(self.url + "api/youtube", {"do": what})

    def sign_in(self, scopes=tuple(SCOPES)) -> str:
        """Signs in as the browser does; what the last page says."""
        code, got = self.account_do("sign-in")
        assert code == 200, got
        return self.come_back(self.google.allow(got["url"], scopes))

    def come_back(self, to: str) -> str:
        r = raw_get(self.url, to.split(self.url.rstrip("/"))[1])
        assert (r.status, r.headers["Location"]) == (302, "/youtube")
        return raw_get(self.url, "/youtube").read().decode()

    def view(self, short="a") -> dict:
        return call(f"{self.url}short/{short}/api/build")[1]["youtube"]

    def ask(self, short="a", **more):
        return self.do("upload", {**TEXT, "channel": self.google.channel["id"], "visibility": "private", "kids": False,
                                  "thumbnail": base64.b64encode(JPEG).decode(), **more}, short)

    def upload(self, short="a", **more) -> dict:
        """Uploads, and waits: how it ended."""
        code, got = self.ask(short, **more)
        assert code == 200, got
        return self.ended(short)

    def ended(self, short="a") -> dict:
        wait_until(lambda: not H.JOBS.uploading(short), what="the upload")
        return self.view(short)["job"]

    def settled(self, short="a") -> dict:
        """The short's last upload once YouTube has processed it."""
        wait_until(lambda: not self.account.following, what="YouTube to process the video")
        return self.view(short)["uploads"][0]

    @property
    def video(self) -> dict:
        assert len(self.google.videos) == 1, "one video, exactly"
        return next(iter(self.google.videos.values()))


@pytest.fixture
def signed_in(tube) -> Tool:
    tube.sign_in()
    return tube


def test_the_tests_have_a_sign_in_of_their_own():
    """They delete these files: never the ones next to run.py, which can be the only copy."""
    for f in (YT.CLIENT_JSON, YT.TOKEN_FILE, YT.SESSIONS):
        assert REPO not in f.resolve().parents, f


# ---------------------------------------------------------------- hidden
def test_nothing_of_it_is_there_without_a_client_file(tube):
    delete(YT.CLIENT_JSON)
    assert tube.view() is None
    for what in ("look", "upload", "cancel"):
        assert tube.do(what)[0] == 404
    assert tube.account_do("sign-in")[0] == 404
    assert raw_get(tube.url, "/youtube").status == 404
    assert b"<title>" in raw_get(tube.url, "/?state=x&code=y").read()        # the home page, as ever
    assert tube.google.asked == []


@pytest.mark.parametrize("content, says", [
    ({"web": {"client_id": "1-x.apps.googleusercontent.com"}}, "type Desktop app"), ({"installed": {}}, "can't be used"),
    ({"installed": {"client_id": "evil.example"}}, "can't be used"), ([], "can't be used"), ("{", "can't be used")])
def test_a_client_file_that_is_no_good_says_so(tube, content, says):
    YT.CLIENT_JSON.write_text(content if isinstance(content, str) else json.dumps(content))
    assert says in tube.view()["problem"]
    code, got = tube.account_do("sign-in")
    assert code == 409 and says in got["error"]


# ---------------------------------------------------------------- signing in and out
def test_sign_in(tube):
    assert tube.view()["signed_in"] is False
    code, got = tube.account_do("sign-in")
    q = {k: v[0] for k, v in parse_qs(urlparse(got["url"]).query).items()}
    assert q["redirect_uri"] == tube.url and re.fullmatch(r"http://127\.0\.0\.1:\d+/", tube.url)
    assert set(q["scope"].split()) == {UPLOAD, READ}                              # and no more
    assert tube.view()["signing_in"] is True
    said = tube.come_back(tube.google.allow(got["url"]))                          # (the stand-in checks PKCE and the rest)
    assert "Signed in" in said and "go back to bf6-shorts" in said
    v = tube.view()
    assert (v["signed_in"], v["signing_in"], v["problem"]) == (True, False, "")
    assert tube.do("look")[1]["channel"] == {"id": tube.google.channel["id"], "title": "Fake Channel"}


def test_googles_own_addresses_are_the_ones_used(monkeypatch):
    monkeypatch.delenv("BF6_GOOGLE", raising=False)
    asked = []
    monkeypatch.setattr(YT, "client", lambda: {"client_id": "me", "client_secret": ""})
    url = YT.Account().sign_in("http://127.0.0.1:8765/")
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?client_id=me&redirect_uri=http%3A%2F%2F127.0.0.1%3A8765%2F&")
    monkeypatch.setattr(YT, "_opener", type("O", (), {"open": lambda self, req, timeout: asked.append(req.full_url) or (_ for _ in ()).throw(OSError())})())
    for u in (YT.TOKEN, YT.REVOKE, YT.API + "x", YT.SEND + "x"):
        with pytest.raises(YT.Unreachable):
            YT._ask("GET", u)
    assert all(a.startswith(("https://oauth2.googleapis.com/", "https://youtube.googleapis.com/")) for a in asked) and len(asked) == 4
    monkeypatch.setenv("BF6_GOOGLE", "http://evil.example:80")                    # only ever a stand-in on this PC
    assert YT._at(YT.TOKEN) == YT.TOKEN
    assert not YT._is_googles("https://evil.example/upload") and not YT._is_googles("http://www.googleapis.com/x")
    assert YT._is_googles("https://www.googleapis.com/upload/youtube/v3/videos?upload_id=x")


def test_an_answer_that_wasnt_asked_for_signs_nobody_in(tube):
    q = lambda url: dict(parse_qs(urlparse(url).query))  # noqa: E731
    assert "isn't waiting" in tube.come_back(tube.url + "?state=x&code=y").replace("&#x27;", "'")
    url = tube.account_do("sign-in")[1]["url"]
    good = tube.google.allow(url)
    tube.come_back(good.replace(q(good)["state"][0], "x" * 43))                   # another's state: ours still waits
    assert tube.view()["signing_in"] and not tube.view()["signed_in"]
    tube.come_back(good)
    assert tube.view()["signed_in"]
    tube.account_do("sign-out")
    tube.come_back(good)                                                          # used up
    assert not tube.view()["signed_in"]


def test_a_code_is_no_good_without_the_secret_of_this_sign_in(tube):
    url = tube.account_do("sign-in")[1]["url"]
    tube.account.asked["verifier"] = "another-one"
    tube.come_back(tube.google.allow(url))
    v = tube.view()
    assert not v["signed_in"] and "didn't sign you in" in v["problem"]


def test_a_sign_in_waits_a_quarter_of_an_hour(tube, monkeypatch):
    to = tube.google.allow(tube.account_do("sign-in")[1]["url"])
    now = time.time()
    monkeypatch.setattr(YT.time, "time", lambda: now + 16 * 60)
    assert not tube.view()["signing_in"]
    tube.come_back(to)
    assert not tube.view()["signed_in"]


def test_not_allowing_it_changes_nothing(tube):
    url = tube.account_do("sign-in")[1]["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    said = tube.come_back(f"{tube.url}?state={state}&error=access_denied")
    assert "Not signed in" in said and "didn&#x27;t allow it" in said
    v = tube.view()
    assert not v["signed_in"] and not v["signing_in"] and "didn't allow it" in v["problem"]
    tube.account_do("sign-in")
    assert tube.view()["problem"] == ""
    tube.account_do("not-now")
    assert not tube.view()["signing_in"]


@pytest.mark.parametrize("scopes", [[UPLOAD], [READ], []])
def test_a_box_that_was_unticked(tube, scopes):
    assert "both boxes" in tube.sign_in(scopes)
    assert not tube.view()["signed_in"] and "tick both" in tube.view()["problem"]
    assert tube.google.grants == {} and not YT.TOKEN_FILE.exists()                 # not kept, there or here


def test_the_token_is_kept_for_this_user_only(signed_in, monkeypatch):
    kept = next(iter(signed_in.google.grants))
    raw = YT.TOKEN_FILE.read_bytes()
    if sys.platform == "win32":
        assert kept.encode() not in raw and b"token" not in raw                   # encrypted by Windows
        monkeypatch.setattr(YT, "_windows", lambda do, data: (_ for _ in ()).throw(OSError()))     # another user's
        signed_in.account._read = (None, "")
        assert signed_in.view()["signed_in"] is False
    else:
        assert YT.TOKEN_FILE.stat().st_mode & 0o777 == 0o600
    assert not list(ROOT.glob("google-token*.tmp"))


def test_windows_encryption_is_asked_for_what_is_written(tube, monkeypatch):
    """On any system: what goes in the file is what Windows made of it."""
    done = []
    monkeypatch.setattr(YT.sys, "platform", "win32")
    monkeypatch.setattr(YT, "_windows", lambda do, data: done.append(do) or bytes(b ^ 90 for b in data))
    f = WORK / "secret.dat"
    YT._keep(f, {"token": "abc"})
    assert b"abc" not in f.read_bytes() and YT._kept(f) == {"token": "abc"}
    assert done == ["CryptProtectData", "CryptUnprotectData"]


def test_it_stays_signed_in(signed_in, monkeypatch):
    again = YT.Account()                        # the tool started again
    monkeypatch.setattr(H, "YOUTUBE", again)
    assert signed_in.view()["signed_in"] and again.access == ""
    assert again.channel()["title"] == "Fake Channel"
    signed_in.google.expire()                   # an hour later
    assert again.channel()["title"] == "Fake Channel"


def test_sign_out_withdraws_and_deletes(signed_in):
    code, got = signed_in.account_do("sign-out")
    assert code == 200 and got["said"] == "Signed out"
    assert signed_in.google.grants == {} and not YT.TOKEN_FILE.exists()
    assert not signed_in.view()["signed_in"]
    code, got = signed_in.do("look")
    assert code == 409 and got["error"] == YT.SIGN_IN_FIRST


def test_sign_out_without_a_connection(signed_in):
    signed_in.google.down = True
    got = signed_in.account_do("sign-out")[1]
    assert "myaccount.google.com/connections" in got["said"]
    assert not YT.TOKEN_FILE.exists() and not signed_in.view()["signed_in"]


def test_access_that_was_withdrawn(signed_in):
    signed_in.google.withdraw()
    code, got = signed_in.do("look")
    assert code == 409 and got["error"] == YT.WITHDRAWN
    v = signed_in.view()
    assert not v["signed_in"] and v["problem"] == YT.WITHDRAWN and not YT.TOKEN_FILE.exists()
    signed_in.sign_in()
    assert signed_in.view()["signed_in"] and signed_in.view()["problem"] == ""


def test_no_connection_isnt_taken_for_withdrawn(signed_in):
    signed_in.google.expire()
    signed_in.account.access = ""
    signed_in.google.fail("token", 503, "backendError")
    assert signed_in.do("look") == (409, {"error": YT.UNREACHABLE})
    signed_in.google.down = True
    assert signed_in.do("look") == (409, {"error": YT.UNREACHABLE})
    signed_in.google.down = False
    assert signed_in.view()["signed_in"] and signed_in.do("look")[0] == 200


# ---------------------------------------------------------------- an upload
def test_a_private_upload(signed_in):
    code, got = signed_in.do("look")
    assert code == 200 and got["before"] == [] and got["maybe"] == "" and got["stale"] is False
    job = signed_in.upload(visibility="private", kids=False)
    assert job["state"] == "done" and job["progress"] == 1
    v = signed_in.video
    assert v["data"] == VIDEO
    assert v["about"] == {"snippet": {"title": TEXT["title"], "description": TEXT["description"], "tags": ["BF6", "Battlefield 6"], "categoryId": "20"},
                          "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False}}
    assert [b - a for a, b in signed_in.google.pieces] == [256 * KB] * 3 + [len(VIDEO) - 768 * KB]
    u = signed_in.settled()
    vid = next(iter(signed_in.google.videos))
    assert (u["id"], u["link"], u["visibility"], u["this_build"]) == (vid, f"https://www.youtube.com/shorts/{vid}", "private", True)
    assert u["thumbnail"] == "set" and v["thumbnail"] == JPEG            # after it was processed, which the stand-in checks
    assert R.posted("a") is None                                          # only you see it
    card = call(signed_in.url + "api/library")[1]["shorts"][0]
    assert card["youtube"] == {"link": u["link"], "visibility": "private", "publish_at": ""} and card["posted"] is None


@pytest.mark.parametrize("visibility", ["unlisted", "public"])
def test_one_that_others_can_see_is_posted(signed_in, visibility):
    signed_in.upload(visibility=visibility, kids=True)
    assert signed_in.video["about"]["status"] == {"privacyStatus": visibility, "selfDeclaredMadeForKids": True}
    assert R.posted("a") == {"date": time.strftime("%Y-%m-%d"), "link": signed_in.view()["uploads"][0]["link"]}


@pytest.mark.parametrize("change, says", [
    ({"title": " "}, "a title"), ({"title": "x" * 101}, "too long"), ({"title": "a\nb"}, "more than one line"), ({"title": "a <b>"}, "no < or >"),
    ({"description": "x" * 5001}, "too long"), ({"description": "->"}, "no < or >"), ({"tags": "a" * 501}, "too long"), ({"tags": None}, "send"),
    ({"visibility": None}, "who can see"), ({"visibility": "everyone"}, "who can see"), ({"kids": None}, "made for kids"), ({"kids": "no"}, "made for kids"),
    ({"channel": "UCanother"}, "signed in as Fake Channel now"), ({"channel": None}, "signed in as Fake Channel now")])
def test_what_isnt_right_isnt_sent(signed_in, change, says):
    """And nothing is cut short or left out to make it fit."""
    code, got = signed_in.ask(**change)
    assert code == 409 and says in got["error"]
    assert "videos.insert" not in signed_in.google.asked and not (R.short_dir("a") / YT.RECORD).exists()


def test_a_short_without_a_video(signed_in):
    R.video("a").unlink()
    assert signed_in.do("look") == signed_in.ask() == (409, {"error": "Build the short first."})


def test_a_thumbnail_that_cant_be_set(signed_in):
    signed_in.google.fail("thumbnails.set", 403, "forbidden")
    signed_in.upload()
    u = signed_in.settled()
    assert "youtube.com/verify" in u["thumbnail"] and YT.BY_HAND in u["thumbnail"]
    assert signed_in.view()["job"]["state"] == "done"                      # the video is up all the same


def test_a_thumbnail_that_youtube_took_and_dropped(signed_in):
    """It answers 200 all the same, as it did to the first real upload."""
    g = signed_in.google
    g.drop = 1
    signed_in.upload()
    assert signed_in.settled()["thumbnail"] == "set" and signed_in.video["thumbnail"] == JPEG and g.asked.count("thumbnails.set") == 2
    g.drop = 100
    signed_in.upload(again=True)
    wait_until(lambda: not signed_in.account.following, what="the thumbnail")
    assert signed_in.view()["uploads"][0]["thumbnail"] == YT.UNSEEN and g.asked.count("thumbnails.set") == 2 + len(YT.THUMB_LOOKS)


def test_a_thumbnail_set_by_hand_meanwhile_stays(signed_in, monkeypatch):
    g = signed_in.google
    g.drop = 1
    send = YT.Account._send_thumbnail
    def by_hand(self, video, jpeg):
        send(self, video, jpeg)
        g.videos[video]["thumbnail"] = b"mine"
    monkeypatch.setattr(YT.Account, "_send_thumbnail", by_hand)
    signed_in.upload()
    assert signed_in.settled()["thumbnail"] == "set" and signed_in.video["thumbnail"] == b"mine" and g.asked.count("thumbnails.set") == 1


def test_when_youtube_cant_say_whether_it_has_the_thumbnail(signed_in, monkeypatch):
    monkeypatch.setattr(YT.Account, "_has_thumbnail", lambda *a: (_ for _ in ()).throw(YT.Trouble("no")))
    signed_in.upload()
    assert signed_in.settled()["thumbnail"] == YT.UNSEEN


def test_the_thumbnail_of_a_video_on_its_side(signed_in):
    """It is no Short, so its own thumbnail shows in another way."""
    head = lambda high, wide: b"\xff\xd8\xff\xe0\x00\x04ab\xff\xc0\x00\x11\x08" + high.to_bytes(2) + wide.to_bytes(2) + b"rest"  # noqa: E731
    assert YT._upright(head(3840, 2160)) and not YT._upright(head(2160, 3840)) and YT._upright(JPEG)
    g = signed_in.google
    g.short = False
    signed_in.upload(thumbnail=base64.b64encode(head(2160, 3840)).decode())
    assert signed_in.settled()["thumbnail"] == "set" and g.asked.count("thumbnails.set") == 1
    signed_in.upload(again=True)                                          # upright: `hasCustomThumbnail` alone isn't believed
    assert signed_in.settled()["thumbnail"] == YT.UNSEEN


def test_the_thumbnail_waits_until_processing_succeeded(signed_in):
    """uploadStatus says "processed" before that."""
    g = signed_in.google
    g.processing, g.refuse_early = 3, {"uploadStatus": "processed"}
    signed_in.upload()
    assert signed_in.settled()["thumbnail"] == "set" and signed_in.video["looks"] > 3


# ---------------------------------------------------------------- a time to go public
def soon(seconds: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def past(signed_in):
    """The time of the scheduled video is over, there and here."""
    was = YT._utc(datetime.now(timezone.utc) - timedelta(minutes=1))
    for v in signed_in.google.videos.values():
        v["about"]["status"]["publishAt"] = was
    rec = YT._record("a")
    rec["uploads"][-1]["publish_at"] = was
    YT._save_record("a", rec)


def test_a_scheduled_upload(signed_in):
    at = soon(3600)
    signed_in.upload(publish_at=at)
    st = signed_in.video["about"]["status"]
    assert st == {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "publishAt": YT._utc(datetime.fromisoformat(at))}
    u = signed_in.settled()
    assert (u["visibility"], u["publish_at"], u["trouble"], u["thumbnail"]) == ("private", st["publishAt"], "", "set")
    assert R.posted("a") is None and signed_in.do("look")[1]["before"][0]["publish_at"] == st["publishAt"]
    assert call(signed_in.url + "api/library")[1]["shorts"][0]["youtube"]["publish_at"] == st["publishAt"]
    asked = len(signed_in.google.asked)
    signed_in.account.went_public()                                       # not before its time
    assert len(signed_in.google.asked) == asked
    past(signed_in)
    signed_in.account.went_public()
    u = signed_in.view()["uploads"][0]
    assert (u["visibility"], u["publish_at"]) == ("public", "") and R.posted("a")["link"] == u["link"]
    asked = len(signed_in.google.asked)
    signed_in.account.went_public()
    assert len(signed_in.google.asked) == asked


@pytest.mark.parametrize("change, says", [
    ({"publish_at": soon(-60)}, "over already"), ({"publish_at": "2030-01-01T18:00"}, "Choose the day"), ({"publish_at": "tomorrow"}, "Choose the day"),
    ({"publish_at": 5}, "Choose the day"), ({"publish_at": soon(3600), "visibility": "public"}, "Choose the day")])
def test_a_time_that_is_no_good(signed_in, change, says):
    code, got = signed_in.ask(**change)
    assert code == 409 and says in got["error"] and "videos.insert" not in signed_in.google.asked


def test_scheduled_for_another_time_or_no_more(signed_in):
    """In YouTube Studio, meanwhile."""
    signed_in.upload(publish_at=soon(3600))
    signed_in.settled()
    past(signed_in)
    later = YT._utc(datetime.now(timezone.utc) + timedelta(days=2))
    signed_in.video["about"]["status"]["publishAt"] = later
    signed_in.account.went_public()
    assert signed_in.view()["uploads"][0]["publish_at"] == later and R.posted("a") is None
    past(signed_in)
    del signed_in.video["about"]["status"]["publishAt"]
    signed_in.account.asked_of.clear()
    signed_in.account.went_public()
    u = signed_in.view()["uploads"][0]
    assert (u["publish_at"], u["trouble"], u["visibility"]) == ("", YT.NOT_SCHEDULED, "private") and R.posted("a") is None


def test_a_scheduled_video_is_not_asked_about_all_the_time(signed_in):
    signed_in.upload(publish_at=soon(3600))
    signed_in.settled()
    past(signed_in)
    signed_in.video["about"]["status"]["publishAt"] = None                # it's late
    g = signed_in.google
    g.fail("videos.list", 503, "backendError")
    with pytest.raises(YT.Unreachable):
        signed_in.account.went_public()
    asked = g.asked.count("videos.list")
    signed_in.account.went_public()
    assert g.asked.count("videos.list") == asked and signed_in.view()["uploads"][0]["publish_at"]
    signed_in.account_do("sign-out")
    signed_in.account.asked_of.clear()
    signed_in.account.went_public()                                       # signed out: it waits
    assert signed_in.view()["uploads"][0]["publish_at"]


def test_a_scheduled_video_that_was_deleted(signed_in):
    signed_in.upload(publish_at=soon(3600))
    signed_in.settled()
    past(signed_in)
    signed_in.google.videos.clear()
    signed_in.account.went_public()
    u = signed_in.view()["uploads"][0]
    assert u["publish_at"] == "" and "isn't on YouTube any more" in u["trouble"] and R.posted("a") is None


def test_no_thumbnail_to_send(signed_in):
    signed_in.upload(thumbnail="bm90IGEgcGljdHVyZQ==")
    assert signed_in.settled()["thumbnail"] == YT.BY_HAND and "thumbnails.set" not in signed_in.google.asked


def test_closed_before_the_thumbnail_was_set(signed_in, monkeypatch):
    signed_in.google.processing = 10 ** 6
    monkeypatch.setattr(YT, "LOOKS", [0, 100])
    signed_in.upload()
    assert signed_in.view()["uploads"][0]["thumbnail"] == "waiting"
    monkeypatch.setattr(H, "YOUTUBE", YT.Account())                         # started again
    assert "was closed" in signed_in.view()["uploads"][0]["thumbnail"]


# ---------------------------------------------------------------- lost connections
def test_a_lost_connection_goes_on_where_it_was(signed_in):
    signed_in.google.cut(after=600 * KB)
    signed_in.upload()
    assert signed_in.video["data"] == VIDEO and signed_in.google.asked.count("videos.insert") == 1
    assert signed_in.google.pieces[:2] == [(0, 256 * KB), (256 * KB, 512 * KB)]


def test_servers_that_are_busy(signed_in):
    g = signed_in.google
    g.fail("videos.insert", 503, "backendError", times=2)
    g.fail("piece", 500, "", times=2, headers={"Retry-After": "1"})
    g.fail("status", 502)
    signed_in.upload()
    assert signed_in.video["data"] == VIDEO


def test_a_token_that_runs_out_during_the_upload(signed_in):
    signed_in.google.slow = 0.02
    signed_in.ask()
    wait_until(lambda: signed_in.google.pieces, what="the first piece")
    signed_in.google.expire()
    assert signed_in.ended()["state"] == "done" and signed_in.video["data"] == VIDEO


def test_an_answer_that_got_lost_makes_no_second_video(signed_in):
    signed_in.google.lose_answer()
    assert signed_in.upload()["state"] == "done"
    assert signed_in.video["data"] == VIDEO and signed_in.view()["uploads"][0]["id"] in signed_in.google.videos


def test_too_long_without_a_connection_then_on_from_there(signed_in, monkeypatch):
    g = signed_in.google
    monkeypatch.setattr(YT, "TRIES", 2)
    g.cut(after=600 * KB)
    g.fail("status", 503, times=2)
    job = signed_in.upload()
    assert job["state"] == "failed" and job["error"] == YT.LOST and job["details"] == ""
    assert signed_in.view()["cut_off"]["whole"] is False and g.videos == {}
    monkeypatch.setattr(H, "YOUTUBE", YT.Account())                         # even after a restart of the tool
    g.pieces.clear()
    signed_in.upload()
    assert g.pieces[0] == (512 * KB, 768 * KB) and signed_in.video["data"] == VIDEO
    assert g.asked.count("videos.insert") == 1 and signed_in.view()["cut_off"] is None and not YT.SESSIONS.exists()


def test_another_title_is_another_upload(signed_in, monkeypatch):
    """The text went to YouTube when the upload began: going on with it would use the old one."""
    monkeypatch.setattr(YT, "TRIES", 1)
    signed_in.google.cut(after=600 * KB)
    signed_in.google.fail("status", 503)
    signed_in.upload()
    signed_in.upload(title="Better")
    assert signed_in.video["about"]["snippet"]["title"] == "Better" and signed_in.google.asked.count("videos.insert") == 2


def test_lost_at_the_very_end_it_is_found_again(signed_in, monkeypatch):
    """All was sent and the connection stays away: YouTube may have the video, and is asked before another upload."""
    g = signed_in.google
    monkeypatch.setattr(YT, "TRIES", 1)
    g.lose_answer()
    g.fail("status", 503)
    assert signed_in.upload(visibility="unlisted")["error"] == YT.LOST
    assert len(g.videos) == 1 and signed_in.view()["cut_off"]["whole"] is True and R.posted("a") is None
    code, got = signed_in.do("look")
    assert code == 200 and [b["visibility"] for b in got["before"]] == ["unlisted"]
    assert signed_in.ask() == (409, {"error": "This build was uploaded already", "again": True})
    assert len(g.videos) == 1 and signed_in.view()["cut_off"] is None and R.posted("a")["link"]


def test_lost_at_the_very_end_and_youtube_cant_say(signed_in, monkeypatch):
    g = signed_in.google
    monkeypatch.setattr(YT, "TRIES", 1)
    g.lose_answer()
    g.fail("status", 503)
    signed_in.upload()
    g.sessions.clear()                                                       # a week later: it has forgotten
    code, got = signed_in.do("look")
    assert code == 200 and got["before"] == [] and got["maybe"] == YT.MAYBE
    assert signed_in.ask()[0] == 409 and len(g.videos) == 1
    assert signed_in.upload(again=True)["error"] == YT.MAYBE                # it asked once more, and still nobody knows
    assert signed_in.upload(again=True)["state"] == "done" and len(g.videos) == 2


def test_an_upload_that_youtube_forgot_starts_again(signed_in, monkeypatch):
    g = signed_in.google
    monkeypatch.setattr(YT, "TRIES", 1)
    g.cut(after=600 * KB)
    g.fail("status", 503)
    signed_in.upload()
    g.sessions.clear()
    assert signed_in.upload()["state"] == "done" and signed_in.video["data"] == VIDEO


# ---------------------------------------------------------------- cancel
def test_cancel(signed_in):
    signed_in.google.slow = 0.05
    signed_in.ask()
    wait_until(lambda: signed_in.google.pieces, what="the first piece")
    code, got = signed_in.do("cancel")
    assert code == 200 and got["youtube"]["job"] is None and got["youtube"]["cut_off"] is None
    assert signed_in.google.videos == {} and not (R.short_dir("a") / YT.RECORD).exists() and not YT.SESSIONS.exists()
    signed_in.google.slow = 0
    assert signed_in.upload()["state"] == "done" and signed_in.video["data"] == VIDEO


def test_cancel_while_the_connection_is_gone(signed_in, monkeypatch):
    monkeypatch.setattr(YT, "_seconds", lambda n: n)
    signed_in.google.cut(after=600 * KB)
    signed_in.google.fail("status", 503, times=100)
    signed_in.ask()
    wait_until(lambda: "No connection" in signed_in.view()["job"]["phase"], what="the connection to be gone")
    t = time.monotonic()
    assert signed_in.do("cancel")[0] == 200 and time.monotonic() - t < 3
    assert not H.JOBS.uploading("a")


def test_too_late_to_cancel(signed_in, monkeypatch):
    """With the last bytes on their way, the video may be there: then it isn't called cancelled."""
    gate, there, keep = threading.Event(), threading.Event(), YT.Account._uploaded

    def slow(self, *a):
        there.set()
        gate.wait(10)
        return keep(self, *a)
    monkeypatch.setattr(YT.Account, "_uploaded", slow)
    signed_in.ask()
    assert there.wait(10)
    code, got = signed_in.do("cancel")
    gate.set()
    assert code == 409 and "too late to cancel" in got["error"]
    assert signed_in.ended()["state"] == "done" and len(signed_in.google.videos) == 1 and len(signed_in.view()["uploads"]) == 1


# ---------------------------------------------------------------- never twice by accident
def test_the_same_build_only_when_confirmed(signed_in):
    signed_in.upload()
    got = signed_in.do("look")[1]
    assert [(b["short"], b["visibility"]) for b in got["before"]] == [("a", "private")]
    assert signed_in.ask() == (409, {"error": "This build was uploaded already", "again": True}) and len(signed_in.google.videos) == 1
    assert signed_in.ask(again="yes")[0] == 409                              # only as the dialog says it
    signed_in.upload(again=True)
    assert len(signed_in.google.videos) == 2 and len(signed_in.view()["uploads"]) == 2


def test_the_same_build_under_another_name(signed_in):
    signed_in.upload()
    signed_in.settled()
    assert call(signed_in.url + "api/rename-short", {"short": "a", "name": "b"})[0] == 200
    assert signed_in.view("b")["uploads"][0]["this_build"] and signed_in.ask("b")[0] == 409
    call(signed_in.url + "api/new", {"name": "c", "recipe": "all"})
    shutil.copy(R.video("b"), R.video("c"))
    assert signed_in.do("look", short="c")[1]["before"][0]["short"] == "b" and signed_in.ask("c")[0] == 409
    R.video("b").write_bytes(VIDEO + b"!")                                   # built again: another video
    assert signed_in.do("look", short="b")[1]["before"] == [] and signed_in.view("b")["uploads"][0]["this_build"] is False
    assert signed_in.upload("b")["state"] == "done"


def test_one_upload_at_a_time(signed_in):
    signed_in.google.slow = 0.02
    call(signed_in.url + "api/new", {"name": "b", "recipe": "all"})
    R.video("b").write_bytes(VIDEO + b"b")
    assert signed_in.ask()[0] == 200
    assert "being uploaded already" in signed_in.ask()[1]["error"]
    code, got = signed_in.ask("b")
    assert code == 409 and got["error"] == "Uploading a to YouTube is still running"
    assert signed_in.ended()["state"] == "done" and signed_in.upload("b")["state"] == "done"


def test_going_back_to_a_backup_keeps_what_was_uploaded(signed_in):
    before = BK.make("a test")
    signed_in.upload(visibility="public")
    signed_in.settled()
    was = signed_in.view()["uploads"]
    BK.restore(before)
    assert R.posted("a") is None and signed_in.view()["uploads"] == was and signed_in.ask()[0] == 409
    shutil.rmtree(R.short_dir("a"))                                          # and a deleted short gets it back
    BK.restore(BK.listing()[0]["name"])
    assert [u["id"] for u in signed_in.view()["uploads"]] == [u["id"] for u in was]


# ---------------------------------------------------------------- the short stays as it is meanwhile
def test_what_waits_for_an_upload(signed_in, slow_builds, monkeypatch):  # noqa: F811
    signed_in.google.slow = 0.1
    signed_in.ask()
    api = lambda p, **d: call(signed_in.url + p, d)  # noqa: E731
    for code, got in (api("short/a/api/build"), api("api/delete-short", short="a"), api("api/rename-short", short="a", name="b"),
                      api("disk/api/delete-video", short="a")):
        assert code == 409 and "being uploaded to YouTube" in got["error"]
    assert api("disk/api/recycle", clips=["x"]) == (409, {"error": "Wait until the upload to YouTube has finished"})
    for p in ("disk/api/clean", "disk/api/restore", "weapons/api/undo"):
        assert api(p) == (409, {"error": "Wait until the upload to YouTube has finished"})
    assert signed_in.account_do("sign-out")[0] == 409 and signed_in.google.grants
    monkeypatch.setattr(H, "update_status", lambda: {"available": True})
    H._latest = {"tag": "v9.9.9"}
    assert api("api/update") == (409, {"error": "Wait until the upload to YouTube has finished"})
    call(signed_in.url + "api/new", {"name": "b", "recipe": "all"})
    assert api("short/b/api/build")[0] == 200                                # another short's build can go on
    slow_builds.finish("b")
    signed_in.google.slow = 0
    assert signed_in.ended()["state"] == "done"


def test_not_while_it_builds(signed_in, slow_builds):  # noqa: F811
    call(signed_in.url + "short/a/api/build", {})
    code, got = signed_in.ask()
    assert code == 409 and "is building" in got["error"]
    slow_builds.finish("a")


def test_a_quick_draft_is_no_reason_to_wait(signed_in, monkeypatch):
    """It leaves the built video alone, so either can start while the other goes on."""
    go = threading.Event()
    monkeypatch.setattr(H.B, "draft_short", lambda name: go.wait(10) and R.draft_video(name))
    draft = lambda: call(signed_in.url + "short/a/api/draft", {})[1]["draft"]["job"]["state"]  # noqa: E731
    try:
        assert draft() == "running"
        assert signed_in.upload()["state"] == "done"
        assert call(signed_in.url + "api/delete-short", {"short": "a"})[0] == 409         # (that does have to wait)
    finally:
        go.set()
    H.JOBS.drafts["a"].over.wait(10)
    signed_in.google.slow = 0.1
    signed_in.ask(again=True)
    assert draft() in ("running", "done") and H.JOBS.uploading("a")
    signed_in.google.slow = 0
    assert signed_in.ended()["state"] == "done"


# ---------------------------------------------------------------- what YouTube says no to
@pytest.mark.parametrize("status, reason, message, says", [
    (403, "quotaExceeded", "", "Today's uploads are used up"),
    (429, "rateLimitExceeded", "Quota exceeded for quota metric 'Video uploads' and limit 'Video uploads per day'", "Today's uploads are used up"),
    (403, "rateLimitExceeded", "", "too many requests"),
    (400, "uploadLimitExceeded", "", "your channel has reached youtube's own limit"),
    (401, "youtubeSignupRequired", "", "no YouTube channel"),
    (403, "accessNotConfigured", "", "enable YouTube Data API v3"),
    (400, "invalidTitle", "", "refused the title"), (400, "invalidDescription", "", "refused the description"),
    (403, "forbidden", "", "refused the video (403, forbidden)"), (400, "<b>odd</b>", "", "refused the video (400).")])
def test_an_upload_that_is_refused(signed_in, status, reason, message, says):
    signed_in.google.fail("videos.insert", status, reason, message=message)
    job = signed_in.upload()
    assert job["state"] == "failed" and says.lower() in job["error"].lower() and job["details"] == ""
    assert signed_in.view()["cut_off"] is None and signed_in.upload()["state"] == "done"       # nothing is in the way of another try


def test_an_account_without_a_channel(signed_in):
    signed_in.google.channel = None
    assert signed_in.do("look") == (409, {"error": YT.NO_CHANNEL})


@pytest.mark.parametrize("status, says", [
    ({"uploadStatus": "rejected", "rejectionReason": "copyright"}, "infringes a copyright"),
    ({"uploadStatus": "rejected", "rejectionReason": "length"}, "too long for your channel"),
    ({"uploadStatus": "failed", "failureReason": "codec"}, "video's format"), ({"uploadStatus": "rejected", "rejectionReason": "new one"}, "YouTube Studio says why")])
def test_a_video_that_youtube_doesnt_take_after_all(signed_in, status, says):
    signed_in.google.refuse = status
    signed_in.upload(visibility="public")
    u = signed_in.settled()
    assert says in u["refused"] and u["thumbnail"] == "" and signed_in.video["thumbnail"] is None
    assert R.posted("a") is None and signed_in.do("look")[1]["before"] == []


def test_access_withdrawn_during_an_upload(signed_in):
    signed_in.google.slow = 0.05
    signed_in.ask()
    wait_until(lambda: signed_in.google.pieces, what="the first piece")
    signed_in.google.withdraw()
    assert signed_in.ended()["error"] == YT.WITHDRAWN and not signed_in.view()["signed_in"]


@pytest.mark.parametrize("now, then", [
    ("2026-12-24T12:00", "2026-12-25T08:00"), ("2026-12-24T07:59", "2026-12-24T08:00"), ("2026-07-01T07:30", "2026-07-02T07:00"),
    ("2026-07-01T06:59", "2026-07-01T07:00"), ("2027-03-14T09:00", "2027-03-15T07:00"), ("2027-11-07T12:00", "2027-11-08T08:00")])
def test_when_the_days_uploads_start_again(now, then):
    at = lambda t: datetime.fromisoformat(t).replace(tzinfo=timezone.utc)  # noqa: E731
    assert YT._pacific_midnight(at(now)) == at(then)
    assert f"{at(then).astimezone():%H:%M}" in YT.quota_used_up(at(now))


# ---------------------------------------------------------------- only by the dialog's button
def test_the_phone_and_the_automations_cant_upload(signed_in):
    assert not [p for p in {*PH.Handler.GET, *PH.Handler.POST} if "tube" in p or "upload" in p.replace("upload-text", "")]
    for f in ("phone.py", "auto.py", "web/phone.js", "web/phone-new.js", "web/phone-thumb.js", "web/auto.html"):
        text = (REPO / "bf6" / f).read_text(encoding="utf-8")
        assert "youtube-" not in text and "api/youtube" not in text and "start_upload" not in text and "YOUTUBE" not in text, f
    assert not [v for v in vars(H.PHONE).values() if v in (H.start_upload, H.youtube_action)]
    calls = [ln.strip() for ln in (REPO / "bf6" / "home.py").read_text(encoding="utf-8").splitlines() if "start_upload(" in ln]
    assert calls == ["def start_upload(name: str, data: dict) -> Job:", "start_upload(name, data)"]


def test_an_automation_keeps_its_hands_off_an_uploaded_short(signed_in):
    folder = R.short_dir("a")
    (folder / AU.SHORT_JSON).write_text(json.dumps({"short": "a", "automation": "x", "clips": ["c1"], "files": AU._files("a")}))
    assert AU.untouched("a")
    signed_in.google.slow = 0.05
    signed_in.ask()
    wait_until(lambda: signed_in.google.pieces, what="the first piece")
    assert not AU.untouched("a")
    signed_in.google.slow = 0
    signed_in.ended()
    assert not AU.untouched("a")


def test_another_site_cant_start_anything(signed_in):
    host = signed_in.url.split("//")[1].rstrip("/")
    for path in ("/short/a/api/youtube-upload", "/short/a/api/youtube-look", "/api/youtube"):
        assert raw_get(signed_in.url, path).status == 404                    # not with a link or an image
        c = http.client.HTTPConnection(host, timeout=10)
        c.request("POST", path, json.dumps({"do": "sign-out"}), {"Content-Type": "text/plain"})       # nor with a form
        assert c.getresponse().status == 415
    assert signed_in.view()["signed_in"]


# ---------------------------------------------------------------- where the secrets are not
def test_no_secret_gets_out(signed_in, monkeypatch, capsys):
    """Not in the log, an error, an answer to the page, a backup or a file, but for the one that is encrypted."""
    g, said, logged = signed_in.google, [], []
    monkeypatch.setattr(util, "LOG_SINKS", [*util.LOG_SINKS, logged.append])
    monkeypatch.setattr(YT, "TRIES", 1)
    for kind, status, reason in (("videos.insert", 403, "quotaExceeded"), ("videos.insert", 400, "badRequest"), ("piece", 403, "forbidden"),
                                 ("channels.list", 403, "forbidden"), ("token", 400, "odd")):
        g.fail(kind, status, reason)
        if kind == "token":
            signed_in.account.access = ""
        said += [signed_in.do("look"), signed_in.ask(again=True)]
        signed_in.ended()
        said.append(signed_in.view())
    g.cut(after=600 * KB)
    g.fail("status", 503)
    signed_in.ask(again=True, title="more")
    signed_in.ended()                                                        # its session is kept, to go on
    monkeypatch.setattr(YT.Account, "_begin", lambda *a: (_ for _ in ()).throw(RuntimeError("something that wasn't foreseen")))
    signed_in.ask(title="another", again=True)
    signed_in.ended()
    said += [signed_in.view(), call(signed_in.url + "api/home")[1], call(signed_in.url + "api/library")[1]]
    name = BK.make("a test")
    assert name and (WORK / name / "shorts" / "a" / YT.RECORD).is_file()
    secrets = {s for s in g.secrets if len(s) > 8} | set(g.sessions)
    assert len(secrets) > 10
    text = json.dumps(said) + "\n".join(map(str, logged)) + "".join(capsys.readouterr())
    assert "something that wasn't foreseen" in text and not [s for s in secrets if s in text]
    hidden = {YT.TOKEN_FILE, YT.SESSIONS, YT.CLIENT_JSON}
    for f in ROOT.rglob("*"):
        if f.is_file() and f not in hidden:
            assert not [s for s in secrets if s.encode() in f.read_bytes()], f
    if sys.platform == "win32":
        for f in (YT.TOKEN_FILE, YT.SESSIONS):
            assert not [s for s in secrets if s.encode() in f.read_bytes()], f


def test_the_token_isnt_in_a_backup_and_an_update_leaves_it(signed_in, tmp_path, monkeypatch):
    names = {YT.TOKEN_FILE.name, YT.CLIENT_JSON.name, YT.SESSIONS.name}
    assert not [rel for rel in BK._sources() if rel.rsplit("/", 1)[-1] in names]
    assert {YT.TOKEN_FILE.name, YT.CLIENT_JSON.name} <= U.PROTECTED
    with pytest.raises(U.UpdateError):
        U._program({"program": ["bf6-shorts.exe", "google-token.dat"]})
    # Not even by a release that has a file of that name.
    here, new = tmp_path / "here", tmp_path / "new"
    for d, token in ((here, "mine"), (new, "theirs")):
        (d / "_internal").mkdir(parents=True)
        (d / "google-token.dat").write_text(token)
        (d / "README.md").write_text(token)
        (d / "_internal" / "bf6-release.json").write_text(json.dumps({"files": {f: U._sha256(d / f) for f in ("google-token.dat", "README.md")}}))
    monkeypatch.setattr(U, "ROOT", here)
    monkeypatch.setattr(U, "release_info", lambda: json.loads((here / "_internal" / "bf6-release.json").read_text()))
    U._merge(new)
    assert ((here / "google-token.dat").read_text(), (here / "README.md").read_text()) == ("mine", "theirs")


def test_git_never_takes_them():
    def git(*a):
        return subprocess.run(["git", *a], cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if not (REPO / ".git").exists():
        pytest.skip("not a checkout")
    for f in ("google-client.json", "google-client-2.json", "client_secret_123-abc.apps.googleusercontent.com.json", "google-token.dat", "google-token.dat.tmp"):
        assert git("check-ignore", "-q", f).returncode == 0, f
    # Nothing that looks like Google's client secrets, tokens or client ids is in the repository, which is public.
    real = r"GOCSPX-[A-Za-z0-9_-]{20,}|ya29\.[A-Za-z0-9_-]{20,}|1//0[A-Za-z0-9_-]{20,}|[0-9]{6,}-[a-z0-9]{32}\.apps\.googleusercontent\.com"
    got = git("grep", "-lIE", real)
    assert (got.returncode, got.stdout) == (1, ""), got.stdout
