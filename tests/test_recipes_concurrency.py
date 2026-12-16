from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from queue import Queue
from secrets import token_hex
from time import monotonic, sleep

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session, sessionmaker

from macrotrack.models.product import Product
from macrotrack.models.recipe import Recipe
from macrotrack.models.user import User
from macrotrack.schemas.recipe import RecipeCreate, RecipeRead, RecipeUpdate
from macrotrack.services.recipes import RecipeNotFound, get_recipe, save_recipe


@pytest.mark.parametrize("remove", [False, True])
def test_recipe_update_waits_for_writer(
    independent_session_factory: sessionmaker[Session], remove: bool
) -> None:
    factory = independent_session_factory
    with factory() as session:
        user = User(username=f"chef_{token_hex(8)}", password_hash="unused")
        product = Product(name=token_hex(12), calories=100, protein=1, fat=1, carbs=1)
        session.add_all([user, product])
        session.flush()
        uid, pid = user.id, product.id
        recipe = save_recipe(
            session,
            uid,
            RecipeCreate.model_validate(
                dict(
                    name="original",
                    cooked_weight_grams=100,
                    ingredients=[dict(product_id=pid, grams=50)],
                )
            ),
        )
    workers: Queue[int] = Queue()

    def update() -> RecipeRead:
        with factory() as session:
            session.execute(text("SET LOCAL lock_timeout = '15s'"))
            loaded = session.get(Recipe, recipe.id)
            assert loaded is not None
            workers.put(session.scalar(text("SELECT pg_backend_pid()")))
            return save_recipe(session, uid, RecipeUpdate(name="edited"), recipe.id)

    try:
        with ThreadPoolExecutor(max_workers=1) as pool, factory() as gate:
            current = gate.scalar(
                select(Recipe).where(Recipe.id == recipe.id).with_for_update()
            )
            assert current is not None
            if remove:
                gate.delete(current)
            else:
                current.cooked_weight_grams = Decimal(200)
            gate.flush()
            future = pool.submit(update)
            worker = workers.get(timeout=8)
            deadline = monotonic() + 8
            while not gate.scalar(
                text("SELECT cardinality(pg_blocking_pids(:pid))"), {"pid": worker}
            ):
                if monotonic() > deadline:
                    pytest.fail("Recipe update did not wait for writer")
                sleep(0.02)
            gate.commit()
            if remove:
                with pytest.raises(RecipeNotFound):
                    future.result(timeout=20)
                assert gate.get(Recipe, recipe.id) is None
            else:
                result = future.result(timeout=20)
                assert result.name == "edited"
                assert result.cooked_weight_grams == 200
                assert result.per_100g.calories == 25
                assert get_recipe(gate, uid, recipe.id) == result
    finally:
        with factory() as session:
            session.execute(delete(User).where(User.id == uid))
            session.execute(delete(Product).where(Product.id == pid))
            session.commit()
