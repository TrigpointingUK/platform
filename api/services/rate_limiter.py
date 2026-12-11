"""
Fixed-window rate limiter for per-user action limits.

Counts live in Redis so a limit holds across every API task behind the load
balancer. If Redis is unavailable, an in-process counter is used instead, so
the limit is still enforced per task rather than not at all.

Redis keys are namespaced by environment:
fastapi:{environment}:ratelimit:{scope}:{identifier}:{window_start}
"""

import math
import threading
import time
from dataclasses import dataclass
from typing import Optional

from redis.exceptions import RedisError

from api.core.config import settings
from api.core.logging import get_logger
from api.services.cache_service import get_redis_client

logger = get_logger(__name__)

# In-process fallback: key -> (window_start, count)
_local_counts: dict[str, tuple[int, int]] = {}
_local_lock = threading.Lock()


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    count: int
    limit: int
    retry_after: int  # whole seconds until the current window ends


def _redis_increment(key: str, ttl_seconds: int) -> Optional[int]:
    """Increment a Redis counter, returning None if Redis can't be used."""
    client = get_redis_client()
    if client is None:
        return None
    try:
        pipe = client.pipeline()
        pipe.incr(key)
        pipe.expire(key, ttl_seconds)
        count, _ = pipe.execute()
        return int(count)
    except (RedisError, ValueError, TypeError) as e:
        logger.warning(f"Rate limiter falling back to in-process count for {key}: {e}")
        return None


def _local_increment(key: str, window_start: int) -> int:
    """Increment the in-process counter, dropping entries from past windows."""
    with _local_lock:
        stale = [k for k, (start, _) in _local_counts.items() if start < window_start]
        for k in stale:
            del _local_counts[k]
        _, count = _local_counts.get(key, (window_start, 0))
        count += 1
        _local_counts[key] = (window_start, count)
        return count


def hit(
    scope: str, identifier: str, limit: int, window_seconds: int
) -> RateLimitResult:
    """
    Record one action and report whether it is within the limit.

    Every call counts, including ones that are refused, so a client that
    keeps retrying stays blocked until the window ends.

    Args:
        scope: Name of the limited action (e.g. "photo_rotate")
        identifier: Who is acting, normally the user ID
        limit: Maximum actions allowed per window
        window_seconds: Window length in seconds
    """
    now = time.time()
    window_start = int(now // window_seconds) * window_seconds
    retry_after = max(1, math.ceil(window_start + window_seconds - now))
    key = (
        f"fastapi:{settings.ENVIRONMENT}:ratelimit:"
        f"{scope}:{identifier}:{window_start}"
    )

    count = _redis_increment(key, window_seconds * 2)
    if count is None:
        count = _local_increment(key, window_start)

    return RateLimitResult(
        allowed=count <= limit, count=count, limit=limit, retry_after=retry_after
    )
