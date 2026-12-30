"""Write an llms.txt (and llms-full.txt) for a site."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .describe import LLM, LLMError
from .discover import discover
from .extract import PageInfo, extract, short_title
from .fetch import Fetcher, normalise_target, origin
from .fix import fix_text
from .text import estimate_tokens, shorten, squash, tokenize

SMALL_SITE = 10  # pages; below this, named parts of each page are listed too
NAMES = {
    "docs": "Documentation",
    "doc": "Documentation",
    "api": "API reference",
    "blog": "Blog",
    "news": "News",
    "faq": "FAQ",
    "help": "Help",
    "support": "Support",
    "products": "Products",
    "product": "Products",
    "about": "Company",
    "company": "Company",
    "contact": "Company",
    "careers": "Company",
    "privacy": "Policies",
    "privacy-policy": "Policies",
    "terms": "Policies",
    "legal": "Policies",
}
LAST = ["Company", "Policies"]
LOCALE = re.compile(r"^[a-z]{2}(-[a-z]{2})?$", re.I)


@dataclass
class Generated:
    site: str
    text: str
    full_text: str = ""
    source: str = ""
    pages_read: int = 0
    skipped: list[str] = field(default_factory=list)
    descriptions: dict[str, int] = field(default_factory=dict)
    tokens: int = 0
    notes: list[str] = field(default_factory=list)
    recorded_at: str = ""


def section_name(url: str) -> str:
    parts = [p for p in urlsplit(url).path.split("/") if p]
    if parts and LOCALE.match(parts[0]):
        parts = parts[1:]
    if not parts:
        return "Main pages"
    slug = re.sub(r"\.\w+$", "", parts[0].lower())
    if slug in NAMES:
        return NAMES[slug]
    if len(parts) == 1:
        return "Main pages"
    return slug.replace("-", " ").replace("_", " ").capitalize()


def _clean_descriptions(pages: list[PageInfo]) -> None:
    """Many sites give every page the same description. Use the page's own text instead."""
    counts = Counter(p.description.lower() for p in pages if p.description)
    for page in pages:
        if (not page.description or counts[page.description.lower()] > 1) and page.first_text:
            page.description, page.description_from = page.first_text, "body"
        page.description = shorten(page.description, 200)


def _line(name: str, url: str, note: str) -> str:
    url = url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")
    return f"- [{name}]({url})" + (f": {note}" if note else "")


def write_llms_txt(pages: list[PageInfo], site_name: str, summary: str, max_links: int = 60) -> str:
    small = len(pages) <= SMALL_SITE
    sections: dict[str, list[str]] = {}
    told: set[str] = set()
    for page in pages[:max_links]:
        name = short_title(page, site_name)
        entry = _line(name, page.markdown_url or page.url, page.description)
        if small and len(page.anchors) >= 2:
            sections[name] = [entry]
            for anchor in page.anchors:
                if anchor.note and anchor.note in told:
                    continue  # the same block on another page
                told.add(anchor.note)
                title = anchor.title.replace("[", "(").replace("]", ")")
                sections[name].append(_line(title, f"{page.url}#{anchor.id}", anchor.note))
        else:
            sections.setdefault(section_name(page.url), []).append(entry)
    # A section with a single link is noise on a larger site.
    if len(sections) > 4:
        for name in [n for n, rows in sections.items() if len(rows) == 1 and n not in LAST]:
            if name != "Main pages" and not small:
                sections.setdefault("Main pages", []).extend(sections.pop(name))
    order = [n for n in sections if n not in LAST] + [n for n in LAST if n in sections]
    out = [f"# {site_name}"]
    if summary:
        out += ["", f"> {summary}"]
    for name in order:
        out += ["", f"## {name}", "", *sections[name]]
    return "\n".join(out) + "\n"


def write_full(pages: list[PageInfo], site_name: str, summary: str) -> str:
    out = [f"# {site_name}"] + (["", f"> {summary}"] if summary else [])
    for page in pages:
        out += ["", f"## {short_title(page, site_name)}", "", f"Source: {page.url}", "", page.body]
    return "\n".join(out) + "\n"


def generate(
    target: str,
    fetcher: Fetcher,
    max_pages: int = 50,
    max_links: int = 60,
    llm: LLM | None = None,
    relative: bool = True,
    full: bool = False,
    progress=None,
) -> Generated:
    say = progress or (lambda message: None)
    start = normalise_target(target)
    say(f"Looking for pages on {start}")
    urls, source = discover(start, fetcher, max_pages, progress)
    result = Generated(site=start, text="", source=source, recorded_at=fetcher.recorded_at)
    pages: list[PageInfo] = []
    seen: set[str] = set()
    homes: set[str] = set()
    for number, url in enumerate(urls, 1):
        say(f"Reading page {number} of {len(urls)}: {urlsplit(url).path or '/'}")
        page = fetcher.get(url)
        if not page.ok or not page.is_html:
            result.skipped.append(f"{url} ({page.error or f'HTTP {page.status}'})")
            continue
        info = extract(page)
        key = (info.canonical or info.url).rstrip("/")
        # On a test server every canonical names the live site. That is not a duplicate.
        homes = homes or {origin(info.url), origin(key)}
        if info.noindex or key in seen or origin(key) not in homes:
            result.skipped.append(f"{url} ({'noindex' if info.noindex else 'duplicate'})")
            continue
        seen.add(key)
        pages.append(info)
    if not pages:
        raise ValueError(f"No readable pages were found on {start}")
    result.pages_read = len(pages)

    home = next((p for p in pages if urlsplit(p.url).path in ("", "/")), pages[0])
    site_name = home.site_name or short_title(home, "")
    _clean_descriptions(pages)
    summary = home.description or home.first_text
    new_words = set(tokenize(home.first_text)) - set(tokenize(f"{home.title} {summary}"))
    if len(new_words) >= 4:
        home.description, home.description_from = home.first_text, "body"
    elif len(pages) > 1:
        home.description = "Start here."  # the summary above already says the rest
    if not summary:
        result.notes.append("The homepage has no description. Write the > summary by hand.")
    if llm:
        for number, page in enumerate(pages[:max_links], 1):
            say(f"{llm.name} is describing page {number} of {len(pages)}")
            try:
                better = llm.describe(page.title, page.body)
            except LLMError as exc:
                result.notes.append(f"{exc}. Kept the page descriptions.")
                break
            if better:
                page.description, page.description_from = better, "llm"
    result.descriptions = dict(Counter(p.description_from or "none" for p in pages))
    if result.descriptions.get("none"):
        result.notes.append(f"{result.descriptions['none']} pages have no usable description.")
    if len(pages) > max_links:
        result.notes.append(f"Listed the {max_links} most important of {len(pages)} pages.")
    text = write_llms_txt(pages, squash(site_name), summary, max_links)
    # fix_text keeps every destination and adds the Base URL line from spec v2.1.
    result.text = fix_text(text, origin(home.url) + "/llms.txt").text if relative else text
    result.tokens = estimate_tokens(result.text)
    if full:
        result.full_text = write_full(pages, squash(site_name), summary)
    return result
