from decimal import ROUND_HALF_UP, Decimal
from itertools import groupby

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from macrotrack.database import write_transaction
from macrotrack.models.product import Product
from macrotrack.models.recipe import Recipe, RecipeIngredient
from macrotrack.schemas.food_entry import FoodEntrySummary
from macrotrack.schemas.recipe import (
    IngredientRead,
    RecipeCreate,
    RecipeRead,
    RecipeUpdate,
)


class RecipeNotFound(Exception):
    pass


class UnknownIngredient(Exception):
    pass


def _nutrition(
    values: dict[str, Decimal], grams: Decimal, weight: Decimal
) -> FoodEntrySummary:
    return FoodEntrySummary(
        **{
            key: (value * grams / weight).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            for key, value in values.items()
        }
    )


def read_recipes(
    session: Session,
    user_id: int,
    *,
    limit: int,
    offset: int = 0,
    recipe_id: int | None = None,
    grams: Decimal | None = None,
) -> list[RecipeRead]:
    # Paginate recipes before joining so no ingredient list is truncated.
    ids = select(Recipe.id).where(Recipe.user_id == user_id)
    if recipe_id is not None:
        ids = ids.where(Recipe.id == recipe_id)
    page = ids.order_by(Recipe.id.desc()).limit(limit).offset(offset)
    rows = session.execute(
        select(Recipe, RecipeIngredient, Product)
        .execution_options(populate_existing=True)
        .join(RecipeIngredient, RecipeIngredient.recipe_id == Recipe.id)
        .join(Product, Product.id == RecipeIngredient.product_id)
        .where(Recipe.id.in_(page))
        .order_by(Recipe.id.desc(), Product.id)
    )
    result = []
    for recipe, group in groupby(rows, key=lambda row: row[0]):
        ingredients = []
        values = {key: Decimal(0) for key in ("calories", "protein", "fat", "carbs")}
        for _, item, product in group:
            ingredients.append(
                IngredientRead(
                    product_id=product.id, product_name=product.name, grams=item.grams
                )
            )
            for key in values:
                values[key] += getattr(product, key) * item.grams / 100
        weight = recipe.cooked_weight_grams
        result.append(
            RecipeRead(
                id=recipe.id,
                name=recipe.name,
                created_at=recipe.created_at,
                cooked_weight_grams=weight,
                ingredients=ingredients,
                total=_nutrition(values, weight, weight),
                per_100g=_nutrition(values, Decimal(100), weight),
                portion=_nutrition(values, grams, weight)
                if grams is not None
                else None,
            )
        )
    return result


def get_recipe(
    session: Session, user_id: int, recipe_id: int, grams: Decimal | None = None
) -> RecipeRead:
    items = read_recipes(session, user_id, limit=1, recipe_id=recipe_id, grams=grams)
    if not items:
        raise RecipeNotFound
    return items[0]


def save_recipe(
    session: Session,
    user_id: int,
    data: RecipeCreate | RecipeUpdate,
    recipe_id: int | None = None,
) -> RecipeRead:
    try:
        with write_transaction(session):
            if isinstance(data, RecipeCreate):
                recipe = Recipe(
                    user_id=user_id,
                    name=data.name,
                    cooked_weight_grams=data.cooked_weight_grams,
                )
                session.add(recipe)
            else:
                existing = session.scalar(
                    select(Recipe)
                    .where(Recipe.id == recipe_id, Recipe.user_id == user_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                if existing is None:
                    raise RecipeNotFound
                recipe = existing
                if data.name is not None:
                    recipe.name = data.name
                if data.cooked_weight_grams is not None:
                    recipe.cooked_weight_grams = data.cooked_weight_grams
            session.flush()
            if data.ingredients is not None:
                if isinstance(data, RecipeUpdate):
                    session.execute(
                        delete(RecipeIngredient).where(
                            RecipeIngredient.recipe_id == recipe.id
                        )
                    )
                session.add_all(
                    RecipeIngredient(
                        recipe_id=recipe.id, product_id=i.product_id, grams=i.grams
                    )
                    for i in data.ingredients
                )
            session.flush()
            response = get_recipe(session, user_id, recipe.id)

        return response
    except IntegrityError as exc:
        if (
            getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            == "fk_recipe_product"
        ):
            raise UnknownIngredient from exc
        raise


def delete_recipe(session: Session, user_id: int, recipe_id: int) -> None:
    with write_transaction(session):
        removed = session.scalar(
            delete(Recipe)
            .where(Recipe.id == recipe_id, Recipe.user_id == user_id)
            .returning(Recipe.id)
        )
        if removed is None:
            raise RecipeNotFound
