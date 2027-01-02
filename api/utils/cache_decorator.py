"""
Cache decorator for FastAPI endpoints.

Provides @cached() decorator that wraps endpoint functions with Redis caching,
including support for cache headers, bypass, and automatic serialization.
"""

import base64
import functools
import inspect
import json
import zlib
from typing import Any, Callable, Optional

from fastapi import Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from api.core.logging import get_logger
from api.services.cache_service import cache_get, cache_set, generate_cache_key

logger = get_logger(__name__)

# Marks a cached value as a packed Response rather than an endpoint's own JSON
_PACKED_RESPONSE = "__response__"

# Largest packed body worth storing. The cache is small and shared, and callers
# choose the size of some images, so big ones are rebuilt each time instead.
MAX_PACKED_BODY_CHARS = 1024 * 1024


def _pack_response(response: Response) -> Optional[dict[str, Any]]:
    """
    Turn a Response into a JSON-serialisable dict, or None if it shouldn't be cached.

    Streams have no body to store, and only plain successes are safe to replay
    to other callers.
    """
    body = getattr(response, "body", None)
    if not isinstance(body, bytes) or response.status_code != 200:
        return None
    if "set-cookie" in response.headers:
        return None

    packed = base64.b64encode(zlib.compress(body)).decode("ascii")
    if len(packed) > MAX_PACKED_BODY_CHARS:
        return None

    headers = {k: v for k, v in response.headers.items() if k != "content-length"}
    return {_PACKED_RESPONSE: {"headers": headers, "body": packed}}


def _unpack_response(value: Any) -> Optional[Response]:
    """Rebuild a Response stored by _pack_response; None for any other value."""
    if not isinstance(value, dict) or _PACKED_RESPONSE not in value:
        return None
    packed = value[_PACKED_RESPONSE]
    return Response(
        content=zlib.decompress(base64.b64decode(packed["body"])),
        headers=packed["headers"],
    )


def cached(
    resource_type: str,
    ttl: int,
    resource_id_param: Optional[str] = None,
    subresource: Optional[str] = None,
    include_query_params: bool = True,
    version: str = "v1",
    cache_control: Optional[str] = None,
    vary_on_user: bool = False,
):
    """
    Decorator to cache endpoint responses in Redis.

    Args:
        resource_type: Type of resource (e.g., 'trig', 'user', 'log')
        ttl: Time to live in seconds
        resource_id_param: Name of path parameter containing resource ID
        subresource: Optional subresource name (e.g., 'logs', 'photos')
        include_query_params: Whether to include query params in cache key
        version: Cache version for invalidation. Endpoints returning a Response
            use "v2", so that API versions which can't unpack one never read it
        cache_control: Optional Cache-Control header value for Cloudflare caching
        vary_on_user: Include the authenticated user's ID in the cache key. Use
            this whenever the response can depend on `current_user` - otherwise
            one user's personalised result is served to everyone else.

    Usage:
        @router.get("/trigs/{trig_id}")
        @cached(resource_type="trig", ttl=86400, resource_id_param="trig_id")
        def get_trig(trig_id: int, db: Session = Depends(get_db)):
            ...

    The decorator:
    - Generates cache keys based on endpoint and parameters
    - Checks cache before calling endpoint function
    - Stores result in cache on cache miss
    - Adds X-Cache-* headers to response (in middleware)
    - Respects Cache-Control: no-cache header for cache bypass
    - Caches Response objects (images, XML) with their headers, but not streams:
      return Response(content=...) rather than StreamingResponse to be cached

    Note: The Request object is automatically injected by FastAPI's dependency system
    if not already present in the function signature.
    """

    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            # Try to get request from kwargs (may not exist in all endpoints)
            request: Optional[Request] = kwargs.get("request")

            # Check for cache bypass header
            bypass_cache = False
            if request:
                cache_control_header = request.headers.get("cache-control", "").lower()
                if "no-cache" in cache_control_header:
                    bypass_cache = True
                    logger.debug(
                        json.dumps(
                            {
                                "event": "cache_bypass",
                                "reason": "Cache-Control: no-cache header present",
                            }
                        )
                    )

            # Dependency objects (e.g. TrigFilters) can opt a request out of
            # caching when its result depends on data that isn't invalidated
            if any(getattr(v, "cacheable", True) is False for v in kwargs.values()):
                bypass_cache = True

            # Generate cache key
            resource_id = None
            if resource_id_param and resource_id_param in kwargs:
                resource_id = str(kwargs[resource_id_param])

            params = None
            if include_query_params:
                # Build params dict from function kwargs
                # Exclude special parameters like 'db', 'request', 'current_user', etc.
                excluded_params = {
                    "db",
                    "request",
                    "current_user",
                    "_lc",
                    "token_payload",
                }
                params = {
                    k: v
                    for k, v in kwargs.items()
                    if k not in excluded_params
                    and v is not None
                    and k != resource_id_param
                }

            if vary_on_user:
                user = kwargs.get("current_user")
                params = params or {}
                params["_user_id"] = int(user.id) if user is not None else None

            cache_key = generate_cache_key(
                resource_type=resource_type,
                resource_id=resource_id,
                subresource=subresource,
                params=params,
                version=version,
            )

            # Try to get from cache (unless bypassed)
            cached_value = None
            cache_age = None
            cache_status = "MISS"

            if not bypass_cache:
                cached_value, cache_age = cache_get(cache_key)
                if cached_value is not None:
                    cache_status = "HIT"
                    logger.debug(
                        json.dumps(
                            {
                                "event": "cache_hit",
                                "key": cache_key,
                                "age": cache_age,
                            }
                        )
                    )
            else:
                cache_status = "BYPASS"

            # Call endpoint function if cache miss or bypass
            if cached_value is None:
                result = await func(*args, **kwargs)

                if not isinstance(result, Response):
                    result = jsonable_encoder(result)

                # Cache the result (unless bypassed)
                if not bypass_cache:
                    # Serialize result for caching
                    try:
                        # Handle different response types
                        if isinstance(result, Response):
                            packed = _pack_response(result)
                            if packed is not None:
                                cache_set(cache_key, packed, ttl)
                            else:
                                logger.debug(
                                    json.dumps(
                                        {
                                            "event": "cache_skip",
                                            "reason": "Response not cacheable",
                                        }
                                    )
                                )
                        else:
                            cache_set(cache_key, result, ttl)
                            logger.debug(
                                json.dumps(
                                    {
                                        "event": "cache_miss_stored",
                                        "key": cache_key,
                                        "ttl": ttl,
                                    }
                                )
                            )
                    except Exception as e:
                        logger.warning(
                            json.dumps(
                                {
                                    "event": "cache_store_error",
                                    "key": cache_key,
                                    "error": str(e),
                                }
                            )
                        )

                # Add cache headers - wrap in JSONResponse if needed
                if isinstance(result, Response):
                    result.headers["X-Cache-Status"] = cache_status
                    result.headers["X-Cache-Key"] = cache_key
                    result.headers["X-Cache-TTL"] = str(ttl)
                    return result
                else:
                    # Return JSONResponse with cache headers for dict/list results
                    headers = {
                        "X-Cache-Status": cache_status,
                        "X-Cache-Key": cache_key,
                        "X-Cache-TTL": str(ttl),
                    }
                    if cache_control:
                        headers["Cache-Control"] = cache_control
                    return JSONResponse(
                        content=result,
                        headers=headers,
                    )
            else:
                # Return cached result with cache headers
                headers = {
                    "X-Cache-Status": "HIT",
                    "X-Cache-Key": cache_key,
                    "X-Cache-Age": str(cache_age) if cache_age else "0",
                    "X-Cache-TTL": str(ttl),
                }
                if cache_control:
                    headers["Cache-Control"] = cache_control
                response = _unpack_response(cached_value)
                if response is not None:
                    response.headers.update(headers)
                    return response
                # Already plain JSON; encoding it again is slow for long lists
                return JSONResponse(
                    content=cached_value,
                    headers=headers,
                )

        @functools.wraps(func)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            # Try to get request from kwargs (may not exist in all endpoints)
            request: Optional[Request] = kwargs.get("request")

            # Check for cache bypass header
            bypass_cache = False
            if request:
                cache_control_header = request.headers.get("cache-control", "").lower()
                if "no-cache" in cache_control_header:
                    bypass_cache = True
                    logger.debug(
                        json.dumps(
                            {
                                "event": "cache_bypass",
                                "reason": "Cache-Control: no-cache header present",
                            }
                        )
                    )

            # Dependency objects (e.g. TrigFilters) can opt a request out of
            # caching when its result depends on data that isn't invalidated
            if any(getattr(v, "cacheable", True) is False for v in kwargs.values()):
                bypass_cache = True

            # Generate cache key
            resource_id = None
            if resource_id_param and resource_id_param in kwargs:
                resource_id = str(kwargs[resource_id_param])

            params = None
            if include_query_params:
                # Build params dict from function kwargs
                # Exclude special parameters like 'db', 'request', 'current_user', etc.
                excluded_params = {
                    "db",
                    "request",
                    "current_user",
                    "_lc",
                    "token_payload",
                }
                params = {
                    k: v
                    for k, v in kwargs.items()
                    if k not in excluded_params
                    and v is not None
                    and k != resource_id_param
                }

            if vary_on_user:
                user = kwargs.get("current_user")
                params = params or {}
                params["_user_id"] = int(user.id) if user is not None else None

            cache_key = generate_cache_key(
                resource_type=resource_type,
                resource_id=resource_id,
                subresource=subresource,
                params=params,
                version=version,
            )

            # Try to get from cache (unless bypassed)
            cached_value = None
            cache_age = None
            cache_status = "MISS"

            if not bypass_cache:
                cached_value, cache_age = cache_get(cache_key)
                if cached_value is not None:
                    cache_status = "HIT"
                    logger.debug(
                        json.dumps(
                            {
                                "event": "cache_hit",
                                "key": cache_key,
                                "age": cache_age,
                            }
                        )
                    )
            else:
                cache_status = "BYPASS"

            # Call endpoint function if cache miss or bypass
            if cached_value is None:
                result = func(*args, **kwargs)

                if not isinstance(result, Response):
                    result = jsonable_encoder(result)

                # Cache the result (unless bypassed)
                if not bypass_cache:
                    # Serialize result for caching
                    try:
                        # Handle different response types
                        if isinstance(result, Response):
                            packed = _pack_response(result)
                            if packed is not None:
                                cache_set(cache_key, packed, ttl)
                            else:
                                logger.debug(
                                    json.dumps(
                                        {
                                            "event": "cache_skip",
                                            "reason": "Response not cacheable",
                                        }
                                    )
                                )
                        else:
                            cache_set(cache_key, result, ttl)
                            logger.debug(
                                json.dumps(
                                    {
                                        "event": "cache_miss_stored",
                                        "key": cache_key,
                                        "ttl": ttl,
                                    }
                                )
                            )
                    except Exception as e:
                        logger.warning(
                            json.dumps(
                                {
                                    "event": "cache_store_error",
                                    "key": cache_key,
                                    "error": str(e),
                                }
                            )
                        )

                # Add cache headers - wrap in JSONResponse if needed
                if isinstance(result, Response):
                    result.headers["X-Cache-Status"] = cache_status
                    result.headers["X-Cache-Key"] = cache_key
                    result.headers["X-Cache-TTL"] = str(ttl)
                    return result
                else:
                    # Return JSONResponse with cache headers for dict/list results
                    headers = {
                        "X-Cache-Status": cache_status,
                        "X-Cache-Key": cache_key,
                        "X-Cache-TTL": str(ttl),
                    }
                    if cache_control:
                        headers["Cache-Control"] = cache_control
                    return JSONResponse(
                        content=result,
                        headers=headers,
                    )
            else:
                # Return cached result with cache headers
                headers = {
                    "X-Cache-Status": "HIT",
                    "X-Cache-Key": cache_key,
                    "X-Cache-Age": str(cache_age) if cache_age else "0",
                    "X-Cache-TTL": str(ttl),
                }
                if cache_control:
                    headers["Cache-Control"] = cache_control
                response = _unpack_response(cached_value)
                if response is not None:
                    response.headers.update(headers)
                    return response
                # Already plain JSON; encoding it again is slow for long lists
                return JSONResponse(
                    content=cached_value,
                    headers=headers,
                )

        # Return appropriate wrapper based on whether function is async
        wrapper = async_wrapper if inspect.iscoroutinefunction(func) else sync_wrapper
        # Lets tests find every cached route and check it varies on the caller
        # whenever it depends on one
        setattr(wrapper, "cache_vary_on_user", vary_on_user)
        return wrapper

    return decorator
