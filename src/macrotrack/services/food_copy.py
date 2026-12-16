from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from macrotrack.models.food_entry import FoodEntry
from macrotrack.schemas.food_copy import CopyEntry, CopyMeal, CopyRequest, CopyResult
from macrotrack.services.food_entries import InvalidPeriodError
from macrotrack.time_utils import calendar_day_bounds, to_utc

MAX_COPY_ENTRIES = 1000


def _move_time(value: datetime, day: date, zone: ZoneInfo) -> datetime:
    local = value.astimezone(zone)
    if local.date() == day:
        raise InvalidPeriodError("Choose a different target day")

    # Choose the first occurrence of a repeated time. Never shift through a gap.
    target = datetime.combine(day, local.time(), tzinfo=zone).replace(fold=0)
    utc = to_utc(target)
    if utc.astimezone(zone).replace(tzinfo=None) != target.replace(tzinfo=None):
        raise InvalidPeriodError("Local time does not exist on the target day")
    return utc


def _prepare_copies(
    session: Session, user_id: int, data: CopyRequest
) -> list[dict[str, object]]:
    zone = ZoneInfo(data.timezone_name)
    calendar_day_bounds(data.target_day, zone)
    statement = select(
        FoodEntry.product_id, FoodEntry.grams, FoodEntry.meal_type, FoodEntry.eaten_at
    ).where(FoodEntry.user_id == user_id)
    if isinstance(data, CopyEntry):
        statement = statement.where(FoodEntry.id == data.entry_id)
    else:
        if data.source_day == data.target_day:
            raise InvalidPeriodError("Choose a different target day")
        start, end = calendar_day_bounds(data.source_day, zone)
        statement = statement.where(
            FoodEntry.eaten_at >= to_utc(start), FoodEntry.eaten_at < to_utc(end)
        )
        if isinstance(data, CopyMeal):
            statement = statement.where(FoodEntry.meal_type == data.meal_type)

    # Keep source references valid until the new rows have been inserted.
    rows = session.execute(
        statement.order_by(FoodEntry.id)
        .limit(MAX_COPY_ENTRIES + 1)
        .with_for_update(read=True)
    ).all()
    if len(rows) > MAX_COPY_ENTRIES:
        raise InvalidPeriodError(f"Cannot copy more than {MAX_COPY_ENTRIES} entries")
    return [
        {
            "user_id": user_id,
            "product_id": row.product_id,
            "grams": row.grams,
            "meal_type": row.meal_type,
            "eaten_at": _move_time(row.eaten_at, data.target_day, zone),
        }
        for row in rows
    ]


def copy_food_entries(
    session: Session, user_id: int, data: CopyRequest
) -> CopyResult | None:
    try:
        try:
            copies = _prepare_copies(session, user_id, data)
        except InvalidPeriodError:
            raise
        except (ZoneInfoNotFoundError, OverflowError, ValueError) as exc:
            raise InvalidPeriodError("Invalid calendar day or timezone") from exc

        if not copies:
            session.rollback()
            return None
        session.execute(insert(FoodEntry), copies)
        result = CopyResult(copied_count=len(copies))
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise
