from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

redis_client = Redis(
    host="127.0.0.1",
    port=6379,
    decode_responses=True,
    socket_connect_timeout=1.0,
    socket_timeout=1.0,
    retry=Retry(NoBackoff(), 0),
)
