from decimal import Decimal
from typing import Annotated, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from macrotrack.schemas.time import UtcTimestamp

ProductId = Annotated[int, Field(ge=1, le=2_147_483_647)]
PortionGrams = Annotated[Decimal, Field(gt=0, max_digits=8, decimal_places=2)]


class FoodEntryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: ProductId
    grams: PortionGrams
    eaten_at: UtcTimestamp


class FoodEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    product_name: str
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


class FoodEntryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: ProductId | None = None
    grams: PortionGrams | None = None
    eaten_at: UtcTimestamp | None = None

    @model_validator(mode="after")
    def validate_null_values(self) -> Self:
        for field_name in self.model_fields_set:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")

        return self
