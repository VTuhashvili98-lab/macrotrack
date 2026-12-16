from datetime import datetime, timedelta, timezone

from sqlalchemy import DateTime, Subquery, func, literal, select, union_all
from sqlalchemy.orm import Session

from macrotrack.database import write_transaction
from macrotrack.models.nutrition_goal import NutritionGoal, NutritionGoalHistory
from macrotrack.models.user import User
from macrotrack.schemas.nutrition_goal import (
    NutritionGoalRead,
    NutritionGoalVersion,
    NutritionGoalWrite,
)


def get_nutrition_goal(session: Session, user_id: int) -> NutritionGoalRead | None:
    goal = session.get(NutritionGoal, user_id, populate_existing=True)
    return NutritionGoalRead.model_validate(goal) if goal is not None else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lock_owner(session: Session, user_id: int) -> None:
    # Stable parent row serializes creation, update and deletion, including gaps
    # with no current goal. The FK still rejects nonexistent users on creation.
    session.execute(select(User.id).where(User.id == user_id).with_for_update())


def _transition_time(
    session: Session, user_id: int, goal: NutritionGoal | None
) -> datetime:
    now = _now()
    if goal is not None:
        return max(now, goal.updated_at + timedelta(microseconds=1))
    last_end = session.scalar(
        select(func.max(NutritionGoalHistory.valid_until)).where(
            NutritionGoalHistory.user_id == user_id
        )
    )
    return max(now, last_end) if last_end is not None else now


def _archive(session: Session, goal: NutritionGoal, end: datetime) -> None:
    session.add(
        NutritionGoalHistory(
            user_id=goal.user_id,
            valid_from=goal.updated_at,
            valid_until=end,
            calories=goal.calories,
            protein=goal.protein,
            fat=goal.fat,
            carbs=goal.carbs,
        )
    )


def upsert_nutrition_goal(
    session: Session, user_id: int, data: NutritionGoalWrite
) -> NutritionGoalRead:
    with write_transaction(session):
        _lock_owner(session, user_id)
        goal = session.get(NutritionGoal, user_id, populate_existing=True)
        values = data.model_dump()
        if goal is None:
            at = _transition_time(session, user_id, None)
            goal = NutritionGoal(
                user_id=user_id, created_at=at, updated_at=at, **values
            )
            session.add(goal)
        elif any(getattr(goal, key) != value for key, value in values.items()):
            at = _transition_time(session, user_id, goal)
            _archive(session, goal, at)
            for key, value in values.items():
                setattr(goal, key, value)
            goal.updated_at = at
        session.flush()
        # Return canonical database decimals, matching subsequent GET responses.
        session.refresh(goal)
        return NutritionGoalRead.model_validate(goal)


def delete_nutrition_goal(session: Session, user_id: int) -> bool:
    with write_transaction(session):
        _lock_owner(session, user_id)
        goal = session.get(NutritionGoal, user_id, populate_existing=True)
        if goal is None:
            return False
        _archive(session, goal, _transition_time(session, user_id, goal))
        session.delete(goal)
        return True


def goal_versions(user_id: int) -> Subquery:
    """Combine closed periods and the current open period in one SQL snapshot."""
    closed = select(
        NutritionGoalHistory.valid_from,
        NutritionGoalHistory.valid_until,
        NutritionGoalHistory.calories,
        NutritionGoalHistory.protein,
        NutritionGoalHistory.fat,
        NutritionGoalHistory.carbs,
    ).where(NutritionGoalHistory.user_id == user_id)
    current = select(
        NutritionGoal.updated_at.label("valid_from"),
        literal(None, type_=DateTime(timezone=True)).label("valid_until"),
        NutritionGoal.calories,
        NutritionGoal.protein,
        NutritionGoal.fat,
        NutritionGoal.carbs,
    ).where(NutritionGoal.user_id == user_id)
    return union_all(closed, current).subquery()


def list_nutrition_goal_history(
    session: Session, user_id: int, *, limit: int, offset: int
) -> list[NutritionGoalVersion]:
    versions = goal_versions(user_id)
    statement = (
        select(versions)
        .order_by(versions.c.valid_from.desc())
        .limit(limit)
        .offset(offset)
    )
    return [
        NutritionGoalVersion.model_validate(row)
        for row in session.execute(statement).mappings()
    ]
