from typing import Annotated, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from macrotrack.schemas.food_entry import FoodEntrySummary, PortionGrams
from macrotrack.schemas.identifiers import BodyId


class Ingredient(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: BodyId
    grams: PortionGrams


class IngredientRead(Ingredient):
    product_name: str


Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00]+$"
    ),
]
Ingredients = Annotated[list[Ingredient], Field(min_length=1, max_length=100)]


class RecipeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_changes(self) -> Self:
        if not self.model_fields_set or any(
            getattr(self, k) is None for k in self.model_fields_set
        ):
            raise ValueError("Provide at least one field and omit unchanged fields")
        items: list[Ingredient] | None = getattr(self, "ingredients", None)
        if items and len({i.product_id for i in items}) != len(items):
            raise ValueError("Duplicate product")
        return self


class RecipeCreate(RecipeInput):
    name: Name
    cooked_weight_grams: PortionGrams
    ingredients: Ingredients


class RecipeUpdate(RecipeInput):
    model_config = ConfigDict(json_schema_extra={"minProperties": 1})
    ingredients: Ingredients | SkipJsonSchema[None] = None
    name: Name | SkipJsonSchema[None] = None
    cooked_weight_grams: PortionGrams | SkipJsonSchema[None] = None


class RecipeRead(BaseModel):
    id: int
    name: str
    cooked_weight_grams: PortionGrams
    created_at: AwareDatetime
    ingredients: list[IngredientRead]
    total: FoodEntrySummary
    per_100g: FoodEntrySummary
    portion: FoodEntrySummary | None = None
