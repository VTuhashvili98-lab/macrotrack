import asyncio
from math import ceil

import psycopg
from psycopg.rows import tuple_row
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from macrotrack.config import DatabaseSettings, RedisSettings


async def check_postgresql(settings: DatabaseSettings, *, timeout: float) -> bool:
    """Use a short-lived connection independent of the application's sync pool."""
    try:
        async with asyncio.timeout(timeout):
            connection = await psycopg.AsyncConnection.connect(
                host=settings.postgres_host,
                port=settings.postgres_port,
                user=settings.postgres_user,
                password=settings.postgres_password.get_secret_value(),
                dbname=settings.postgres_db,
                autocommit=True,
                row_factory=tuple_row,
                connect_timeout=ceil(timeout),
                options=f"-c statement_timeout={ceil(timeout * 1000)}",
            )
            try:
                cursor = await connection.execute("SELECT 1")
                return await cursor.fetchone() == (1,)
            finally:
                # No transaction to commit or roll back; always close the probe.
                await connection.close()
    except psycopg.Error, OSError, TimeoutError:
        return False


async def check_redis(settings: RedisSettings, *, timeout: float, db: int = 0) -> bool:
    """Ping without updating keys, using a client local to this event loop."""
    try:
        async with asyncio.timeout(timeout):
            async with Redis(
                host=settings.redis_host,
                port=settings.redis_port,
                db=db,
                decode_responses=True,
                socket_connect_timeout=settings.redis_connect_timeout,
                socket_timeout=settings.redis_socket_timeout,
                retry=Retry(NoBackoff(), 0),
            ) as client:
                return await client.ping() is True
    except RedisError, OSError, TimeoutError:
        return False
