from contextvars import ContextVar
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from macrotrack.observability.logging import SafeException, log_request, safe_exception
from macrotrack.observability.metrics import HttpMetrics, Outcome

_REQUEST_ID: ContextVar[str | None] = ContextVar("request_id", default=None)
_METHODS = frozenset(
    ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "CONNECT", "TRACE")
)


def get_request_id() -> str | None:
    return _REQUEST_ID.get()


def _route_template(scope: Scope) -> str:
    route = scope.get("route")
    # Never fall back to the raw URL, even for 404s, redirects or malformed paths.
    return route.path if isinstance(route, Route) else "<unmatched>"


class RequestObservabilityMiddleware:
    """Pure ASGI middleware: no request buffering or sync worker is needed."""

    def __init__(self, app: ASGIApp, *, metrics: HttpMetrics) -> None:
        self.app = app
        self.metrics = metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid4().hex
        token = _REQUEST_ID.set(request_id)
        scope.setdefault("state", {})["request_id"] = request_id
        method = scope["method"] if scope["method"] in _METHODS else "OTHER"
        start = perf_counter()
        status_code: int | None = None
        complete = False
        exception: SafeException | None = None
        outcome: Outcome = "aborted"
        self.metrics.start()

        async def send_with_id(message: Message) -> None:
            nonlocal status_code, complete
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            try:
                await send(message)
            except OSError:
                # ASGI servers may signal a closed client transport this way.
                raise ClientDisconnect from None
            if message["type"] == "http.response.body" and not message.get(
                "more_body", False
            ):
                complete = True
            elif message["type"] == "http.response.pathsend":
                complete = True

        try:
            await self.app(scope, receive, send_with_id)
            if complete:
                outcome = "completed"
        except ClientDisconnect:
            # No response can be delivered to the disconnected client.
            pass
        except Exception as exc:
            outcome = "error"
            exception = safe_exception(exc)
            if status_code is None:
                # Handle here, before Starlette can re-raise the original error to
                # Uvicorn (whose default traceback could contain sensitive data).
                response = JSONResponse(
                    status_code=500,
                    content={"detail": "Internal server error"},
                    headers={"Cache-Control": "no-store"},
                )
                try:
                    await response(scope, receive, send_with_id)
                except ClientDisconnect:
                    pass
            else:
                # Headers are already sent. Let the server abort the response,
                # but never forward the original error/message to its logger.
                raise RuntimeError(
                    "HTTP response failed after headers were sent"
                ) from None
        finally:
            duration = perf_counter() - start
            try:
                self.metrics.finish(
                    status_code=status_code, duration=duration, outcome=outcome
                )
                log_request(
                    request_id=request_id,
                    method=method,
                    route=_route_template(scope),
                    status_code=status_code,
                    duration=duration,
                    outcome=outcome,
                    exception=exception,
                )
            finally:
                _REQUEST_ID.reset(token)
