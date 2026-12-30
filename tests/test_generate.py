import pytest
from conftest import SITE, html

from llmstxt_studio.generate import generate
from llmstxt_studio.notes import add_notes, first_prose
from llmstxt_studio.parser import parse
from llmstxt_studio.validate import validate_text


def test_a_generated_file_passes_its_own_validator(make_fetcher, shop):
    result = generate("shop.test", make_fetcher(shop), full=True)
    report = validate_text(result.text, f"{SITE}/llms.txt")
    assert report.errors == 0 and report.warnings == 0, report.issues
    assert result.text.startswith(
        "# Tea Shop\n\n> Loose leaf tea from Boseong, shipped worldwide.\n\nBase URL: "
    )
    assert "/login" not in result.text
    assert "Opened tea tins" in result.full_text


def test_sections_and_names(make_fetcher, shop):
    doc = parse(generate("shop.test", make_fetcher(shop)).text, f"{SITE}/llms.txt")
    assert [s.title for s in doc.sections] == ["Main pages", "Help", "Company"]
    assert [x.title for x in doc.sections[1].links] == ["Returns", "Shipping"]


def test_without_a_sitemap_it_follows_links(make_fetcher):
    pages = {
        f"{SITE}/": html("Tea", "Tea.", "<a href='/a'>a</a><a href='/b.pdf'>b</a>"),
        f"{SITE}/a": html("Page A", "About a.", "<a href='https://other.test/'>o</a>"),
    }
    fetcher = make_fetcher(pages)
    result = generate("shop.test", fetcher)
    assert (result.source, result.pages_read) == ("crawl", 2)
    assert not any("other.test" in url or ".pdf" in url for url in fetcher.log)


def test_page_cap_and_robots(make_fetcher, shop):
    assert generate("shop.test", make_fetcher(shop), max_pages=2).pages_read == 2
    shop[f"{SITE}/robots.txt"] = f"User-agent: *\nDisallow: /help\nSitemap: {SITE}/sitemap.xml"
    fetcher = make_fetcher(shop)
    result = generate("shop.test", fetcher)
    assert not any("/help/" in url for url in fetcher.log)
    assert sum("robots" in s for s in result.skipped) == 2


def test_noindex_and_duplicates_are_left_out(make_fetcher, shop):
    shop[f"{SITE}/about"] = html("About", "x", head='<meta name="robots" content="noindex">')
    shop[f"{SITE}/help/shipping"] = html(
        "Copy", "x", head=f'<link rel="canonical" href="{SITE}/help/returns">'
    )
    assert generate("shop.test", make_fetcher(shop)).pages_read == 2


def test_shared_descriptions_are_replaced_by_page_text(make_fetcher, shop):
    text = "<p>Green tea is picked in April and roasted the same day in Boseong.</p>"
    for path in ("/help/returns", "/help/shipping"):
        shop[SITE + path] = html(path, "Same everywhere", text.replace("Green", path))
    result = generate("shop.test", make_fetcher(shop))
    assert "Same everywhere" not in result.text and "picked in April" in result.text


def test_markdown_version_is_preferred(make_fetcher, shop):
    link = '<link rel="alternate" type="text/markdown" href="/about.md">'
    shop[f"{SITE}/about"] = html("About", "Who we are.", head=link)
    assert "(about.md)" in generate("shop.test", make_fetcher(shop)).text


def test_no_pages(make_fetcher):
    with pytest.raises(ValueError, match="No readable pages"):
        generate("shop.test", make_fetcher({}))


def test_add_notes_only_touches_empty_ones(make_fetcher, shop):
    links = f"- [Returns]({SITE}/help/returns): Mine\n- [Shipping]({SITE}/help/shipping)\n"
    text = "# Tea\n\n## Help\n\n" + links
    result = add_notes(text, f"{SITE}/llms.txt", make_fetcher(shop))
    assert result.added == 1
    assert "): Mine" in result.text
    assert "): Covers Customs duties abroad, Tracking a parcel." in result.text


def test_first_prose():
    page = (
        "---\nurl: x\n---\n# T\n\n> See llms.txt\n\n```\nlong enough code to match\n```\n\n- a\n\n"
    )
    assert first_prose(page + "Use `uv` to lock [every](x) dependency in one go.") == (
        "Use uv to lock every dependency in one go."
    )


def test_a_test_server_with_live_canonicals(make_fetcher):
    def canonical(url):
        return f'<link rel="canonical" href="{url}">'

    menu = "<a href='/a'>a</a><a href='/b'>b</a>"
    pages = {
        f"{SITE}/": html("Tea", "Tea.", menu, canonical("https://live.test/")),
        f"{SITE}/a": html("A", "About a.", head=canonical("https://live.test/a")),
        f"{SITE}/b": html("B", "Copied.", head=canonical("https://elsewhere.test/b")),
    }
    result = generate("shop.test", make_fetcher(pages))
    assert result.pages_read == 2
    assert [s.split()[0] for s in result.skipped] == [f"{SITE}/b"]


def test_new_notes_skip_headings_that_pages_share(make_fetcher):
    pages = {
        f"{SITE}/{n}": html(
            f"P{n}", body=f"<h2>Best sellers</h2><h2>Blend{n} taste</h2><h2>Brew{n} time</h2>"
        )
        for n in "ab"
    }
    text = f"# Tea\n\n## Teas\n\n- [A]({SITE}/a)\n- [B]({SITE}/b)\n"
    result = add_notes(text, f"{SITE}/llms.txt", make_fetcher(pages))
    assert "Covers Blenda taste, Brewa time." in result.text
    assert "Best sellers" not in result.text
