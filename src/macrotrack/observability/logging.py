import json
import logging
import sys
from collections import deque
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from threading import Lock
from traceback import walk_tb
from typing import TypedDict

from macrotrack.observability.metrics import Outcome

logger = logging.getLogger("macrotrack.http")
_configuration_lock = Lock()
_configuration_stack = ExitStack()
_configuration_users = 0


class StackFrame(TypedDict):
    module: str
    function: str
    line: int


class SafeException(TypedDict):
    type: str
    frames: list[StackFrame]


def safe_exception(exc: Exception) -> SafeException:
    # Exception messages, source lines and locals can contain SQL parameters,
    # credentials, request content or other private data. Never format them.
    frames: deque[StackFrame] = deque(maxlen=32)
    for frame, line in walk_tb(exc.__traceback__):
        module = frame.f_globals.get("__name__")
        frames.append(
            {
                "module": module if isinstance(module, str) else "<unknown>",
                "function": frame.f_code.co_name,
                "line": line,
            }
        )
    return {"type": type(exc).__name__, "frames": list(frames)}


def log_request(
    *,
    request_id: str,
    method: str,
    route: str,
    status_code: int | None,
    duration: float,
    outcome: Outcome,
    exception: SafeException | None,
) -> None:
    if outcome == "error" or (status_code is not None and status_code >= 500):
        level = logging.ERROR
    elif outcome == "aborted" or (status_code is not None and status_code >= 400):
        level = logging.WARNING
    else:
        level = logging.INFO

    # Only allowlisted, server-derived values are serialized. No raw request data.
    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "level": logging.getLevelName(level),
        "event": "http.request",
        "request_id": request_id,
        "method": method,
        "route": route,
        "status_code": status_code,
        "duration_ms": round(duration * 1000, 3),
        "outcome": outcome,
        "exception": exception,
    }
    logger.log(level, json.dumps(event, separators=(",", ":")))


@contextmanager
def _configure_http_logging() -> Iterator[None]:
    """Own only the HTTP logger and suppress Uvicorn's raw URL access logs."""
    access_logger = logging.getLogger("uvicorn.access")
    previous_access_disabled = access_logger.disabled
    previous_handlers = logger.handlers[:]
    previous_level = logger.level
    previous_propagate = logger.propagate
    previous_disabled = logger.disabled
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(message)s"))
    try:
        logger.handlers = [handler]
        logger.setLevel(logging.INFO)
        logger.propagate = False
        logger.disabled = False
        access_logger.disabled = True
        yield
    finally:
        access_logger.disabled = previous_access_disabled
        logger.handlers = previous_handlers
        logger.setLevel(previous_level)
        logger.propagate = previous_propagate
        logger.disabled = previous_disabled
        handler.close()


@contextmanager
def configure_http_logging() -> Iterator[None]:
    """Keep configuration active until the last overlapping lifespan exits."""
    global _configuration_users
    with _configuration_lock:
        if _configuration_users == 0:
            _configuration_stack.enter_context(_configure_http_logging())
        _configuration_users += 1
    try:
        yield
    finally:
        with _configuration_lock:
            _configuration_users -= 1
            if _configuration_users == 0:
                _configuration_stack.close()
