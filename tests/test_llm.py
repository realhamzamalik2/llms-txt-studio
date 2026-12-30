import httpx
import pytest

from llmstxt_studio.describe import Gemini, LLMError, Ollama, get_llm, grounded
from llmstxt_studio.generate import generate
from llmstxt_studio.parser import Link


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def gemini(answer, seen=None):
    def handle(request):
        if seen is not None:
            seen.append(request)
        part = {"text": answer}
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [part]}}]})

    return Gemini("secret", client=client(handle))


def test_gemini_describes_and_keeps_the_key_out_of_the_url():
    seen = []
    text = gemini('"Explains how to return opened tea."', seen).describe("Returns", "opened tea")
    assert text == "Explains how to return opened tea."
    assert "secret" not in str(seen[0].url)
    assert seen[0].headers["x-goog-api-key"] == "secret"


@pytest.mark.parametrize("claim", ["Returns within 90 days of purchase", "Returns run by Amazon"])
def test_invented_facts_are_rejected(claim):
    assert not grounded(claim, "Returns within 30 days of purchase")


def test_picks():
    link = Link("A", "a", "a", "", 1)
    assert gemini("Best: [2, 1]").pick("tea", [link, link]) == [1, 0]
    assert gemini("no idea").pick("tea", [link]) == []


def test_ollama():
    llm = Ollama(client=client(lambda r: httpx.Response(200, json={"response": "Lists tea."})))
    assert llm.ask("x") == "Lists tea."


def test_generation_survives_a_broken_llm(make_fetcher, shop):
    llm = Gemini("k", client=client(lambda r: httpx.Response(429)))
    result = generate("shop.test", make_fetcher(shop), llm=llm)
    assert "Delivery times and costs" in result.text
    assert "HTTP 429" in result.notes[0]


def test_get_llm(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert get_llm("none") is None
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        get_llm("gemini")
