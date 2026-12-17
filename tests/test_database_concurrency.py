import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import Annotated

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import QueuePool
from starlette.responses import StreamingResponse

from macrotrack import database
from macrotrack.dependencies import DatabaseSession
from macrotrack.routers import health, products, users


@pytest.fixture
def request_pool(
    test_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Iterator[QueuePool]:
    # Exercise the real dependency, without sharing the per-test SAVEPOINT.
    engine = create_engine(
        test_engine.url,
        pool_size=database.SESSION_CAPACITY,
        max_overflow=0,
        pool_timeout=1,
    )
    monkeypatch.setattr(
        database, "SessionFactory", database.create_session_factory(engine)
    )
    assert isinstance(engine.pool, QueuePool)
    try:
        yield engine.pool
        assert engine.pool.checkedout() == 0
    finally:
        engine.dispose()


def test_product_burst_and_recovery(request_pool: QueuePool) -> None:
    app = FastAPI()
    app.include_router(products.router)

    async def run() -> None:
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
            asyncio.timeout(15),
        ):
            # More concurrent readers than both the pool and the worker budget.
            for count in (100, 10):
                responses = await asyncio.gather(
                    *(
                        client.get("/products", params={"limit": 1})
                        for _ in range(count)
                    )
                )
                assert all(response.status_code == 200 for response in responses)
                assert request_pool.checkedout() == 0

    asyncio.run(run())


def test_auth_shares_capacity_and_liveness_bypasses_it(request_pool: QueuePool) -> None:
    app = FastAPI()
    app.include_router(users.router)
    app.include_router(health.router)
    entered = 0
    full = asyncio.Event()
    release = asyncio.Event()

    def read(session: DatabaseSession) -> None:
        session.execute(text("SELECT 1"))

    @app.get("/hold", dependencies=[Depends(read)])
    async def hold() -> None:
        nonlocal entered
        entered += 1
        if entered == database.SESSION_CAPACITY:
            full.set()
        await release.wait()

    async def run() -> None:
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
            asyncio.timeout(10),
            asyncio.TaskGroup() as group,
        ):
            holders = [
                group.create_task(client.get("/hold"))
                for _ in range(database.SESSION_CAPACITY)
            ]
            await full.wait()
            try:
                # Missing credentials still resolve get_current_user's session.
                auth = group.create_task(client.get("/users/me"))
                live = await client.get("/health/live")
                assert live.status_code == 200
                done, _ = await asyncio.wait([auth], timeout=0.1)
                assert not done
                holders[0].cancel()
                assert (await auth).status_code == 401
                assert request_pool.checkedout() == database.SESSION_CAPACITY - 1
            finally:
                release.set()

    asyncio.run(run())
    assert request_pool.checkedin() == database.SESSION_CAPACITY


def test_session_returned_before_body_and_after_exception(
    request_pool: QueuePool,
) -> None:
    app = FastAPI()

    def read(session: DatabaseSession) -> int:
        session.execute(text("SELECT 1"))
        return request_pool.checkedout()

    @app.get("/stream")
    def stream(count: Annotated[int, Depends(read)]) -> StreamingResponse:
        assert count == 1

        async def body() -> AsyncIterator[str]:
            yield str(request_pool.checkedout())

        return StreamingResponse(body())

    @app.get("/error", dependencies=[Depends(read)])
    def error() -> None:
        raise ValueError("failure after checkout")

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            with pytest.raises(ValueError, match="failure after checkout"):
                await client.get("/error")
            assert request_pool.checkedout() == 0
            assert (await client.get("/stream")).text == "0"

    asyncio.run(run())
