from decimal import Decimal
from typing import Annotated, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema


def _reject_nul(value: object) -> object:
    if isinstance(value, str) and "\x00" in value:
        raise ValueError("Text must not contain NUL characters")
    return value


def normalize_product_text(value: object) -> object:
    value = _reject_nul(value)
    if isinstance(value, str):
        return " ".join(value.split())
    return value


ProductName = Annotated[
    str, Field(min_length=1, max_length=200), BeforeValidator(normalize_product_text)
]


def _normalize_brand(value: object) -> object:
    normalized = normalize_product_text(value)
    return None if normalized == "" else normalized


ProductBrand = Annotated[
    Annotated[str, Field(max_length=100)] | None, BeforeValidator(_normalize_brand)
]


ProductNutrient = Annotated[Decimal, Field(ge=0, max_digits=8, decimal_places=2)]


class ProductCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ProductName
    brand: ProductBrand = None

    calories: ProductNutrient
    protein: ProductNutrient
    fat: ProductNutrient
    carbs: ProductNutrient


class ProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    brand: str | None
    calories: Decimal
    protein: Decimal
    fat: Decimal
    carbs: Decimal


def _remove_null_defaults(schema: object) -> None:
    if not isinstance(schema, dict):
        return
    schema["minProperties"] = 1
    properties = schema.get("properties")
    if isinstance(properties, dict):
        for field in ("name", "calories", "protein", "fat", "carbs"):
            property_schema = properties.get(field)
            if isinstance(property_schema, dict):
                property_schema.pop("default", None)


class ProductUpdate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra=_remove_null_defaults,
    )

    name: ProductName | SkipJsonSchema[None] = None
    brand: ProductBrand = None

    calories: ProductNutrient | SkipJsonSchema[None] = None
    protein: ProductNutrient | SkipJsonSchema[None] = None
    fat: ProductNutrient | SkipJsonSchema[None] = None
    carbs: ProductNutrient | SkipJsonSchema[None] = None

    @model_validator(mode="after")
    def validate_null_values(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Provide at least one field")
        for field_name in ("name", "calories", "protein", "fat", "carbs"):
            if (
                field_name in self.model_fields_set
                and getattr(self, field_name) is None
            ):
                raise ValueError(f"{field_name} cannot be null")

        return self
