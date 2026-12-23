"""Timezone and business-hours utilities with safe Windows/Linux fallback."""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_FALLBACK_OFFSETS: dict[str, int] = {
    "asia/jakarta": 7,
    "asia/pontianak": 7,
    "asia/makassar": 8,
    "asia/jayapura": 9,
    "utc": 0,
}


def get_timezone(tz_name: str = "Asia/Jakarta") -> tzinfo:
    """Resolve an IANA timezone name with a safe fixed-offset fallback."""
    cleaned = (tz_name or "Asia/Jakarta").strip()
    try:
        return ZoneInfo(cleaned)
    except ZoneInfoNotFoundError:
        hours = _FALLBACK_OFFSETS.get(cleaned.lower(), 7)
        return timezone(timedelta(hours=hours))


def now_local(tz_name: str = "Asia/Jakarta") -> datetime:
    """Return the current aware datetime in the configured timezone."""
    return datetime.now(get_timezone(tz_name))


def parse_hhmm(value: str) -> time:
    """Parse an HH:MM string into a datetime.time object."""
    parts = value.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Format jam tidak valid: '{value}'. Gunakan HH:MM.")
    hour, minute = int(parts[0]), int(parts[1])
    return time(hour=hour, minute=minute)


def is_within_business_hours(
    start_hhmm: str = "08:00",
    end_hhmm: str = "20:00",
    tz_name: str = "Asia/Jakarta",
    *,
    now: datetime | None = None,
) -> bool:
    """Return True if the given (or current) local time falls within business hours."""
    tz = get_timezone(tz_name)
    current = now.astimezone(tz) if now is not None else datetime.now(tz)
    current_t = current.time()
    start_t = parse_hhmm(start_hhmm)
    end_t = parse_hhmm(end_hhmm)

    if start_t <= end_t:
        return start_t <= current_t <= end_t
    # Overnight window (e.g., 22:00 - 06:00)
    return current_t >= start_t or current_t <= end_t


def format_local_timestamp(
    raw_timestamp: str,
    tz_name: str = "Asia/Jakarta",
    label: str = "WIB",
) -> str:
    """Convert a SQLite UTC timestamp ('YYYY-MM-DD HH:MM:SS') into local display format."""
    if not raw_timestamp:
        return "-"
    text = raw_timestamp.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            dt = datetime.strptime(text, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            local_dt = dt.astimezone(get_timezone(tz_name))
            return f"{local_dt.strftime('%d/%m/%Y %H:%M')} {label}"
        except ValueError:
            continue
    return text
