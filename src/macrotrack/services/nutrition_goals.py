from sqlalchemy import delete, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from macrotrack.models.nutrition_goal import NutritionGoal
from macrotrack.schemas.nutrition_goal import NutritionGoalRead, NutritionGoalWrite


def get_nutrition_goal(session: Session, user_id: int) -> NutritionGoalRead | None:
    goal = session.get(NutritionGoal, user_id, populate_existing=True)
    return NutritionGoalRead.model_validate(goal) if goal is not None else None


def upsert_nutrition_goal(
    session: Session, user_id: int, data: NutritionGoalWrite
) -> NutritionGoalRead:
    insert_statement = insert(NutritionGoal).values(
        user_id=user_id,
        calories=data.calories,
        protein=data.protein,
        fat=data.fat,
        carbs=data.carbs,
    )
    statement = insert_statement.on_conflict_do_update(
        index_elements=[NutritionGoal.user_id],
        set_={
            "calories": insert_statement.excluded.calories,
            "protein": insert_statement.excluded.protein,
            "fat": insert_statement.excluded.fat,
            "carbs": insert_statement.excluded.carbs,
            "updated_at": func.now(),
        },
    ).returning(NutritionGoal)

    try:
        goal = session.scalars(
            statement, execution_options={"populate_existing": True}
        ).one()
        result = NutritionGoalRead.model_validate(goal)
        session.commit()
    except Exception:
        session.rollback()
        raise

    return result


def delete_nutrition_goal(session: Session, user_id: int) -> bool:
    statement = (
        delete(NutritionGoal)
        .where(NutritionGoal.user_id == user_id)
        .returning(NutritionGoal.user_id)
    )

    try:
        deleted_user_id = session.execute(statement).scalar_one_or_none()
        session.commit()
    except Exception:
        session.rollback()
        raise

    return deleted_user_id is not None
