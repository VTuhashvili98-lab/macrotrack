"""Run a bounded HTTP benchmark against a fresh, dedicated local load stack."""

import argparse
import asyncio
import errno
import json
import os
import platform
import re
import secrets
import socket
import subprocess
import sys
from collections.abc import Iterator, Sequence
from contextlib import AsyncExitStack, contextmanager, suppress
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from math import isfinite
from pathlib import Path
from time import perf_counter
from typing import Literal

import httpx
import psycopg
import uvicorn
from redis import Redis
from redis.exceptions import RedisError

from benchmarks.reporting import (
    Observation,
    ProcessSample,
    StageReport,
    markdown_report,
    stage_report,
    summarize,
)

DB_NAME = "macrotrack_load"
DB_USER = "macrotrack_load"
DB_PASSWORD = "macrotrack_load_only_password"
DB_PORT = 55432
REDIS_PORT = 56379
MAX_USERS = 500
LISTEN_BACKLOG = 2048
REQUEST_TIMEOUT = 10.0
KEEPALIVE_SECONDS = 5
CSRF = {"X-CSRF-Protection": "1"}
PRODUCT_PREFIX = "Benchmark product"
SeedField = Literal["id", "access_token"]


class SetupError(RuntimeError):
    """A benchmark prerequisite failed."""


@dataclass(frozen=True)
class Options:
    levels: tuple[int, ...]
    seconds: float
    think_time: float
    output_dir: Path
    fail_on_errors: bool
    recovery: bool


@dataclass
class VirtualUser:
    client: httpx.AsyncClient
    refresh_enabled: bool = True


def parse_levels(value: str) -> tuple[int, ...]:
    try:
        levels = tuple(int(item) for item in value.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Use comma-separated positive integers"
        ) from exc
    if (
        not levels
        or len(levels) > 10
        or any(not 1 <= n <= MAX_USERS for n in levels)
        or any(a >= b for a, b in zip(levels, levels[1:]))
    ):
        raise argparse.ArgumentTypeError("Use up to 10 increasing levels from 1 to 500")
    return levels


def parse_options(argv: Sequence[str] | None = None) -> Options:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--levels", type=parse_levels, default=parse_levels("10,50,100,250,500")
    )
    parser.add_argument("--seconds", type=float, default=10.0)
    parser.add_argument("--think-time", type=float, default=0.25)
    parser.add_argument("--output-dir", type=Path, default=Path("load-results"))
    parser.add_argument("--fail-on-errors", action="store_true")
    parser.add_argument(
        "--recovery", action="store_true", help="Repeat the first level after peak load"
    )
    args = parser.parse_args(argv)
    if not isfinite(args.seconds) or not 1 <= args.seconds <= 120:
        parser.error("--seconds must be between 1 and 120")
    if not isfinite(args.think_time) or not 0.05 <= args.think_time <= 5:
        parser.error("--think-time must be between 0.05 and 5")
    return Options(
        args.levels,
        args.seconds,
        args.think_time,
        args.output_dir,
        args.fail_on_errors,
        args.recovery,
    )


def benchmark_environment() -> dict[str, str]:
    # Do not inherit application credentials, database names or security limits
    # from the caller's .env/environment. This process only targets load services.
    return {
        **{
            key: value
            for key, value in os.environ.items()
            if key in {"PATH", "HOME", "TMPDIR", "TEMP", "TMP", "LANG", "TZ"}
            or key.startswith("LC_")
        },
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": str(DB_PORT),
        "POSTGRES_DB": DB_NAME,
        "POSTGRES_USER": DB_USER,
        "POSTGRES_PASSWORD": DB_PASSWORD,
        "REDIS_HOST": "127.0.0.1",
        "REDIS_PORT": str(REDIS_PORT),
        "REDIS_CONNECT_TIMEOUT": "1",
        "REDIS_SOCKET_TIMEOUT": "1",
        "HEALTH_CHECK_TIMEOUT_SECONDS": "2",
        "JWT_SECRET_KEY": secrets.token_hex(32),
        "ADMIN_API_KEY": secrets.token_hex(32),
        "ACCESS_TOKEN_EXPIRE_MINUTES": "15",
        "REFRESH_TOKEN_EXPIRE_DAYS": "30",
        "AUTH_SESSION_EXPIRE_DAYS": "90",
        "REFRESH_COOKIE_SECURE": "false",
        # All virtual users originate from loopback; keep the real Redis limiter,
        # but raise its limits exclusively for this isolated benchmark process.
        "LOGIN_RATE_LIMIT": "10000",
        "REGISTRATION_RATE_LIMIT": "10000",
        "REFRESH_RATE_LIMIT": "10000",
        "LOGIN_RATE_WINDOW_SECONDS": "60",
        "REGISTRATION_RATE_WINDOW_SECONDS": "60",
        "REFRESH_RATE_WINDOW_SECONDS": "60",
    }


def ensure_fresh_services() -> None:
    """Fail closed before migrations if the dedicated database isn't empty."""
    try:
        with psycopg.connect(
            host="127.0.0.1",
            hostaddr="127.0.0.1",
            port=DB_PORT,
            dbname=DB_NAME,
            user=DB_USER,
            password=DB_PASSWORD,
            connect_timeout=3,
        ) as conn:
            result = conn.execute(
                "SELECT current_database(), current_user, EXISTS("
                "SELECT 1 FROM pg_catalog.pg_tables "
                "WHERE schemaname NOT IN ('pg_catalog', 'information_schema') "
                "AND schemaname NOT LIKE 'pg_%')"
            ).fetchone()
            if result != (DB_NAME, DB_USER, False):
                raise SetupError(
                    "Refusing to use a nonempty or unexpected load database"
                )
        with Redis(
            host="127.0.0.1",
            port=REDIS_PORT,
            socket_connect_timeout=2,
            socket_timeout=2,
        ) as client:
            if client.dbsize() != 0:
                raise SetupError("Refusing to use nonempty load Redis")
    except (psycopg.Error, OSError) as exc:
        raise SetupError("Dedicated load PostgreSQL is unavailable") from exc
    except RedisError as exc:
        raise SetupError("Dedicated load Redis is unavailable") from exc


@contextmanager
def running_server(env: dict[str, str], output_dir: Path) -> Iterator[tuple[str, int]]:
    # Bind an ephemeral loopback socket ourselves; never accept an external target.
    with socket.socket() as listener, (output_dir / "server.log").open("wb") as log:
        listener.bind(("127.0.0.1", 0))
        listener.listen(LISTEN_BACKLOG)
        port = listener.getsockname()[1]
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "macrotrack.main:app",
                "--fd",
                str(listener.fileno()),
                "--workers",
                "1",
                "--backlog",
                str(LISTEN_BACKLOG),
                "--timeout-keep-alive",
                str(KEEPALIVE_SECONDS),
                "--no-access-log",
            ],
            env=env,
            pass_fds=(listener.fileno(),),
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            yield f"http://127.0.0.1:{port}", server.pid
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


def json_field(response: httpx.Response, field: SeedField) -> int | str | None:
    try:
        data: object = response.json()
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    value: object = data.get(field)
    if field == "id":
        return value if type(value) is int and value > 0 else None
    return value if isinstance(value, str) and value else None


def transport_reason(exc: httpx.RequestError) -> str:
    """Report the HTTPX category and OS error code without exception text or URLs."""
    category = type(exc).__name__
    cause: BaseException | None = exc
    # HTTPX, httpcore and the async backend may each wrap the socket error.
    # Bound traversal even if a custom transport creates a cyclic exception chain.
    for _ in range(10):
        if cause is None:
            break
        if isinstance(cause, OSError) and cause.errno is not None:
            return f"{category}:{errno.errorcode.get(cause.errno, str(cause.errno))}"
        cause = cause.__cause__ or cause.__context__
    return category


def is_descriptor_conflict(exc: Exception) -> bool:
    # On macOS a reset burst can surface this asyncio error directly or
    # inside an AnyIO task group. Never swallow unrelated programming errors.
    if isinstance(exc, ExceptionGroup):
        return all(is_descriptor_conflict(item) for item in exc.exceptions)
    return isinstance(exc, RuntimeError) and bool(
        re.match(r"File descriptor [0-9]+ is used by transport <", str(exc))
    )


async def observed_request(
    client: httpx.AsyncClient,
    observations: list[Observation],
    method: str,
    path: str,
    *,
    expected: int = 200,
    label: str | None = None,
    data: dict[str, object] | None = None,
    params: dict[str, str | int] | None = None,
    field: SeedField | None = None,
) -> httpx.Response | None:
    start = perf_counter()
    endpoint = label or f"{method} {path}"
    try:
        response = await client.request(method, path, json=data, params=params)
    except (httpx.RequestError, RuntimeError, ExceptionGroup) as exc:
        if isinstance(exc, httpx.RequestError):
            reason = transport_reason(exc)
        elif is_descriptor_conflict(exc):
            reason = "AsyncioDescriptorConflict"
        else:
            raise
        observations.append(
            Observation(
                endpoint,
                (perf_counter() - start) * 1000,
                "transport_error",
                False,
                reason,
                datetime.now(timezone.utc).isoformat(),
            )
        )
        return None
    valid = response.status_code == expected and (
        field is None or json_field(response, field) is not None
    )
    status = str(response.status_code)
    if response.status_code == expected and not valid:
        status = "invalid_response"
    observations.append(
        Observation(endpoint, (perf_counter() - start) * 1000, status, valid)
    )
    return response if valid else None


async def require_request(
    client: httpx.AsyncClient,
    observations: list[Observation],
    method: str,
    path: str,
    *,
    expected: int = 200,
    data: dict[str, object] | None = None,
    field: SeedField | None = None,
) -> httpx.Response:
    response = await observed_request(
        client, observations, method, path, expected=expected, data=data, field=field
    )
    if response is None:
        failure = observations[-1]
        reason = f" {failure.transport_error}" if failure.transport_error else ""
        raise SetupError(
            f"Fixture setup failed: {failure.endpoint} "
            f"({failure.status}{reason}, {failure.duration_ms:.2f} ms)"
        )
    return response


def client_for(base_url: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=base_url,
        trust_env=False,
        timeout=REQUEST_TIMEOUT,
        headers=CSRF,
        limits=httpx.Limits(
            max_connections=1,
            max_keepalive_connections=1,
            keepalive_expiry=KEEPALIVE_SECONDS,
        ),
    )


async def wait_ready(base_url: str) -> None:
    async with httpx.AsyncClient(
        base_url=base_url, trust_env=False, timeout=2
    ) as client:
        deadline = perf_counter() + 40
        while perf_counter() < deadline:
            try:
                if (await client.get("/health/ready")).status_code == 200:
                    return
            except httpx.RequestError:
                pass
            await asyncio.sleep(0.25)
    raise SetupError("Benchmark API did not become ready; see server.log")


def entry_data(product_id: int, eaten_at: datetime) -> dict[str, object]:
    return {
        "product_id": product_id,
        "grams": "100",
        "eaten_at": eaten_at.isoformat(),
        "meal_type": "lunch",
    }


async def seed(
    base_url: str,
    admin_key: str,
    users: list[VirtualUser],
    observations: list[Observation],
    day: datetime,
) -> int:
    async with client_for(base_url) as admin:
        admin.headers["Authorization"] = f"Bearer {admin_key}"
        product_id = 0
        for index in range(20):
            response = await require_request(
                admin,
                observations,
                "POST",
                "/products",
                expected=201,
                field="id",
                data={
                    "name": f"{PRODUCT_PREFIX} {index:02}",
                    "calories": "150",
                    "protein": "10",
                    "fat": "5",
                    "carbs": "16",
                },
            )
            value = json_field(response, "id")
            assert isinstance(value, int)
            if index == 0:
                product_id = value

    # Bound concurrent Argon2 password hashing during setup.
    semaphore = asyncio.Semaphore(4)

    async def prepare(index: int, user: VirtualUser) -> None:
        async with semaphore:
            credentials: dict[str, object] = {
                "username": f"load_user_{index:04}",
                "password": secrets.token_urlsafe(24),
            }
            await require_request(
                user.client,
                observations,
                "POST",
                "/users",
                expected=201,
                data=credentials,
            )
            login = await require_request(
                user.client,
                observations,
                "POST",
                "/auth/login",
                data=credentials,
                field="access_token",
            )
            token = json_field(login, "access_token")
            assert isinstance(token, str)
            user.client.headers["Authorization"] = f"Bearer {token}"
            await require_request(
                user.client,
                observations,
                "PUT",
                "/nutrition-goals",
                data={
                    "calories": "2000",
                    "protein": "100",
                    "fat": "60",
                    "carbs": "265",
                },
            )
            for offset in range(7):
                await require_request(
                    user.client,
                    observations,
                    "POST",
                    "/food-entries",
                    expected=201,
                    field="id",
                    data=entry_data(product_id, day - timedelta(days=offset)),
                )

    try:
        async with asyncio.TaskGroup() as group:
            for index, user in enumerate(users):
                group.create_task(prepare(index, user))
    except* SetupError as errors:
        print(f"Fixture failure: {errors.exceptions[0]}", file=sys.stderr)
        raise SetupError("User fixture setup failed") from errors
    return product_id


async def user_journey(
    user: VirtualUser,
    observations: list[Observation],
    product_id: int,
    day: datetime,
    deadline: float,
    think_time: float,
) -> None:
    # All users use the same fixed UTC calendar day, even across midnight.
    start, end = (
        day.replace(hour=0, minute=0, second=0, microsecond=0),
        (day.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)),
    )
    diary: dict[str, str | int] = {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "limit": 20,
    }
    progress: dict[str, str | int] = {
        "day": day.date().isoformat(),
        "timezone_name": "UTC",
        "period": "week",
    }
    analytics: dict[str, str | int] = {
        "start": (start - timedelta(days=6)).date().isoformat(),
        "end": end.date().isoformat(),
        "timezone_name": "UTC",
    }
    iteration = 0

    async def request(
        method: str,
        path: str,
        *,
        expected: int = 200,
        label: str | None = None,
        params: dict[str, str | int] | None = None,
        data: dict[str, object] | None = None,
        field: SeedField | None = None,
    ) -> httpx.Response | None:
        if perf_counter() >= deadline:
            return None
        return await observed_request(
            user.client,
            observations,
            method,
            path,
            expected=expected,
            label=label,
            params=params,
            data=data,
            field=field,
        )

    while perf_counter() < deadline:
        await request(
            "GET", "/products", params={"search": PRODUCT_PREFIX, "limit": 20}
        )
        entry = await request(
            "POST",
            "/food-entries",
            expected=201,
            field="id",
            data=entry_data(product_id, day),
        )
        await request("GET", "/food-entries", params=diary)
        await request(
            "GET",
            "/food-entries/summary",
            params={"start": start.isoformat(), "end": end.isoformat()},
        )
        await request("GET", "/nutrition-goals/progress", params=progress)
        await request("GET", "/nutrition-analytics", params=analytics)
        if entry is not None:
            entry_id = json_field(entry, "id")
            assert isinstance(entry_id, int)
            await request(
                "DELETE",
                f"/food-entries/{entry_id}",
                expected=204,
                label="DELETE /food-entries/{entry_id}",
            )
        iteration += 1
        if iteration % 5 == 0 and user.refresh_enabled and perf_counter() < deadline:
            refresh = await request("POST", "/auth/refresh", field="access_token")
            # On uncertain rotations never retry an old refresh cookie.
            if refresh is None:
                user.refresh_enabled = False
            else:
                token = json_field(refresh, "access_token")
                assert isinstance(token, str)
                user.client.headers["Authorization"] = f"Bearer {token}"
        await asyncio.sleep(min(think_time, max(0, deadline - perf_counter())))


def sample_process(pid: int) -> ProcessSample | None:
    try:
        result = subprocess.run(
            ["ps", "-o", "pcpu=,rss=", "-p", str(pid)],
            check=True,
            capture_output=True,
            text=True,
            timeout=2,
        )
        cpu, rss = result.stdout.split()
        return ProcessSample(float(cpu), round(float(rss) / 1024, 2))
    except OSError, subprocess.SubprocessError, ValueError:
        return None


async def sample_loop(pid: int, samples: list[ProcessSample]) -> None:
    while True:
        sample = await asyncio.to_thread(sample_process, pid)
        if sample is not None:
            samples.append(sample)
        await asyncio.sleep(1)


async def measure(
    users: list[VirtualUser],
    seconds: float,
    think_time: float,
    product_id: int,
    day: datetime,
    pid: int,
) -> StageReport:
    observations: list[Observation] = []
    samples: list[ProcessSample] = []
    sampler = asyncio.create_task(sample_loop(pid, samples))
    start = perf_counter()
    try:
        async with asyncio.TaskGroup() as group:
            for user in users:
                group.create_task(
                    user_journey(
                        user, observations, product_id, day, start + seconds, think_time
                    )
                )
    finally:
        sampler.cancel()
        with suppress(asyncio.CancelledError):
            await sampler
    return stage_report(len(users), perf_counter() - start, observations, samples)


async def save_server_metrics(base_url: str, admin_key: str, destination: Path) -> None:
    async with client_for(base_url) as client:
        client.headers["Authorization"] = f"Bearer {admin_key}"
        try:
            response = await client.get("/metrics")
            if response.status_code == 200:
                destination.write_text(response.text, encoding="utf-8")
            else:
                print(
                    f"Metrics snapshot unavailable: HTTP {response.status_code}",
                    flush=True,
                )
        except httpx.RequestError as exc:
            print(f"Metrics snapshot unavailable: {transport_reason(exc)}", flush=True)


async def run_load(
    base_url: str, pid: int, env: dict[str, str], options: Options
) -> bool:
    await wait_ready(base_url)
    day = datetime.now(timezone.utc)
    setup: list[Observation] = []
    reports: list[StageReport] = []
    async with AsyncExitStack() as stack:
        users = [
            VirtualUser(await stack.enter_async_context(client_for(base_url)))
            for _ in range(max(options.levels))
        ]
        setup_start = perf_counter()
        product_id = await seed(base_url, env["ADMIN_API_KEY"], users, setup, day)
        setup_elapsed = perf_counter() - setup_start
        setup_stats = summarize(setup, setup_elapsed)
        setup_endpoints = stage_report(len(users), setup_elapsed, setup, []).endpoints
        await save_server_metrics(
            base_url, env["ADMIN_API_KEY"], options.output_dir / "metrics-setup.txt"
        )
        print(
            f"Seeded {len(users)} users; {setup_stats.requests} setup requests.",
            flush=True,
        )
        levels = options.levels + (options.levels[:1] if options.recovery else ())
        for index, level in enumerate(levels):
            recovery = index == len(options.levels)
            report = await measure(
                users[:level], options.seconds, options.think_time, product_id, day, pid
            )
            if recovery:
                report = replace(report, recovery=True)
            reports.append(report)
            print(
                f"{'Recovery ' if recovery else ''}{level} users: {report.total.requests} requests, "
                f"{report.total.rps} RPS, {report.total.failures} errors",
                flush=True,
            )
            for sample in report.transport_error_samples:
                print(
                    f"{sample.failed_at_utc} {sample.endpoint} "
                    f"{sample.transport_error} {sample.duration_ms:.2f} ms",
                    flush=True,
                )
            # Write after each stage so completed measurements survive interruptions.
            (options.output_dir / "report.md").write_text(
                markdown_report(setup_stats, reports), encoding="utf-8"
            )
            (options.output_dir / "report.json").write_text(
                json.dumps(
                    {
                        "environment": {
                            "platform": platform.system(),
                            "machine": platform.machine(),
                            "cpu_count": os.cpu_count(),
                            "python": platform.python_version(),
                            "workers": 1,
                            "httpx": httpx.__version__,
                            "uvicorn": uvicorn.__version__,
                            "connections_per_user": 1,
                            "timeout_seconds": REQUEST_TIMEOUT,
                            "keepalive_seconds": KEEPALIVE_SECONDS,
                            "requested_backlog": LISTEN_BACKLOG,
                        },
                        "target_seconds": options.seconds,
                        "think_time": options.think_time,
                        "setup": asdict(setup_stats),
                        "setup_endpoints": {
                            key: asdict(value) for key, value in setup_endpoints.items()
                        },
                        "stages": [asdict(r) for r in reports],
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            await save_server_metrics(
                base_url,
                env["ADMIN_API_KEY"],
                options.output_dir / f"metrics-{'recovery' if recovery else level}.txt",
            )
    # Both the initial load and the return to it must succeed.
    return (
        all(r.total.requests > 0 for r in reports)
        and reports[0].total.failures == 0
        and (not options.recovery or reports[-1].total.failures == 0)
        and (not options.fail_on_errors or all(r.total.failures == 0 for r in reports))
    )


def main(argv: Sequence[str] | None = None) -> int:
    options = parse_options(argv)
    options.output_dir.mkdir(parents=True, exist_ok=True)
    env = benchmark_environment()
    try:
        if any(options.output_dir.iterdir()):
            raise SetupError(
                "Choose an empty output directory to preserve prior results"
            )
        ensure_fresh_services()
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True
        )
        with running_server(env, options.output_dir) as (base_url, pid):
            return 0 if asyncio.run(run_load(base_url, pid, env, options)) else 1
    except (SetupError, subprocess.CalledProcessError) as exc:
        print(f"Load test stopped: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
