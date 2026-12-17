import argparse
import asyncio
import errno
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx
import psycopg
import pytest

from benchmarks import connection_probe, load_test
from benchmarks.load_test import (
    DB_NAME,
    DB_PORT,
    REDIS_PORT,
    SetupError,
    benchmark_environment,
    ensure_fresh_services,
    json_field,
    observed_request,
    parse_levels,
    parse_options,
    require_request,
)
from benchmarks.reporting import (
    Observation,
    ProcessSample,
    markdown_report,
    stage_report,
    summarize,
)


def test_levels_are_bounded_and_increasing() -> None:
    assert parse_levels("10,50,100,250,500") == (10, 50, 100, 250, 500)


@pytest.mark.parametrize(
    "levels", ["", "0", "501", "10,10", "50,10", "a", "1,2,3,4,5,6,7,8,9,10,11"]
)
def test_invalid_levels(levels: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        parse_levels(levels)


@pytest.mark.parametrize(
    "args",
    [
        ["--seconds", "nan"],
        ["--seconds", "121"],
        ["--think-time", "0"],
        ["--think-time", "inf"],
    ],
)
def test_invalid_benchmark_duration_or_pacing(args: list[str]) -> None:
    with pytest.raises(SystemExit):
        parse_options(args)


def test_benchmark_environment_overrides_production_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POSTGRES_DB", "macrotrack")
    monkeypatch.setenv("postgres_db", "macrotrack")
    monkeypatch.setenv("POSTGRES_PORT", "5432")
    monkeypatch.setenv("REDIS_PORT", "6379")
    monkeypatch.setenv("JWT_SECRET_KEY", "production-key")
    monkeypatch.setenv("PGSERVICE", "production")
    monkeypatch.setenv("HTTP_PROXY", "http://example.invalid")
    env = benchmark_environment()
    assert env["POSTGRES_DB"] == DB_NAME
    assert env["POSTGRES_PORT"] == str(DB_PORT)
    assert env["REDIS_PORT"] == str(REDIS_PORT)
    assert env["POSTGRES_HOST"] == env["REDIS_HOST"] == "127.0.0.1"
    assert "postgres_db" not in env
    assert "PGSERVICE" not in env
    assert "HTTP_PROXY" not in env
    assert env["JWT_SECRET_KEY"] != "production-key"
    assert env["JWT_SECRET_KEY"] != env["ADMIN_API_KEY"]
    assert env["REFRESH_COOKIE_SECURE"] == "false"


@pytest.mark.parametrize(
    "result",
    [
        (DB_NAME, DB_NAME, True),
        ("macrotrack", DB_NAME, False),
        (DB_NAME, "postgres", False),
    ],
)
def test_nonempty_or_unexpected_database_is_rejected(
    monkeypatch: pytest.MonkeyPatch, result: tuple[str, str, bool]
) -> None:
    connection = Mock()
    connection.__enter__ = Mock(return_value=connection)
    connection.__exit__ = Mock(return_value=False)
    connection.execute.return_value.fetchone.return_value = result
    monkeypatch.setattr(psycopg, "connect", Mock(return_value=connection))
    redis = Mock()
    monkeypatch.setattr(load_test, "Redis", redis)
    with pytest.raises(SetupError, match="Refusing"):
        ensure_fresh_services()
    redis.assert_not_called()


@pytest.mark.parametrize("dbsize", [0, 1])
def test_only_empty_redis_is_allowed(
    monkeypatch: pytest.MonkeyPatch, dbsize: int
) -> None:
    connection = Mock()
    connection.__enter__ = Mock(return_value=connection)
    connection.__exit__ = Mock(return_value=False)
    connection.execute.return_value.fetchone.return_value = (DB_NAME, DB_NAME, False)
    monkeypatch.setattr(psycopg, "connect", Mock(return_value=connection))
    redis = Mock()
    redis.__enter__ = Mock(return_value=redis)
    redis.__exit__ = Mock(return_value=False)
    redis.dbsize.return_value = dbsize
    monkeypatch.setattr(load_test, "Redis", Mock(return_value=redis))
    if dbsize:
        with pytest.raises(SetupError, match="nonempty load Redis"):
            ensure_fresh_services()
    else:
        ensure_fresh_services()


def test_stage_statistics_include_failed_requests_and_empty_percentiles() -> None:
    observations = [
        Observation("GET /products", 10.0, "200", True),
        Observation("GET /products", 100.0, "503", False),
        Observation("POST /food-entries", 20.0, "201", True),
        Observation("GET /products", 1000.0, "transport_error", False),
    ]
    report = stage_report(
        10, 2.0, observations, [ProcessSample(70, 40), ProcessSample(110, 45)]
    )
    assert report.total.requests == 4
    assert report.total.failures == 2
    assert report.total.rps == 2
    assert report.total.error_rate_percent == 50
    assert report.total.p50_ms == 20
    assert report.total.p95_ms == report.total.p99_ms == 1000
    assert report.total.statuses == {"200": 1, "201": 1, "503": 1, "transport_error": 1}
    assert report.endpoints["GET /products"].requests == 3
    assert report.cpu_peak_percent == 110
    assert report.rss_peak_mib == 45
    empty = summarize([], 2)
    assert empty.rps == empty.error_rate_percent == 0
    assert empty.p99_ms is None
    assert "| 10 |" in markdown_report(empty, [report])


@pytest.mark.parametrize(
    ("status", "data", "expected", "success"),
    [
        (201, {"id": 1}, "201", True),
        (201, {"id": True}, "invalid_response", False),
        (201, {"token": "not-an-id"}, "invalid_response", False),
        (429, {"detail": "redacted"}, "429", False),
        (503, {}, "503", False),
    ],
)
def test_request_records_status_and_validates_required_field(
    status: int, data: dict[str, object], expected: str, success: bool
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=data)

    async def run() -> None:
        observations: list[Observation] = []
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="http://test"
        ) as client:
            response = await observed_request(
                client, observations, "POST", "/food-entries", expected=201, field="id"
            )
        assert (response is not None) is success
        assert len(observations) == 1
        assert observations[0].status == expected
        assert observations[0].success is success
        assert observations[0].duration_ms >= 0

    asyncio.run(run())


def test_transport_failure_is_recorded_without_raw_error_message() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("private detail", request=request)

    async def run() -> None:
        observations: list[Observation] = []
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="http://test"
        ) as client:
            assert (
                await observed_request(client, observations, "GET", "/products") is None
            )
            with pytest.raises(SetupError, match="transport_error") as exc:
                await require_request(
                    client, observations, "POST", "/users", expected=201
                )
            assert "private detail" not in str(exc.value)
        assert len(observations) == 2
        assert all(
            not observation.success and observation.status == "transport_error"
            for observation in observations
        )

    asyncio.run(run())


def test_json_field_rejects_invalid_json_and_empty_tokens() -> None:
    assert json_field(httpx.Response(200, content=b"bad"), "id") is None
    assert (
        json_field(httpx.Response(200, json={"access_token": ""}), "access_token")
        is None
    )
    assert json_field(httpx.Response(200, json={"id": -1}), "id") is None


@pytest.mark.parametrize(
    ("failures", "strict", "success"),
    [
        ((0, 0, 0), True, True),
        ((0, 1, 0), False, True),
        ((0, 1, 0), True, False),
        ((0, 0, 1), False, False),
    ],
)
def test_recovery_reuses_first_level_and_preserves_results(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    failures: tuple[int, int, int],
    strict: bool,
    success: bool,
) -> None:
    args = ["--levels", "1,2", "--recovery", "--output-dir", str(tmp_path)]
    if strict:
        args.append("--fail-on-errors")
    options = parse_options(args)
    reports = [
        stage_report(
            count,
            1,
            [Observation("GET /products", 1, "500" if failed else "200", not failed)],
            [],
        )
        for count, failed in zip((1, 2, 1), failures, strict=True)
    ]
    measure = AsyncMock(side_effect=reports)
    metrics = AsyncMock()
    monkeypatch.setattr(load_test, "wait_ready", AsyncMock())
    monkeypatch.setattr(load_test, "seed", AsyncMock(return_value=1))
    monkeypatch.setattr(load_test, "measure", measure)
    monkeypatch.setattr(load_test, "save_server_metrics", metrics)
    assert (
        asyncio.run(
            load_test.run_load("http://test", 1, {"ADMIN_API_KEY": "test"}, options)
        )
        is success
    )
    stages = [call.args[0] for call in measure.await_args_list]
    assert [len(stage) for stage in stages] == [1, 2, 1]
    assert stages[0][0] is stages[2][0]
    assert [call.args[2].name for call in metrics.await_args_list] == [
        "metrics-setup.txt",
        "metrics-1.txt",
        "metrics-2.txt",
        "metrics-recovery.txt",
    ]
    assert "| 1 (recovery) |" in (tmp_path / "report.md").read_text()
    data = json.loads((tmp_path / "report.json").read_text())
    assert [stage["recovery"] for stage in data["stages"]] == [False, False, True]


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectTimeout,
        httpx.PoolTimeout,
        httpx.WriteTimeout,
        httpx.ReadTimeout,
        httpx.ReadError,
        httpx.WriteError,
        httpx.RemoteProtocolError,
        httpx.ConnectError,
    ],
)
def test_distinct_httpx_failures(error: type[httpx.RequestError]) -> None:
    assert load_test.transport_reason(error("secret")) == error.__name__


def test_transport_diagnostics_are_safe_and_bounded() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        try:
            raise ConnectionResetError(errno.ECONNRESET, "secret message")
        except ConnectionResetError:
            # The socket errno can be behind both explicit and implicit wrappers.
            try:
                raise OSError("wrapper")
            except OSError as wrapper:
                raise httpx.ConnectError("secret request", request=request) from wrapper

    async def run() -> None:
        observations: list[Observation] = []
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            base_url="http://test",
            headers={"Authorization": "Bearer secret"},
        ) as client:
            for _ in range(24):
                await observed_request(
                    client,
                    observations,
                    "GET",
                    "/products",
                    params={"search": "secret"},
                )
            with pytest.raises(SetupError, match="ConnectError:ECONNRESET") as exc:
                await require_request(
                    client, [], "POST", "/users", data={"password": "secret"}
                )
            assert "secret" not in str(exc.value)
        report = stage_report(250, 10, observations, [])
        assert report.total.statuses == {"transport_error": 24}
        assert report.total.failures == 24
        assert report.endpoints["GET /products"].transport_errors == {
            "ConnectError:ECONNRESET": 24
        }
        assert len(report.transport_error_samples) == 20
        sample = report.transport_error_samples[0]
        assert sample.failed_at_utc is not None
        assert datetime.fromisoformat(sample.failed_at_utc).tzinfo is not None
        assert sample.endpoint == "GET /products"
        assert sample.duration_ms >= 0
        summary = markdown_report(summarize([], 0), [report])
        assert "24 × `ConnectError:ECONNRESET`" in summary
        assert "secret" not in summary + json.dumps(asdict(report))

    asyncio.run(run())


def test_connection_probe_keeps_direct_failures_separate(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clients: list[httpx.AsyncClient] = []
    calls: list[int] = []

    def client_for(url: str) -> httpx.AsyncClient:
        index = len(clients)

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/health/live"
            calls.append(index)
            if index == 0:
                raise httpx.ConnectError("private detail")
            return httpx.Response(200)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=url)
        clients.append(client)
        return client

    monkeypatch.setattr(connection_probe, "client_for", client_for)
    assert not asyncio.run(connection_probe.compare("http://test", (1, 2)))
    assert sorted(calls) == [0, 0, 1, 2, 2, 2, 3, 3]
    assert all(client.is_closed for client in clients)
    output = capsys.readouterr().out
    assert "direct: 1/2 errors" in output
    assert "prepare: 0/2 errors" in output
    assert "warm: 0/2 errors" in output
    assert "ConnectError" in output
    assert "private detail" not in output


def test_asyncio_descriptor_conflict_is_counted_without_hiding_other_errors() -> None:
    conflict = RuntimeError(
        "File descriptor 233 is used by transport <private details>"
    )
    unrelated = RuntimeError("unexpected bug")
    errors = iter(
        [
            conflict,
            ExceptionGroup("connect", [ExceptionGroup("worker", [conflict])]),
            unrelated,
            ExceptionGroup("mixed", [conflict, unrelated]),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        raise next(errors)

    async def run() -> None:
        observations: list[Observation] = []
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="http://test"
        ) as client:
            for _ in range(2):
                assert (
                    await observed_request(client, observations, "GET", "/products")
                    is None
                )
            with pytest.raises(RuntimeError, match="unexpected bug"):
                await observed_request(client, observations, "GET", "/products")
            with pytest.raises(ExceptionGroup, match="mixed"):
                await observed_request(client, observations, "GET", "/products")
        stats = summarize(observations, 1)
        assert stats.failures == stats.requests == 2
        assert stats.transport_errors == {"AsyncioDescriptorConflict": 2}
        assert "private details" not in str(observations)

    asyncio.run(run())
