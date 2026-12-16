from macrotrack.config import MAX_INT32
from macrotrack.redis_client import redis_client

INCREMENT_COUNTER_SCRIPT = """
local attempts = redis.call("INCR", KEYS[1])

if attempts == 1 then
    redis.call("EXPIRE", KEYS[1], ARGV[1])
end

return attempts
"""


def increment_counter(key: str, window_seconds: int) -> int:
    """Increment a fixed-window counter without extending its lifetime."""
    if not 1 <= window_seconds <= MAX_INT32:
        raise ValueError("window_seconds must be a positive 32-bit integer")

    attempts = redis_client.eval(
        INCREMENT_COUNTER_SCRIPT,
        1,
        key,
        window_seconds,
    )

    if not isinstance(attempts, int):
        raise TypeError("Redis counter must return an integer")

    return attempts
