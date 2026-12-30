"""Find the pages of a site: sitemap first, then a small breadth-first crawl."""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from lxml import etree

from .fetch import Fetcher, origin

SKIP_FILE = re.compile(
    r"\.(jpe?g|png|gif|webp|avif|svg|ico|css|js|mjs|json|xml|zip|gz|mp[34]|webm|pdf|woff2?)$", re.I
)
UTILITY = re.compile(
    r"/(login|log-in|signin|sign-in|signup|register|cart|basket|checkout|account|my-account|"
    r"wp-admin|wp-login\.php|search|tag|tags|author|feed|page/\d+|thank-you|unsubscribe|404)(/|$)",
    re.I,
)
MAX_SITEMAPS = 20


@dataclass
class Entry:
    url: str
    priority: float = 0.5
    lastmod: str = ""


def read_sitemaps(site: str, fetcher: Fetcher, scope: str = "") -> list[Entry]:
    start = fetcher.robots(site).sitemaps or [urljoin(site, "/sitemap.xml")]
    if scope and scope.rstrip("/") != site:
        start = [urljoin(scope, "sitemap.xml"), *start]
    queue, seen = deque(start), set()
    entries: dict[str, Entry] = {}
    parser_options = {"resolve_entities": False, "no_network": True, "recover": True}
    while queue and len(seen) < MAX_SITEMAPS:
        url = queue.popleft()
        if url in seen:
            continue
        seen.add(url)
        page = fetcher.get(url)
        if not page.ok or page.is_html:
            continue
        try:
            root = etree.fromstring(page.text.encode(), etree.XMLParser(**parser_options))
        except etree.XMLSyntaxError:
            continue
        if root is None:
            continue
        for node in root.iter("{*}sitemap", "{*}url"):
            loc = (node.findtext("{*}loc") or "").strip()
            if not loc:
                continue
            if etree.QName(node).localname == "sitemap":
                queue.append(loc)
                continue
            try:
                priority = float(node.findtext("{*}priority") or 0.5)
            except ValueError:
                priority = 0.5
            lastmod = (node.findtext("{*}lastmod") or "").strip()
            entries.setdefault(loc, Entry(loc, priority, lastmod))
    return list(entries.values())


def wanted(url: str, site: str) -> bool:
    parts = urlsplit(url)
    return (
        origin(url) == site
        and not parts.query
        and not SKIP_FILE.search(parts.path)
        and not UTILITY.search(parts.path)
    )


def page_links(html: str, base: str) -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    return [urljoin(base, a["href"]).split("#")[0] for a in soup.select("a[href]")]


def discover(start: str, fetcher: Fetcher, max_pages: int, progress=None) -> tuple[list[str], str]:
    """Page addresses in order of importance, and where they came from."""
    home = fetcher.get(start)
    site = origin(home.final_url or start)
    first = home.final_url or start
    entries = [e for e in read_sitemaps(site, fetcher) if wanted(e.url, site)]
    if entries:
        menu = set(page_links(home.text, first)) if home.ok else set()

        def importance(entry: Entry):
            depth = urlsplit(entry.url).path.strip("/").count("/")
            return (
                entry.url.rstrip("/") != first.rstrip("/"),
                entry.url not in menu,
                -entry.priority,
                depth,
                entry.url,
            )

        urls = [e.url for e in sorted(entries, key=importance)]
        if first.rstrip("/") not in {u.rstrip("/") for u in urls}:
            urls.insert(0, first)
        return urls[:max_pages], f"sitemap ({len(entries)} pages)"
    queue, found = deque([first]), [first]
    visited = 0
    while queue and len(found) < max_pages and visited < max_pages:
        url = queue.popleft()
        visited += 1
        if progress:
            progress(f"No sitemap, following links: {len(found)} pages so far")
        page = fetcher.get(url)
        if not page.ok or not page.is_html:
            continue
        for link in page_links(page.text, page.final_url):
            if wanted(link, site) and link not in found and len(found) < max_pages:
                found.append(link)
                queue.append(link)
    return found, "crawl"
