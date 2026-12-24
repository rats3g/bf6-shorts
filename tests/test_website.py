"""The website (docs/) and the material for Google's reviews (google-review/): what the reviews need is there, it says the
same as the program does, and nothing secret or private is in it. No test opens a page of someone else's."""
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from bf6 import youtube as YT

ROOT = Path(__file__).resolve().parent.parent
PAGES = sorted((ROOT / "docs").glob("*.html"))
REVIEW = sorted((ROOT / "google-review").glob("*.md"))


class Links(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.links, self.ids, self.scripts = [], set(), 0
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.ids.add(a.get("id"))
        self.scripts += tag == "script"
        self.links += [a[k] for k in ("href", "src") if a.get(k)]


def text(name):
    return (ROOT / "docs" / name).read_text(encoding="utf-8")


def test_the_program_links_to_a_page_that_is_there():
    assert "Y.site + 'privacy.html'" in (ROOT / "bf6/web/youtube.js").read_text(encoding="utf-8")
    assert (ROOT / "docs/privacy.html").exists() and (ROOT / "docs/.nojekyll").exists()


def test_one_address_everywhere():
    """GitHub Pages takes the domain from docs/CNAME: the name alone, on one line."""
    assert YT.SITE == f"https://{(ROOT / 'docs/CNAME').read_text(encoding='utf-8').strip()}/"
    guide = (ROOT / "google-review/README.md").read_text(encoding="utf-8")
    assert all(YT.SITE + p in guide for p in ("", "privacy.html", "terms.html"))
    for f in REVIEW:
        says = f.read_text(encoding="utf-8")
        assert "example.com" not in says and "your domain⟩" not in says, f.name


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_a_page(page):
    got = Links(page.read_text(encoding="utf-8"))
    assert not got.scripts                                     # the privacy policy says there are none
    for to in got.links:
        if to.startswith("https://"):
            continue
        path, _, _ = to.partition("#")
        assert (page.parent / (path or page.name)).exists(), to       # relative: right at any address
    assert {"https://www.youtube.com/t/terms", "https://www.google.com/policies/privacy"} <= set(got.links)
    assert page.name == "privacy.html" or "privacy.html" in got.links


def test_the_privacy_policy_says_what_youtube_wants_it_to():
    says = text("privacy.html")
    for what in ("YouTube API Services", "http://www.google.com/policies/privacy", "https://security.google.com/settings/security/permissions",
                 "Limited Use", "Sign out", "/issues", YT.TOKEN_FILE.name, YT.RECORD):
        assert what in says, what


def test_the_permissions_are_those_the_program_asks_for():
    want = {s.rsplit("/", 1)[1] for s in YT.SCOPES}
    for name in ("index.html", "privacy.html"):
        assert set(re.findall(r"youtube\.(?:upload|readonly|force-ssl)\b", text(name))) == want
    guide = (ROOT / "google-review/README.md").read_text(encoding="utf-8")
    assert set(re.findall(r"^https://www\.googleapis\.com/auth/\S+$", guide, re.M)) == set(YT.SCOPES)
    assert YT.CLIENT_JSON.name in guide


@pytest.mark.parametrize("page", REVIEW, ids=lambda p: p.name)
def test_the_review_material(page):
    says = page.read_text(encoding="utf-8")
    for to in re.findall(r'\]\(([^)\s]+)\)|src="([^"]+)"', says):
        to = "".join(to)
        assert to.startswith("https://") or (page.parent / to).exists(), to


def test_nothing_secret_or_private_is_in_it():
    for f in [*PAGES, *REVIEW]:
        says = f.read_text(encoding="utf-8")
        assert not re.search(r"GOCSPX-|ya29\.|\b1//0|\d+-\w+\.apps\.googleusercontent|[\w.+-]+@[\w-]+\.\w+", says), f.name
