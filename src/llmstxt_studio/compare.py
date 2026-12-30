"""Validate several sites and rank them."""

from __future__ import annotations

from pathlib import Path

from .fetch import Fetcher
from .validate import Report, validate_site


def read_targets(path: str) -> list[str]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [x.split("#")[0].strip() for x in lines if x.split("#")[0].strip()]


def compare(targets: list[str], fetcher: Fetcher, progress=None, **options) -> list[Report]:
    reports = [validate_site(t, fetcher, progress=progress, **options) for t in targets]
    return sorted(reports, key=lambda r: -(r.scores.get("overall") or 0))
