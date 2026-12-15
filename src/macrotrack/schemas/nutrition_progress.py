from decimal import Decimal

from pydantic import AwareDatetime, BaseModel, Field


class NutrientProgress(BaseModel):
    target: Decimal = Field(ge=0)
    consumed: Decimal = Field(ge=0)
    remaining: Decimal
    percentage: Decimal | None = Field(ge=0)


class NutritionProgressRead(BaseModel):
    start: AwareDatetime
    end: AwareDatetime
    calories: NutrientProgress
    protein: NutrientProgress
    fat: NutrientProgress
    carbs: NutrientProgress
