"""robots.txt matching (RFC 9309): longest rule wins, with * and $ support."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

# Agents that people meet through AI assistants. Used only to report access, never to crawl.
AI_AGENTS = ("OAI-SearchBot", "ChatGPT-User", "Claude-User", "Claude-SearchBot", "PerplexityBot")


class Robots:
    def __init__(self, text: str = ""):
        self.groups: dict[str, list[tuple[bool, str]]] = {}
        self.delays: dict[str, float] = {}
        self.sitemaps: list[str] = []
        agents: list[str] = []
        in_rules = False
        for raw in text.splitlines():
            key, _, value = raw.split("#", 1)[0].partition(":")
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if in_rules:
                    agents, in_rules = [], False
                agents.append(value.lower())
                self.groups.setdefault(value.lower(), [])
            elif key in ("allow", "disallow"):
                in_rules = True
                if value:
                    for agent in agents:
                        self.groups[agent].append((key == "allow", value))
            elif key == "crawl-delay":
                in_rules = True
                if re.fullmatch(r"\d+(\.\d+)?", value):
                    self.delays.update(dict.fromkeys(agents, float(value)))
            elif key == "sitemap" and value:
                self.sitemaps.append(value)

    def _group(self, agent: str) -> str:
        agent = agent.lower()
        named = [name for name in self.groups if name != "*" and name and name in agent]
        return max(named, key=len) if named else "*"

    def delay(self, agent: str) -> float:
        return self.delays.get(self._group(agent), 0.0)

    def allows(self, url: str, agent: str) -> bool:
        parts = urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        best = (-1, True)
        for allow, rule in self.groups.get(self._group(agent), []):
            pattern = re.escape(rule).replace(r"\*", ".*")
            if pattern.endswith(r"\$"):
                pattern = pattern[:-2] + "$"
            if re.match(pattern, path):
                best = max(best, (len(rule), allow))
        return best[1]
