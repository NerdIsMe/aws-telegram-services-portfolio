from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain.tools import tool


@tool(parse_docstring=True)
def calculate_date_from_offset(
    base_date: str,
    days: int = 0,
    weeks: int = 0,
    hours: int = 0,
) -> str:
    """Calculates a future or past date by applying an offset to a base date.

    Args:
        base_date: The starting date in ISO format.
        days: Number of days to add or subtract.
        weeks: Number of weeks to add or subtract.
        hours: Number of hours to add or subtract.

    Returns:
        The resulting ISO datetime string, or an error string when parsing fails.
    """
    try:
        clean_base_date = base_date.replace("Z", "+00:00")
        target_dt = datetime.fromisoformat(clean_base_date) + timedelta(
            days=days,
            weeks=weeks,
            hours=hours,
        )
        return target_dt.isoformat()
    except ValueError as exc:
        return (
            "Error parsing date. Ensure you are providing a valid ISO format string. "
            f"Details: {exc}"
        )


@tool(parse_docstring=True)
def calculate_date_difference(start_date: str, end_date: str) -> str:
    """Calculates the difference between two dates.

    Args:
        start_date: The earlier date in ISO format.
        end_date: The later date in ISO format.

    Returns:
        A human-readable difference string, or an error string when parsing fails.
    """
    try:
        clean_start_date = start_date.replace("Z", "+00:00")
        clean_end_date = end_date.replace("Z", "+00:00")
        delta = datetime.fromisoformat(clean_end_date) - datetime.fromisoformat(clean_start_date)
        total_seconds = delta.total_seconds()
        days = abs(delta.days)
        hours = int(abs(total_seconds) % 86400 // 3600)
        if total_seconds < 0:
            return f"The end_date is BEFORE the start_date by {days} days and {hours} hours."
        return f"The difference is {days} days and {hours} hours."
    except ValueError as exc:
        return (
            "Error parsing dates. Ensure you are providing valid ISO format strings. "
            f"Details: {exc}"
        )


def get_time_in_timezone(timezone_str: str) -> str:
    """Gets the current time in a specified timezone.

    Args:
        timezone_str: The IANA timezone name.

    Returns:
        A formatted timezone-aware timestamp.

    Raises:
        ValueError: If the timezone string is invalid.
    """
    try:
        timezone = ZoneInfo(timezone_str)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Invalid timezone string provided: '{timezone_str}'") from exc
    return datetime.now(timezone).strftime("%a. %Y-%m-%d %H:%M:%S %Z")