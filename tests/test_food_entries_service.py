from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from macrotrack.models.product import Product
from macrotrack.models.user import User
from macrotrack.schemas.food_entry import FoodEntryCreate, FoodEntryUpdate
from macrotrack.services.food_entries import (
    InvalidPeriodError,
    ProductNotFoundError,
    create_food_entry,
    delete_food_entry,
    get_food_entry,
    list_food_entries,
    summarize_food_entries,
    update_food_entry,
)

START = datetime(2026, 12, 14, tzinfo=timezone.utc)
END = START + timedelta(days=1)


@pytest.fixture
def diary_data(db_session: Session) -> tuple[int, int, int]:
    first = User(username="diary_first", password_hash="unused")
    second = User(username="diary_second", password_hash="unused")
    product = Product(
        name="Diary buckwheat",
        calories=Decimal("110"),
        protein=Decimal("4"),
        fat=Decimal("1"),
        carbs=Decimal("21"),
    )
    db_session.add_all([first, second, product])
    db_session.flush()
    ids = first.id, second.id, product.id
    db_session.commit()
    return ids


def _data(product_id: int, eaten_at: datetime = START) -> FoodEntryCreate:
    return FoodEntryCreate(
        product_id=product_id,
        grams=Decimal("250"),
        eaten_at=eaten_at,
    )


def test_create_and_read_calculated_nutrients(
    db_session: Session, diary_data: tuple[int, int, int]
) -> None:
    user_id, _, product_id = diary_data
    entry = create_food_entry(db_session, user_id, _data(product_id))

    assert entry.product_name == "Diary buckwheat"
    assert entry.grams == Decimal("250")
    assert entry.calories == Decimal("275")
    assert entry.protein == Decimal("10")
    assert entry.fat == Decimal("2.5")
    assert entry.carbs == Decimal("52.5")
    assert entry.created_at.utcoffset() is not None
    assert get_food_entry(db_session, user_id, entry.id) == entry


def test_reads_use_current_product_values(
    db_session: Session, diary_data: tuple[int, int, int]
) -> None:
    user_id, _, product_id = diary_data
    entry = create_food_entry(db_session, user_id, _data(product_id))
    product = db_session.get(Product, product_id)
    assert product is not None
    product.calories = Decimal("130")
    db_session.commit()

    current = get_food_entry(db_session, user_id, entry.id)
    assert current is not None
    assert current.calories == Decimal("325")


def test_list_filters_owner_and_half_open_period(
    db_session: Session, diary_data: tuple[int, int, int]
) -> None:
    user_id, other_id, product_id = diary_data
    first = create_food_entry(db_session, user_id, _data(product_id))
    last = create_food_entry(
        db_session, user_id, _data(product_id, END - timedelta(seconds=1))
    )
    create_food_entry(db_session, user_id, _data(product_id, END))
    create_food_entry(
        db_session, user_id, _data(product_id, START - timedelta(seconds=1))
    )
    create_food_entry(db_session, other_id, _data(product_id))

    entries = list_food_entries(db_session, user_id, START, END)
    assert [entry.id for entry in entries] == [last.id, first.id]


def test_update_recalculates_nutrients(
    db_session: Session, diary_data: tuple[int, int, int]
) -> None:
    user_id, _, product_id = diary_data
    entry = create_food_entry(db_session, user_id, _data(product_id))
    updated = update_food_entry(
        db_session, user_id, entry.id, FoodEntryUpdate(grams=Decimal("125"))
    )

    assert updated is not None
    assert updated.calories == Decimal("137.5")
    assert updated.eaten_at == entry.eaten_at
    assert updated.created_at == entry.created_at


def test_other_user_cannot_read_update_or_delete_entry(
    db_session: Session, diary_data: tuple[int, int, int]
) -> None:
    user_id, other_id, product_id = diary_data
    entry = create_food_entry(db_session, user_id, _data(product_id))

    assert get_food_entry(db_session, other_id, entry.id) is None
    assert update_food_entry(
        db_session, other_id, entry.id, FoodEntryUpdate(grams=Decimal("1"))
    ) is None
    assert not delete_food_entry(db_session, other_id, entry.id)
    assert get_food_entry(db_session, user_id, entry.id) == entry


def test_delete_owned_entry(
    db_session: Session, diary_data: tuple[int, int, int]
) -> None:
    user_id, _, product_id = diary_data
    entry = create_food_entry(db_session, user_id, _data(product_id))

    assert delete_food_entry(db_session, user_id, entry.id)
    assert get_food_entry(db_session, user_id, entry.id) is None
    assert not delete_food_entry(db_session, user_id, entry.id)


def test_create_with_missing_product_rolls_back(
    db_session: Session, diary_data: tuple[int, int, int]
) -> None:
    user_id, _, product_id = diary_data

    with pytest.raises(ProductNotFoundError):
        create_food_entry(db_session, user_id, _data(2_147_483_647))

    assert list_food_entries(db_session, user_id, START, END) == []
    assert create_food_entry(db_session, user_id, _data(product_id)).id > 0


def test_update_with_missing_product_preserves_entry(
    db_session: Session, diary_data: tuple[int, int, int]
) -> None:
    user_id, _, product_id = diary_data
    entry = create_food_entry(db_session, user_id, _data(product_id))

    with pytest.raises(ProductNotFoundError):
        update_food_entry(
            db_session, user_id, entry.id, FoodEntryUpdate(product_id=2_147_483_647)
        )

    assert get_food_entry(db_session, user_id, entry.id) == entry


def test_list_rejects_invalid_period(
    db_session: Session, diary_data: tuple[int, int, int]
) -> None:
    user_id, _, _ = diary_data

    with pytest.raises(InvalidPeriodError):
        list_food_entries(db_session, user_id, END, START)
    with pytest.raises(InvalidPeriodError):
        list_food_entries(db_session, user_id, START.replace(tzinfo=None), END)


def test_summary_sums_current_nutrients_and_filters_period_and_owner(
    db_session: Session, diary_data: tuple[int, int, int]
) -> None:
    user_id, other_id, product_id = diary_data
    product = Product(
        name="Diary second product",
        calories=Decimal("123.45"),
        protein=Decimal("6.78"),
        fat=Decimal("2.34"),
        carbs=Decimal("12.56"),
    )
    db_session.add(product)
    db_session.flush()
    second_product_id = product.id
    db_session.commit()

    create_food_entry(db_session, user_id, _data(product_id))
    create_food_entry(
        db_session,
        user_id,
        FoodEntryCreate(
            product_id=second_product_id,
            grams=Decimal("12.34"),
            eaten_at=END - timedelta(seconds=1),
        ),
    )
    create_food_entry(db_session, user_id, _data(product_id, END))
    create_food_entry(
        db_session, user_id, _data(product_id, START - timedelta(seconds=1))
    )
    create_food_entry(db_session, other_id, _data(product_id))

    summary = summarize_food_entries(db_session, user_id, START, END)
    assert summary.calories == Decimal("290.23373")
    assert summary.protein == Decimal("10.836652")
    assert summary.fat == Decimal("2.788756")
    assert summary.carbs == Decimal("54.049904")

    product = db_session.get(Product, product_id)
    assert product is not None
    product.calories = Decimal("130")
    db_session.commit()
    assert summarize_food_entries(
        db_session, user_id, START, END
    ).calories == Decimal("340.23373")


def test_summary_returns_zeros_for_empty_period(
    db_session: Session, diary_data: tuple[int, int, int]
) -> None:
    user_id, other_id, product_id = diary_data
    create_food_entry(db_session, other_id, _data(product_id))
    create_food_entry(db_session, user_id, _data(product_id, END))

    summary = summarize_food_entries(db_session, user_id, START, END)
    assert summary.model_dump() == {
        "calories": Decimal("0"),
        "protein": Decimal("0"),
        "fat": Decimal("0"),
        "carbs": Decimal("0"),
    }


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (END, START),
        (START, START),
        (START.replace(tzinfo=None), END),
        (START, END.replace(tzinfo=None)),
    ],
)
def test_summary_rejects_invalid_period(
    db_session: Session,
    diary_data: tuple[int, int, int],
    start: datetime,
    end: datetime,
) -> None:
    user_id, _, _ = diary_data
    with pytest.raises(InvalidPeriodError):
        summarize_food_entries(db_session, user_id, start, end)
