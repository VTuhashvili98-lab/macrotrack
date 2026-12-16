from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from queue import Queue
from secrets import token_hex
from time import monotonic, sleep

import pytest
from sqlalchemy import Engine, create_engine, delete, select, text
from sqlalchemy.orm import Session

from macrotrack.config import TEST_DATABASE_NAME
from macrotrack.database import engine
from macrotrack.models.food_entry import FoodEntry
from macrotrack.models.product import Product
from macrotrack.models.user import User
from macrotrack.schemas.food_entry import (
    FoodEntryCreate,
    FoodEntryRead,
    FoodEntryUpdate,
)
from macrotrack.services.food_entries import create_food_entry, update_food_entry

START = datetime(2026, 12, 14, tzinfo=timezone.utc)
UPDATED_AT = datetime(2026, 12, 15, tzinfo=timezone.utc)


@pytest.fixture
def concurrent_diary() -> Iterator[tuple[Engine, int, int]]:
    test_engine = create_engine(engine.url.set(database=TEST_DATABASE_NAME))
    user_id = None
    product_id = None
    try:
        with Session(test_engine) as session:
            user = User(username=f"race_{token_hex(8)}", password_hash="unused")
            product = Product(
                name=f"Race product {token_hex(8)}",
                calories=Decimal("100"),
                protein=Decimal("4"),
                fat=Decimal("1"),
                carbs=Decimal("20"),
            )
            session.add_all([user, product])
            session.flush()
            user_id, product_id = user.id, product.id
            entry = create_food_entry(
                session,
                user_id,
                FoodEntryCreate(
                    product_id=product_id, grams=Decimal("100"), eaten_at=START
                ),
            )
        yield test_engine, user_id, entry.id
    finally:
        try:
            with Session(test_engine) as session:
                if user_id is not None:
                    session.execute(delete(User).where(User.id == user_id))
                if product_id is not None:
                    session.execute(delete(Product).where(Product.id == product_id))
                session.commit()
        finally:
            test_engine.dispose()


def test_concurrent_partial_updates_preserve_both_changes(
    concurrent_diary: tuple[Engine, int, int],
) -> None:
    test_engine, user_id, entry_id = concurrent_diary
    pids: Queue[int] = Queue()

    def update_time() -> FoodEntryRead | None:
        with Session(test_engine) as session:
            session.execute(text("SET LOCAL lock_timeout = '15s'"))
            session.execute(text("SET LOCAL statement_timeout = '20s'"))
            # Preload the ORM object to exercise populate_existing after locking.
            existing = session.get(FoodEntry, entry_id)
            assert existing is not None
            pid = session.scalar(text("SELECT pg_backend_pid()"))
            assert isinstance(pid, int)
            pids.put(pid)
            return update_food_entry(
                session, user_id, entry_id, FoodEntryUpdate(eaten_at=UPDATED_AT)
            )

    with ThreadPoolExecutor(max_workers=1) as pool, Session(test_engine) as gate:
        locked = gate.scalar(
            select(FoodEntry).where(FoodEntry.id == entry_id).with_for_update()
        )
        assert locked is not None
        locked.grams = Decimal("150")
        gate.flush()
        try:
            future = pool.submit(update_time)
            pid = pids.get(timeout=8)
            deadline = monotonic() + 8
            while monotonic() < deadline:
                if gate.scalar(
                    text("SELECT cardinality(pg_blocking_pids(:pid))"), {"pid": pid}
                ):
                    break
                sleep(0.02)
            else:
                pytest.fail("Concurrent update did not wait for the row lock")
            gate.commit()
        finally:
            gate.rollback()
        updated = future.result(timeout=25)

    assert updated is not None
    assert updated.grams == Decimal("150")
    assert updated.eaten_at == UPDATED_AT
    assert updated.calories == Decimal("150")
    with Session(test_engine) as session:
        persisted = session.get(FoodEntry, entry_id)
        assert persisted is not None
        assert persisted.grams == Decimal("150")
        assert persisted.eaten_at == UPDATED_AT
