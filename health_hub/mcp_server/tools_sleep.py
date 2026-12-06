
"""MCP tool: sleep_detail.

Returns deduplicated sleep sessions with stages for a date range.
Sessions are attributed by end_utc per SPEC section 7.3.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from health_hub.aggregate.sleep_dedup import deduplicate_sleep_sessions
from health_hub.aggregate.timewindow import day_bounds_utc, local_date_of
from health_hub.config import load_settings
from health_hub.mcp_server.server import get_db, mcp

_settings = load_settings()

_AWAKE_STAGES = frozenset({"awake", "awake_in_bed"})


def _parse_date(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _end_window(date_from: str, date_to: str) -> tuple[str, str]:
    """Return UTC bounds for the inclusive date range."""
    start = _parse_date(date_from)
    end = _parse_date(date_to) + timedelta(days=1)
    return (
        start.strftime("%Y-%m-%dT00:00:00Z"),
        end.strftime("%Y-%m-%dT00:00:00Z"),
    )


@mcp.tool()
async def sleep_detail(
    date_from: str,
    date_to: str,
) -> dict:
    """Get detailed sleep data with stages for a date range.

    Args:
        date_from: Start date YYYY-MM-DD
        date_to: End date YYYY-MM-DD (inclusive)
    """
    db = get_db()

    try:
        start_date = _parse_date(date_from).date()
        end_date = _parse_date(date_to).date()
    except ValueError:
        return {
            "sessions": [],
            "caveats": ["invalid date format, expected YYYY-MM-DD"],
        }

    if start_date > end_date:
        return {
            "sessions": [],
            "caveats": ["date_from must not be later than date_to"],
        }

    tz = _settings.timezone
    boundary = _settings.day_boundary_hour

    begin_utc, _ = day_bounds_utc(
        start_date.isoformat(), tz, boundary
    )
    _, finish_utc = day_bounds_utc(
        end_date.isoformat(), tz, boundary
    )

    cursor = await db.execute(
        "SELECT event_id, start_utc, end_utc, value_json "
        "FROM events WHERE data_type = 'sleep' "
        "AND julianday(end_utc) >= julianday(?) "
        "AND julianday(end_utc) < julianday(?) "
        "ORDER BY julianday(end_utc), event_id",
        (begin_utc, finish_utc),
    )

    sleep_rows = await cursor.fetchall()

    if not sleep_rows:
        return {
            "sessions": [],
            "caveats": [
                f"no sleep sessions for {date_from} to {date_to}"
            ],
        }

    sessions = []
    caveats: list[str] = []

    for row in sleep_rows:
        event_id, start_utc_val, end_utc_val, value_json = row

        stages = await _load_stages(db, event_id)

        time_in_bed, time_asleep = _parse_durations(
            value_json, stages
        )

        date_label = local_date_of(
            end_utc_val, tz, boundary
        )

        session = {
            "date": date_label,
            "start_utc": start_utc_val,
            "end_utc": end_utc_val,
            "time_in_bed_s": time_in_bed,
            "time_asleep_s": time_asleep,
            "stages": stages,
        }

        sessions.append(session)

    # Deduplicate separately for each attributed local date.
    selected = []

    for date_label in sorted({s["date"] for s in sessions}):
        daily_sessions = [
            s for s in sessions if s["date"] == date_label
        ]

        selected.extend(
            deduplicate_sleep_sessions(
                daily_sessions,
                get_start=lambda s: s["start_utc"],
                get_end=lambda s: s["end_utc"],
                get_quality=lambda s: (
                    bool(s["stages"]),
                    sum(
                        max(0, st["seconds"])
                        for st in s["stages"]
                    ),
                    len(s["stages"]),
                ),
            )
        )

    removed = len(sessions) - len(selected)

    if removed:
        caveats.append(
            f"{removed} overlapping sleep sessions excluded "
            "from results; original records preserved"
        )

    for session in selected:
        if not session["stages"]:
            caveats.append(
                f"sleep session ending {session['end_utc']} "
                "has no stage data"
            )

    return {
        "sessions": selected,
        "caveats": caveats or ["all sessions have stage data"],
    }


async def _load_stages(db, session_event_id: str) -> list[dict]:
    """Load sleep stages for one session."""
    cursor = await db.execute(
        "SELECT stage, start_utc, end_utc, seconds "
        "FROM sleep_stages WHERE session_event_id = ? "
        "ORDER BY julianday(start_utc)",
        (session_event_id,),
    )

    return [
        {
            "stage": r[0],
            "start_utc": r[1],
            "end_utc": r[2],
            "seconds": r[3],
        }
        for r in await cursor.fetchall()
    ]


def _parse_durations(
    value_json: str,
    stages: list[dict],
) -> tuple[int, int]:
    """Extract time in bed and time asleep in seconds."""
    try:
        data = json.loads(value_json)
    except (json.JSONDecodeError, TypeError):
        data = {}

    in_bed = data.get("duration_seconds")

    if in_bed is None and stages:
        in_bed = sum(s["seconds"] for s in stages)

    asleep = data.get("asleep_seconds")

    if asleep is None and stages:
        asleep = sum(
            s["seconds"]
            for s in stages
            if s["stage"] not in _AWAKE_STAGES
        )

    return int(in_bed or 0), int(asleep or 0)

