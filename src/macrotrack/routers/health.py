import asyncio

from fastapi import APIRouter, Response, status

from macrotrack.config import (
    get_database_settings,
    get_health_settings,
    get_redis_settings,
)
from macrotrack.schemas.health import HealthResponse, HealthStatus, ReadinessResponse
from macrotrack.services.health import check_postgresql, check_redis

router = APIRouter(prefix="/health", tags=["Health"])


def _set_probe_response(response: Response, *, healthy: bool) -> HealthStatus:
    response.headers["Cache-Control"] = "no-store"
    if healthy:
        return "ok"
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return "unavailable"


@router.get(
    "",
    responses={503: {"model": HealthResponse, "description": "PostgreSQL unavailable"}},
)
async def health_check(response: Response) -> HealthResponse:
    """Legacy PostgreSQL-only health check."""
    healthy = await check_postgresql(
        get_database_settings(),
        timeout=get_health_settings().health_check_timeout_seconds,
    )
    return HealthResponse(status=_set_probe_response(response, healthy=healthy))


@router.get("/live")
async def liveness(response: Response) -> HealthResponse:
    """Report that the API can respond, without contacting external services."""
    return HealthResponse(status=_set_probe_response(response, healthy=True))


@router.get(
    "/ready",
    responses={
        503: {"model": ReadinessResponse, "description": "Dependencies unavailable"}
    },
)
async def readiness(response: Response) -> ReadinessResponse:
    """Check PostgreSQL and Redis concurrently before accepting traffic."""
    timeout = get_health_settings().health_check_timeout_seconds
    postgresql, redis = await asyncio.gather(
        check_postgresql(get_database_settings(), timeout=timeout),
        check_redis(get_redis_settings(), timeout=timeout),
    )
    return ReadinessResponse(
        status=_set_probe_response(response, healthy=postgresql and redis),
        postgresql="ok" if postgresql else "unavailable",
        redis="ok" if redis else "unavailable",
    )
