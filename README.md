# llms.txt Studio

[![CI](https://github.com/realhamzamalik2/llms-txt-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/realhamzamalik2/llms-txt-studio/actions/workflows/ci.yml)

Write, check and repair `llms.txt` files, then measure whether an AI agent can find the right page with them. Runs on a normal laptop. No API key needed.

![Validating a public llms.txt file: scores, the file with line numbers, and the Agent Test](docs/validate.png)

## Why another llms.txt tool?

[llms.txt](https://llmstxt.org) is a short Markdown file that tells AI agents what a site is and which pages matter. Many tools write one or check its syntax. Three gaps remained:

| Gap | What this tool does |
| --- | --- |
| A file can be valid and still useless. The spec says to test it by asking an agent questions, but that is manual work. | **Agent Test**: takes real topics from the linked pages and measures how often the right page can be picked from the file alone. Free, offline and repeatable. |
| Spec v2.1 (November 2026) allows relative links with a `Base URL` line and drops the special `Optional` section. Older files and checkers follow the old rules. | **Fix**: moves a file to v2.1 and checks that every link keeps its destination. |
| In a [Common Crawl study](https://commoncrawl.org/blog/a-content-analysis-of-llms-txt-files-from-the-july-2026-crawl-archive) of 584,107 files, only 33% had link notes. | **Add missing notes**: writes them from the pages, and shows the Agent Test before and after. |

## What the example runs found

Pages recorded on 30 December 2026. Ten links per site were opened.

- **Every link worked, yet agents would still get lost.** On five well-known developer sites, 50 of 50 sampled links worked. The right page was among the first three picks for only 46 of 112 topics.
- **Notes matter.** For the three sites that write notes, 32 of 71 topics were found with the notes and 23 of 71 with the notes hidden.
- **Added notes help.** The uv docs list 55 links with no notes. After this tool added 55, the topics found rose from 49 to 70 of 182. Topics quoted in the new notes were left out of that count. The cost was about 1,227 extra tokens.
- **Relative links are cheaper.** Moving the same file to v2.1 cut it from about 1,287 to 939 tokens, 27% less.

![Leaderboard of five public llms.txt files](docs/compare.png)

See the [leaderboard](examples/leaderboard.md), a [full report](examples/report-uv-docs.md), and a [generated file](examples/realhamzamalik.com-llms.txt) for my own site, which had none. I edited four of its notes by hand after generating it, which is how the tool is meant to be used.

The sites are neutral public examples. I have no relationship with them, and a low score is not a judgement of their docs.

## Does llms.txt help with AI search?

Be careful with that claim. [Ahrefs](https://ahrefs.com/blog/llmstxt-study/) looked at 137,210 domains and found that 97% of llms.txt files got no requests in May 2026. AI search bots were about 1% of the requests that did arrive. The best case for the file is **agents that are pointed to it**, such as coding agents reading docs. This tool therefore scores how well a file guides an agent. It does not promise rankings or citations.

## Quick start

Python 3.11 or newer. On Windows PowerShell:

```powershell
git clone https://github.com/realhamzamalik2/llms-txt-studio
cd llms-txt-studio
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .
llmstxt web
```

Open http://127.0.0.1:8321. On macOS or Linux, use `python3 -m venv .venv` and `source .venv/bin/activate`.

### Command line

```bash
llmstxt generate https://example.com --max-pages 200 --full
llmstxt validate https://example.com
llmstxt validate public/llms.txt --site https://example.com/llms.txt --fail-under 80   # for CI
llmstxt fix llms.txt --site https://example.com/llms.txt -o llms.txt
llmstxt notes llms.txt --site https://example.com/llms.txt -o llms.txt
llmstxt compare examples/sites.txt --links 10
```

`--json` and `--markdown` save reports. `--questions file.txt` runs the Agent Test on your own questions ([example](examples/questions.txt)). `--record run.json` saves every page of a run, and `--snapshot run.json` replays it without a network.

### Example output

```text
https://docs.astral.sh/uv/llms.txt
  Overall 78   Format 100   Links 100   Usefulness 45
  55 links, about 1,287 tokens

  WARNING line 20   55 of 55 links have no note. An agent can only judge them by name.
                    Add a colon and one line that says what question the page answers.

  Agent Test (BM25): 8 of 23 topics found
    missed: 'Setting up Python' is on 'GitHub Actions'   add: setting, up, python
```

### Optional LLM

An LLM can write the notes (`generate --llm`, `notes --llm`) or do the picking in the Agent Test (`validate --llm`). Use a free Gemini key (`GEMINI_API_KEY`) or a local Ollama model. A description is rejected when it contains a number or a name that the page never mentions. If the LLM fails, the tool carries on without it.

## How it works

```mermaid
flowchart LR
  A[Site] --> B[Sitemap, or a small crawl]
  B --> C[Title, description, topics]
  C --> D[llms.txt and llms-full.txt]
  D --> E[Parser with line numbers]
  F[Existing llms.txt] --> E
  E --> G[Format rules, spec v2.1]
  E --> H[Open a sample of links]
  H --> I[Agent Test]
  G & H & I --> J[Score, fixes, report]
```

**The Agent Test**

1. Open a sample of the linked pages and take up to three subheadings from each. These are the topics. A heading that several pages share, such as "Best sellers", is skipped, because no single page is the answer.
2. Rank every line of llms.txt for each topic with BM25, a classic search formula. It sees only what the file says.
3. A topic is found when the right page is in the first three. Ties count against the file.

A miss lists the words the entry never uses, so you know what to add. With fewer than 10 topics the result is shown but left out of the score.

**The score** is 30% format, 30% links and 40% usefulness. Usefulness combines notes, distinct notes, file size and the Agent Test (one third). Parts that were not checked are left out, never guessed.

**Politeness.** The tool obeys robots.txt, names itself in the User-Agent, waits 0.5 seconds between requests to a site, and stops at 300 requests per run.

## Limitations

- The Agent Test matches words, not meaning. A real LLM also understands synonyms, so treat the result as a way to compare two versions of a file, not as an absolute grade.
- With about 20 topics per site, a result can move by around 20 points with another sample. Raise `--links` for a steadier number.
- Notes that name a page's subheadings score well on those same subheadings. That is why "Add missing notes" is measured on other topics. Generated files for small sites will look very good for the same reason.
- Pages that need JavaScript to show their text are read as empty.
- Token counts are estimates (four characters per token, one for Korean, Japanese and Chinese).
- The example numbers come from pages read live on 30 December 2026 and will drift as the sites change. The screenshots were taken with an earlier build that still counted shared headings, so a few of their Agent Test numbers differ slightly.
- The LLM options are covered by tests with fake answers. I have not benchmarked real models.

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check .
```

MIT License. Fonts are under the SIL Open Font License, see `src/llmstxt_studio/web/static/fonts`.
