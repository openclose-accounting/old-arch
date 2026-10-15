"""Shared lease policy for queued work and chat turns."""

from __future__ import annotations

import datetime as _dt


TURN_LEASE_SECONDS = 300


def lease_expired(value, lease_seconds: int = TURN_LEASE_SECONDS, *, now=None) -> bool:
    """Treat missing or invalid timestamps as expired; otherwise compare elapsed time."""
    if not value:
        return True
    try:
        claimed_at = value if isinstance(value, _dt.datetime) else _dt.datetime.fromisoformat(
            str(value).replace("Z", "+00:00")
        )
    except (TypeError, ValueError):
        return True
    current = now or _dt.datetime.now(_dt.timezone.utc)
    return current - claimed_at >= _dt.timedelta(seconds=max(0, lease_seconds))
