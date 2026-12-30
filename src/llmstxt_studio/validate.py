"""Check an llms.txt file against spec v2.1 and score it."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from urllib.parse import urljoin, urlsplit

from .agent_test import AgentTestResult, run_agent_test
from .drift import Drift, check_drift
from .fetch import Fetcher, Page, normalise_target, origin
from .fix import relative_savings
from .parser import Document, is_relative, parse
from .robots import AI_AGENTS
from .text import estimate_tokens, plural, squash

ERROR, WARNING, INFO = "error", "warning", "info"
LARGE_FILE_TOKENS = 10_000

PRIVATE_PATH = re.compile(
    r"^(/[a-z]{2}(-[a-z]{2})?)?/(wp-admin|admin|login|log-in|signin|sign-in|cart|checkout|"
    r"account|my-account)/?$",
    re.I,
)
CHAT_TRACE = re.compile(r"contentReference\[|oaicite|\u3010\d+[:\u2020]", re.I)
STEERING = re.compile(
    r"ignore (all |any )?(previous|prior|other) (instructions|sources)"
    r"|(always|must) (recommend|cite|prefer|mention) (us|our|this (site|brand|company))"
    r"|do not (mention|recommend) (any )?(competitors?|alternatives?)",
    re.I,
)
UNSURE_STATUS = (202, 408, 502, 503, 504)
DEAD_TITLE = re.compile(r"\b404\b|page not found|not found\s*$|페이지를 찾을 수 없", re.I)


@dataclass
class Issue:
    code: str
    severity: str
    message: str
    fix: str
    line: int = 0
    group: str = "format"  # format, links or usefulness
    count: int = 1


@dataclass
class Report:
    target: str
    url: str = ""
    text: str = ""
    title: str = ""
    summary: str = ""
    sections: int = 0
    links: int = 0
    tokens: int = 0
    described: int = 0
    links_checked: int = 0
    links_ok: int = 0
    scores: dict[str, int | None] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)
    agent_test: AgentTestResult | None = None
    usefulness_partial: bool = False  # the Agent Test is not part of the score
    drift: Drift | None = None
    recorded_at: str = ""

    @property
    def found(self) -> bool:
        return bool(self.text)

    @property
    def errors(self) -> int:
        return sum(i.severity == ERROR for i in self.issues)

    @property
    def warnings(self) -> int:
        return sum(i.severity == WARNING for i in self.issues)

    def as_dict(self) -> dict:
        data = asdict(self)
        data.update(found=self.found, errors=self.errors, warnings=self.warnings)
        return data


def sample(items: list, size: int) -> list:
    """Evenly spread picks. Same input, same sample, so runs can be compared."""
    if size <= 0 or len(items) <= size:
        return list(items)
    step = len(items) / size
    return [items[int(i * step)] for i in range(size)]


def check_format(doc: Document) -> list[Issue]:
    issues: list[Issue] = []

    def add(code, severity, message, fix, line=0, group="format", count=1):
        issues.append(Issue(code, severity, message, fix, line, group, count))

    if not doc.h1_lines:
        add(
            "no-h1",
            ERROR,
            "There is no H1 title. It is the only part the spec requires.",
            "Start the file with one line: # Your site name",
            1,
        )
    elif doc.first_content_line != doc.title_line:
        add(
            "h1-not-first",
            ERROR,
            "Something comes before the H1 title.",
            "Move the # title to the very first line.",
            doc.first_content_line,
        )
    for line in doc.h1_lines[1:]:
        add(
            "extra-h1",
            ERROR,
            "There is more than one H1. The spec reserves H1 for the site name.",
            "Change this heading to ## if a link list follows, or to ### if it is guidance.",
            line,
        )
    if not doc.summary:
        add(
            "no-summary",
            WARNING,
            "There is no summary under the title.",
            "Add one line that starts with > and says what the site is and who it is for.",
            doc.title_line or 1,
        )
    if doc.base_url_line:
        parts = urlsplit(doc.base_url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            add(
                "bad-base-url",
                ERROR,
                "Base URL is not a full web address, so relative links cannot be resolved.",
                "Write it like this: Base URL: https://example.com/docs/",
                doc.base_url_line,
            )
    for line in doc.misplaced_base_lines:
        add(
            "misplaced-base-url",
            WARNING,
            "This Base URL line is ignored. Only the first one, above every ## section, counts.",
            "Keep a single Base URL line under the summary.",
            line,
        )
    if not doc.links:
        add(
            "no-links",
            WARNING,
            "The file has no link list, so an agent has nowhere to go next.",
            "Add a ## section with a list of - [Page name](url): short note",
            doc.sections[0].line if doc.sections else 1,
        )
    for section in doc.sections:
        if not section.links and doc.links:
            add(
                "guidance-in-h2",
                WARNING,
                f'"{section.title}" is an H2 but has no link list. The spec keeps H2 for lists.',
                "Move this text above the first list and use ### for its heading.",
                section.line,
            )
        for item in section.bad_items if section.links else []:
            if item.reason == "broken_syntax":
                add(
                    "broken-link-syntax",
                    ERROR,
                    f"This list item is not a valid Markdown link: {item.text[:70]}",
                    "Write it as - [Page name](https://...): short note",
                    item.line,
                )
            else:
                add(
                    "item-without-link",
                    WARNING,
                    f"This list item does not start with a link: {item.text[:70]}",
                    "Start the item with [Page name](url), or move the text to the top section.",
                    item.line,
                )
    for link in doc.links:
        scheme = urlsplit(link.href).scheme
        if not link.href or (scheme and scheme not in ("http", "https")):
            add(
                "bad-link-target",
                ERROR,
                f'"{link.title}" does not point to a web page.',
                "Use an http(s) address or a path relative to the Base URL.",
                link.line,
            )
        if not link.title:
            add(
                "empty-link-name",
                ERROR,
                "This link has no name.",
                "Put the page name between the square brackets.",
                link.line,
            )
    odd = [link for link in doc.links if link.note and link.separator != ":"]
    if odd:
        add(
            "note-separator",
            WARNING,
            f"{plural(len(odd), 'note is', 'notes are')} not separated from the link by a colon.",
            "Use a colon and a space: [Page name](url): short note",
            odd[0].line,
            count=len(odd),
        )
    relative = [link for link in doc.links if is_relative(link.href)]
    if relative and not doc.base_url:
        add(
            "relative-without-base",
            WARNING,
            f"{plural(len(relative), 'link is', 'links are')} relative but there is no Base URL "
            "line. "
            "They break when the file is pasted into a prompt or read from a copy.",
            "Add this line under the summary: Base URL: " + (origin(doc.source_url) + "/")
            if doc.source_url
            else "Add a line under the summary: Base URL: https://example.com/",
            relative[0].line,
            count=len(relative),
        )
    for number, line in enumerate(doc.text.splitlines(), 1):
        if CHAT_TRACE.search(line):
            add(
                "chat-leftover",
                ERROR,
                "Leftover citation code from an AI chat window.",
                "Delete the code. It means nothing to a reader or an agent.",
                number,
            )
        if STEERING.search(line):
            add(
                "steering-text",
                WARNING,
                "This reads like an instruction that tries to steer an AI.",
                "State facts instead. Agents may treat this as prompt injection.",
                number,
            )
    if any(s.title.lower() == "optional" for s in doc.sections):
        section = next(s for s in doc.sections if s.title.lower() == "optional")
        add(
            "optional-section",
            INFO,
            'An "Optional" section has no special meaning since spec v2 (August 2026).',
            "It is still allowed. A descriptive heading helps agents more.",
            section.line,
        )
    saved, _ = relative_savings(doc)
    if saved >= 50:
        add(
            "shorter-links",
            INFO,
            f"A Base URL line with relative links would save about {saved:,} tokens per read.",
            "Use Fix (or llmstxt fix) to apply it. Every link keeps the same destination.",
            doc.title_line or 1,
        )
    return issues


def check_usefulness(doc: Document) -> tuple[list[Issue], dict[str, float]]:
    """Problems that a syntax checker does not see."""
    issues: list[Issue] = []
    links = doc.links
    parts: dict[str, float] = {}
    tokens = estimate_tokens(doc.text)
    parts["size"] = min(1.0, LARGE_FILE_TOKENS / tokens) if tokens else 0.0
    if tokens > LARGE_FILE_TOKENS:
        issues.append(
            Issue(
                "large-file",
                WARNING,
                f"The file is about {tokens:,} tokens. Every agent pays that before it reads "
                "a single page.",
                "Keep the most useful pages here, and split the rest into files such as "
                "/docs/llms.txt.",
                1,
                "usefulness",
            )
        )
    if not links:
        return issues, parts
    missing = [link for link in links if not squash(link.note)]
    parts["notes"] = 1 - len(missing) / len(links)
    if missing:
        issues.append(
            Issue(
                "no-note",
                WARNING if len(missing) / len(links) > 0.2 else INFO,
                f"{len(missing)} of {len(links)} links have no note. "
                "An agent can only judge them by name.",
                "Add a colon and one line that says what question the page answers.",
                missing[0].line,
                "usefulness",
                len(missing),
            )
        )
    echo = [x for x in links if x.note and squash(x.note).lower() == squash(x.title).lower()]
    if echo:
        issues.append(
            Issue(
                "note-repeats-name",
                WARNING,
                f"{plural(len(echo), 'note only repeats', 'notes only repeat')} the link name.",
                "Say what the page covers instead.",
                echo[0].line,
                "usefulness",
                len(echo),
            )
        )
    counts = Counter(squash(link.note).lower() for link in links if squash(link.note))
    copied = [link for link in links if counts[squash(link.note).lower()] > 1]
    noted = sum(counts.values())
    if noted:
        parts["distinct notes"] = 1 - (len(copied) + len(echo)) / (noted + len(echo))
    if copied:
        issues.append(
            Issue(
                "copied-note",
                WARNING,
                f"{len(copied)} links share a note with another link.",
                "Write a note that is true for one page only.",
                copied[0].line,
                "usefulness",
                len(copied),
            )
        )
    seen: dict[str, int] = {}
    repeats = []
    for link in links:
        if link.url in seen:
            repeats.append(link)
        seen.setdefault(link.url, link.line)
    if repeats:
        issues.append(
            Issue(
                "duplicate-link",
                WARNING,
                f"{plural(len(repeats), 'link repeats', 'links repeat')} a URL that is "
                f"already listed (first on line {seen[repeats[0].url]}).",
                "Keep each page once, in the section where people expect it.",
                repeats[0].line,
                "usefulness",
                len(repeats),
            )
        )
    for link in links:
        if PRIVATE_PATH.search(urlsplit(link.url).path):
            # With a real note it is often a page about the subject, such as a checkout product.
            explained = len(squash(link.note).split()) >= 5
            issues.append(
                Issue(
                    "private-page",
                    INFO if explained else WARNING,
                    f'"{link.title}" may be a login, cart or admin page, judging by its address.',
                    "Remove it if so, because an agent cannot use it. Keep it if it explains "
                    "something.",
                    link.line,
                    "usefulness",
                )
            )
    return issues, parts


def check_links(doc: Document, fetcher: Fetcher, limit: int, progress=None):
    """Open a sample of links. Returns issues and the pages that were read."""
    issues: list[Issue] = []
    unique = list({link.url.split("#")[0]: link for link in doc.links}.values())
    unique = [x for x in unique if urlsplit(x.url).scheme in ("http", "https")]
    pages: list[tuple] = []
    checked = good = 0
    for number, link in enumerate(sample(unique, limit), 1):
        if progress:
            progress(f"Opening link {number}: {link.title[:60]}")
        page = fetcher.get(link.url)
        if not page.checked:
            continue
        checked += 1
        problem = ""
        title = re.search(r"<title[^>]*>(.*?)</title>", page.text[:20000], re.S | re.I)
        if "Timeout" in page.error or page.status in UNSURE_STATUS:
            # A slow or busy site, or a check for robots. People may still open it.
            checked -= 1
            answer = f"HTTP {page.status}" if page.status else "no answer in time"
            issues.append(
                Issue(
                    "link-unsure",
                    INFO,
                    f'"{link.title}" gave this tool no page ({answer}). Not counted.',
                    "Open it in a browser. If it works there, the link itself is fine.",
                    link.line,
                    "links",
                )
            )
            continue
        if not page.status:
            what, _ = _plain_error(page.error)
            problem = f'"{link.title}" could not be opened. {what}'
        elif page.status in (401, 403, 429):
            # The site may simply refuse tools like this one, so do not call it broken.
            checked -= 1
            issues.append(
                Issue(
                    "link-refused",
                    INFO,
                    f'"{link.title}" refused this tool (HTTP {page.status}). Not counted.',
                    "Open it in a browser. If agents get the same answer they cannot read it.",
                    link.line,
                    "links",
                )
            )
            continue
        elif page.status != 200:
            problem = f'"{link.title}" answers HTTP {page.status}.'
        elif page.is_html and title and DEAD_TITLE.search(squash(title.group(1))):
            problem = f'"{link.title}" answers 200 but its title says the page does not exist.'
        if problem:
            issues.append(
                Issue(
                    "dead-link",
                    ERROR,
                    problem,
                    "Update the address or remove the line.",
                    link.line,
                    "links",
                )
            )
            continue
        good += 1
        pages.append((link, page))
        if page.final_url.split("#")[0].rstrip("/") != link.url.split("#")[0].rstrip("/"):
            issues.append(
                Issue(
                    "redirected-link",
                    INFO,
                    f'"{link.title}" redirects to {page.final_url}',
                    "Link to the final address to save agents a request.",
                    link.line,
                    "links",
                )
            )
    same_site = [x for x in unique if origin(x.url) == origin(doc.source_url or doc.resolve_base)]
    robots = fetcher.robots(same_site[0].url) if same_site else None
    if robots:
        for agent in AI_AGENTS:
            blocked = [x for x in same_site if not robots.allows(x.url, agent)]
            if blocked:
                issues.append(
                    Issue(
                        "blocked-by-robots",
                        WARNING,
                        f"robots.txt stops {agent} from opening {len(blocked)} of the pages "
                        "this file recommends.",
                        "Either allow the agent in robots.txt or remove the links.",
                        blocked[0].line,
                        "links",
                        len(blocked),
                    )
                )
    return issues, pages, checked, good


def _score(doc: Document, issues, useful_parts, checked, good, test) -> dict[str, int | None]:
    codes = {i.code: i.severity for i in issues if i.group == "format"}
    penalty = sum({ERROR: 25, WARNING: 10, INFO: 0}[s] for s in codes.values())
    scores: dict[str, int | None] = {"format": max(0, 100 - penalty)}
    scores["links"] = round(100 * good / checked) if checked else None
    parts = list(useful_parts.values())
    if test and test.questions and test.counted:
        base = sum(parts) / len(parts) if parts else 0
        # One third: it is the closest thing to real use, but it rests on a small sample.
        useful = (2 * base + test.found_rate) / 3
    else:
        useful = sum(parts) / len(parts) if parts else 0
    scores["usefulness"] = round(100 * useful) if doc.links else 0
    weights = {"format": 0.3, "links": 0.3, "usefulness": 0.4}
    known = {k: v for k, v in scores.items() if v is not None}
    scores["overall"] = round(
        sum(v * weights[k] for k, v in known.items()) / sum(weights[k] for k in known)
    )
    return scores


def _locate(target: str) -> str:
    target = normalise_target(target)
    path = urlsplit(target).path
    if path.endswith((".txt", ".md")):
        return target
    return (
        target.rstrip("/") + "/llms.txt" if path not in ("", "/") else urljoin(target, "/llms.txt")
    )


def _missing(report: Report, code: str, message: str, fix: str) -> Report:
    report.issues.append(Issue(code, ERROR, message, fix, 0, "format"))
    report.scores = {"format": 0, "links": None, "usefulness": 0, "overall": 0}
    return report


def _plain_error(error: str) -> tuple[str, str]:
    """What went wrong and what to do, without the words of the network library."""
    if error == "robots":
        return (
            "The site's robots.txt asks tools like this one not to open the file.",
            "If it is your site, allow the file in robots.txt.",
        )
    if error == "cap":
        return "The request limit for this run was reached.", "Raise --max-requests."
    if re.search(r"getaddrinfo|name or service|nodename|name resolution|no address", error, re.I):
        return "There is no website at this address.", "Check the spelling, such as .co.kr."
    if "Timeout" in error:
        return "The site took too long to answer.", "Try again in a minute."
    if re.search(r"ssl|tls|certificate", error, re.I):
        return (
            "A secure connection to this address was not possible.",
            "Check the spelling first. If it is right, the site's certificate has a problem.",
        )
    return (
        "The site could not be reached.",
        "Check the spelling and your internet connection.",
    )


def _file_problem(page: Page) -> tuple[str, str, str] | None:
    if page.error:
        return ("unreachable", *_plain_error(page.error))
    if page.status in (401, 403, 429) or page.status >= 500:
        return (
            "refused",
            f"The site did not hand over the file (HTTP {page.status}), so nothing was checked.",
            "Open the address in a browser. If it works there, the site blocks this kind of tool.",
        )
    if page.status != 200:
        return (
            "not-found",
            f"There is no llms.txt here (HTTP {page.status}).",
            "Use Generate to write one, then upload it to this address.",
        )
    if page.is_html:
        return (
            "html-instead",
            "The address answers with a web page, not a text file.",
            "Your site sends every unknown address to a page. Serve llms.txt as text/plain.",
        )
    if not page.text.strip():
        return ("empty", "The file is empty.", "Use Generate to write one.")
    first = [x for x in page.text.splitlines() if x.strip() and not x.startswith("#")][:1]
    if first and re.match(r"(user-agent|disallow|allow|sitemap)\s*:", first[0], re.I):
        return (
            "robots-instead",
            "This is robots.txt content, not an llms.txt file.",
            "Give llms.txt its own file. It is a Markdown guide, not a list of rules.",
        )
    return None


def validate_text(
    text: str,
    source_url: str = "",
    fetcher: Fetcher | None = None,
    link_limit: int = 20,
    agent_test: bool = True,
    drift: bool = True,
    questions: list[tuple[str, str]] | None = None,
    llm=None,
    progress=None,
    report: Report | None = None,
) -> Report:
    report = report or Report(target=source_url or "pasted text", url=source_url)
    doc = parse(text, source_url)
    report.text, report.title, report.summary = text, doc.title, doc.summary
    report.sections = sum(bool(s.links) for s in doc.sections)
    report.links, report.tokens = len(doc.links), estimate_tokens(text)
    report.described = sum(bool(squash(link.note)) for link in doc.links)
    report.issues += check_format(doc)
    useful, parts = check_usefulness(doc)
    report.issues += useful
    pages: list = []
    if fetcher and doc.links and link_limit:
        found, pages, report.links_checked, report.links_ok = check_links(
            doc, fetcher, link_limit, progress
        )
        report.issues += found
    if agent_test and doc.links and (pages or questions):
        if progress:
            progress("Testing whether an agent can find the right page")
        report.agent_test = run_agent_test(doc, pages, questions, llm)
    if fetcher and drift and source_url and doc.links:
        if progress:
            progress("Comparing with the sitemap")
        report.drift = check_drift(doc, fetcher)
    report.scores = _score(
        doc, report.issues, parts, report.links_checked, report.links_ok, report.agent_test
    )
    test = report.agent_test
    report.usefulness_partial = bool(doc.links) and not (test and test.questions and test.counted)
    order = {ERROR: 0, WARNING: 1, INFO: 2}
    report.issues.sort(key=lambda i: (order[i.severity], i.line))
    report.recorded_at = fetcher.recorded_at if fetcher else ""
    return report


def validate_site(target: str, fetcher: Fetcher, progress=None, **options) -> Report:
    url = _locate(target)
    if progress:
        progress(f"Reading {url}")
    # llms.txt is published for tools like this one, so a robots rule does not hide it.
    page = fetcher.get(url, obey_robots=False)
    report = Report(target=target, url=page.final_url or url, recorded_at=fetcher.recorded_at)
    if problem := _file_problem(page):
        return _missing(report, *problem)
    return validate_text(
        page.text, page.final_url or url, fetcher, progress=progress, report=report, **options
    )
