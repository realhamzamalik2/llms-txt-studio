import httpx
import pytest

from llmstxt_studio.fetch import BOT_NAME, USER_AGENT, Fetcher, SnapshotFetcher
from llmstxt_studio.robots import Robots


@pytest.mark.parametrize(
    ("rules", "path", "allowed"),
    [
        ("Disallow: /a", "/a/b", False),
        ("Disallow: /a\nAllow: /a/b", "/a/b", True),
        ("Disallow: /*.pdf$", "/x.pdf", False),
        ("Disallow: /*.pdf$", "/x.pdf?a=1", True),
        ("Disallow:", "/x", True),
        ("Disallow: /", "/x", False),
    ],
)
def test_robots_rules(rules, path, allowed):
    robots = Robots("User-agent: *\n" + rules)
    assert robots.allows("https://a.test" + path, "x") is allowed


def test_robots_picks_the_named_group():
    robots = Robots("User-agent: *\nDisallow: /\n\nUser-agent: GPTBot\nUser-agent: Foo\nAllow: /")
    assert robots.allows("https://a.test/x", "foo/1.0")
    assert not robots.allows("https://a.test/x", "bar")


def test_blocked_pages_are_never_requested(make_fetcher):
    fetcher = make_fetcher({"https://a.test/robots.txt": "User-agent: *\nDisallow: /"})
    page = fetcher.get("https://a.test/x")
    assert page.error == "robots" and not page.checked
    assert fetcher.log == ["https://a.test/robots.txt"]


def test_request_cap_and_cache(make_fetcher):
    fetcher = make_fetcher({"https://a.test/1": "one"}, max_requests=2)
    assert fetcher.get("https://a.test/1").ok  # robots.txt was the first request
    assert fetcher.get("https://a.test/1#part").ok  # same page, no new request
    assert fetcher.get("https://a.test/2").error == "cap"
    assert len(fetcher.log) == 2


def test_it_waits_between_requests():
    waits = []
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="x")))
    fetcher = Fetcher(delay=5, client=client, sleep=waits.append)
    fetcher.get("https://a.test/1")
    assert len(waits) == 1 and 4 < waits[0] <= 5


def test_honest_user_agent():
    assert BOT_NAME in USER_AGENT and "github.com" in USER_AGENT
    assert Fetcher()._client.headers["user-agent"] == USER_AGENT


def test_network_errors_do_not_crash():
    def fail(request):
        raise httpx.ConnectError("down")

    fetcher = Fetcher(delay=0, client=httpx.Client(transport=httpx.MockTransport(fail)))
    page = fetcher.get("https://a.test/")
    assert page.status == 0 and "ConnectError" in page.error


def test_snapshot_round_trip(make_fetcher, tmp_path):
    fetcher = make_fetcher({"https://a.test/1": "one"})
    fetcher.get("https://a.test/1")
    fetcher.save_snapshot(tmp_path / "s.json")
    replay = SnapshotFetcher(tmp_path / "s.json")
    assert replay.get("https://a.test/1").text == "one"
    assert replay.recorded_at
    other = replay.get("https://a.test/new")
    assert other.error == "not_recorded" and not other.checked
