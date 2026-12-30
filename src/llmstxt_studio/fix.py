"""Safe, mechanical repairs. No link ever changes its destination."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from .parser import Document, is_relative, parse
from .text import estimate_tokens, plural

CHAT_CODE = re.compile(r"\s*:?contentReference\[[^\]]*\](\{[^}]*\})?")


@dataclass
class FixResult:
    text: str
    changes: list[str] = field(default_factory=list)
    tokens_before: int = 0
    tokens_after: int = 0


def _tail(url: str, base: str) -> str:
    """The relative form of url, or an empty string when it is not safe to shorten."""
    if not url.startswith(base) or len(url) == len(base):
        return ""
    tail = url[len(base) :]
    if ":" in tail.split("/")[0] or tail.startswith(("/", "?", "#")):
        return ""
    return tail if urljoin(base, tail) == url else ""


def _best_base(doc: Document) -> str:
    """The folder that removes the most characters over all links."""
    if doc.base_url:
        return doc.base_url
    urls = [link.url for link in doc.links if urlsplit(link.url).scheme in ("http", "https")]
    if not urls:
        return ""
    folders: Counter[str] = Counter()
    for url in urls:
        parts = urlsplit(url)
        folder = f"{parts.scheme}://{parts.netloc}/"
        folders[folder] += 0
        for step in parts.path.strip("/").split("/")[:-1]:
            folder += step + "/"
            folders[folder] += 0
    for folder in folders:
        folders[folder] = sum(len(folder) for url in urls if _tail(url, folder))
    return max(folders, key=lambda f: (folders[f], -len(f)))


def _shorten_links(doc: Document) -> tuple[str, str, int]:
    """Text with relative links, the base that was used, and how many links changed."""
    base = _best_base(doc)
    if not base:
        return doc.text, "", 0
    lines = doc.text.split("\n")
    changed = 0
    # Relative links that are already there must keep working under the new base.
    for link in doc.links:
        tail = _tail(link.url, base)
        new = tail or (link.url if is_relative(link.href) else "")
        if not new or new == link.href or not link.url.startswith("http"):
            continue
        row = link.line - 1
        updated = lines[row].replace(f"({link.href})", f"({new})", 1)
        if updated != lines[row]:
            lines[row] = updated
            changed += 1
    if not doc.base_url and (changed or any(is_relative(x.href) for x in doc.links)):
        at = _after_summary(doc, lines)
        lines[at:at] = ["", f"Base URL: {base}"]
    return "\n".join(lines), base, changed


def _after_summary(doc: Document, lines: list[str]) -> int:
    at = doc.summary_line or doc.title_line
    if doc.summary_line:
        while at < len(lines) and lines[at].lstrip().startswith(">"):
            at += 1
    return at


def _same_links(before: Document, after: Document) -> bool:
    return [x.url for x in before.links] == [x.url for x in after.links]


def relative_savings(doc: Document) -> tuple[int, str]:
    """Tokens saved per read by moving to a Base URL line."""
    if doc.base_url or not doc.links or not doc.title_line:
        return 0, ""
    text, base, _ = _shorten_links(doc)
    if not _same_links(doc, parse(text, doc.source_url)):
        return 0, ""
    return estimate_tokens(doc.text) - estimate_tokens(text), base


def fix_text(text: str, source_url: str = "") -> FixResult:
    result = FixResult(text, tokens_before=estimate_tokens(text))
    text = text.replace("\r\n", "\n")

    cleaned = CHAT_CODE.sub("", text)
    if cleaned != text:
        result.changes.append("Removed leftover AI chat citation codes")
        text = cleaned

    doc = parse(text, source_url)
    lines = text.split("\n")
    colons = bare = 0
    for section in doc.sections:
        for link in section.links:
            if link.note and link.separator != ":":
                row = link.line - 1
                new = re.sub(
                    r"(\]\([^)\s]*\))\s*(?:[-\u2013\u2014|]+|\uff1a)?\s*(?=\S)",
                    r"\1: ",
                    lines[row],
                    count=1,
                )
                colons += new != lines[row]
                lines[row] = new
        for item in section.bad_items:
            found = re.match(r"^(\s*[-*+]\s+)<?(https?://[^\s>]+)>?\s*(.*)$", lines[item.line - 1])
            if found and section.links:
                url = found.group(2)
                name = urlsplit(url).path.strip("/").split("/")[-1] or urlsplit(url).netloc
                name = re.sub(r"\.\w+$", "", name).replace("-", " ").replace("_", " ").capitalize()
                note = found.group(3).lstrip(":- ")
                lines[item.line - 1] = f"{found.group(1)}[{name}]({url})" + (
                    f": {note}" if note else ""
                )
                bare += 1
    if colons:
        result.changes.append(f"Put a colon before {plural(colons, 'note', 'notes')}")
    if bare:
        result.changes.append(f"Gave {plural(bare, 'plain URL', 'plain URLs')} a name")

    # Guidance sections above the first list belong in the top section, as H3.
    lowered = 0
    for section in doc.sections:
        if section.links or not doc.links:
            break
        row = section.line - 1
        if lines[row].startswith("## "):
            lines[row] = "#" + lines[row]
            lowered += 1
    if lowered:
        result.changes.append(
            f"Moved {plural(lowered, 'guidance heading', 'guidance headings')} from ## to ###"
        )

    doc = parse("\n".join(lines), source_url)
    seen: set[str] = set()
    drop: set[int] = set()
    for link in doc.links:
        one_line = not (link.line < len(lines) and re.match(r"\s+\S", lines[link.line]))
        if link.url in seen and one_line:
            drop.add(link.line - 1)
        seen.add(link.url)
    if drop:
        lines = [x for i, x in enumerate(lines) if i not in drop]
        result.changes.append(f"Removed {plural(len(drop), 'repeated link', 'repeated links')}")

    text = "\n".join(lines)
    doc = parse(text, source_url)
    if doc.title_line:
        shorter, base, count = _shorten_links(doc)
        smaller = estimate_tokens(shorter) < estimate_tokens(text)
        needed = not doc.base_url and any(is_relative(x.href) for x in doc.links)
        if (smaller or needed) and _same_links(doc, parse(shorter, source_url)):
            if not doc.base_url:
                result.changes.append(f"Added the line Base URL: {base}")
            if count:
                result.changes.append(f"Made {plural(count, 'link', 'links')} relative")
            text = shorter
    result.text, result.tokens_after = text, estimate_tokens(text)
    return result
