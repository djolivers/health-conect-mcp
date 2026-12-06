"""Tests for sleep session deduplication."""

from health_hub.aggregate.sleep_dedup import deduplicate_sleep_sessions


def _session(start, end, quality=1):
    return {
        "start_utc": start,
        "end_utc": end,
        "quality": quality,
    }


def _dedup(sessions):
    return deduplicate_sleep_sessions(
        sessions,
        get_start=lambda s: s["start_utc"],
        get_end=lambda s: s["end_utc"],
        get_quality=lambda s: (s["quality"],),
    )


def test_empty_sessions():
    assert _dedup([]) == []


def test_single_session():
    a = _session(
        "2026-12-05T22:00:00Z",
        "2026-12-06T06:00:00Z",
    )
    assert _dedup([a]) == [a]


def test_duplicate_sessions():
    a = _session(
        "2026-12-05T22:00:00Z",
        "2026-12-06T06:00:00Z",
    )
    b = dict(a)

    assert len(_dedup([a, b])) == 1


def test_duplicate_prefers_higher_quality():
    a = _session(
        "2026-12-05T22:00:00Z",
        "2026-12-06T06:00:00Z",
        quality=1,
    )
    b = _session(
        "2026-12-05T22:00:00Z",
        "2026-12-06T06:00:00Z",
        quality=10,
    )

    assert _dedup([a, b]) == [b]
    assert _dedup([b, a]) == [b]


def test_separate_sessions_are_preserved():
    a = _session(
        "2026-12-05T22:00:00Z",
        "2026-12-06T06:00:00Z",
    )
    b = _session(
        "2026-12-06T13:00:00Z",
        "2026-12-06T14:00:00Z",
    )

    result = _dedup([a, b])

    assert len(result) == 2
    assert a in result
    assert b in result
