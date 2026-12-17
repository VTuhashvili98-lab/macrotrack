from typing import Literal

from pydantic import BaseModel

HealthStatus = Literal["ok", "unavailable"]


class HealthResponse(BaseModel):
    status: HealthStatus


class ReadinessResponse(HealthResponse):
    postgresql: HealthStatus
    redis: HealthStatus
