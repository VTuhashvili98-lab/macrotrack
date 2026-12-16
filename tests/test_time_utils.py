from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from pydantic import TypeAdapter, ValidationError

from macrotrack.schemas.time import CalendarDate, UtcTimestamp
from macrotrack.time_utils import calendar_day_bounds, to_utc


@pytest.mark.parametrize(
    "value",
    [
        0,
        1760000000,
        1760000000.5,
        "1760000000",
        "2026-12-15",
        "2026-12-15T09:00:00",
        "2026-02-30T00:00:00Z",
        "2026-12-15T00:00:00+24:00",
        "0001-01-01T00:00:00+01:00",
        "9999-12-31T23:59:59-01:00",
        datetime(2026, 12, 15),
    ],
)
def test_reject_invalid_timestamp(value: object) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(UtcTimestamp).validate_python(value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (
            "2026-12-15T09:00:00+03:00",
            datetime(2026, 12, 15, 6, tzinfo=timezone.utc),
        ),
        ("0001-01-01T01:00:00+01:00", datetime.min.replace(tzinfo=timezone.utc)),
        (
            "9999-12-31T22:59:59.999999-01:00",
            datetime.max.replace(tzinfo=timezone.utc),
        ),
        (
            datetime(2026, 11, 1, 1, 30, tzinfo=ZoneInfo("America/New_York"), fold=1),
            datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc),
        ),
    ],
)
def test_normalize_timestamp(value: object, expected: datetime) -> None:
    result = TypeAdapter(UtcTimestamp).validate_python(value)
    assert result == expected
    assert result.tzinfo is timezone.utc


@pytest.mark.parametrize(
    "value", [0, "0", "2026-12-15T00:00:00", "2026-02-30", datetime(2026, 12, 15)]
)
def test_reject_non_calendar_date(value: object) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(CalendarDate).validate_python(value)


def test_accept_leap_day() -> None:
    assert TypeAdapter(CalendarDate).validate_python("2024-02-29") == date(2024, 2, 29)


@pytest.mark.parametrize(
    ("day", "zone", "start_utc", "duration"),
    [
        (
            date(2026, 3, 8),
            "America/New_York",
            datetime(2026, 3, 8, 5, tzinfo=timezone.utc),
            23,
        ),
        (
            date(2026, 11, 1),
            "America/New_York",
            datetime(2026, 11, 1, 4, tzinfo=timezone.utc),
            25,
        ),
        (
            date(2018, 11, 4),
            "America/Sao_Paulo",
            datetime(2018, 11, 4, 3, tzinfo=timezone.utc),
            23,
        ),
        (
            date(2020, 11, 1),
            "America/Havana",
            datetime(2020, 11, 1, 4, tzinfo=timezone.utc),
            25,
        ),
        (
            date(2011, 12, 29),
            "Pacific/Apia",
            datetime(2011, 12, 29, 10, tzinfo=timezone.utc),
            24,
        ),
    ],
)
def test_calendar_day_transitions(
    day: date, zone: str, start_utc: datetime, duration: int
) -> None:
    tz = ZoneInfo(zone)
    start, end = calendar_day_bounds(day, tz)
    assert to_utc(start) == start_utc
    assert to_utc(end) - start_utc == timedelta(hours=duration)
    assert to_utc(start).astimezone(tz) == start
    assert start.date() == day


@pytest.mark.parametrize(
    ("day", "zone"),
    [
        (date(2011, 12, 30), "Pacific/Apia"),
        (date(2009, 11, 1), "America/St_Johns"),
    ],
)
def test_reject_unrepresentable_calendar_day(day: date, zone: str) -> None:
    with pytest.raises(ValueError):
        calendar_day_bounds(day, ZoneInfo(zone))


def test_historical_offset_with_seconds_is_returned_in_utc() -> None:
    start, end = calendar_day_bounds(date(1900, 1, 1), ZoneInfo("Europe/Moscow"))
    assert start == datetime(1899, 12, 31, 21, 29, 43, tzinfo=timezone.utc)
    assert end - start == timedelta(days=1)
    assert start.tzinfo is end.tzinfo is timezone.utc
