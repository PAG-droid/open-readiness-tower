"""UTC policy for allocation windows, evidence expiry, and evaluation times."""

from datetime import UTC, datetime


def naive_utc_now() -> datetime:
    """Current UTC time without tzinfo: the historical default for record timestamps.

    Equivalent to the deprecated ``datetime.utcnow()``.
    """
    return datetime.now(UTC).replace(tzinfo=None)


def as_utc(value: datetime) -> datetime:
    """Interpret legacy naive timestamps as UTC; convert explicit offsets to UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
