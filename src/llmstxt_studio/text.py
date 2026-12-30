"""Small text helpers shared by every module."""

from __future__ import annotations

import math
import re

CJK = "\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af"
_WORD = re.compile(rf"[a-z0-9]+|[{CJK}]+")

STOPWORDS = frozenset(
    re.findall(
        r"\w+",
        "a an and are as at be by can do does for from how i in into is it its my of on or our "
        "that the their this to use using we what when where which who why will with you your",
    )
)


def squash(text: str) -> str:
    """One line, single spaces, without the arrow icons that sites put on links."""
    return re.sub(r"[\s\u2190-\u21ff\u2794\u279c\u27a1]+", " ", text or "").strip()


def plural(count: int, one: str, many: str) -> str:
    return f"{count:,} {one if count == 1 else many}"


def estimate_tokens(text: str) -> int:
    """Rough token count: about 4 characters per token, or 1 per CJK character.

    This is an estimate. Each model has its own tokenizer.
    """
    cjk = len(re.findall(f"[{CJK}]", text))
    return math.ceil((len(text) - cjk) / 4) + cjk


def _stem(word: str) -> str:
    """Very light stemming so that 'lockfiles' matches 'lockfile'."""
    if word.isdigit() or len(word) <= 3:
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("ing") and len(word) > 5:
        word = word[:-3]
    elif word.endswith("ed") and len(word) > 4:
        word = word[:-2]
    elif word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    if len(word) > 4 and word[-1] == "e":
        word = word[:-1]
    if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "ls":
        word = word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    """Lowercase words without stopwords. Korean, Japanese and Chinese become bigrams."""
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    out: list[str] = []
    for word in _WORD.findall(text.lower()):
        if re.match(f"[{CJK}]", word):
            out += [word[i : i + 2] for i in range(len(word) - 1)] or [word]
        elif word not in STOPWORDS and len(word) > 1:
            out.append(_stem(word))
    return out


def shorten(text: str, limit: int = 160) -> str:
    """Cut at a sentence end when there is one, otherwise at a word."""
    text = squash(text)
    if len(text) <= limit:
        return text
    head = text[:limit]
    stop = max(head.rfind(mark) for mark in (". ", "! ", "? ", "。"))
    if stop >= 50:
        return head[: stop + 1]
    return head[: head.rfind(" ") if " " in head else limit].rstrip(" ,;:-") + "..."
