"""Fill in missing notes from the linked pages, so an agent has more than a name to go on.

A note names the first topics of the page. In the uv docs experiment (see README) this helped
more than quoting the opening sentence, and cost fewer tokens.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass

from .agent_test import page_topics, run_agent_test, shared_topics
from .describe import LLM, LLMError
from .extract import extract
from .fetch import Fetcher, Page
from .parser import parse
from .text import shorten, squash

TOPICS_IN_NOTE = 3
TOPICS_PER_PAGE = 10  # for the before and after check, so one huge page does not dominate
INDEX_HINT = re.compile(r"llms\.txt|documentation index|markdown version", re.I)


@dataclass
class NotesResult:
    text: str
    added: int = 0
    missing: int = 0  # links that still have no note
    message: str = ""
    # Agent Test on topics that the new notes do not quote, so the notes cannot cheat.
    topics: int = 0
    found_before: int = 0
    found_after: int = 0


def first_prose(markdown: str) -> str:
    """The first real sentence of a Markdown page. Skips headings, code, lists and callouts."""
    text = re.sub(r"\A---\n.*?\n---\n", "", markdown, flags=re.S)
    text = re.sub(r"^(```|~~~).*?^\1", "", text, flags=re.S | re.M)
    for block in re.split(r"\n\s*\n", text):
        block = block.strip()
        if not block or re.match(r"(#|>|[-*+] |\d+\. |\||!|:::|<|=)", block):
            continue
        block = re.sub(r"!?\[([^\]]*)\](\([^)]*\)|\[[^\]]*\])", r"\1", block)
        block = squash(re.sub(r"[`*]|(?<!\w)_|_(?!\w)", "", block))
        if len(block) >= 30 and not INDEX_HINT.search(block):
            return block
    return ""


def note_from_page(
    page: Page, name: str, llm: LLM | None = None, skip: Collection[str] = ()
) -> str:
    if page.is_html:
        info = extract(page)
        note, body = info.description or info.first_text, info.body
    else:
        note, body = first_prose(page.text), page.text
    topics = page_topics(page.text, page.is_html, name, limit=0, skip=skip)[:TOPICS_IN_NOTE]
    if len(topics) >= 2:
        note = "Covers " + ", ".join(t.rstrip(".:?!") for t in topics) + "."
    if llm and (better := llm.describe(name, body)):
        note = better
    note = re.sub(r"\s*:$", ".", shorten(note, 180))
    return "" if note.lower().rstrip(".") == name.lower() else note


def add_notes(
    text: str, source_url: str, fetcher: Fetcher, llm: LLM | None = None, progress=None
) -> NotesResult:
    """Only links without a note are touched. Notes people wrote stay as they are."""
    doc = parse(text, source_url)
    lines = text.split("\n")
    todo = [link for link in doc.links if not squash(link.note)]
    result = NotesResult(text)
    found: dict[int, str] = {}
    pages = []
    for number, link in enumerate(todo, 1):
        if progress:
            progress(f"Reading page {number} of {len(todo)}: {link.title[:60]}")
        page = fetcher.get(link.url)
        if page.ok:
            pages.append((link, page))
    shared = shared_topics(pages)
    for number, (link, page) in enumerate(pages, 1):
        if progress and llm:
            progress(f"Writing note {number} of {len(pages)}: {link.title[:60]}")
        try:
            note = note_from_page(page, link.title, llm, shared)
        except LLMError as exc:
            result.message, llm = f"{exc}. Used the page text instead.", None
            note = note_from_page(page, link.title, skip=shared)
        if note:
            found[link.line - 1] = note
    # A sentence that many pages open with describes none of them.
    counts = Counter(found.values())
    for row, note in found.items():
        if counts[note] == 1:
            lines[row] = lines[row].rstrip().rstrip(":") + f": {note}"
            result.added += 1
    result.text = "\n".join(lines)
    result.missing = len(todo) - result.added
    if progress:
        progress("Testing the file before and after")
    after = parse(result.text, source_url)
    new_notes = {link.url: link.note.lower() for link in after.links}
    held_out = [
        (topic, link.url)
        for link, page in pages
        for topic in page_topics(page.text, page.is_html, link.title, TOPICS_PER_PAGE, shared)
        if topic.lower().rstrip(".:?!") not in new_notes[link.url]
    ]
    if held_out:
        result.topics = len(held_out)
        result.found_before = run_agent_test(doc, [], held_out).found
        result.found_after = run_agent_test(after, [], held_out).found
    return result
