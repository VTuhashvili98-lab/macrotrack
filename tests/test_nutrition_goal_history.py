from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from secrets import token_hex

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from macrotrack.models.nutrition_goal import NutritionGoalHistory
from macrotrack.models.product import Product
from macrotrack.models.user import User
from macrotrack.schemas.nutrition_goal import NutritionGoalWrite
from macrotrack.services.nutrition_goals import (
    list_nutrition_goal_history,
    upsert_nutrition_goal,
)
from macrotrack.tokens import create_access_token

URL = "/nutrition-goals"
TARGETS = {"calories": "1000", "protein": "100", "fat": "0", "carbs": "200"}


def test_history_and_calendar_progress(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = User(username="history_owner", password_hash="unused")
    other = User(username="history_other", password_hash="unused")
    product = Product(
        name="History food",
        calories=Decimal(100),
        protein=Decimal(10),
        fat=Decimal(5),
        carbs=Decimal(20),
    )
    db_session.add_all([owner, other, product])
    db_session.commit()
    headers = {"Authorization": f"Bearer {create_access_token(owner.id)}"}
    other_headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}
    now = datetime(2026, 12, 14, 10, tzinfo=timezone.utc)
    monkeypatch.setattr("macrotrack.services.nutrition_goals._now", lambda: now)
    assert client.get(URL + "/history", headers=headers).json() == []
    assert client.get(URL + "/history").status_code == 401

    def put(calories: str) -> dict[str, object]:
        response = client.put(
            URL, headers=headers, json=TARGETS | {"calories": calories}
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert isinstance(data, dict)
        return data

    def progress(day: str, period: str = "day") -> Response:
        return client.get(
            URL + "/progress",
            headers=headers,
            params={"day": day, "timezone_name": "Europe/Moscow", "period": period},
        )

    first = put("1000")
    assert put("1000") == first  # no-op updates do not create history
    # Midnight in Moscow: old goal applies to Dec 15, new to Dec 16.
    now = datetime(2026, 12, 15, 21, tzinfo=timezone.utc)
    second = put("2000")
    assert first["created_at"] == second["created_at"]
    assert Decimal(progress("2026-12-15").json()["calories"]["target"]) == 1000
    assert Decimal(progress("2026-12-16").json()["calories"]["target"]) == 2000
    assert progress("2026-12-13").status_code == 404
    # Same-day changes are retained in history, latest wins for that day.
    now = datetime(2026, 12, 16, 11, tzinfo=timezone.utc)
    put("2500")
    assert Decimal(progress("2026-12-16").json()["calories"]["target"]) == 2500
    now = datetime(2026, 12, 17, 10, tzinfo=timezone.utc)
    assert client.delete(URL, headers=headers).status_code == 204
    assert client.get(URL, headers=headers).status_code == 404
    assert progress("2026-12-17").status_code == 404
    assert Decimal(progress("2026-12-16").json()["calories"]["target"]) == 2500
    now = datetime(2026, 12, 19, 8, tzinfo=timezone.utc)
    put("3000")
    for day in (14, 15, 16, 17, 18, 19, 20):
        result = client.post(
            "/food-entries",
            headers=headers,
            json={
                "product_id": product.id,
                "grams": "100",
                "eaten_at": f"2026-12-{day}T12:00:00+03:00",
            },
        )
        assert result.status_code == 201, result.text
    # Two uncovered days don't count toward progress, but remain in the diary.
    week = progress("2026-12-15", "week")
    assert week.status_code == 200, week.text
    data = week.json()
    assert (data["goal_days"], data["period_days"]) == (5, 7)
    assert Decimal(data["calories"]["target"]) == 10500
    assert Decimal(data["calories"]["consumed"]) == 500
    assert Decimal(data["protein"]["target"]) == 500
    assert Decimal(data["fat"]["consumed"]) == 25
    assert data["fat"]["percentage"] is None
    month = progress("2026-12-15", "month").json()
    assert (month["goal_days"], month["period_days"]) == (16, 31)
    assert Decimal(month["calories"]["target"]) == 43500
    history = client.get(URL + "/history", headers=headers).json()
    assert [Decimal(row["calories"]) for row in history] == [3000, 2500, 2000, 1000]
    assert history[0]["valid_until"] is None
    assert history[1]["valid_until"] != history[0]["valid_from"]  # deletion gap
    assert history[2]["valid_until"] == history[1]["valid_from"]
    assert history[3]["valid_until"] == history[2]["valid_from"]
    assert (
        client.get(URL + "/history?limit=2&offset=1", headers=headers).json()
        == history[1:3]
    )
    assert client.get(URL + "/history?limit=0", headers=headers).status_code == 422
    assert client.get(URL + "/history", headers=other_headers).json() == []
    # Deleting the user (unlike deleting a goal) cascades to its history.
    db_session.execute(delete(User).where(User.id == owner.id))
    db_session.flush()
    assert not db_session.scalars(
        select(NutritionGoalHistory).where(NutritionGoalHistory.user_id == owner.id)
    ).all()


def test_concurrent_goal_updates_keep_contiguous_versions(
    independent_session_factory: sessionmaker[Session],
) -> None:
    with independent_session_factory() as session:
        user = User(username=f"history_{token_hex(5)}", password_hash="unused")
        session.add(user)
        session.commit()
        user_id = user.id
    try:

        def write(calories: str) -> None:
            with independent_session_factory() as session:
                upsert_nutrition_goal(
                    session,
                    user_id,
                    NutritionGoalWrite.model_validate(TARGETS | {"calories": calories}),
                )

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(write, ("1000", "2000", "3000", "4000")))
        with independent_session_factory() as session:
            versions = list_nutrition_goal_history(
                session, user_id, limit=100, offset=0
            )
            assert {version.calories for version in versions} == {
                1000,
                2000,
                3000,
                4000,
            }
            assert versions[0].valid_until is None
            for newer, older in zip(versions, versions[1:]):
                assert older.valid_until == newer.valid_from
                assert older.valid_from < newer.valid_from
    finally:
        with independent_session_factory() as session:
            session.execute(delete(User).where(User.id == user_id))
            session.commit()


def test_archiving_rolls_back_with_failed_write(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = User(username="history_rollback", password_hash="unused")
    db_session.add(user)
    db_session.commit()
    user_id = user.id
    first = NutritionGoalWrite.model_validate(TARGETS)
    upsert_nutrition_goal(db_session, user_id, first)

    def fail() -> None:
        raise RuntimeError("commit failure")

    with monkeypatch.context() as patch:
        patch.setattr(db_session, "commit", fail)
        with pytest.raises(RuntimeError, match="commit failure"):
            upsert_nutrition_goal(
                db_session,
                user_id,
                NutritionGoalWrite.model_validate(TARGETS | {"calories": "2000"}),
            )
    versions = list_nutrition_goal_history(db_session, user_id, limit=10, offset=0)
    assert len(versions) == 1 and versions[0].calories == 1000
    assert versions[0].valid_until is None
