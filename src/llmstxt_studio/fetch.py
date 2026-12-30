"""Polite HTTP: honest User-Agent, robots.txt, a delay per host, and a hard request cap.

A run can also be recorded to a JSON snapshot and replayed later without any network.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import __version__
from .robots import Robots

BOT_NAME = "llms-txt-studio"
USER_AGENT = f"{BOT_NAME}/{__version__} (+https://github.com/realhamzamalik2/llms-txt-studio)"
MAX_BYTES = 5_000_000


@dataclass
class Page:
    url: str
    status: int = 0  # 0 means there was no HTTP answer
    final_url: str = ""
    content_type: str = ""
    text: str = ""
    error: str = ""  # "robots", "cap", "not_recorded" or a network error
    link_header: str = ""

    @property
    def ok(self) -> bool:
        return self.status == 200

    @property
    def checked(self) -> bool:
        """False when we chose not to ask, so the result says nothing about the page."""
        return self.error not in ("robots", "cap", "not_recorded")

    @property
    def is_html(self) -> bool:
        head = self.text[:300].lstrip().lower()
        return "text/html" in self.content_type or head.startswith(("<!doctype html", "<html"))


def origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def normalise_target(target: str) -> str:
    target = target.strip()
    if "://" not in target:
        target = "https://" + target
    parts = urlsplit(target)
    if parts.scheme not in ("http", "https") or not parts.netloc or " " in parts.netloc:
        raise ValueError(f"Not a web address: {target}")
    return target if parts.path or parts.query else target + "/"


class Fetcher:
    def __init__(
        self,
        delay: float = 0.5,
        max_requests: int = 300,
        timeout: float = 15.0,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.delay = delay
        self.max_requests = max_requests
        self.requests = 0
        self.recorded: dict[str, Page] = {}
        self.recorded_at = ""  # set when replaying a snapshot
        self._robots: dict[str, Robots] = {}
        self._last: dict[str, float] = {}
        self._sleep = sleep
        self._client = client or httpx.Client(
            headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=timeout
        )

    def _send(self, url: str) -> Page:
        host = origin(url)
        wait = self.delay
        if host in self._robots:
            wait = max(wait, min(self._robots[host].delay(BOT_NAME), 10))
        pause = self._last.get(host, -1e9) + wait - time.monotonic()
        if pause > 0:
            self._sleep(pause)
        self.requests += 1
        try:
            with self._client.stream("GET", url) as reply:
                body = b""
                for chunk in reply.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        break
                return Page(
                    url,
                    reply.status_code,
                    str(reply.url),
                    reply.headers.get("content-type", ""),
                    body.decode(reply.encoding or "utf-8", "replace"),
                    link_header=reply.headers.get("link", ""),
                )
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            return Page(url, error=f"{type(exc).__name__}: {exc}"[:200])
        finally:
            self._last[host] = time.monotonic()

    def robots(self, url: str) -> Robots:
        host = origin(url)
        if host not in self._robots:
            page = self.get(host + "/robots.txt", obey_robots=False)
            usable = page.ok and not page.is_html
            self._robots[host] = Robots(page.text if usable else "")
        return self._robots[host]

    def get(self, url: str, obey_robots: bool = True) -> Page:
        url = url.split("#", 1)[0]
        if url in self.recorded:
            return self.recorded[url]
        if obey_robots and not self.robots(url).allows(url, BOT_NAME):
            return Page(url, error="robots")
        if self.requests >= self.max_requests:
            return Page(url, error="cap")
        page = self._send(url)
        self.recorded[url] = page
        return page

    def save_snapshot(self, path: str | Path) -> None:
        stamp = datetime.now(UTC).strftime("%Y-%m-%d")
        data = {"recorded": stamp, "pages": [asdict(p) for p in self.recorded.values()]}
        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


class SnapshotFetcher(Fetcher):
    """Answers only from recorded pages. Never touches the network."""

    def __init__(self, *paths: str | Path):
        super().__init__(delay=0)
        for path in paths:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            self.recorded_at = max(self.recorded_at, data["recorded"])
            for item in data["pages"]:
                page = Page(**item)
                self.recorded[page.url] = page

    def _send(self, url: str) -> Page:
        return Page(url, error="not_recorded")
