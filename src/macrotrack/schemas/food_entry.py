from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from macrotrack.schemas.time import UtcTimestamp

MealType = Literal["breakfast", "lunch", "dinner", "snack", "unassigned"]
ProductId = Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]
PortionGrams = Annotated[Decimal, Field(gt=0, max_digits=8, decimal_places=2)]


class FoodEntryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: ProductId
    grams: PortionGrams
    eaten_at: UtcTimestamp
    meal_type: MealType = "unassigned"


class FoodEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    product_name: str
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
    product_id: ProductId | SkipJsonSchema[None] = Field(default_factory=lambda: None)
    grams: PortionGrams | SkipJsonSchema[None] = Field(default_factory=lambda: None)
    eaten_at: UtcTimestamp | SkipJsonSchema[None] = Field(default_factory=lambda: None)
    meal_type: MealType | SkipJsonSchema[None] = Field(default_factory=lambda: None)

    @model_validator(mode="after")
    def validate_null_values(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Provide at least one field")
        for field_name in self.model_fields_set:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")

        return self
