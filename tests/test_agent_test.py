from llmstxt_studio.agent_test import page_topics, run_agent_test
from llmstxt_studio.fetch import Page
from llmstxt_studio.parser import parse

BASE = "https://shop.test/"
BARE = f"# Shop\n\n## Help\n\n- [Returns]({BASE}r)\n- [Shipping]({BASE}s)\n- [Gifts]({BASE}g)\n" + (
    f"- [News]({BASE}n)\n- [Jobs]({BASE}j)\n"
)
GOOD = BARE.replace(f"({BASE}s)", f"({BASE}s): Customs duties, tracking and delivery times")
SHIPPING = Page(
    f"{BASE}s", 200, text="# Shipping\n\n## Customs duties abroad\n\n## Tracking parcels\n"
)


def run(text, **options):
    doc = parse(text)
    return run_agent_test(doc, [(doc.links[1], SHIPPING)], **options)


def test_notes_make_pages_findable():
    assert run(BARE).found == 0
    assert run(GOOD).found == 2
    assert run(GOOD, use_notes=False).found == 0


def test_a_miss_names_the_missing_words():
    question = run(BARE).questions[0]
    assert question.missing_words == ["customs", "duties", "abroad"]
    assert question.rank == 0


def test_ties_count_against_the_file():
    same = "".join(f"- [Page {n}]({BASE}{n}): customs duties\n" for n in range(5))
    doc = parse(f"# Shop\n\n## Help\n\n{same}")
    page = Page(f"{BASE}0", 200, text="## Customs duties abroad\n")
    assert run_agent_test(doc, [(doc.links[0], page)]).found == 0


def test_own_questions():
    result = run(GOOD, questions=[("how much are customs", "/s"), ("wholesale", "/wholesale")])
    assert [q.found for q in result.questions] == [True, False]


def test_llm_can_do_the_picking():
    class Fake:
        name = "Fake"

        def pick(self, topic, links):
            return [99, 1]  # an entry that does not exist, then the right one

    result = run(BARE, llm=Fake())
    assert result.method == "Fake"


def test_topics_skip_generic_headings_and_code():
    text = "## Overview\n\n```\n## In code block here\n```\n\n## [Locking files](#x)\n\n## Tea\n"
    assert page_topics(text, False, "Docs") == ["Locking files"]


def test_markdown_escapes_are_removed_from_topics():
    text = "# API\n\n## The parse\\_llms\\_txt function\n"
    assert page_topics(text, False, "Docs") == ["The parse_llms_txt function"]


def test_korean():
    doc = parse(
        "# 가게\n\n## 도움말\n\n- [배송](https://a.test/1): 배송 기간과 관세 안내\n"
        "- [반품](https://a.test/2): 반품 방법\n"
    )
    result = run_agent_test(doc, [], questions=[("관세 얼마예요", "/1")])
    assert result.questions[0].rank == 1


def _shop(own_topics: int):
    links = "".join(f"- [Page {n}]({BASE}{n}): thing{n}\n" for n in range(4))
    doc = parse(f"# Shop\n\n## Help\n\n{links}")
    pages = []
    for n, link in enumerate(doc.links):
        own = "".join(f"## Thing{n} detail{i}\n\n" for i in range(own_topics))
        text = f"## Best sellers\n\n{own}## Only at our shop\n"
        pages.append((link, Page(link.url, 200, text=text)))
    return doc, pages


def test_headings_shared_by_pages_are_skipped():
    result = run_agent_test(*_shop(3))
    assert result.repeated == ["Best sellers", "Only at our shop"]
    assert len(result.questions) == 12
    assert result.counted and not result.caution


def test_few_topics_are_shown_but_not_scored():
    result = run_agent_test(*_shop(1))
    assert len(result.questions) == 4
    assert not result.counted
    assert "Only 4 topics" in result.caution
    assert run(GOOD, questions=[("customs", "/s")]).counted  # own questions always count


def test_nested_heading_links_become_plain_text():
    text = "### \\[[`build-constraint-dependencies`](#a)\\](#a)\n\n### [Lock files](#b)\n"
    assert page_topics(text, False, "Settings") == [
        "build-constraint-dependencies",
        "Lock files",
    ]
