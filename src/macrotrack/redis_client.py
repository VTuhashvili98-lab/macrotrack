from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from macrotrack.config import get_redis_settings


def create_redis_client(*, db: int = 0) -> Redis:
    settings = get_redis_settings()
    return Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=db,
        decode_responses=True,
        socket_connect_timeout=settings.redis_connect_timeout,
        socket_timeout=settings.redis_socket_timeout,
        retry=Retry(NoBackoff(), 0),
    )


redis_client = create_redis_client()
