from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from macrotrack.schemas.food_entry import MealType
from macrotrack.schemas.identifiers import BodyId
from macrotrack.schemas.time import CalendarDate


class CopyTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_day: CalendarDate
    timezone_name: str = Field(min_length=1, max_length=255)


class CopyEntry(CopyTarget):
    scope: Literal["entry"]
    entry_id: BodyId


class CopyMeal(CopyTarget):
    scope: Literal["meal"]
    source_day: CalendarDate
    meal_type: MealType


class CopyDay(CopyTarget):
    scope: Literal["day"]
    source_day: CalendarDate


CopyRequest = Annotated[CopyEntry | CopyMeal | CopyDay, Field(discriminator="scope")]


class CopyResult(BaseModel):
    copied_count: int
