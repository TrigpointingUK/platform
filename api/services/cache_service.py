"""
Redis cache service for API response caching.

Provides Redis client singleton, cache key generation, and pattern-based invalidation.
Gracefully degrades when Redis is unavailable.
"""

import fnmatch
import hashlib
import json
import re
import ssl
import time
import uuid
from datetime import date, datetime
from typing import Any, Optional
from urllib.parse import urlparse

import redis
from redis.exceptions import RedisError

from api.core.config import settings
from api.core.logging import get_logger
from api.core.sentry import record_cache_operation

logger = get_logger(__name__)


class CacheKeyEncoder(json.JSONEncoder):
    """Custom JSON encoder for cache key generation that handles date/datetime objects."""

    def default(self, obj: Any) -> Any:
        if isinstance(obj, datetime):
            return obj.isoformat()
        if isinstance(obj, date):
            return obj.isoformat()
        # Dependency objects (e.g. TrigFilters) describe their own key params
        if hasattr(obj, "cache_key_params"):
            return obj.cache_key_params()
        return super().default(obj)


# Global Redis client singleton
_redis_client: Optional[redis.Redis] = None
_redis_available: bool = True


def get_redis_client() -> Optional[redis.Redis]:
    """
    Get or create Redis client singleton.

    Returns:
        Redis client or None if unavailable/disabled
    """
    global _redis_client, _redis_available

    # Check if caching is disabled via environment variable
    cache_enabled = getattr(settings, "CACHE_ENABLED", True)
    if not cache_enabled:
        logger.debug("Caching disabled via CACHE_ENABLED=false")
        return None

    # Return existing client if available
    if _redis_client is not None:
        return _redis_client

    # Check if we previously determined Redis is unavailable
    if not _redis_available:
        return None

    # Check if Redis URL is configured
    if not settings.REDIS_URL:
        logger.debug("Redis not configured (REDIS_URL not set), caching disabled")
        _redis_available = False
        return None

    try:
        redis_url = settings.REDIS_URL

        # Convert redis:// to rediss:// for serverless endpoints (ElastiCache Serverless)
        if "serverless" in redis_url and redis_url.startswith("redis://"):
            redis_url = redis_url.replace("redis://", "rediss://", 1)

        parsed = urlparse(redis_url)

        # Build connection with or without TLS
        if parsed.scheme == "rediss":
            ssl_context = ssl.create_default_context()
            ssl_context.check_hostname = False
            ssl_context.verify_mode = ssl.CERT_NONE

            _redis_client = redis.from_url(
                redis_url,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
                retry_on_timeout=True,
                ssl=True,
                ssl_context=ssl_context,
            )
        else:
            _redis_client = redis.from_url(
                redis_url,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
                retry_on_timeout=True,
            )

        # Verify connection
        _redis_client.ping()
        logger.info(
            json.dumps(
                {
                    "event": "cache_redis_connected",
                    "host": parsed.hostname,
                    "port": parsed.port,
                }
            )
        )
        return _redis_client

    except Exception as e:
        logger.warning(
            json.dumps(
                {
                    "event": "cache_redis_connection_failed",
                    "error": str(e),
                    "message": "Caching disabled - API will continue without cache",
                }
            )
        )
        _redis_available = False
        return None


def generate_cache_key(
    resource_type: str,
    resource_id: Optional[str] = None,
    subresource: Optional[str] = None,
    params: Optional[dict] = None,
    version: str = "v1",
) -> str:
    """
    Generate a cache key following the pattern:
    fastapi:{environment}:{resource_type}:{resource_id}:{subresource}:params_{hash}:{version}

    Args:
        resource_type: Type of resource (e.g., 'trig', 'user', 'log')
        resource_id: Optional ID of the resource
        subresource: Optional subresource (e.g., 'logs', 'photos')
        params: Optional dict of query parameters to hash
        version: Cache version for invalidation

    Returns:
        Cache key string

    Example:
        generate_cache_key('trig', '123', 'logs', {'skip': 0, 'limit': 10})
        # Returns: 'fastapi:development:trig:123:logs:params_abc123:v1'
    """
    # Get environment from settings (development, staging, production)
    environment = settings.ENVIRONMENT.lower()

    # Start with app name and environment namespace
    parts = ["fastapi", environment, resource_type]

    if resource_id:
        parts.append(str(resource_id))

    if subresource:
        parts.append(subresource)

    # Hash parameters for consistent key generation
    if params:
        # Sort keys for consistent hashing, use custom encoder for date objects
        params_str = json.dumps(params, sort_keys=True, cls=CacheKeyEncoder)
        # Keep the full digest: params are attacker-chosen (e.g. free-text name
        # filters) and a hit returns the stored value without re-checking them,
        # so a short hash would let one request's result be served for another.
        params_hash = hashlib.sha256(params_str.encode()).hexdigest()
        parts.append(f"params_{params_hash}")

    parts.append(version)

    return ":".join(parts)


# Only allow known resource and subresource names into metrics. Redis keys also
# contain member IDs, query hashes and versions, none of which belong in labels.
_CACHE_RESOURCES = frozenset("""
    area area_boundary area_types areas_by_type areas_containing condition conditions
    location_search log logs news photo photos reference_current_use
    reference_historic_use reference_variant_groups search_logs_regex
    search_logs_substring search_places search_postcodes search_station_numbers
    search_trigpoints search_users sitemap stats trig trig_type trig_type_categories
    trig_type_category trig_types trigs unified_search user users
    """.split())
_CACHE_SUBRESOURCES = frozenset("""
    area-breakdown badge export geojson index list log-timeline logged-trigs logs
    map photos points site static total trigs-{page}
    """.split())


def _cache_family(key: str) -> str:
    if key.startswith("triglist:default_trig_ids:"):
        return "triglist.default_trig_ids"
    parts = key.split(":")
    if len(parts) < 4 or parts[0] != "fastapi" or parts[2] not in _CACHE_RESOURCES:
        return "other"
    family = parts[2]
    for part in parts[3:5]:
        if part in _CACHE_SUBRESOURCES:
            family += "." + part
            break
    if parts[-1] == "meta":
        family += ".meta"
    return family


# Writes clear whole groups of entries, such as every list cached for one trig.
# Searching Redis for them means walking every key, so each entry in a group
# stores the group's token instead, and is only valid while that token is still
# the current one. Deleting the token drops the whole group in one operation.
# A token that expires or is evicted is replaced by a new random one, so losing
# it can only cause a miss, never a stale hit.
_PLAIN_SEGMENT = re.compile(r"[^*?\[\]]+")


def _cache_group(key: str) -> Optional[str]:
    """
    The group a key belongs to: its first four segments, if it has more.

    ``fastapi:production:trig:123:logs:v1`` is in ``fastapi:production:trig:123``.
    Keys with nothing but parameters after the resource aren't in a group,
    because nothing clears them separately.
    """
    parts = key.split(":")
    if len(parts) < 5 or parts[0] != "fastapi" or parts[3].startswith("params_"):
        return None
    return ":".join(parts[:4])


def _pattern_group(pattern: str) -> Optional[str]:
    """The group a pattern covers exactly (``...:trig:123:*``), or None."""
    if not pattern.endswith(":*") or not _PLAIN_SEGMENT.fullmatch(pattern[:-2]):
        return None
    group = pattern[:-2]
    return group if _cache_group(f"{group}:x") == group else None


def _token_key(group: str) -> str:
    _, environment, resource, name = group.split(":")
    return f"fastapi:{environment}:cachegroup:{resource}:{name}"


def _token_for_write(client: redis.Redis, group: str, ttl: Optional[int]) -> str:
    """Get or create a group's token, keeping it at least as long as the entry."""
    token_key = _token_key(group)
    pipe = client.pipeline()
    pipe.set(token_key, uuid.uuid4().hex, nx=True, ex=ttl)
    if ttl is None:
        pipe.persist(token_key)
    else:
        pipe.expire(token_key, ttl, gt=True)
    pipe.get(token_key)
    return str(pipe.execute()[-1])


def cache_get(key: str) -> tuple[Optional[Any], Optional[int]]:
    """
    Get value from cache.

    Args:
        key: Cache key

    Returns:
        Tuple of (value, age_seconds) or (None, None) if not found or error
    """
    client = get_redis_client()
    if not client:
        return None, None

    start = time.perf_counter()
    outcome = "error"
    size = None
    try:
        # Use pipeline to get value, TTL and group token atomically
        group = _cache_group(key)
        pipe = client.pipeline()
        pipe.get(key)
        pipe.ttl(key)
        if group:
            pipe.get(_token_key(group))
        results = pipe.execute()

        value = results[0]
        ttl = results[1]

        if value is None:
            outcome = "miss"
            return None, None

        # Deserialize JSON
        try:
            data = json.loads(value)

            if group and (results[2] is None or data.get("token") != results[2]):
                outcome = "miss"  # cleared since it was stored
                return None, None

            # Calculate age from TTL if available
            age = None
            if ttl > 0 and "ttl" in data:
                original_ttl = data.get("ttl", ttl)
                age = original_ttl - ttl

            cached = data.get("value")
            if cached is not None:
                outcome = "hit"
                # cache_set writes ASCII-escaped JSON, so length is the wire size.
                size = len(value)
            else:
                outcome = "miss"
            return cached, age
        except json.JSONDecodeError:
            logger.warning(f"Failed to decode cached value for key: {key}")
            return None, None

    except RedisError as e:
        logger.warning(
            json.dumps(
                {
                    "event": "cache_get_error",
                    "key": key,
                    "error": str(e),
                }
            )
        )
        return None, None
    finally:
        if settings.SENTRY_DSN:
            record_cache_operation(
                _cache_family(key),
                "get",
                outcome,
                (time.perf_counter() - start) * 1000,
                size,
            )


def cache_set(key: str, value: Any, ttl: Optional[int] = None) -> bool:
    """
    Set value in cache with TTL.

    Args:
        key: Cache key
        value: Value to cache (must be JSON serializable)
        ttl: Time to live in seconds. When None, the key does not expire.

    Returns:
        True if successful, False otherwise
    """
    client = get_redis_client()
    if not client:
        return False

    start = time.perf_counter()
    size = None
    try:
        # Wrap value with metadata
        cache_data = {
            "value": value,
            "ttl": ttl,
            "cached_at": int(time.time()),
        }
        group = _cache_group(key)
        if group:
            cache_data["token"] = _token_for_write(client, group, ttl)

        serialized = json.dumps(cache_data)

        if ttl is None:
            client.set(key, serialized)
        else:
            client.setex(key, ttl, serialized)

        size = len(serialized)
        logger.debug(
            json.dumps(
                {
                    "event": "cache_set",
                    "key": key,
                    "ttl": ttl,
                }
            )
        )
        return True

    except (RedisError, TypeError, ValueError) as e:
        logger.warning(
            json.dumps(
                {
                    "event": "cache_set_error",
                    "key": key,
                    "error": str(e),
                }
            )
        )
        return False
    finally:
        if settings.SENTRY_DSN:
            record_cache_operation(
                _cache_family(key),
                "set",
                "stored" if size is not None else "error",
                (time.perf_counter() - start) * 1000,
                size,
            )


def cache_delete(key: str) -> bool:
    """
    Delete a single cache key.

    Args:
        key: Cache key to delete

    Returns:
        True if successful, False otherwise
    """
    client = get_redis_client()
    if not client:
        return False

    try:
        deleted = client.delete(key)  # type: ignore[misc]
        logger.debug(
            json.dumps(
                {
                    "event": "cache_delete",
                    "key": key,
                    "deleted": deleted > 0,  # type: ignore[operator]
                }
            )
        )
        return deleted > 0  # type: ignore[operator]

    except RedisError as e:
        logger.warning(
            json.dumps(
                {
                    "event": "cache_delete_error",
                    "key": key,
                    "error": str(e),
                }
            )
        )
        return False


def cache_delete_pattern(pattern: str) -> int:
    """
    Delete all cache keys matching a pattern.

    Args:
        pattern: Redis key pattern (e.g., 'trig:123:*')

    Returns:
        Number of keys deleted, or -1 on error
    """
    client = get_redis_client()
    if not client:
        return -1

    try:
        # Use SCAN to avoid blocking on large keysets
        deleted_count = 0
        cursor = 0

        while True:
            cursor, keys = client.scan(cursor, match=pattern, count=100)  # type: ignore[misc]
            if keys:
                deleted_count += client.delete(*keys)  # type: ignore[operator]

            if cursor == 0:  # type: ignore[comparison-overlap]
                break

        logger.info(
            json.dumps(
                {
                    "event": "cache_delete_pattern",
                    "pattern": pattern,
                    "deleted_count": deleted_count,
                }
            )
        )
        return deleted_count

    except RedisError as e:
        logger.warning(
            json.dumps(
                {
                    "event": "cache_delete_pattern_error",
                    "pattern": pattern,
                    "error": str(e),
                }
            )
        )
        return -1


def cache_delete_patterns_batched(patterns: list[str]) -> int:
    """
    Clear cache entries matching any of the patterns.

    A pattern covering one group (``...:trig:123:*``) only needs the group's
    token deleting. Anything else (``...:trigs:*``) needs every key scanned, so
    keep those to rare admin changes.

    Args:
        patterns: List of Redis key patterns (e.g., ['trig:123:*', 'user:1:*'])

    Returns:
        Number of groups and single keys cleared, or -1 on error
    """
    client = get_redis_client()
    if not client:
        return -1

    if not patterns:
        return 0

    try:
        groups = {p: _pattern_group(p) for p in patterns}
        token_keys = sorted({_token_key(g) for g in groups.values() if g})
        to_scan = [p for p, group in groups.items() if not group]

        deleted_count = 0
        if token_keys:
            deleted_count += client.delete(*token_keys)  # type: ignore[operator]
        if to_scan:
            deleted_count += _scan_and_delete(client, to_scan)

        logger.info(
            json.dumps(
                {
                    "event": "cache_delete_patterns_batched",
                    "patterns_count": len(patterns),
                    "scanned_patterns": len(to_scan),
                    "deleted_count": deleted_count,
                }
            )
        )
        return deleted_count

    except RedisError as e:
        logger.warning(
            json.dumps(
                {
                    "event": "cache_delete_patterns_batched_error",
                    "patterns_count": len(patterns),
                    "error": str(e),
                }
            )
        )
        return -1


def _scan_and_delete(client: redis.Redis, patterns: list[str]) -> int:
    """Delete keys matching any pattern, in one pass over the whole keyspace."""
    matches = re.compile("|".join(fnmatch.translate(p) for p in patterns)).match
    deleted_count = 0
    cursor = 0
    keys_to_delete: list[str] = []

    while True:
        cursor, keys = client.scan(cursor, match="fastapi:*", count=500)  # type: ignore[misc]
        for key in keys:
            # decode_responses=True yields str, but the client stubs type
            # scan() keys as bytes | str, so normalise defensively
            key_str = key.decode() if isinstance(key, bytes) else key
            if matches(key_str):
                keys_to_delete.append(key_str)

        # Delete in batches to avoid huge commands
        if keys_to_delete and (len(keys_to_delete) >= 100 or cursor == 0):
            deleted_count += client.delete(*keys_to_delete)  # type: ignore[operator]
            keys_to_delete = []

        if cursor == 0:  # type: ignore[comparison-overlap]
            return deleted_count


def cache_flush_all() -> bool:
    """
    Flush all cache keys from the current database.

    WARNING: This deletes ALL keys in the Redis database!

    Returns:
        True if successful, False otherwise
    """
    client = get_redis_client()
    if not client:
        return False

    try:
        client.flushdb()
        logger.info(
            json.dumps(
                {
                    "event": "cache_flush_all",
                    "message": "All cache keys flushed",
                }
            )
        )
        return True

    except RedisError as e:
        logger.warning(
            json.dumps(
                {
                    "event": "cache_flush_all_error",
                    "error": str(e),
                }
            )
        )
        return False


def cache_get_stats() -> Optional[dict]:
    """
    Get cache statistics.

    Returns:
        Dict with cache statistics or None on error
    """
    client = get_redis_client()
    if not client:
        return None

    try:
        info = client.info("stats")  # type: ignore[misc]
        memory = client.info("memory")  # type: ignore[misc]
        keyspace = client.info("keyspace")  # type: ignore[misc]

        # Count total keys
        total_keys = 0
        if "db0" in keyspace:  # type: ignore[operator]
            total_keys = keyspace["db0"].get("keys", 0)  # type: ignore[index,union-attr]

        # Calculate hit rate
        hits = info.get("keyspace_hits", 0)  # type: ignore[union-attr]
        misses = info.get("keyspace_misses", 0)  # type: ignore[union-attr]
        total_requests = hits + misses
        hit_rate = (hits / total_requests * 100) if total_requests > 0 else 0

        return {
            "total_keys": total_keys,
            "memory_used_bytes": memory.get("used_memory", 0),  # type: ignore[union-attr]
            "memory_used_human": memory.get("used_memory_human", "0B"),  # type: ignore[union-attr]
            "keyspace_hits": hits,
            "keyspace_misses": misses,
            "hit_rate_percent": round(hit_rate, 2),
            "connected_clients": info.get("connected_clients", 0),  # type: ignore[union-attr]
        }

    except RedisError as e:
        logger.warning(
            json.dumps(
                {
                    "event": "cache_stats_error",
                    "error": str(e),
                }
            )
        )
        return None
