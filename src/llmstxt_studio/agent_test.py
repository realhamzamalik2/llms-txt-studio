"""The Agent Test: can an agent pick the right page from llms.txt alone?

The spec suggests testing a file by asking an agent questions about the site. This module
turns that advice into a repeatable measurement that runs offline and costs nothing.

1. Open a sample of the linked pages and take the topics each page covers (its subheadings).
   A heading that several pages share, such as "Best sellers", is skipped: no page is the answer.
2. For each topic, rank every line of llms.txt with BM25, using only what the file says.
3. A topic counts as found when the right page is among the first three.

The questions come from the pages, not from llms.txt, so vague notes cannot score well.
An LLM can do the picking instead of BM25 when one is available.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass, field

from bs4 import BeautifulSoup

from .parser import Document, Link
from .text import plural, squash, tokenize

TOP = 3
PER_PAGE = 3
MIN_TOPICS = 10  # with fewer, one lucky pick moves the result too much to score it
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
GENERIC = re.compile(
    r"^(main contents?|skip to .*|"
    r"overview|introduction|intro|examples?|usage|summary|see also|next steps?|contents|"
    r"table of contents|on this page|getting started|installation|parameters?|options|notes?|"
    r"prerequisites|before you begin|references?|related.*|what's next|learn more|faq|contact.*|"
    r"more|resources|limitations|documentation index|was this .*|feedback)$",
    re.I,
)


@dataclass
class Question:
    topic: str
    expected: str
    expected_title: str
    line: int
    rank: int = 0  # 0 means the file gives no hint at all
    found: bool = False
    picked: str = ""  # what came first
    missing_words: list[str] = field(default_factory=list)


@dataclass
class AgentTestResult:
    method: str = "BM25"
    questions: list[Question] = field(default_factory=list)
    pages: int = 0
    repeated: list[str] = field(default_factory=list)  # skipped, several pages have them
    counted: bool = True  # False when there are too few topics for a fair score
    caution: str = ""

    @property
    def found(self) -> int:
        return sum(q.found for q in self.questions)

    @property
    def found_rate(self) -> float:
        return self.found / len(self.questions) if self.questions else 0.0


def shared_topics(pages: list[tuple]) -> dict[str, str]:
    """Headings found on more than one page, lower case to original. They fit no single page."""
    seen: dict[str, tuple[str, set[str]]] = {}
    for link, page in pages:
        for topic in page_topics(page.text, page.is_html, "", limit=0):
            seen.setdefault(topic.lower(), (topic, set()))[1].add(link.url.split("#")[0])
    return {key: topic for key, (topic, urls) in seen.items() if len(urls) > 1}


def page_topics(
    text: str,
    is_html: bool,
    title: str,
    limit: int = PER_PAGE,
    skip: Collection[str] = (),
) -> list[str]:
    """Subheadings that say something the link name does not already say. 0 means no limit."""
    if is_html:
        soup = BeautifulSoup(text, "lxml")
        for junk in soup.select("nav, header, footer, aside, script, style"):
            junk.decompose()
        heads = [h.get_text(" ", strip=True) for h in soup.select("h2, h3")]
    else:
        body = re.sub(r"^(```|~~~).*?^\1", "", text, flags=re.S | re.M)
        heads = re.findall(r"^#{2,3}\s+(.+?)\s*#*$", body, re.M)
    known = set(tokenize(title))
    topics: list[str] = []
    for head in heads:
        head = LINK.sub(r"\1", head)
        head = re.sub(r"\{#.*?\}|<[^>]+>|(?<!\\)[`*]", "", head)
        if not is_html:  # Markdown writes parse_llms_txt as parse\_llms\_txt
            head = re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", head)
            head = LINK.sub(r"\1", head)  # uv writes \[[name](#x)\](#x)
        head = squash(head).strip("# ")
        words = set(tokenize(head))
        if len(words) < 2 or words <= known or GENERIC.match(head) or len(head) > 90:
            continue
        if head not in topics and head.lower() not in skip:
            topics.append(head)
    if limit and len(topics) > limit:
        step = len(topics) / limit
        topics = [topics[int(i * step)] for i in range(limit)]
    return topics


class Ranker:
    """BM25 over the lines of one llms.txt file."""

    def __init__(self, links: list[Link], use_notes: bool = True):
        self.links = links
        self.docs = [
            Counter(tokenize(f"{x.section} {x.title} {x.title} {x.note if use_notes else ''}"))
            for x in links
        ]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.mean = (sum(self.lengths) / len(links) or 1.0) if links else 1.0
        self.df = Counter(word for doc in self.docs for word in doc)

    def scores(self, query: str) -> list[float]:
        total = len(self.docs)
        out = [0.0] * total
        for word in set(tokenize(query)):
            if word not in self.df:
                continue
            idf = math.log(1 + (total - self.df[word] + 0.5) / (self.df[word] + 0.5))
            for i, doc in enumerate(self.docs):
                if tf := doc[word]:
                    norm = 1.2 * (0.25 + 0.75 * self.lengths[i] / self.mean)
                    out[i] += idf * tf * 2.2 / (tf + norm)
        return out


def _rank(ranker: Ranker, topic: str, target: str) -> tuple[int, str]:
    """Position of the target. Ties count against the file, so luck never helps."""
    scores = ranker.scores(topic)
    best: dict[str, float] = {}
    for link, score in zip(ranker.links, scores, strict=True):
        url = link.url.split("#")[0]
        best[url] = max(best.get(url, 0.0), score)
    first = max(range(len(scores)), key=scores.__getitem__)
    picked = ranker.links[first].title if scores[first] > 0 else ""
    mine = best.get(target, 0.0)
    if mine <= 0:
        return 0, picked
    return sum(score >= mine for score in best.values()), picked


def _is_wanted(url: str, wanted: str) -> bool:
    """People write a full address or a part of the path, such as /help/returns."""
    if "://" in wanted:
        return url == wanted
    return bool(wanted) and wanted in "/" + url.split("/", 3)[-1]


def run_agent_test(
    doc: Document,
    pages: list[tuple],
    questions: list[tuple[str, str]] | None = None,
    llm=None,
    use_notes: bool = True,
) -> AgentTestResult:
    links = doc.links
    result = AgentTestResult(method=llm.name if llm else "BM25")
    todo: list[tuple[str, Link | str]] = []
    for topic, wanted in questions or []:
        match = next((x for x in links if _is_wanted(x.url, wanted)), None)
        todo.append((topic, match or wanted))
    if not questions:
        shared = shared_topics(pages)
        result.repeated = list(shared.values())
        for link, page in pages:
            topics = page_topics(page.text, page.is_html, link.title, skip=shared)
            result.pages += bool(topics)
            todo += [(topic, link) for topic in topics]
        if len(todo) < MIN_TOPICS:
            result.counted = False
            result.caution = (
                f"Only {plural(len(todo), 'topic', 'topics')} could be tested, "
                "too few for a fair result, so this test is not part of the score."
            )
    ranker = Ranker(links, use_notes)
    for topic, link in todo:
        if isinstance(link, str):
            result.questions.append(Question(topic, link, "a page that is not in the file", 0))
            continue
        target = link.url.split("#")[0]
        if llm:
            picks = [i for i in llm.pick(topic, links) if 0 <= i < len(links)]
            urls = [links[i].url.split("#")[0] for i in picks]
            rank = urls.index(target) + 1 if target in urls else 0
            picked = links[picks[0]].title if urls else ""
        else:
            rank, picked = _rank(ranker, topic, target)
        found = 0 < rank <= TOP
        missing: list[str] = []
        if not found:
            here = set(tokenize(f"{link.section} {link.title} {link.note}"))
            missing = [
                w
                for w in dict.fromkeys(re.findall(r"\w[\w.-]*", topic.lower()))
                if (t := tokenize(w)) and not set(t) <= here
            ][:4]
        result.questions.append(
            Question(topic, target, link.title, link.line, rank, found, picked, missing)
        )
    return result
