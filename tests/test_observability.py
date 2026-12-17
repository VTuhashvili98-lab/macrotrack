import asyncio
import json
import logging
from collections.abc import AsyncIterator, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier
from traceback import format_exception
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from macrotrack.config import get_auth_settings
from macrotrack.main import app, lifespan
from macrotrack.observability.logging import configure_http_logging, logger
from macrotrack.observability.metrics import HttpMetrics
from macrotrack.observability.middleware import (
    RequestObservabilityMiddleware,
    get_request_id,
)
from macrotrack.routers.metrics import create_metrics_router
from macrotrack.tokens import create_access_token


@pytest.fixture
def monitored_app() -> tuple[FastAPI, HttpMetrics]:
    monitored = FastAPI(lifespan=lifespan)
    metrics = HttpMetrics()
    monitored.add_middleware(RequestObservabilityMiddleware, metrics=metrics)
    monitored.include_router(create_metrics_router(metrics))

    @monitored.post("/items/{item_id}")
    def read_item(item_id: str, request: Request, response: Response) -> dict[str, str]:
        request_id = get_request_id()
        assert request_id == request.state.request_id
        assert request_id is not None
        # The server-generated header wins over an endpoint's header.
        response.headers["X-Request-ID"] = "endpoint-supplied"
        return {"request_id": request_id}

    @monitored.get("/handled/{code}")
    async def handled(code: int) -> None:
        raise HTTPException(status_code=code, detail="private handled detail")

    @monitored.post("/fail")
    async def fail() -> None:
        secret = "private_exception_value"
        raise RuntimeError(secret)

    @monitored.get("/stream")
    async def stream() -> StreamingResponse:
        async def content() -> AsyncIterator[bytes]:
            yield b"first chunk"
            raise ValueError("private_stream_error")

        return StreamingResponse(content())

    return monitored, metrics


@pytest.fixture
def monitored_client(
    monitored_app: tuple[FastAPI, HttpMetrics],
) -> Iterator[TestClient]:
    monitored, _ = monitored_app
    with TestClient(monitored) as test_client:
        yield test_client


def parse_events(lines: list[str]) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    for line in lines:
        event = json.loads(line)
        assert isinstance(event, dict)
        events.append(event)
    return events


def read_events(capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    return parse_events(capsys.readouterr().out.splitlines())


def read_log_events(caplog: pytest.LogCaptureFixture) -> list[dict[str, object]]:
    return parse_events(
        [record.getMessage() for record in caplog.records if record.name == logger.name]
    )


def test_request_logs_use_server_id_and_route_template(
    monitored_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    response = monitored_client.post(
        "/items/private_path_value?token=private_query_value",
        headers={
            "Authorization": "Bearer private_header_value",
            "Cookie": "refresh_token=private_cookie_value",
            "X-Request-ID": "private_inbound_id",
            "User-Agent": "private_user_agent",
        },
        json={"password": "private_body_value"},
    )
    assert response.status_code == 200
    request_id = response.headers["X-Request-ID"]
    assert UUID(hex=request_id).version == 4
    assert response.json() == {"request_id": request_id}
    assert len(response.headers.get_list("X-Request-ID")) == 1

    events = read_log_events(caplog)
    assert len(events) == 1
    event = events[0]
    assert event["event"] == "http.request"
    assert event["level"] == "INFO"
    assert event["request_id"] == request_id
    assert event["method"] == "POST"
    assert event["route"] == "/items/{item_id}"
    assert event["status_code"] == 200
    assert event["outcome"] == "completed"
    assert event["exception"] is None
    elapsed = event["duration_ms"]
    assert isinstance(elapsed, float) and elapsed >= 0
    timestamp = event["timestamp"]
    assert isinstance(timestamp, str)
    assert datetime.fromisoformat(timestamp).utcoffset() is not None
    assert "private_" not in json.dumps(events)
    assert get_request_id() is None


def test_unmatched_urls_and_arbitrary_methods_are_not_logged(
    monitored_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    response = monitored_client.request(
        "PRIVATE_METHOD_VALUE", "/private_path_value?private_query_value=1"
    )
    assert response.status_code == 404
    assert response.headers["X-Request-ID"]
    event = read_log_events(caplog)[0]
    assert event["method"] == "OTHER"
    assert event["route"] == "<unmatched>"
    assert event["status_code"] == 404
    assert event["level"] == "WARNING"
    assert "private_" not in json.dumps(event)
    assert "PRIVATE_METHOD_VALUE" not in json.dumps(event)


@pytest.mark.parametrize("code", [400, 401, 403, 404, 422, 429, 503])
def test_handled_statuses_are_logged_without_exception_data(
    monitored_client: TestClient, caplog: pytest.LogCaptureFixture, code: int
) -> None:
    response = monitored_client.get(f"/handled/{code}")
    assert response.status_code == code
    event = read_log_events(caplog)[0]
    assert event["request_id"] == response.headers["X-Request-ID"]
    assert event["status_code"] == code
    assert event["route"] == "/handled/{code}"
    assert event["outcome"] == "completed"
    assert event["exception"] is None
    assert event["level"] == ("ERROR" if code >= 500 else "WARNING")
    assert "private handled detail" not in json.dumps(event)


def test_unhandled_exception_returns_generic_500_and_safe_stack(
    monitored_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    response = monitored_client.post("/fail", json={"token": "private_body_value"})
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert response.headers["Cache-Control"] == "no-store"
    event = read_log_events(caplog)[0]
    assert event["request_id"] == response.headers["X-Request-ID"]
    assert event["route"] == "/fail"
    assert event["status_code"] == 500
    assert event["level"] == "ERROR"
    assert event["outcome"] == "error"
    exception = event["exception"]
    assert isinstance(exception, dict)
    assert exception["type"] == "RuntimeError"
    assert any(frame["function"] == "fail" for frame in exception["frames"])
    assert "private_" not in json.dumps(event)
    assert "private_" not in response.text


def test_streaming_error_preserves_started_status_and_sanitizes_reraise(
    monitored_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with pytest.raises(RuntimeError, match="HTTP response failed") as error:
        monitored_client.get("/stream")
    assert "private_stream_error" not in "".join(format_exception(error.value))
    event = read_log_events(caplog)[0]
    assert event["status_code"] == 200
    assert event["outcome"] == "error"
    assert event["level"] == "ERROR"
    assert "private_stream_error" not in json.dumps(event)


def test_metrics_requires_admin_and_does_not_use_database(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with TestClient(app) as test_client:
        for headers in (
            {},
            {"Authorization": "Bearer wrong-key"},
            {"Authorization": f"Bearer {create_access_token(42)}"},
        ):
            response = test_client.get("/metrics", headers=headers)
            assert response.status_code == 401
            assert response.headers["Cache-Control"] == "no-store"
            assert response.headers["WWW-Authenticate"] == "Bearer"
        admin = get_auth_settings().admin_api_key.get_secret_value()
        response = test_client.get(
            "/metrics", headers={"Authorization": f"Bearer {admin}"}
        )
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert (
            response.headers["Content-Type"]
            == "text/plain; version=0.0.4; charset=utf-8"
        )
        assert response.headers["X-Request-ID"]
        assert "# TYPE macrotrack_http_requests_total counter" in response.text
        assert admin not in response.text
    assert admin not in json.dumps(read_events(capsys))


def test_metrics_counts_status_classes_errors_duration_and_current_requests(
    monitored_client: TestClient, monitored_app: tuple[FastAPI, HttpMetrics]
) -> None:
    _, metrics = monitored_app
    assert monitored_client.post("/items/1").status_code == 200
    assert monitored_client.get("/missing").status_code == 404
    assert monitored_client.get("/handled/503").status_code == 503
    assert monitored_client.post("/fail").status_code == 500
    admin = get_auth_settings().admin_api_key.get_secret_value()
    response = monitored_client.get(
        "/metrics", headers={"Authorization": f"Bearer {admin}"}
    )
    assert response.status_code == 200
    # The active scrape is included in in-flight, but not yet in finished requests.
    lines = response.text.splitlines()
    assert 'macrotrack_http_requests_total{status_class="2xx"} 1' in lines
    assert 'macrotrack_http_requests_total{status_class="4xx"} 1' in lines
    assert 'macrotrack_http_requests_total{status_class="5xx"} 2' in lines
    assert "macrotrack_http_server_errors_total 2" in lines
    assert "macrotrack_http_exceptions_total 1" in lines
    assert "macrotrack_http_aborted_total 0" in lines
    assert "macrotrack_http_in_flight 1" in lines
    assert "macrotrack_http_request_duration_seconds_count 4" in lines
    assert 'macrotrack_http_request_duration_seconds_bucket{le="+Inf"} 4' in lines
    assert "macrotrack_http_in_flight 0" in metrics.render().splitlines()
    assert (
        "macrotrack_http_request_duration_seconds_count 5"
        in metrics.render().splitlines()
    )


def test_metrics_buckets_and_thread_safety() -> None:
    metrics = HttpMetrics()
    workers = 8
    barrier = Barrier(workers)

    def count(_: int) -> None:
        metrics.start()
        barrier.wait(timeout=5)
        metrics.finish(status_code=200, duration=0.05, outcome="completed")

    with ThreadPoolExecutor(max_workers=workers) as executor:
        list(executor.map(count, range(workers), timeout=10))
    snapshot = metrics.render().splitlines()
    assert 'macrotrack_http_request_duration_seconds_bucket{le="0.025"} 0' in snapshot
    assert 'macrotrack_http_request_duration_seconds_bucket{le="0.05"} 8' in snapshot
    assert 'macrotrack_http_request_duration_seconds_bucket{le="+Inf"} 8' in snapshot
    assert "macrotrack_http_request_duration_seconds_count 8" in snapshot
    assert "macrotrack_http_in_flight 0" in snapshot
    duration_line = next(
        line
        for line in snapshot
        if line.startswith("macrotrack_http_request_duration_seconds_sum ")
    )
    assert float(duration_line.split()[-1]) == pytest.approx(0.4)


def test_concurrent_request_context_is_isolated_and_reset(
    capsys: pytest.CaptureFixture[str],
) -> None:
    monitored = FastAPI()
    metrics = HttpMetrics()
    monitored.add_middleware(RequestObservabilityMiddleware, metrics=metrics)

    async def run() -> None:
        both_started = asyncio.Event()
        entered = 0

        @monitored.get("/concurrent")
        async def concurrent(request: Request) -> dict[str, str]:
            nonlocal entered
            request_id = get_request_id()
            assert request_id is not None
            entered += 1
            if entered == 2:
                both_started.set()
            async with asyncio.timeout(2):
                await both_started.wait()
            assert request_id == get_request_id() == request.state.request_id
            return {"request_id": request_id}

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=monitored), base_url="http://test"
        ) as client:

            async def fetch() -> str:
                response = await client.get("/concurrent")
                assert get_request_id() is None
                assert response.json()["request_id"] == response.headers["X-Request-ID"]
                return response.headers["X-Request-ID"]

            first, second = await asyncio.gather(fetch(), fetch())
            assert first != second

    with configure_http_logging():
        asyncio.run(run())
    events = read_events(capsys)
    assert len(events) == 2
    assert events[0]["request_id"] != events[1]["request_id"]
    assert get_request_id() is None


def test_cancelled_request_does_not_leak_context_or_active_count(
    capsys: pytest.CaptureFixture[str],
) -> None:
    metrics = HttpMetrics()

    async def cancelled(scope: Scope, receive: Receive, send: Send) -> None:
        raise asyncio.CancelledError

    async def receive() -> Message:
        return {"type": "http.request"}

    async def send(message: Message) -> None:
        pytest.fail("Cancelled request should not send a response")

    async def run() -> None:
        middleware = RequestObservabilityMiddleware(cancelled, metrics=metrics)
        with pytest.raises(asyncio.CancelledError):
            await middleware({"type": "http", "method": "GET"}, receive, send)
        assert get_request_id() is None

    with configure_http_logging():
        asyncio.run(run())
    assert "macrotrack_http_in_flight 0" in metrics.render().splitlines()
    assert "macrotrack_http_aborted_total 1" in metrics.render().splitlines()
    assert (
        'macrotrack_http_requests_total{status_class="none"} 1'
        in metrics.render().splitlines()
    )
    event = read_events(capsys)[0]
    assert event["status_code"] is None
    assert event["outcome"] == "aborted"


def test_logging_configuration_suppresses_raw_access_logs_and_restores_state() -> None:
    access = logging.getLogger("uvicorn.access")
    root_handlers = logging.getLogger().handlers[:]
    handlers = logger.handlers[:]
    was_disabled = access.disabled
    with configure_http_logging():
        assert access.disabled
        assert logger.level == logging.INFO
        assert not logger.propagate
        assert logging.getLogger().handlers == root_handlers
    assert access.disabled == was_disabled
    assert logger.handlers == handlers
    assert logging.getLogger().handlers == root_handlers


def test_overlapping_lifespans_restore_logging_only_after_last_exit() -> None:
    from contextlib import ExitStack

    access = logging.getLogger("uvicorn.access")
    was_disabled = access.disabled
    handlers = logger.handlers[:]
    with ExitStack() as first, ExitStack() as second:
        first.enter_context(configure_http_logging())
        installed = logger.handlers[:]
        second.enter_context(configure_http_logging())
        assert logger.handlers == installed
        # Real concurrent TestClients can shut down in non-LIFO order.
        first.close()
        assert access.disabled
        assert logger.handlers == installed
    assert access.disabled == was_disabled
    assert logger.handlers == handlers


def test_closed_client_transport_is_counted_as_aborted(
    capsys: pytest.CaptureFixture[str],
) -> None:
    metrics = HttpMetrics()

    async def response(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"content"})

    async def receive() -> Message:
        return {"type": "http.request"}

    async def send(message: Message) -> None:
        if message["type"] == "http.response.body":
            raise BrokenPipeError("private_socket_detail")

    async def run() -> None:
        middleware = RequestObservabilityMiddleware(response, metrics=metrics)
        await middleware({"type": "http", "method": "GET"}, receive, send)
        assert get_request_id() is None

    with configure_http_logging():
        asyncio.run(run())
    snapshot = metrics.render().splitlines()
    assert "macrotrack_http_in_flight 0" in snapshot
    assert "macrotrack_http_aborted_total 1" in snapshot
    assert "macrotrack_http_exceptions_total 0" in snapshot
    event = read_events(capsys)[0]
    assert event["status_code"] == 200
    assert event["outcome"] == "aborted"
    assert "private_socket_detail" not in json.dumps(event)
