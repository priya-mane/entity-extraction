"""Discover, filter, and fetch pages from a company website.

Two guards live here:
  Guard 1 (hard 404 / non-HTML): fetch() returns None on any non-200 or non-HTML
    response, so error pages never reach the model.
  (Guard 2, "is this real company content?", lives in extract.py — the model flags
   soft-404s / poems / login walls that return HTTP 200.)
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse, urldefrag

import requests
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) entity-extraction/0.1"
)

# URL-path / anchor-text signals that a page lists people. Hybrid crawl: we
# discover the whole site but only send pages that match these to the model.
PEOPLE_KEYWORDS = (
    "about",
    "team",
    "leadership",
    "board",
    "company",
    "people",
    "our-team",
    "management",
    "founder",
    "who-we-are",
    "executive",
    "directors",
    "advisors",
)

MAX_TEXT_CHARS = 8000  # keep the prompt bounded for a smaller model

_session = requests.Session()
_session.headers["User-Agent"] = USER_AGENT


@dataclass
class Candidate:
    url: str
    anchor_text: str = ""

    @property
    def score(self) -> int:
        haystack = f"{urlparse(self.url).path.lower()} {self.anchor_text.lower()}"
        return sum(1 for kw in PEOPLE_KEYWORDS if kw in haystack)


def _normalize(url: str) -> str:
    """Drop the fragment and any trailing slash so we don't double-count pages."""
    url, _ = urldefrag(url)
    if url.endswith("/") and len(urlparse(url).path) > 1:
        url = url[:-1]
    return url


def _same_site(a: str, b: str) -> bool:
    ha, hb = urlparse(a).netloc.lower(), urlparse(b).netloc.lower()
    return ha.removeprefix("www.") == hb.removeprefix("www.")


def _get(url: str) -> requests.Response | None:
    try:
        return _session.get(url, timeout=10, allow_redirects=True)
    except requests.RequestException:
        return None


def _links_from_html(base_url: str, html: str) -> list[Candidate]:
    soup = BeautifulSoup(html, "html.parser")
    out: list[Candidate] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        full = _normalize(urljoin(base_url, href))
        if full.startswith(("http://", "https://")) and _same_site(base_url, full):
            out.append(Candidate(full, a.get_text(" ", strip=True)))
    return out


def _sitemap_urls(root: str) -> list[Candidate]:
    resp = _get(urljoin(root, "/sitemap.xml"))
    if resp is None or resp.status_code != 200:
        return []
    locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", resp.text, flags=re.I)
    return [Candidate(_normalize(u)) for u in locs if _same_site(root, u)]


def discover(root_url: str, cap: int = 25) -> list[Candidate]:
    """Return up to `cap` same-site, people-likely candidate pages, best first.

    Homepage links + sitemap.xml are enough to reach leadership/team/board pages;
    we don't need a deep crawl for key personalities.
    """
    root = _normalize(root_url)
    seen: dict[str, Candidate] = {}

    def add(cands: list[Candidate]) -> None:
        for c in cands:
            if c.url not in seen or (c.anchor_text and not seen[c.url].anchor_text):
                seen[c.url] = c

    # Always include the homepage itself as a candidate.
    add([Candidate(root, "home")])

    resp = _get(root)
    if resp is not None and resp.status_code == 200 and "html" in resp.headers.get(
        "content-type", ""
    ):
        add(_links_from_html(resp.url, resp.text))

    add(_sitemap_urls(root))

    # Hybrid filter: keep only pages that look like they contain people
    # (score > 0), plus the homepage. Rank by score, then cap.
    ranked = sorted(
        (c for c in seen.values() if c.score > 0 or c.url == root),
        key=lambda c: c.score,
        reverse=True,
    )
    return ranked[:cap]


def fetch_clean(url: str) -> tuple[int | None, str | None]:
    """Fetch a page and return (status_code, cleaned_text).

    Guard 1: text is None unless we got a 200 HTML response. Boilerplate
    (script/style/nav/header/footer/aside) is stripped so only readable content
    reaches the model.
    """
    resp = _get(url)
    if resp is None:
        return None, None
    if resp.status_code != 200 or "html" not in resp.headers.get("content-type", ""):
        return resp.status_code, None

    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "noscript"]):
        tag.decompose()
    text = soup.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text)
    return resp.status_code, text[:MAX_TEXT_CHARS]
