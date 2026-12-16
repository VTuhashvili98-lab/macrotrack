from calendar import monthrange
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo


class InvalidCalendarDayError(ValueError):
    pass


def to_utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("Timestamp must include a timezone")
    try:
        return value.astimezone(timezone.utc)
    except (OverflowError, ValueError) as exc:
        raise ValueError("Timestamp is out of range in UTC") from exc


def _offset_transition(before: datetime, after: datetime, zone: ZoneInfo) -> datetime:
    """Find a zone offset change between two UTC instants."""
    original_offset = before.astimezone(zone).utcoffset()
    while after - before > timedelta(microseconds=1):
        midpoint = before + (after - before) // 2
        if midpoint.astimezone(zone).utcoffset() == original_offset:
            before = midpoint
        else:
            after = midpoint
    return after


def _calendar_boundary(day: date, zone: ZoneInfo) -> datetime:
    midnight = datetime.combine(day, time.min)
    first, second = sorted(
        to_utc(midnight.replace(tzinfo=zone, fold=fold)) for fold in (0, 1)
    )
    first_local = first.astimezone(zone)
    if first == second:
        return first_local

    transition = _offset_transition(first, second, zone).astimezone(zone)
    if first_local.replace(tzinfo=None) == midnight:
        # Midnight is repeated. Choose its first occurrence unless the rollback
        # crosses into the previous day, making the calendar day discontinuous.
        if transition.date() < day:
            raise InvalidCalendarDayError(
                "Calendar day cannot be represented by one interval"
            )
        return first_local

    # Midnight does not exist: the first real instant is the forward transition.
    return transition


def _serializable_boundary(value: datetime) -> datetime:
    # RFC 3339 offsets have minute precision. Historical offsets may have seconds.
    offset = value.utcoffset()
    if offset is not None and offset % timedelta(minutes=1):
        return to_utc(value)
    return value


def calendar_day_bounds(day: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    start = _calendar_boundary(day, zone)
    end = _calendar_boundary(day + timedelta(days=1), zone)
    if start.date() != day or to_utc(start) >= to_utc(end):
        raise InvalidCalendarDayError("Calendar day has no duration")
    return _serializable_boundary(start), _serializable_boundary(end)


ProgressPeriod = Literal["day", "week", "month"]


def calendar_period_bounds(
    day: date, zone: ZoneInfo, period: ProgressPeriod
) -> tuple[datetime, datetime, int]:
    """Return local bounds and the number of calendar days, independent of DST."""
    if period == "day":
        first, days = day, 1
    elif period == "week":
        first, days = day - timedelta(days=day.weekday()), 7
    elif period == "month":
        first, days = day.replace(day=1), monthrange(day.year, day.month)[1]
    else:
        raise ValueError("Invalid progress period")

    # Apply the same skipped/discontinuous date policy as daily progress.
    start, end = calendar_day_bounds(first, zone)
    for offset in range(1, days):
        _, end = calendar_day_bounds(first + timedelta(days=offset), zone)
    return start, end, days
