"""UTC time helpers. Python 3.10 has no datetime.UTC, and fromisoformat rejects Z."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

UTC = timezone.utc


def utcnow() -> datetime:
    """Current time in UTC, or AOI_NOW when set (demo and tests)."""
    raw = os.getenv("AOI_NOW")
    if raw and raw.strip():
        return parse_datetime(raw.strip())
    return datetime.now(UTC)


def parse_datetime(value: str | int | float | datetime | None) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)):
        if value == 0:
            return None
        dt = datetime.fromtimestamp(int(value), tz=UTC)
    else:
        text = str(value).strip()
        if not text or text == "0":
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        if " " in text and "T" not in text:
            text = text.replace(" ", "T", 1)
        dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def format_xai_time(dt: datetime) -> str:
    """xAI analytics timestamps: ``YYYY-MM-DD HH:MM:SS`` in Etc/GMT, end exclusive."""
    return dt.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")


def format_iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(UTC).isoformat()


def month_bounds(label: str) -> tuple[datetime, datetime]:
    try:
        start = datetime.strptime(label, "%Y-%m").replace(tzinfo=UTC)
    except ValueError as exc:
        raise ValueError(f"month must be YYYY-MM, got {label!r}") from exc
    if start.month == 12:
        end = datetime(start.year + 1, 1, 1, tzinfo=UTC)
    else:
        end = datetime(start.year, start.month + 1, 1, tzinfo=UTC)
    return start, end


def month_label(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m")


def recent_month_labels(now: datetime, count: int) -> list[str]:
    if count < 1:
        raise ValueError("month count must be at least 1")
    year, month = now.astimezone(UTC).year, now.astimezone(UTC).month
    labels: list[str] = []
    for _ in range(count):
        labels.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    return list(reversed(labels))


def months_overlapping(start: datetime, end: datetime) -> list[str]:
    if end <= start:
        return []
    cur = start.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    last = end.astimezone(UTC) - timedelta(microseconds=1)
    labels: list[str] = []
    while cur <= last:
        labels.append(month_label(cur))
        if cur.month == 12:
            cur = cur.replace(year=cur.year + 1, month=1)
        else:
            cur = cur.replace(month=cur.month + 1)
    return labels


def start_of_month(dt: datetime) -> datetime:
    current = dt.astimezone(UTC)
    return current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
