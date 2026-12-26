"""
Tile usage tracking service with Redis-based rate limiting.

Tracks OS Maps API tile usage for cost control and protection:
- Global totals (premium + free)
- Per-IP totals (premium + free), with IPv6 clients counted per /64
- Per-IPv6-/48 totals (premium + free), so one customer's many /64s are
  also capped together

Note: All tile requests are anonymous because browser image requests
don't send Authorization headers. User-based tracking is not possible.

All counters are tracked weekly and automatically reset. A tile is counted
before it is served or fetched (see TileUsageTracker.consume), and a failed
upstream fetch stays counted.

When a client goes over its per-IP or /48 limit, OPS_EMAIL is sent an alert:
one per client (IPv6 /64 or /48) a day, and no more than
IP_BREACH_EMAILS_PER_DAY in all.

Redis keys are namespaced by environment to prevent conflicts:
fastapi:{environment}:tiles:usage:weekly:{YYYY-WW}:{metric_type}:{identifier}
"""

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock
from typing import List, Optional, Tuple

import redis
from redis.exceptions import RedisError

from api.core.config import settings
from api.core.logging import get_logger
from api.utils.ip_address import (
    IPV6_RATE_LIMIT_WIDE_PREFIX,
    rate_limit_ip_bucket,
    rate_limit_ip_wide_bucket,
)

logger = get_logger(__name__)

IP_BREACH_EMAILS_PER_DAY = 5
ALERT_WINDOW_SECONDS = 24 * 60 * 60
# Just over a week, so a counter outlives its ISO week and then cleans up
COUNTER_TTL_SECONDS = 8 * 24 * 60 * 60


@dataclass(frozen=True)
class _Limit:
    """One weekly counter a tile is checked against."""

    scope: str  # "global", "ip" or "wide_prefix"
    key: str
    limit: int
    bucket: Optional[str]  # the client bucket, for logs and alerts
    message: str


def is_premium_tile(layer: str, z: int, from_cache: bool) -> bool:
    """
    Determine if a tile counts as premium (costs money from OS API).

    Cached tiles are ALWAYS free (no API call needed).
    Premium tiles are high-zoom tiles that incur OS API costs.

    Premium classification:
    - Outdoor_3857 or Light_3857 at zoom > 16: Premium
    - Leisure_27700 at zoom > 5: Premium
    - All other combinations: Free

    Args:
        layer: Tile layer name (e.g., 'Outdoor_3857')
        z: Zoom level
        from_cache: Whether tile was served from cache

    Returns:
        True if tile is premium, False otherwise
    """
    if from_cache:
        return False  # Cached tiles are always free (no OS API call)

    if layer in ["Outdoor_3857", "Light_3857"] and z > 16:
        return True

    if layer == "Leisure_27700" and z > 5:
        return True

    return False  # Low zoom tiles are free from OS API


def get_week_number() -> str:
    """
    Get current ISO week number as YYYY-WW format.

    Returns:
        Week identifier (e.g., '2025-45')
    """
    now = datetime.now(timezone.utc)
    year, week, _ = now.isocalendar()
    return f"{year}-{week:02d}"


def get_redis_client() -> Optional[redis.Redis]:
    """
    Get Redis client for usage tracking.

    Returns:
        Redis client or None if Redis is not configured
    """
    if not settings.REDIS_URL:
        logger.warning("REDIS_URL not configured, tile usage tracking disabled")
        return None

    try:
        client = redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=5,
        )
        # Verify connection
        client.ping()
        return client
    except RedisError as e:
        logger.error(f"Failed to connect to Redis for tile usage: {e}")
        return None


class TileUsageTracker:
    """
    Track and enforce tile usage limits across multiple dimensions.
    """

    def __init__(self):
        self.redis_client = get_redis_client()
        self.limits = settings.tile_limits

    def _get_key(self, metric_type: str, identifier: Optional[str] = None) -> str:
        """
        Generate Redis key for usage counter.

        Args:
            metric_type: Type of metric (e.g., 'total', 'ip', 'user', 'anon_total')
            identifier: Optional identifier (IP address or user ID)

        Returns:
            Redis key string
        """
        week = get_week_number()
        env = settings.ENVIRONMENT
        if identifier:
            return f"fastapi:{env}:tiles:usage:weekly:{week}:{metric_type}:{identifier}"
        else:
            return f"fastapi:{env}:tiles:usage:weekly:{week}:{metric_type}"

    def _ip_key(self, client_ip: str, tile_type: str) -> str:
        """
        Redis key for one client's counter.

        IPv6 clients are counted per /64 (see rate_limit_ip_bucket), so moving
        to another address in the same prefix does not reset the quota.
        """
        return self._get_key(f"ip:{rate_limit_ip_bucket(client_ip)}:{tile_type}")

    def _get_counter(self, key: str) -> int:
        """
        Get current counter value from Redis.

        Args:
            key: Redis key

        Returns:
            Current counter value (0 if key doesn't exist)
        """
        if not self.redis_client:
            return 0

        try:
            value = self.redis_client.get(key)
            return int(value) if value else 0
        except (RedisError, ValueError) as e:
            logger.error(f"Failed to get counter {key}: {e}")
            return 0

    def _limits_for(self, client_ip: str, tile_type: str) -> List[_Limit]:
        """Every limit one tile of tile_type counts against, in reporting order."""
        limits = [
            _Limit(
                scope="global",
                key=self._get_key(f"total:{tile_type}"),
                limit=self.limits[f"global_{tile_type}"],
                bucket=None,
                message=f"Global {tile_type} tile limit exceeded for this week",
            ),
            _Limit(
                scope="ip",
                key=self._ip_key(client_ip, tile_type),
                limit=self.limits[f"per_ip_{tile_type}"],
                bucket=rate_limit_ip_bucket(client_ip),
                message=f"IP address {tile_type} tile limit exceeded for this week",
            ),
        ]
        wide = rate_limit_ip_wide_bucket(client_ip)
        if wide:
            limits.append(
                _Limit(
                    scope="wide_prefix",
                    key=self._get_key(f"prefix:{wide}:{tile_type}"),
                    limit=self.limits[f"per_wide_prefix_{tile_type}"],
                    bucket=wide,
                    message=f"IPv6 network {tile_type} tile limit exceeded for this week",
                )
            )
        return limits

    def consume(
        self,
        layer: str,
        z: int,
        from_cache: bool,
        client_ip: str,
        source: str = "map tile proxy",
    ) -> Tuple[bool, Optional[str]]:
        """
        Count one tile against every limit that applies, or refuse it.

        Call this before serving a cached tile or fetching one from OS. An
        allowed upstream fetch stays counted even if it then fails, so failures
        cannot be retried without limit.

        Each counter is raised with INCR in a single transaction, and the value
        INCR returns is compared with the limit. Requests in flight at the same
        time therefore see different values and cannot all pass. A refused
        request takes its increments back, so a client that keeps asking after
        its own limit does not use up the global quota.

        Args:
            layer: Tile layer name
            z: Zoom level
            from_cache: Whether tile is from cache
            client_ip: Client IP address
            source: What wants the tile, for the breach alert email

        Returns:
            Tuple of (allowed, error_message)
        """
        if not self.redis_client:
            # If Redis is down, allow requests (fail open for availability)
            logger.warning(
                "Redis unavailable, allowing tile request without limit check"
            )
            return True, None

        premium = is_premium_tile(layer, z, from_cache)
        tile_type = "premium" if premium else "free"
        limits = self._limits_for(client_ip, tile_type)

        try:
            pipe = self.redis_client.pipeline()
            for item in limits:
                pipe.incr(item.key)
                pipe.expire(item.key, COUNTER_TTL_SECONDS)
            results = pipe.execute()
            counts = [int(value) for value in results[0::2]]
        except (RedisError, ValueError, TypeError) as e:
            logger.error(f"Tile usage counters unavailable, allowing request: {e}")
            return True, None

        for item, count in zip(limits, counts):
            if count <= item.limit:
                continue
            self._give_back(limits)
            used = count - 1  # this request's own increment was given back
            self._log_limit_breach(item.scope, tile_type, used, item.limit, item.bucket)
            if item.bucket:
                self._alert_ip_limit_breach(
                    bucket=item.bucket,
                    tile_type=tile_type,
                    count=used,
                    limit=item.limit,
                    source=source,
                )
            return False, item.message

        return True, None

    def _give_back(self, limits: List[_Limit]) -> None:
        """Undo the increments of a refused request."""
        try:
            pipe = self.redis_client.pipeline()  # type: ignore[union-attr]
            for item in limits:
                pipe.decr(item.key)
            pipe.execute()
        except RedisError as e:
            logger.error(f"Failed to give back refused tile counts: {e}")

    def get_usage_stats(self, client_ip: Optional[str] = None) -> dict:
        """
        Get current usage statistics.

        Args:
            client_ip: Optional IP to get IP-specific stats

        Returns:
            Dictionary with usage stats and limits
        """
        if not self.redis_client:
            return {"error": "Redis not available"}

        week = get_week_number()
        stats = {
            "week": week,
            "global": {
                "premium": {
                    "used": self._get_counter(self._get_key("total:premium")),
                    "limit": self.limits["global_premium"],
                },
                "free": {
                    "used": self._get_counter(self._get_key("total:free")),
                    "limit": self.limits["global_free"],
                },
            },
        }

        if client_ip:
            stats["ip"] = {
                "premium": {
                    "used": self._get_counter(self._ip_key(client_ip, "premium")),
                    "limit": self.limits["per_ip_premium"],
                },
                "free": {
                    "used": self._get_counter(self._ip_key(client_ip, "free")),
                    "limit": self.limits["per_ip_free"],
                },
            }
            wide = rate_limit_ip_wide_bucket(client_ip)
            if wide:
                stats["wide_prefix"] = {
                    "network": wide,
                    **{
                        tile_type: {
                            "used": self._get_counter(
                                self._get_key(f"prefix:{wide}:{tile_type}")
                            ),
                            "limit": self.limits[f"per_wide_prefix_{tile_type}"],
                        }
                        for tile_type in ("premium", "free")
                    },
                }

        return stats

    def _log_limit_breach(
        self,
        limit_type: str,
        tile_type: str,
        current_value: int,
        limit_value: int,
        identifier: Optional[str] = None,
    ) -> None:
        """
        Log a structured JSON message when a limit is breached.

        Args:
            limit_type: Type of limit (global, ip, wide_prefix)
            tile_type: Tile type (premium or free)
            current_value: Current counter value
            limit_value: Limit that was exceeded
            identifier: Optional identifier (user ID or IP)
        """
        log_data = {
            "event": "tile_limit_exceeded",
            "limit_type": limit_type,
            "tile_type": tile_type,
            "current_value": current_value,
            "limit_value": limit_value,
            "week": get_week_number(),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        if identifier:
            log_data["identifier"] = identifier

        logger.warning(json.dumps(log_data))

    def _alert_ip_limit_breach(
        self, *, bucket: str, tile_type: str, count: int, limit: int, source: str
    ) -> None:
        """
        Email OPS_EMAIL that a client has gone over its per-IP or /48 tile limit.

        A client that is over its limit is refused on every request, so this
        sends one email per client (bucket) in ALERT_WINDOW_SECONDS, and at most
        IP_BREACH_EMAILS_PER_DAY in that window across all clients. Both are
        counted in Redis so the caps hold across tasks. Errors are logged, never
        raised: an alert must not change the tile response.
        """
        if not self.redis_client:
            return
        env = settings.ENVIRONMENT
        prefix = f"fastapi:{env}:tiles:alerts"
        try:
            if not self.redis_client.set(
                f"{prefix}:ip:{bucket}", 1, nx=True, ex=ALERT_WINDOW_SECONDS
            ):
                return  # this client was already reported in the window
            # Create the counter with its expiry first; INCR keeps the TTL, so the
            # window cannot be left without one.
            self.redis_client.set(f"{prefix}:sent", 0, nx=True, ex=ALERT_WINDOW_SECONDS)
            sent = int(self.redis_client.incr(f"{prefix}:sent"))
        except (RedisError, ValueError, TypeError) as e:
            logger.error(f"Tile limit alert bookkeeping failed: {e}")
            return

        if sent > IP_BREACH_EMAILS_PER_DAY:
            logger.warning(
                json.dumps(
                    {
                        "event": "tile_limit_alert_suppressed",
                        "identifier": bucket,
                        "tile_type": tile_type,
                        "emails_in_window": sent - 1,
                    }
                )
            )
            return

        try:
            _send_ip_breach_email(
                bucket=bucket,
                tile_type=tile_type,
                count=count,
                limit=limit,
                source=source,
                sent=sent,
            )
        except Exception as e:  # pragma: no cover - defensive
            logger.error(f"Tile limit alert email failed: {e}")


def _send_ip_breach_email(
    *, bucket: str, tile_type: str, count: int, limit: int, source: str, sent: int
) -> None:
    from api.services.email_service import email_service

    env = settings.ENVIRONMENT
    env_prefix = "" if env == "production" else f"[{env}] "
    if bucket.endswith(f"/{IPV6_RATE_LIMIT_WIDE_PREFIX}"):
        scope = f"per-/{IPV6_RATE_LIMIT_WIDE_PREFIX}"
        client = f"{bucket} (every /64 in this network counted together)"
    elif "/" in bucket:
        scope = "per-IP"
        client = f"{bucket} (IPv6 clients are counted per /64)"
    else:
        scope = "per-IP"
        client = bucket
    lines = [
        f"A client has gone over its weekly {scope} {tile_type} OS tile limit.",
        "",
        f"Environment: {env}",
        f"Client: {client}",
        f"Tiles used this week: {count} (limit {limit})",
        f"Week: {get_week_number()}",
        f"Refused while serving: {source}",
        f"Time (UTC): {datetime.now(timezone.utc).isoformat()}",
        "",
        "Its further requests for these tiles are refused until the weekly",
        "counters reset. You are told about each client once a day.",
        "",
        f"This is alert {sent} of at most {IP_BREACH_EMAILS_PER_DAY} in 24 hours.",
    ]
    if sent == IP_BREACH_EMAILS_PER_DAY:
        lines.append(
            "Further breaches in this window are only logged "
            "(event tile_limit_alert_suppressed)."
        )
    ok = email_service.send_contact_email(
        to_email=settings.OPS_EMAIL,
        reply_to="contact@trigpointing.uk",
        subject=f"{env_prefix}Tile limit breached by {bucket}",
        message="\n".join(lines),
        name="TrigpointingUK tile limits",
    )
    if not ok:
        logger.error("Failed to send tile limit alert email")


# Global instance
_tracker = None
_tracker_lock = Lock()


def get_tile_usage_tracker() -> TileUsageTracker:
    """
    Get global tile usage tracker instance.

    Returns:
        TileUsageTracker instance
    """
    global _tracker
    # Multiple tile workers can reach the initial Redis connection together.
    with _tracker_lock:
        if _tracker is None:
            _tracker = TileUsageTracker()
        return _tracker
