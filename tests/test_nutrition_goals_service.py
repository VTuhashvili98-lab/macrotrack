from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from macrotrack.models.nutrition_goal import NutritionGoal
from macrotrack.models.user import User
from macrotrack.schemas.nutrition_goal import NutritionGoalWrite
from macrotrack.services.nutrition_goals import (
    delete_nutrition_goal,
    get_nutrition_goal,
    upsert_nutrition_goal,
)


@pytest.fixture
def user_ids(db_session: Session) -> tuple[int, int]:
    first = User(username="goal_service_first", password_hash="unused")
    second = User(username="goal_service_second", password_hash="unused")
    db_session.add_all([first, second])
    db_session.flush()
    ids = (first.id, second.id)
    db_session.commit()
    return ids


def _targets(calories: str = "2500.50") -> NutritionGoalWrite:
    return NutritionGoalWrite.model_validate(
        {
            "calories": calories,
            "protein": "130.25",
            "fat": "75.50",
            "carbs": "325.00",
        }
    )


def test_get_missing_goal(db_session: Session, user_ids: tuple[int, int]) -> None:
    assert get_nutrition_goal(db_session, user_ids[0]) is None


def test_upsert_creates_goal(db_session: Session, user_ids: tuple[int, int]) -> None:
    user_id = user_ids[0]
    goal = upsert_nutrition_goal(db_session, user_id, _targets())

    assert goal.calories == Decimal("2500.50")
    assert goal.protein == Decimal("130.25")
    assert goal.fat == Decimal("75.50")
    assert goal.carbs == Decimal("325.00")
    assert goal.created_at == goal.updated_at
    assert get_nutrition_goal(db_session, user_id) == goal


def test_upsert_replaces_all_targets_and_preserves_created_at(
    db_session: Session, user_ids: tuple[int, int]
) -> None:
    user_id = user_ids[0]
    first = upsert_nutrition_goal(db_session, user_id, _targets())
    old_timestamp = datetime(2000, 1, 1, tzinfo=timezone.utc)
    db_session.execute(
        update(NutritionGoal)
        .where(NutritionGoal.user_id == user_id)
        .values(updated_at=old_timestamp)
    )
    db_session.commit()

    # Keep an ORM instance in the identity map to verify RETURNING refreshes it.
    cached = db_session.get(NutritionGoal, user_id)
    assert cached is not None
    assert cached.updated_at == old_timestamp

    data = NutritionGoalWrite.model_validate(
        {"calories": "3000", "protein": "160", "fat": "90", "carbs": "387.50"}
    )
    result = upsert_nutrition_goal(db_session, user_id, data)

    assert result.model_dump(include=set(data.model_fields_set)) == data.model_dump()
    assert result.created_at == first.created_at
    assert result.updated_at > old_timestamp
    assert get_nutrition_goal(db_session, user_id) == result
    assert cached.calories == Decimal("3000")
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(NutritionGoal)
            .where(NutritionGoal.user_id == user_id)
        )
        == 1
    )


def test_upsert_repeated_request_keeps_one_goal(
    db_session: Session, user_ids: tuple[int, int]
) -> None:
    user_id = user_ids[0]
    data = _targets()
    first = upsert_nutrition_goal(db_session, user_id, data)
    second = upsert_nutrition_goal(db_session, user_id, data)

    assert second.created_at == first.created_at
    assert second.model_dump(include=set(data.model_fields_set)) == data.model_dump()
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(NutritionGoal)
            .where(NutritionGoal.user_id == user_id)
        )
        == 1
    )


def test_goals_are_isolated_by_user(
    db_session: Session, user_ids: tuple[int, int]
) -> None:
    first_id, second_id = user_ids
    first = upsert_nutrition_goal(db_session, first_id, _targets())
    second = upsert_nutrition_goal(db_session, second_id, _targets("3000"))

    assert get_nutrition_goal(db_session, first_id) == first
    assert get_nutrition_goal(db_session, second_id) == second

    upsert_nutrition_goal(db_session, first_id, _targets("3500"))
    assert get_nutrition_goal(db_session, second_id) == second

    assert delete_nutrition_goal(db_session, first_id) is True
    assert get_nutrition_goal(db_session, first_id) is None
    assert get_nutrition_goal(db_session, second_id) == second


def test_delete_missing_goal(db_session: Session, user_ids: tuple[int, int]) -> None:
    assert delete_nutrition_goal(db_session, user_ids[0]) is False


def test_delete_then_recreate_goal(
    db_session: Session, user_ids: tuple[int, int]
) -> None:
    user_id = user_ids[0]
    upsert_nutrition_goal(db_session, user_id, _targets())

    assert delete_nutrition_goal(db_session, user_id) is True
    assert delete_nutrition_goal(db_session, user_id) is False
    assert get_nutrition_goal(db_session, user_id) is None

    goal = upsert_nutrition_goal(db_session, user_id, _targets("3000"))
    assert goal.calories == Decimal("3000")
    assert get_nutrition_goal(db_session, user_id) == goal


def test_upsert_rolls_back_on_foreign_key_error(
    db_session: Session, user_ids: tuple[int, int]
) -> None:
    user_id = user_ids[0]
    existing = upsert_nutrition_goal(db_session, user_id, _targets())

    with pytest.raises(IntegrityError):
        upsert_nutrition_goal(db_session, -1, _targets())

    assert get_nutrition_goal(db_session, user_id) == existing
