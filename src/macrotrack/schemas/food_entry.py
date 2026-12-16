from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    WithJsonSchema,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from macrotrack.config import MAX_INT32
from macrotrack.schemas.identifiers import BodyId
from macrotrack.schemas.time import UtcTimestamp

MealType = Literal["breakfast", "lunch", "dinner", "snack", "unassigned"]
PortionGrams = Annotated[Decimal, Field(gt=0, max_digits=8, decimal_places=2)]


# Keep IDs optional when omitted, but retain the original strict integer error
# location and non-null OpenAPI schema. Explicit nulls are rejected below.
OptionalSourceId = Annotated[
    BodyId | None,
    WithJsonSchema({"type": "integer", "minimum": 1, "maximum": MAX_INT32}),
]


class FoodEntryCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "oneOf": [{"required": ["product_id"]}, {"required": ["recipe_id"]}]
        },
    )

    product_id: OptionalSourceId = Field(default_factory=lambda: None)
    recipe_id: OptionalSourceId = Field(default_factory=lambda: None)
    grams: PortionGrams
    eaten_at: UtcTimestamp
    meal_type: MealType = "unassigned"

    @model_validator(mode="after")
    def validate_source(self) -> Self:
        sources = self.model_fields_set & {"product_id", "recipe_id"}
        if len(sources) != 1 or (self.product_id is None and self.recipe_id is None):
            raise ValueError("Provide exactly one non-null product_id or recipe_id")
        return self


class FoodEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int | None
    product_name: str | None
    recipe_id: int | None = None
    recipe_name: str | None = None
    meal_type: MealType = "unassigned"
    grams: Decimal
    eaten_at: AwareDatetime
    created_at: AwareDatetime

    calories: Decimal
    protein: Decimal
    fat: Decimal
    carbs: Decimal


class FoodEntrySummary(BaseModel):
    calories: Decimal
    protein: Decimal
    fat: Decimal
    carbs: Decimal


class MealSummary(FoodEntrySummary):
    meal_type: MealType


class FoodEntryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"minProperties": 1})

    # Omitted fields have no OpenAPI default. Explicit nulls are rejected below.
    product_id: OptionalSourceId = Field(default_factory=lambda: None)
    recipe_id: OptionalSourceId = Field(default_factory=lambda: None)
    grams: PortionGrams | SkipJsonSchema[None] = Field(default_factory=lambda: None)
    eaten_at: UtcTimestamp | SkipJsonSchema[None] = Field(default_factory=lambda: None)
    meal_type: MealType | SkipJsonSchema[None] = Field(default_factory=lambda: None)

    @model_validator(mode="after")
    def validate_null_values(self) -> Self:
        if {"product_id", "recipe_id"} <= self.model_fields_set:
            raise ValueError("Provide at most one food source")
        if not self.model_fields_set:
            raise ValueError("Provide at least one field")
        for field_name in self.model_fields_set:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")

        return self
