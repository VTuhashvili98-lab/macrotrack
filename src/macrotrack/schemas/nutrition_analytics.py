from datetime import date

from pydantic import BaseModel

from macrotrack.schemas.food_entry import FoodEntrySummary


class DailyNutrition(FoodEntrySummary):
    day: date


class NutritionAnalytics(BaseModel):
    start: date
    end: date
    timezone_name: str
    days: list[DailyNutrition]
    totals: FoodEntrySummary
    averages: FoodEntrySummary
