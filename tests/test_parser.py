from llmstxt_studio.parser import parse

V21 = """# Tea Shop

> Loose leaf tea.

Base URL: https://shop.test/docs

### Notes

- Prices are in won
- See [the blog](https://blog.test)

## Help

How to get support.

- [Returns](returns.md): Send tea back
- Group name
  - [Shipping](/help/shipping)
- https://shop.test/plain

## External

- [Guide](https://other.test/guide.md) - with a dash
"""


def test_reads_every_part_with_line_numbers():
    doc = parse(V21, "https://shop.test/llms.txt")
    assert (doc.title, doc.title_line) == ("Tea Shop", 1)
    assert (doc.summary, doc.summary_line) == ("Loose leaf tea.", 3)
    assert (doc.base_url, doc.base_url_line) == ("https://shop.test/docs/", 5)
    assert [s.title for s in doc.sections] == ["Help", "External"]
    assert doc.sections[0].summary == "How to get support."


def test_resolves_relative_links_like_the_spec_says():
    links = parse(V21, "https://shop.test/llms.txt").links
    assert [x.url for x in links] == [
        "https://shop.test/docs/returns.md",
        "https://shop.test/help/shipping",
        "https://other.test/guide.md",
    ]
    assert [x.line for x in links] == [16, 18, 23]


def test_without_a_base_line_the_file_address_is_the_base():
    doc = parse("# A\n\n## B\n\n- [C](c.md)\n", "https://shop.test/docs/llms.txt")
    assert doc.links[0].url == "https://shop.test/docs/c.md"


def test_group_names_are_fine_but_plain_urls_are_not():
    bad = parse(V21).sections[0].bad_items
    assert [(b.line, b.reason) for b in bad] == [(19, "broken_syntax")]


def test_note_and_separator():
    links = parse(V21).links
    assert (links[0].note, links[0].separator) == ("Send tea back", ":")
    assert (links[2].note, links[2].separator) == ("with a dash", "-")


def test_code_blocks_are_not_parsed():
    doc = parse("# A\n\n```\n## Not a section\n- [x](y)\n```\n\n## Real\n\n- [C](c.md)\n")
    assert [s.title for s in doc.sections] == ["Real"]


def test_bom_and_windows_line_ends():
    doc = parse("\ufeff# A\r\n\r\n> B\r\n\r\n## C\r\n\r\n- [D](https://d.test): e\r\n")
    assert (doc.title, doc.summary, doc.links[0].note) == ("A", "B", "e")


def test_empty_text():
    doc = parse("")
    assert doc.links == [] and doc.title == ""


def test_a_list_above_the_first_section_does_not_confuse_the_section():
    doc = parse("# A\n\n- Fast\n\n## B\n\nIntro text.\n\n- [C](https://c.test)\n")
    assert doc.sections[0].bad_items == [] and doc.sections[0].summary == "Intro text."
