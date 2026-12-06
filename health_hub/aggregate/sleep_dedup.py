"""Shared deduplication for overlapping sleep sessions."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import TypeVar

T = TypeVar("T")


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value)


def deduplicate_sleep_sessions(
    sessions: list[T],
    get_start: Callable[[T], str],
    get_end: Callable[[T], str],
    get_quality: Callable[[T], tuple],
) -> list[T]:
    """Keep the best representative of substantially overlapping sessions."""

    def bounds(session):
        return (
            _parse_iso(get_start(session)),
            _parse_iso(get_end(session)),
        )

    def is_duplicate(first, second):
        a_start, a_end = bounds(first)
        b_start, b_end = bounds(second)

        a_duration = (a_end - a_start).total_seconds()
        b_duration = (b_end - b_start).total_seconds()

        if min(a_duration, b_duration) <= 0:
            return False

        overlap = (
            min(a_end, b_end) - max(a_start, b_start)
        ).total_seconds()

        if overlap <= 0:
            return False

        return overlap / max(a_duration, b_duration) >= 0.80

    ranked = sorted(
        sessions,
        key=lambda session: (
            get_quality(session),
            (bounds(session)[1] - bounds(session)[0]).total_seconds(),
            bounds(session)[1],
        ),
        reverse=True,
    )

    selected = []

    for session in ranked:
        if not any(
            is_duplicate(session, existing)
            for existing in selected
        ):
            selected.append(session)

    return sorted(selected, key=lambda session: bounds(session)[0])
