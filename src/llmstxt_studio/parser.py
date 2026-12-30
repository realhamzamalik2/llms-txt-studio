"""Parse llms.txt into a document that remembers the line number of every part."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from markdown_it import MarkdownIt

BASE_URL_LINE = re.compile(r"^\s*Base URL:\s*(\S+)\s*$", re.I)
_MD = MarkdownIt("commonmark")


@dataclass
class Link:
    title: str
    href: str
    url: str  # absolute, after resolving against the base
    note: str
    line: int
    section: str = ""
    separator: str = ":"  # what the author put between the link and the note


@dataclass
class BadItem:
    line: int
    text: str
    reason: str  # "no_link" or "broken_syntax"


@dataclass
class Section:
    title: str
    line: int
    level: int = 2
    links: list[Link] = field(default_factory=list)
    bad_items: list[BadItem] = field(default_factory=list)
    summary: str = ""
    has_other_content: bool = False


@dataclass
class Document:
    text: str
    source_url: str = ""
    title: str = ""
    title_line: int = 0
    h1_lines: list[int] = field(default_factory=list)
    first_content_line: int = 0
    summary: str = ""
    summary_line: int = 0
    base_url: str = ""
    base_url_line: int = 0
    misplaced_base_lines: list[int] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)

    @property
    def links(self) -> list[Link]:
        return [link for section in self.sections for link in section.links]

    @property
    def resolve_base(self) -> str:
        return self.base_url or self.source_url


def is_relative(href: str) -> bool:
    parts = urlsplit(href)
    return not parts.scheme and not parts.netloc


def _inline_text(tokens) -> str:
    return "".join(
        "\n" if t.type in ("softbreak", "hardbreak") else t.content
        for t in tokens
        if t.type in ("text", "code_inline", "softbreak", "hardbreak")
    )


def _read_item(inline, line: int, base: str, section: str) -> Link | BadItem:
    """One list item. A valid one starts with a Markdown link."""
    kids = [t for t in inline.children or [] if not (t.type == "text" and not t.content.strip())]
    while kids and kids[0].type in ("strong_open", "em_open"):
        kids = kids[1:]
    raw = inline.content.strip()
    if not kids or kids[0].type != "link_open":
        broken = re.match(r"^(\*\*)?\[[^\]]*\]\s*\(?", raw) or re.match(r"^<?https?://\S+", raw)
        return BadItem(line, raw, "broken_syntax" if broken else "no_link")
    end = next(i for i, t in enumerate(kids) if t.type == "link_close")
    href = str(kids[0].attrs.get("href", ""))
    title = _inline_text(kids[1:end]).strip()
    rest = _inline_text(kids[end + 1 :]).strip()
    match = re.match(r"^(:|\s*[-\u2013\u2014|]+(?=\s)|\uff1a)\s*", rest)
    separator = match.group(1).strip() if match else (":" if not rest else "")
    note = rest[match.end() :] if match else rest
    return Link(title, href, urljoin(base, href) if base else href, note, line, section, separator)


def parse(text: str, source_url: str = "") -> Document:
    doc = Document(text=text, source_url=source_url)
    text = text.removeprefix("\ufeff")
    tokens = _MD.parse(text)
    lines = text.splitlines()

    # The base line has to be known before any link can be resolved.
    first_h2 = next(
        (t.map[0] for t in tokens if t.type == "heading_open" and t.tag == "h2" and t.map),
        len(lines),
    )
    for token in tokens:
        if token.type != "inline" or not token.map:
            continue
        for offset, content in enumerate(token.content.splitlines()):
            if found := BASE_URL_LINE.match(content):
                number = token.map[0] + offset
                if number < first_h2 and not doc.base_url:
                    doc.base_url = found.group(1).strip("<>").rstrip("/") + "/"
                    doc.base_url_line = number + 1
                else:
                    doc.misplaced_base_lines.append(number + 1)

    current: Section | None = None
    item_open = False
    for i, token in enumerate(tokens):
        line = token.map[0] + 1 if token.map else 0
        if token.map and not doc.first_content_line:
            doc.first_content_line = line
        if token.type == "heading_open":
            heading = _inline_text(tokens[i + 1].children or []).strip()
            if token.tag == "h1":
                doc.h1_lines.append(line)
                if not doc.title_line:
                    doc.title, doc.title_line = heading, line
            elif token.tag == "h2":
                current = Section(heading, line)
                doc.sections.append(current)
        elif token.type == "blockquote_open" and current is None and not doc.summary_line:
            quoted = next(t for t in tokens[i:] if t.type in ("inline", "blockquote_close"))
            doc.summary = _inline_text(quoted.children or []).strip()
            doc.summary_line = line
        elif token.type == "list_item_open":
            item_open = True
        elif token.type == "inline" and current is None:
            item_open = False
        elif token.type == "inline":
            if item_open:
                item = _read_item(token, line, doc.resolve_base, current.title)
                # "- Tutorials" with an indented list below it is a group name, not a mistake.
                is_group = i + 2 < len(tokens) and tokens[i + 2].type.endswith("list_open")
                if isinstance(item, Link):
                    current.links.append(item)
                elif not is_group:
                    current.bad_items.append(item)
                item_open = False
            elif tokens[i - 1].type == "paragraph_open" and token.level == 1:
                if not current.links and not current.summary:
                    current.summary = _inline_text(token.children or []).strip()
                else:
                    current.has_other_content = True
    return doc
