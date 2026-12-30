import pytest

from llmstxt_studio.fix import fix_text
from llmstxt_studio.parser import parse

SOURCE = "https://shop.test/docs/llms.txt"
MESSY = """# Tea Shop

> Loose leaf tea.

## How to use this file

Ask nicely.

## Help

- [Returns](https://shop.test/docs/help/returns.md) - Send tea back
- [Shipping](https://shop.test/docs/help/shipping.md): Costs
- [Returns again](https://shop.test/docs/help/returns.md)
- https://shop.test/docs/help/gift-cards.md
- [Colon](https://shop.test/docs/a:b.md): Cannot be shortened safely
- [Other](https://other.test/x.md): Elsewhere
"""


def test_repairs_everything_mechanical():
    out = fix_text(MESSY, SOURCE).text
    assert "### How to use this file" in out
    assert "Base URL: https://shop.test/docs/help/" in out
    assert "- [Returns](returns.md): Send tea back" in out
    assert "- [Gift cards](gift-cards.md)" in out
    assert "Returns again" not in out
    assert "(https://shop.test/docs/a:b.md)" in out


def test_links_keep_their_destination():
    before = {x.url for x in parse(MESSY, SOURCE).links}
    after = {x.url for x in parse(fix_text(MESSY, SOURCE).text, SOURCE).links}
    assert before <= after


def test_running_it_twice_changes_nothing():
    once = fix_text(MESSY, SOURCE).text
    again = fix_text(once, SOURCE)
    assert again.text == once and again.changes == []


@pytest.mark.parametrize("href", ["/help/x", "x.md", "../up.md", "?page=2", "#part"])
def test_existing_relative_links_survive(href):
    text = f"# A\n\n## B\n\n- [One]({href}): n\n- [Two](https://shop.test/very/long/path/t.md): n\n"
    before = [x.url for x in parse(text, SOURCE).links]
    assert [x.url for x in parse(fix_text(text, SOURCE).text, SOURCE).links] == before


def test_a_file_without_a_title_is_left_alone():
    text = "## B\n\n- [One](https://shop.test/a.md): n\n"
    assert fix_text(text, SOURCE).text == text


def test_removes_chat_codes():
    text = "# A\n\n> Tea :contentReference[oaicite:3]{index=3} shop\n"
    assert fix_text(text).text == "# A\n\n> Tea shop\n"
