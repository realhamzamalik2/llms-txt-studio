# llms.txt report: https://docs.astral.sh/uv/llms.txt

Pages recorded on 2026-12-30.

**Overall 78 / 100**

| Part | Score |
| --- | --- |
| Format (spec v2.1) | 100 |
| Links | 100 |
| Usefulness | 45 |

55 links in 7 sections, about 1,287 tokens. 0 links have a note. 10 of 10 opened links work.

## Issues

| Line | Level | Problem | Fix |
| --- | --- | --- | --- |
| 20 | warning | 55 of 55 links have no note. An agent can only judge them by name. | Add a colon and one line that says what question the page answers. |
| 1 | info | A Base URL line with relative links would save about 348 tokens per read. | Use Fix (or llmstxt fix) to apply it. Every link keeps the same destination. |

## Agent Test: 8 of 23 topics found

Picked by BM25, using only the text of llms.txt.

| Topic | Right page | Result | Words the entry is missing |
| --- | --- | --- | --- |
| Python versions | Features | missed | python, versions |
| The pip interface | Features | missed | pip, interface |
| Creating a new project | Working on projects | found (rank 3) |  |
| .python-version | Working on projects | missed | python-version |
| Viewing your version | Working on projects | missed | viewing, version |
| Setting up Python | GitHub Actions | missed | setting, up, python |
| Syncing and running | GitHub Actions | missed | syncing, running |
| Private repos | GitHub Actions | missed | private, repos |
| Dependency fields | Managing dependencies | found (rank 1) |  |
| Dependency sources | Managing dependencies | found (rank 1) |  |
| Nesting groups | Managing dependencies | missed | nesting, groups |
| Workspace sources | Using workspaces | found (rank 1) |  |
| Workspace layouts | Using workspaces | found (rank 1) |  |
| When (not) to use workspaces | Using workspaces | found (rank 1) |  |
| Enabling preview features | Preview features | found (rank 1) |  |
| frozen-lockfile | Preview features | missed | frozen-lockfile |
| proxy-index | Preview features | missed | proxy-index |
| Locking requirements | Locking environments | found (rank 2) |  |
| Syncing an environment | Locking environments | missed | syncing |
| Adding build constraints | Locking environments | missed | adding, build, constraints |
| uv auth | Commands | missed | uv, auth |
| uv tool upgrade | Commands | missed | uv, tool, upgrade |
| uv pip list | Commands | missed | uv, pip, list |

## Compared with the sitemap

55 of 84 sitemap pages under https://docs.astral.sh/uv/ are listed. 0 listed pages are not in the sitemap.
