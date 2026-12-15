from decimal import Decimal

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from macrotrack.models.nutrition_goal import NutritionGoal
from macrotrack.models.user import User


@pytest.fixture
def goal_user_id(db_session: Session) -> int:
    user = User(username="goal_user", password_hash="unused")
    db_session.add(user)
    db_session.flush()
    return user.id


def _goal(user_id: int) -> NutritionGoal:
    return NutritionGoal(
        user_id=user_id,
        calories=Decimal("3200"),
        protein=Decimal("160"),
        fat=Decimal("90"),
        carbs=Decimal("437.50"),
    )


def test_nutrition_goal_persists_decimal_values_and_timestamps(
    db_session: Session, goal_user_id: int
) -> None:
    db_session.add(_goal(goal_user_id))
    db_session.flush()

    goal = db_session.get(NutritionGoal, goal_user_id)
    assert goal is not None
    assert goal.calories == Decimal("3200")
    assert goal.carbs == Decimal("437.50")
    assert goal.created_at.utcoffset() is not None
    assert goal.updated_at == goal.created_at


def test_only_one_goal_per_user(db_session: Session, goal_user_id: int) -> None:
    db_session.add(_goal(goal_user_id))
    db_session.flush()

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(_goal(goal_user_id))
        db_session.flush()


def test_goal_requires_existing_user(db_session: Session) -> None:
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(_goal(-1))
        db_session.flush()


def test_deleting_user_cascades_to_goal(db_session: Session, goal_user_id: int) -> None:
    db_session.add(_goal(goal_user_id))
    db_session.flush()
    db_session.execute(delete(User).where(User.id == goal_user_id))

    assert (
        db_session.scalar(
            select(NutritionGoal).where(NutritionGoal.user_id == goal_user_id)
        )
        is None
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("calories", "0"),
        ("calories", "-1"),
        ("protein", "-1"),
        ("fat", "-1"),
        ("carbs", "-1"),
        ("calories", "NaN"),
        ("protein", "NaN"),
        ("fat", "NaN"),
        ("carbs", "NaN"),
    ],
)
def test_invalid_goal_values_rejected_by_database(
    db_session: Session, goal_user_id: int, field: str, value: str
) -> None:
    goal = _goal(goal_user_id)
    setattr(goal, field, Decimal(value))

    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.add(goal)
        db_session.flush()


def test_zero_macronutrient_targets_are_allowed(
    db_session: Session, goal_user_id: int
) -> None:
    goal = _goal(goal_user_id)
    goal.protein = goal.fat = goal.carbs = Decimal("0")
    db_session.add(goal)
    db_session.flush()

    assert db_session.get(NutritionGoal, goal_user_id) is not None
