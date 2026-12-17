from fastapi import APIRouter, Response
from fastapi.responses import PlainTextResponse

from macrotrack.dependencies import admin_required
from macrotrack.observability.metrics import HttpMetrics


def create_metrics_router(metrics: HttpMetrics) -> APIRouter:
    router = APIRouter(tags=["Monitoring"])

    @router.get(
        "/metrics",
        response_class=PlainTextResponse,
        dependencies=[admin_required],
    )
    def get_metrics() -> Response:
        """Expose process-local HTTP metrics to authenticated operators."""
        return Response(
            content=metrics.render(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    return router
