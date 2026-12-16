from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal

from sqlalchemy import ColumnElement, Subquery, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from macrotrack.config import DEFAULT_PAGE_SIZE, MAX_PAGE_OFFSET, MAX_PAGE_SIZE
from macrotrack.database import write_transaction
from macrotrack.models.food_entry import FoodEntry
from macrotrack.models.product import Product
from macrotrack.schemas.food_entry import (
    FoodEntryCreate,
    FoodEntryRead,
    FoodEntrySummary,
    FoodEntryUpdate,
    MealSummary,
    MealType,
)
from macrotrack.services.recipes import get_recipe
from macrotrack.time_utils import to_utc


class InvalidPeriodError(ValueError):
    pass


class ProductNotFoundError(Exception):
    pass


def _read_entries(
    session: Session,
    user_id: int,
    *,
    entry_id: int | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int | None = None,
    offset: int = 0,
    meal_type: MealType | None = None,
) -> list[FoodEntryRead]:
    portion = FoodEntry.grams / 100

    statement = (
        select(
            FoodEntry.id,
            FoodEntry.product_id,
            FoodEntry.product_name,
            FoodEntry.recipe_id,
            FoodEntry.recipe_name,
            FoodEntry.grams,
            FoodEntry.meal_type,
            FoodEntry.eaten_at,
            FoodEntry.created_at,
            (FoodEntry.calories_per_100g * portion).label("calories"),
            (FoodEntry.protein_per_100g * portion).label("protein"),
            (FoodEntry.fat_per_100g * portion).label("fat"),
            (FoodEntry.carbs_per_100g * portion).label("carbs"),
        )
        .where(FoodEntry.user_id == user_id)
        .order_by(FoodEntry.eaten_at.desc(), FoodEntry.id.desc())
    )

    if entry_id is not None:
        statement = statement.where(FoodEntry.id == entry_id)
    if start is not None:
        statement = statement.where(FoodEntry.eaten_at >= start)
    if end is not None:
        statement = statement.where(FoodEntry.eaten_at < end)
    if meal_type is not None:
        statement = statement.where(FoodEntry.meal_type == meal_type)
    if limit is not None:
        statement = statement.limit(limit).offset(offset)

    return [
        FoodEntryRead.model_validate(row._mapping) for row in session.execute(statement)
    ]


def summarize_meals(
    session: Session, user_id: int, start: datetime, end: datetime
) -> list[MealSummary]:
    start, end = _normalize_period(start, end)
    statement = (
        select(FoodEntry.meal_type, *nutrition_totals_columns())
        .select_from(FoodEntry)
        .where(
            FoodEntry.user_id == user_id,
            FoodEntry.eaten_at >= start,
            FoodEntry.eaten_at < end,
        )
        .group_by(FoodEntry.meal_type)
        .order_by(FoodEntry.meal_type)
    )
    rows = session.execute(statement).mappings()
    return [MealSummary.model_validate(row) for row in rows]


def get_food_entry(
    session: Session, user_id: int, entry_id: int
) -> FoodEntryRead | None:
    entries = _read_entries(session, user_id, entry_id=entry_id)
    return entries[0] if entries else None


def _normalize_period(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    if start.utcoffset() is None or end.utcoffset() is None:
        raise InvalidPeriodError("Period boundaries must include a timezone")
    try:
        start_utc = to_utc(start)
        end_utc = to_utc(end)
    except ValueError as exc:
        raise InvalidPeriodError("Period boundaries are out of range") from exc
    if start_utc >= end_utc:
        raise InvalidPeriodError("Start must be before end")
    return start_utc, end_utc


def list_food_entries(
    session: Session,
    user_id: int,
    start: datetime,
    end: datetime,
    *,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
    meal_type: MealType | None = None,
) -> list[FoodEntryRead]:
    start, end = _normalize_period(start, end)
    if not 1 <= limit <= MAX_PAGE_SIZE:
        raise ValueError("Invalid page size")
    if not 0 <= offset <= MAX_PAGE_OFFSET:
        raise ValueError("Invalid page offset")

    return _read_entries(
        session,
        user_id,
        start=start,
        end=end,
        limit=limit,
        offset=offset,
        meal_type=meal_type,
    )


def nutrition_totals_columns() -> tuple[ColumnElement[Decimal], ...]:
    portion = FoodEntry.grams / 100
    zero = Decimal("0")
    return (
        func.coalesce(func.sum(FoodEntry.calories_per_100g * portion), zero).label(
            "calories"
        ),
        func.coalesce(func.sum(FoodEntry.protein_per_100g * portion), zero).label(
            "protein"
        ),
        func.coalesce(func.sum(FoodEntry.fat_per_100g * portion), zero).label("fat"),
        func.coalesce(func.sum(FoodEntry.carbs_per_100g * portion), zero).label(
            "carbs"
        ),
    )


def food_entry_totals(user_id: int, start: datetime, end: datetime) -> Subquery:
    """Build a single aggregate row for a user's half-open time interval."""
    start, end = _normalize_period(start, end)
    statement = (
        select(*nutrition_totals_columns())
        .select_from(FoodEntry)
        .where(
            FoodEntry.user_id == user_id,
            FoodEntry.eaten_at >= start,
            FoodEntry.eaten_at < end,
        )
    )

    return statement.subquery()


def summarize_food_entries(
    session: Session, user_id: int, start: datetime, end: datetime
) -> FoodEntrySummary:
    statement = select(food_entry_totals(user_id, start, end))
    result = session.execute(statement).mappings().one()
    return FoodEntrySummary.model_validate(result)


def _get_entry_for_update(
    session: Session, user_id: int, entry_id: int
) -> FoodEntry | None:
    return session.scalar(
        select(FoodEntry)
        .where(FoodEntry.id == entry_id, FoodEntry.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


@contextmanager
def _entry_transaction(session: Session) -> Iterator[None]:
    try:
        with write_transaction(session):
            yield
    except IntegrityError as exc:
        constraint_name = getattr(
            getattr(exc.orig, "diag", None),
            "constraint_name",
            None,
        )
        if constraint_name == "food_entries_product_id_fkey":
            raise ProductNotFoundError("Product not found") from exc
        raise


def _read_saved_entry(session: Session, entry: FoodEntry) -> FoodEntryRead:
    session.flush()
    result = get_food_entry(session, entry.user_id, entry.id)
    if result is None:
        raise RuntimeError("Saved food entry could not be read")
    return result


def _snapshot_product(session: Session, entry: FoodEntry, product_id: int) -> None:
    # Read one current version even if the session has a cached Product.
    product = session.get(
        Product, product_id, populate_existing=True, with_for_update={"read": True}
    )
    if product is None:
        raise ProductNotFoundError("Product not found")
    entry.recipe_id = None
    entry.recipe_name = None
    entry.product_id = product.id
    entry.product_name = product.name
    entry.calories_per_100g = product.calories
    entry.protein_per_100g = product.protein
    entry.fat_per_100g = product.fat
    entry.carbs_per_100g = product.carbs


def _snapshot_recipe(session: Session, entry: FoodEntry, recipe_id: int) -> None:
    # get_recipe reads the recipe and all ingredients in one SQL statement.
    recipe = get_recipe(session, entry.user_id, recipe_id)
    entry.product_id = None
    entry.product_name = None
    entry.recipe_id = recipe.id
    entry.recipe_name = recipe.name
    entry.calories_per_100g = recipe.per_100g.calories
    entry.protein_per_100g = recipe.per_100g.protein
    entry.fat_per_100g = recipe.per_100g.fat
    entry.carbs_per_100g = recipe.per_100g.carbs


def create_food_entry(
    session: Session, user_id: int, data: FoodEntryCreate
) -> FoodEntryRead:
    with _entry_transaction(session):
        entry = FoodEntry(
            user_id=user_id,
            grams=data.grams,
            meal_type=data.meal_type,
            eaten_at=data.eaten_at,
        )
        if data.product_id is not None:
            _snapshot_product(session, entry, data.product_id)
        elif data.recipe_id is not None:
            _snapshot_recipe(session, entry, data.recipe_id)
        else:
            raise ValueError("Missing food source")
        session.add(entry)
        return _read_saved_entry(session, entry)


def update_food_entry(
    session: Session, user_id: int, entry_id: int, data: FoodEntryUpdate
) -> FoodEntryRead | None:
    with _entry_transaction(session):
        entry = _get_entry_for_update(session, user_id, entry_id)
        if entry is None:
            return None

        if data.product_id is not None and data.product_id != entry.product_id:
            _snapshot_product(session, entry, data.product_id)
        if data.recipe_id is not None and data.recipe_id != entry.recipe_id:
            _snapshot_recipe(session, entry, data.recipe_id)
        if data.meal_type is not None:
            entry.meal_type = data.meal_type
        if data.grams is not None:
            entry.grams = data.grams
        if data.eaten_at is not None:
            entry.eaten_at = data.eaten_at

        return _read_saved_entry(session, entry)


def delete_food_entry(session: Session, user_id: int, entry_id: int) -> bool:
    with _entry_transaction(session):
        entry = _get_entry_for_update(session, user_id, entry_id)
        if entry is None:
            return False

        session.delete(entry)
        return True
