"""Pull title, description, sections and readable text out of an HTML page."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

from bs4 import BeautifulSoup, NavigableString, Tag

from .fetch import Page
from .text import shorten, squash

JUNK = "script, style, noscript, template, svg, nav, footer, aside, form, dialog, [hidden]"
NESTED_BLOCK = re.compile(r"^(p|pre|ul|ol|table|div|blockquote|h[1-6])$")
SEPARATORS = re.compile(r"\s+[|\u00b7\u2013\u2014\u2022:-]\s+|\s*[|\u00b7]\s*")


@dataclass
class Anchor:
    id: str
    title: str
    note: str


@dataclass
class PageInfo:
    url: str
    title: str = ""
    heading: str = ""
    description: str = ""
    description_from: str = ""  # meta, body or llm
    site_name: str = ""
    markdown_url: str = ""
    canonical: str = ""
    lang: str = ""
    noindex: bool = False
    body: str = ""
    first_text: str = ""
    anchors: list[Anchor] = field(default_factory=list)


def _meta(soup: BeautifulSoup, *names: str) -> str:
    for name in names:
        tag = soup.find("meta", attrs={"name": re.compile(f"^{name}$", re.I)}) or soup.find(
            "meta", attrs={"property": name}
        )
        if tag and squash(tag.get("content", "")):
            return squash(tag["content"])
    return ""


def _paragraphs(node: Tag) -> list[str]:
    texts = (squash(p.get_text(" ")) for p in node.find_all("p"))
    return [re.sub(r"\s+([.,;:!?])", r"\1", t) for t in texts if len(t) >= 40]


def _anchors(main: Tag) -> list[Anchor]:
    """Named parts of a page, such as <section id="services"> with a heading inside."""
    out: list[Anchor] = []
    for head in main.find_all(["h2", "h3"]):
        box = head.find_parent("section", id=True)
        if head.get("id") and head.name == "h2":
            target, scope = head["id"], head.find_parent("section") or head.parent
        elif box and box.find(["h2", "h3"]) is head:
            target, scope = box["id"], box
        else:
            continue
        title = squash(head.get_text(" "))
        if not title or any(a.id == target for a in out):
            continue
        notes = _paragraphs(scope)
        subs = [squash(h.get_text(" ")) for h in scope.find_all("h3") if h is not head]
        # The names of the things inside say more than an opening line.
        if len(subs) >= 2:
            note = shorten(", ".join(dict.fromkeys(subs)), 200)
        else:
            note = shorten(notes[0]) if notes else ""
        out.append(Anchor(target, title, note))
    return out


def to_markdown(node: Tag) -> str:
    """A small HTML to Markdown converter, enough for llms-full.txt."""
    blocks: list[str] = []

    def inline(el) -> str:
        if isinstance(el, NavigableString):
            return str(el)
        inner = "".join(inline(c) for c in el.children)
        if el.name == "code":
            return f"`{squash(inner)}`"
        return f" {inner} " if el.name in ("br", "div", "span", "td", "th", "dt", "dd") else inner

    def walk(el: Tag) -> None:
        loose = ""
        for child in el.children:
            if isinstance(child, NavigableString):
                loose += str(child)
                continue
            name = child.name
            block = name in ("p", "pre", "blockquote", "ul", "ol", "table") or re.fullmatch(
                r"h[1-6]", name
            )
            if not block and not child.find(NESTED_BLOCK):
                loose += f" {inline(child)} "
                continue
            if squash(loose):
                blocks.append(squash(loose))
            loose = ""
            if re.fullmatch(r"h[1-6]", name):
                level = min(int(name[1]) + 1, 6)
                if text := squash(inline(child)):
                    blocks.append("#" * level + " " + text)
            elif name == "pre":
                blocks.append("```\n" + child.get_text().strip("\n") + "\n```")
            elif name in ("ul", "ol"):
                items = [squash(inline(li)) for li in child.find_all("li", recursive=False)]
                blocks.append("\n".join(f"- {i}" for i in items if i))
            elif name == "table":
                rows = [
                    " | ".join(squash(inline(c)) for c in tr.find_all(["td", "th"]))
                    for tr in child.find_all("tr")
                ]
                blocks.append("\n".join(f"- {r}" for r in rows if r.strip(" |")))
            elif name in ("p", "blockquote"):
                blocks.append(squash(inline(child)))
            else:
                walk(child)
        if squash(loose):
            blocks.append(squash(loose))

    walk(node)
    return "\n\n".join(b for b in blocks if b.strip())


def extract(page: Page) -> PageInfo:
    url = page.final_url or page.url
    soup = BeautifulSoup(page.text, "lxml")
    info = PageInfo(url=url)
    info.title = squash(soup.title.get_text()) if soup.title else ""
    info.site_name = _meta(soup, "og:site_name", "application-name")
    info.description = _meta(soup, "description", "og:description", "twitter:description")
    info.description_from = "meta" if info.description else ""
    info.noindex = "noindex" in _meta(soup, "robots").lower()
    info.lang = (soup.html.get("lang") or "")[:5] if soup.html else ""
    for link in soup.find_all("link", href=True):
        rel = " ".join(link.get("rel") or []).lower()
        if rel == "canonical":
            info.canonical = urljoin(url, link["href"])
        elif rel == "alternate" and link.get("type") == "text/markdown":
            info.markdown_url = urljoin(url, link["href"])
    if h1 := soup.find("h1"):
        info.heading = squash(h1.get_text(" "))
    for junk in soup.select(JUNK):
        junk.decompose()
    main = soup.find("main") or soup.find("article") or soup.body or soup
    info.anchors = _anchors(main)
    paragraphs = _paragraphs(main)
    info.first_text = shorten(paragraphs[0]) if paragraphs else ""
    info.body = to_markdown(main)
    return info


def short_title(info: PageInfo, site_name: str) -> str:
    """Page title without the site name that most sites add to it."""
    title = info.title or info.heading or info.url
    parts = [p for p in SEPARATORS.split(title) if p]
    kept = [p for p in parts if site_name and p.lower() != site_name.lower()]
    return squash((kept or parts or [title])[0]).replace("[", "(").replace("]", ")")
