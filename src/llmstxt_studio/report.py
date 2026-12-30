"""Reports as plain text, Markdown or JSON."""

from __future__ import annotations

import json

from .validate import Report


def _number(value) -> str:
    return "n/a" if value is None else str(value)


def to_json(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def markdown_report(report: Report) -> str:
    s = report.scores
    out = [f"# llms.txt report: {report.url}", ""]
    if report.recorded_at:
        out += [f"Pages recorded on {report.recorded_at}.", ""]
    out += [
        f"**Overall {s['overall']} / 100**",
        "",
        "| Part | Score |",
        "| --- | --- |",
        f"| Format (spec v2.1) | {_number(s['format'])} |",
        f"| Links | {_number(s['links'])} |",
        f"| Usefulness{' (without the Agent Test)' if report.usefulness_partial else ''} "
        f"| {_number(s['usefulness'])} |",
        "",
        f"{report.links} links in {report.sections} sections, about {report.tokens:,} tokens. "
        f"{report.described} links have a note. "
        f"{report.links_ok} of {report.links_checked} opened links work.",
    ]
    if report.issues:
        out += [
            "",
            "## Issues",
            "",
            "| Line | Level | Problem | Fix |",
            "| --- | --- | --- | --- |",
        ]
        out += [
            f"| {i.line or ''} | {i.severity} | {i.message.replace('|', '/')} "
            f"| {i.fix.replace('|', '/')} |"
            for i in report.issues
        ]
    if test := report.agent_test:
        out += [
            "",
            f"## Agent Test: {test.found} of {len(test.questions)} topics found",
            "",
            f"Picked by {test.method}, using only the text of llms.txt.",
            "",
            *([test.caution, ""] if test.caution else []),
            *(
                [f"Skipped, on several pages: {', '.join(test.repeated)}", ""]
                if test.repeated
                else []
            ),
            "| Topic | Right page | Result | Words the entry is missing |",
            "| --- | --- | --- | --- |",
        ]
        for q in test.questions:
            result = f"found (rank {q.rank})" if q.found else "missed"
            topic = q.topic.replace("|", "/")
            out.append(
                f"| {topic} | {q.expected_title} | {result} | {', '.join(q.missing_words)} |"
            )
    if d := report.drift:
        out += [
            "",
            "## Compared with the sitemap",
            "",
            f"{d.listed} of {d.sitemap_pages} sitemap pages under {d.covers} are listed. "
            f"{len(d.not_in_sitemap)} listed pages are not in the sitemap.",
        ]
    return "\n".join(out) + "\n"


def leaderboard(reports: list[Report]) -> str:
    out = [
        "| # | Site | Overall | Format | Links | Usefulness | Agent Test | Tokens | Links listed |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for place, r in enumerate(reports, 1):
        s, t = r.scores, r.agent_test
        test = f"{t.found}/{len(t.questions)}" if t and t.questions else "n/a"
        test += " (not scored)" if t and t.questions and not t.counted else ""
        star = "*" if r.usefulness_partial else ""
        out.append(
            f"| {place} | {r.url} | {s['overall']} | {_number(s['format'])} | "
            f"{_number(s['links'])} | {_number(s['usefulness'])}{star} | {test} | "
            f"{r.tokens:,} | {r.links} |"
        )
    if any(r.usefulness_partial for r in reports):
        out += ["", "\\* Without the Agent Test."]
    return "\n".join(out) + "\n"
