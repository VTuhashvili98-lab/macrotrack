import re
from datetime import date, datetime
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, BeforeValidator

from macrotrack.time_utils import to_utc


def _require_datetime(value: object) -> object:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt ]", value):
        return value
    raise ValueError("Timestamp must be an ISO 8601 datetime with a timezone")


def _require_date(value: object) -> object:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return value
    raise ValueError("Calendar date must be in YYYY-MM-DD format")


UtcTimestamp = Annotated[
    AwareDatetime, BeforeValidator(_require_datetime), AfterValidator(to_utc)
]
CalendarDate = Annotated[date, BeforeValidator(_require_date)]
