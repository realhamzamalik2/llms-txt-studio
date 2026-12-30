"""Has the site moved on since the file was written?"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from .discover import read_sitemaps
from .fetch import Fetcher, origin
from .parser import Document


@dataclass
class Drift:
    sitemap_pages: int = 0  # pages under the path that this file covers
    listed: int = 0
    not_in_sitemap: list[str] = field(default_factory=list)
    not_in_file: list[str] = field(default_factory=list)
    covers: str = ""


def page_key(url: str) -> str:
    """One key for page.html, page.md, page/ and page/index.md."""
    parts = urlsplit(url)
    path = re.sub(r"(/index)?(\.html?)?(\.md)?$", "", parts.path)
    return parts.netloc.removeprefix("www.") + path.rstrip("/")


def check_drift(doc: Document, fetcher: Fetcher) -> Drift | None:
    root = urljoin(doc.source_url, ".")
    entries = read_sitemaps(origin(doc.source_url), fetcher, scope=root)
    covered = {page_key(e.url): e.url for e in entries if e.url.startswith(root)}
    if not covered:
        return None
    mine = {page_key(x.url): x.url for x in doc.links if x.url.startswith(root)}
    drift = Drift(sitemap_pages=len(covered), covers=root)
    drift.listed = len(covered.keys() & mine.keys())
    drift.not_in_sitemap = [url for key, url in mine.items() if key not in covered]
    drift.not_in_file = [url for key, url in covered.items() if key not in mine]
    return drift
