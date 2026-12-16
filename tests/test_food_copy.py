from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from macrotrack.models.food_entry import FoodEntry
from macrotrack.models.product import Product
from macrotrack.models.user import User
from macrotrack.schemas.food_copy import CopyDay
from macrotrack.services.food_copy import copy_food_entries
from macrotrack.services.food_entries import InvalidPeriodError


def test_copy_limit_and_rollback(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = User(username="copy_owner", password_hash="unused")
    product = Product(
        name="Copy product",
        calories=Decimal("100"),
        protein=Decimal("1"),
        fat=Decimal("2"),
        carbs=Decimal("3"),
    )
    db_session.add_all([user, product])
    db_session.flush()
    user_id = user.id
    source = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    db_session.add_all(
        FoodEntry(
            user_id=user_id,
            product_id=product.id,
            product_name=product.name,
            calories_per_100g=product.calories,
            protein_per_100g=product.protein,
            fat_per_100g=product.fat,
            carbs_per_100g=product.carbs,
            grams=Decimal("100"),
            eaten_at=source,
        )
        for _ in range(101)
    )
    db_session.commit()
    request = CopyDay(
        scope="day",
        source_day=date(2026, 1, 1),
        target_day=date(2026, 1, 2),
        timezone_name="UTC",
    )
    count = select(func.count()).where(FoodEntry.user_id == user_id)
    with monkeypatch.context() as patch:
        patch.setattr("macrotrack.services.food_copy.MAX_COPY_ENTRIES", 100)
        with pytest.raises(InvalidPeriodError):
            copy_food_entries(db_session, user_id, request)
    assert db_session.scalar(count) == 101

    def fail_commit() -> None:
        assert db_session.scalar(count) == 202
        raise RuntimeError("Simulated commit failure")

    with monkeypatch.context() as patch:
        patch.setattr(db_session, "commit", fail_commit)
        with pytest.raises(RuntimeError, match="Simulated commit failure"):
            copy_food_entries(db_session, user_id, request)
    assert db_session.scalar(count) == 101
    result = copy_food_entries(db_session, user_id, request)
    assert result is not None and result.copied_count == 101
    assert db_session.scalar(count) == 202
