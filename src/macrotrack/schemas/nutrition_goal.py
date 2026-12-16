from decimal import Decimal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class NutritionGoalWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    calories: Decimal = Field(gt=0, max_digits=8, decimal_places=2)
    protein: Decimal = Field(ge=0, max_digits=8, decimal_places=2)
    fat: Decimal = Field(ge=0, max_digits=8, decimal_places=2)
    carbs: Decimal = Field(ge=0, max_digits=8, decimal_places=2)


class NutritionGoalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    calories: Decimal
    protein: Decimal
    fat: Decimal
    carbs: Decimal
    created_at: AwareDatetime
    updated_at: AwareDatetime


class NutritionGoalVersion(BaseModel):
    calories: Decimal
    protein: Decimal
    fat: Decimal
    carbs: Decimal
    valid_from: AwareDatetime
    valid_until: AwareDatetime | None
