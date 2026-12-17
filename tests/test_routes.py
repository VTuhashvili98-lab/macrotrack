from macrotrack.main import app


def test_api_route_contract() -> None:
    expected = {
        "/favorites": {"get"},
        "/favorites/{product_id}": {"put", "delete"},
        "/recipes": {"get", "post"},
        "/recipes/{recipe_id}": {"get", "patch", "delete"},
        "/health": {"get"},
        "/metrics": {"get"},
        "/health/live": {"get"},
        "/health/ready": {"get"},
        "/products": {"get", "post"},
        "/products/{product_id}": {"get", "patch", "delete"},
        "/users": {"post"},
        "/users/me": {"get"},
        "/auth/login": {"post"},
        "/auth/refresh": {"post"},
        "/auth/logout": {"post"},
        "/food-entries": {"get", "post"},
        "/food-entries/copy": {"post"},
        "/food-entries/summary": {"get"},
        "/food-entries/summary/by-meal": {"get"},
        "/nutrition-analytics": {"get"},
        "/nutrition-goals": {"get", "put", "delete"},
        "/nutrition-goals/progress": {"get"},
        "/nutrition-goals/history": {"get"},
        "/food-entries/{entry_id}": {"get", "patch", "delete"},
    }

    actual = {
        path: set(operations) for path, operations in app.openapi()["paths"].items()
    }

    assert actual == expected


def test_patch_requires_changes() -> None:
    import pytest
    from pydantic import ValidationError

    from macrotrack.schemas.food_entry import FoodEntryUpdate
    from macrotrack.schemas.product import ProductUpdate
    from macrotrack.schemas.recipe import RecipeUpdate

    for schema in (ProductUpdate, FoodEntryUpdate, RecipeUpdate):
        with pytest.raises(ValidationError):
            schema.model_validate({})
        assert schema.model_json_schema()["minProperties"] == 1
    assert ProductUpdate(brand=None).model_fields_set == {"brand"}
