"""
Campus timezone utilities.

The institution operates in Hyderabad, India (Asia/Kolkata, IST, UTC+05:30).
All SQLAlchemy DateTime columns and gate validation checks store and compare
naive UTC datetimes, while student schedule inputs (exit_date/exit_time) and
human-facing UI/message formatting use campus IST time.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    CAMPUS_TZ = ZoneInfo("Asia/Kolkata")
except ZoneInfoNotFoundError:
    CAMPUS_TZ = timezone(timedelta(hours=5, minutes=30), name="IST")


def campus_now_ist() -> datetime:
    """Return the current timezone-aware datetime in campus IST (Asia/Kolkata)."""
    return datetime.now(CAMPUS_TZ)


def parse_ist_outpass_datetime(date_str: Optional[str], time_str: Optional[str]) -> datetime:
    """
    Parse YYYY-MM-DD and HH:MM (or 12-hour H:MM AM/PM) strings as timezone-aware campus IST datetime.
    Raises ValueError on missing or malformed inputs rather than falling back.
    """
    clean_date = (date_str or "").strip()
    clean_time = " ".join((time_str or "").strip().split())
    if not clean_date or not clean_time:
        raise ValueError("Both date (YYYY-MM-DD) and time (HH:MM) are required.")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %I:%M %p"):
        try:
            naive_dt = datetime.strptime(f"{clean_date} {clean_time.upper()}", fmt)
            return naive_dt.replace(tzinfo=CAMPUS_TZ)
        except ValueError:
            continue
    raise ValueError("Invalid date or time format. Expected YYYY-MM-DD and HH:MM.")


def ist_to_utc_naive(dt_ist: datetime) -> datetime:
    """Convert an IST datetime (aware or naive-IST) to a naive UTC datetime for DB storage."""
    if dt_ist.tzinfo is None:
        dt_ist = dt_ist.replace(tzinfo=CAMPUS_TZ)
    return dt_ist.astimezone(timezone.utc).replace(tzinfo=None)


def utc_naive_to_ist(dt: datetime) -> datetime:
    """Convert a naive-UTC (or timezone-aware) datetime to timezone-aware campus IST."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(CAMPUS_TZ)


def is_legacy_ist_authorization(auth) -> bool:
    """
    Identify pre-fix HOD-created GateAuthorization rows whose valid_from/valid_until
    were stored verbatim as naive IST wall-clock datetimes instead of naive UTC.

    Pre-fix hod_decision set:
      - valid_from = naive_exit_dt - 30m (00 seconds, 00 microseconds)
      - valid_until = naive_return_dt (if expected_return_time) or valid_from + 4h
    New UTC-converted HOD rows have valid_from = naive_exit_dt - 6h, so they cannot
    collide with naive_exit_dt - 30m for the same outpass schedule.
    """
    if auth is None or getattr(auth, "outpass", None) is None:
        return False

    outpass = auth.outpass
    if getattr(outpass, "hod_id", None) is None:
        return False

    valid_from = getattr(auth, "valid_from", None)
    valid_until = getattr(auth, "valid_until", None)
    if valid_from is None or valid_until is None:
        return False

    if (
        valid_from.second != 0
        or valid_from.microsecond != 0
        or valid_until.second != 0
        or valid_until.microsecond != 0
    ):
        return False

    clean_date = (getattr(outpass, "exit_date", None) or "").strip()
    clean_time = (getattr(outpass, "exit_time", None) or "").strip()
    if not clean_date or not clean_time:
        return False

    try:
        exit_dt_naive = datetime.strptime(f"{clean_date} {clean_time}", "%Y-%m-%d %H:%M")
    except ValueError:
        return False

    if valid_from.replace(tzinfo=None) != exit_dt_naive - timedelta(minutes=30):
        return False

    clean_return = (getattr(outpass, "expected_return_time", None) or "").strip()
    if clean_return:
        try:
            expected_until = datetime.strptime(f"{clean_date} {clean_return}", "%Y-%m-%d %H:%M")
        except ValueError:
            return False
    else:
        expected_until = valid_from.replace(tzinfo=None) + timedelta(hours=4)

    return valid_until.replace(tzinfo=None) == expected_until


def authorization_dt_to_ist(auth, dt: datetime) -> datetime:
    """
    Convert a GateAuthorization timestamp to timezone-aware IST for display,
    preserving legacy HOD-created naive-IST authorizations without double-shifting.
    """
    if is_legacy_ist_authorization(auth):
        if dt.tzinfo is None:
            return dt.replace(tzinfo=CAMPUS_TZ)
        return dt.astimezone(CAMPUS_TZ)
    return utc_naive_to_ist(dt)


def format_ist_datetime(dt: datetime, fmt: str = "%d-%b-%Y %I:%M %p") -> str:
    """Format a naive-UTC (or aware) datetime in campus IST."""
    return utc_naive_to_ist(dt).strftime(fmt)


def format_authorization_datetime(auth, dt: datetime, fmt: str = "%d-%b-%Y %I:%M %p") -> str:
    """Format a GateAuthorization timestamp in campus IST with legacy IST compatibility."""
    return authorization_dt_to_ist(auth, dt).strftime(fmt)
