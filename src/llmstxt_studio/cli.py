"""Command line: llmstxt generate | validate | fix | notes | compare | web"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .compare import compare, read_targets
from .describe import LLMError, get_llm
from .fetch import Fetcher, SnapshotFetcher
from .fix import fix_text
from .generate import generate
from .notes import add_notes
from .report import leaderboard, markdown_report, to_json
from .validate import validate_site, validate_text


def _say(message: str) -> None:
    print(f"  {message}", file=sys.stderr)


def _write(path: str, text: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="utf-8", newline="\n")
    print(f"Saved {path}", file=sys.stderr)


def read_questions(path: str) -> list[tuple[str, str]]:
    """Lines such as: how do I cancel an order | /help/cancel"""
    rows = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        question, bar, wanted = line.rpartition("|")
        if not bar or not question.strip() or not wanted.strip():
            raise ValueError(f"{path} line {number}: write it as question | part of the right URL")
        rows.append((question.strip(), wanted.strip()))
    return rows


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="llmstxt", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    net = argparse.ArgumentParser(add_help=False)
    net.add_argument("--delay", type=float, default=0.5, help="seconds between requests to a site")
    net.add_argument("--max-requests", type=int, default=300, help="hard limit for one run")
    net.add_argument("--snapshot", action="append", help="replay recorded pages, no network")
    net.add_argument("--record", help="save every page of this run to a snapshot file")
    llm = argparse.ArgumentParser(add_help=False)
    llm.add_argument("--llm", choices=["none", "gemini", "ollama"], default="none")
    check = argparse.ArgumentParser(add_help=False)
    check.add_argument("--links", type=int, default=20, help="links to open, 0 to skip")
    check.add_argument("--json", help="save the full report as JSON")
    check.add_argument("--markdown", help="save the report as Markdown")

    p = sub.add_parser("generate", parents=[net, llm], help="write an llms.txt for a site")
    p.add_argument("site")
    p.add_argument("--max-pages", type=int, default=50)
    p.add_argument("--max-links", type=int, default=60)
    p.add_argument("--absolute", action="store_true", help="full URLs instead of a Base URL line")
    p.add_argument("--full", action="store_true", help="also write llms-full.txt")
    p.add_argument("-o", "--output", default="llms.txt")

    p = sub.add_parser("validate", parents=[net, llm, check], help="check a site or a local file")
    p.add_argument("target", help="site, llms.txt address or local file")
    p.add_argument("--site", default="", help="address a local file will be published at")
    p.add_argument("--questions", help="your own questions for the Agent Test")
    p.add_argument("--fail-under", type=int, default=0, help="exit 1 below this score, for CI")

    p = sub.add_parser("fix", help="repair a local file and move it to spec v2.1")
    p.add_argument("file")
    p.add_argument("--site", default="", help="address the file is published at")
    p.add_argument("-o", "--output", help="default: print the result")

    p = sub.add_parser("notes", parents=[net, llm], help="write notes for links that have none")
    p.add_argument("file")
    p.add_argument("--site", required=True, help="address the file is published at")
    p.add_argument("-o", "--output", help="default: print the result")

    p = sub.add_parser("compare", parents=[net, check], help="rank several sites")
    p.add_argument("file", help="text file with one site per line")

    p = sub.add_parser("web", parents=[net], help="open the local web app")
    p.add_argument("--port", type=int, default=8321)
    return parser


def _print_report(report) -> None:
    s = report.scores
    print(f"\n{report.url or report.target}")
    partial = " (without Agent Test)" if report.usefulness_partial else ""
    links = "not checked" if s["links"] is None else s["links"]
    print(
        f"  Overall {s['overall']}   Format {s['format']}   Links {links}   "
        f"Usefulness {s['usefulness']}{partial}"
    )
    print(f"  {report.links} links, about {report.tokens:,} tokens\n")
    for i in report.issues:
        where = f"line {i.line}" if i.line else "file"
        print(f"  {i.severity.upper():<8}{where:<10}{i.message}\n{'':20}{i.fix}")
    if t := report.agent_test:
        print(f"\n  Agent Test ({t.method}): {t.found} of {len(t.questions)} topics found")
        if t.caution:
            print(f"    {t.caution}")
        if t.repeated:
            names = ", ".join(t.repeated[:5])
            print(f"    skipped, on several pages: {names}")
        for q in [q for q in t.questions if not q.found][:5]:
            hint = f"   add: {', '.join(q.missing_words)}" if q.missing_words else ""
            print(f"    missed: {q.topic!r} is on {q.expected_title!r}{hint}")
    if d := report.drift:
        print(
            f"\n  Sitemap: {d.listed} of {d.sitemap_pages} pages listed, "
            f"{len(d.not_in_sitemap)} listed pages not in the sitemap"
        )


def _run(args) -> int:
    if args.command == "fix":
        source = Path(args.file).read_text(encoding="utf-8")
        result = fix_text(source, args.site)
        for change in result.changes or ["Nothing to fix"]:
            _say(change)
        _say(f"About {result.tokens_before:,} tokens before, {result.tokens_after:,} after")
        _write(args.output, result.text) if args.output else print(result.text)
        return 0
    if args.command == "web":
        from .web.app import serve

        serve(args.port, args.snapshot, args.delay, args.max_requests)
        return 0

    fetcher = (
        SnapshotFetcher(*args.snapshot)
        if args.snapshot
        else Fetcher(delay=args.delay, max_requests=args.max_requests)
    )
    code = 0
    if args.command == "generate":
        result = generate(
            args.site,
            fetcher,
            args.max_pages,
            args.max_links,
            get_llm(args.llm),
            relative=not args.absolute,
            full=args.full,
            progress=_say,
        )
        _write(args.output, result.text)
        if args.full:
            _write(str(Path(args.output).with_name("llms-full.txt")), result.full_text)
        _say(f"{result.pages_read} pages from {result.source}, about {result.tokens:,} tokens")
        for note in result.notes:
            _say(f"Note: {note}")
    elif args.command == "notes":
        source = Path(args.file).read_text(encoding="utf-8")
        result = add_notes(source, args.site, fetcher, get_llm(args.llm), _say)
        _say(f"Added {result.added} notes. {result.missing} links still have none.")
        if result.topics:
            _say(
                f"Agent Test on {result.topics} topics the notes do not quote: "
                f"{result.found_before} found before, {result.found_after} after"
            )
        if result.message:
            _say(result.message)
        _write(args.output, result.text) if args.output else print(result.text)
    elif args.command == "validate":
        options = {
            "link_limit": args.links,
            "llm": get_llm(args.llm),
            "questions": read_questions(args.questions) if args.questions else None,
            "progress": _say,
        }
        if Path(args.target).is_file():
            text = Path(args.target).read_text(encoding="utf-8")
            report = validate_text(text, args.site, fetcher, **options)
        else:
            report = validate_site(args.target, fetcher, **options)
        _print_report(report)
        if args.json:
            _write(args.json, to_json(report.as_dict()))
        if args.markdown:
            _write(args.markdown, markdown_report(report))
        code = int(report.scores["overall"] < args.fail_under)
    else:
        reports = compare(read_targets(args.file), fetcher, progress=_say, link_limit=args.links)
        print(leaderboard(reports))
        if args.json:
            _write(args.json, to_json([r.as_dict() for r in reports]))
        if args.markdown:
            _write(args.markdown, leaderboard(reports))
    if args.record:
        fetcher.save_snapshot(args.record)
        print(f"Saved {args.record}", file=sys.stderr)
    return code


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    args = _parser().parse_args(argv)
    try:
        return _run(args)
    except (ValueError, OSError, LLMError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
