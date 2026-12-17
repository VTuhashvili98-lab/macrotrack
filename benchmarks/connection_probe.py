"""Compare connection bursts and keep-alive requests without a database or Redis."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import httpx

from benchmarks.load_test import (
    SetupError,
    benchmark_environment,
    client_for,
    observed_request,
    running_server,
)
from benchmarks.reporting import Observation, RequestStats, summarize


async def burst(clients: list[httpx.AsyncClient], batch_size: int) -> RequestStats:
    observations: list[Observation] = []
    start = perf_counter()
    for offset in range(0, len(clients), batch_size):
        await asyncio.gather(
            *(
                observed_request(client, observations, "GET", "/health/live")
                for client in clients[offset : offset + batch_size]
            )
        )
    return summarize(observations, perf_counter() - start)


@asynccontextmanager
async def cohort(base_url: str, users: int) -> AsyncIterator[list[httpx.AsyncClient]]:
    async with AsyncExitStack() as stack:
        yield [
            await stack.enter_async_context(client_for(base_url)) for _ in range(users)
        ]


def display(label: str, result: RequestStats) -> None:
    print(
        f"{result.requests} users {label}: {result.failures}/{result.requests} errors, "
        f"p95 {result.p95_ms} ms, {result.statuses}, {result.transport_errors}",
        flush=True,
    )


async def compare(base_url: str, levels: tuple[int, ...]) -> bool:
    success = True
    for mode in ("direct", "warm"):
        async with cohort(base_url, max(levels)) as clients:
            if mode == "warm":
                ready = await burst(clients, 25)
                display("prepare", ready)
                if ready.failures:
                    success = False
            for users in levels:
                result = await burst(clients[:users], users)
                display(mode, result)
                if result.failures:
                    success = False
                await asyncio.sleep(0.2)
    return success


async def run(base_url: str) -> bool:
    # The regular readiness check requires PostgreSQL and Redis.
    async with client_for(base_url) as client:
        async with asyncio.timeout(15):
            while not await observed_request(client, [], "GET", "/health/live"):
                await asyncio.sleep(0.1)
    success = True
    for iteration in range(1, 4):
        print(f"Round {iteration}", flush=True)
        if not await compare(base_url, (10, 50, 100, 250, 500, 10)):
            success = False
    return success


def main() -> int:
    with (
        TemporaryDirectory() as directory,
        running_server(benchmark_environment(), Path(directory)) as (url, _),
    ):
        try:
            return 0 if asyncio.run(run(url)) else 1
        except TimeoutError as exc:
            raise SetupError("Local Uvicorn liveness check timed out") from exc


if __name__ == "__main__":
    raise SystemExit(main())
