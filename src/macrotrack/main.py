from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from macrotrack.config import get_auth_settings, get_health_settings
from macrotrack.observability.logging import configure_http_logging
from macrotrack.observability.metrics import HttpMetrics
from macrotrack.observability.middleware import RequestObservabilityMiddleware
from macrotrack.routers import (
    auth,
    favorites,
    food_entries,
    health,
    nutrition_analytics,
    nutrition_goals,
    products,
    recipes,
    users,
)
from macrotrack.routers.metrics import create_metrics_router
from macrotrack.services.food_entries import InvalidPeriodError

# Fail at startup when authentication or health probe settings are invalid.
get_auth_settings()
get_health_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    with configure_http_logging():
        yield


http_metrics = HttpMetrics()
app = FastAPI(lifespan=lifespan)
app.add_middleware(RequestObservabilityMiddleware, metrics=http_metrics)
app.include_router(create_metrics_router(http_metrics))
app.include_router(favorites.router)
app.include_router(food_entries.router)
app.include_router(health.router)
app.include_router(nutrition_analytics.router)
app.include_router(nutrition_goals.router)
app.include_router(products.router)
app.include_router(recipes.router)
app.include_router(users.router)
app.include_router(auth.router)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    # Do not reflect raw input or exception context containing credentials.
    errors = [
        {"loc": error["loc"], "type": error["type"], "msg": error["msg"]}
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": errors},
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(InvalidPeriodError)
async def handle_invalid_period(
    _request: Request,
    exc: InvalidPeriodError,
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": str(exc)},
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(request: Request, exc: StarletteHTTPException) -> Response:
    response = await http_exception_handler(request, exc)
    response.headers["Cache-Control"] = "no-store"
    return response
