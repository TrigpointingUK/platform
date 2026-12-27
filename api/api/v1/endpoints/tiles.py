"""
OS Maps tile proxy endpoint with caching and usage tracking.

Proxies requests to OS Maps API while:
- Hiding API key from client
- Caching tiles in EFS for cost savings
- Tracking usage across multiple dimensions
- Enforcing rate limits to control costs
"""

from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from api.api.deps import get_current_user_optional, require_admin
from api.core.config import settings
from api.core.logging import get_logger
from api.core.tile_timing import TileTimings
from api.services.tile_cache import write_cached_tile
from api.services.tile_usage import get_tile_usage_tracker, is_premium_tile
from api.utils.ip_address import get_client_ip

logger = get_logger(__name__)

router = APIRouter()

# OS Maps WMTS GetCapabilities, TileMatrixLimits (2026-12-27).
# Zoom -> (min column, max column, min row, max row), all inclusive.
# The limits are rounded separately at each zoom, so doubling is inaccurate.
_WEB_MERCATOR_LIMITS = {
    7: (60, 64, 36, 43),
    8: (120, 129, 71, 87),
    9: (240, 259, 143, 174),
    10: (481, 518, 286, 349),
    11: (962, 1036, 573, 698),
    12: (1925, 2072, 1146, 1397),
    13: (3851, 4144, 2292, 2794),
    14: (7702, 8289, 4584, 5589),
    15: (15404, 16579, 9169, 11179),
    16: (30808, 33158, 18338, 22359),
    17: (61616, 66316, 36676, 44718),
    18: (123233, 132633, 73353, 89436),
    19: (246467, 265266, 146706, 178872),
    20: (492935, 530532, 293412, 357745),
}
_TILE_LIMITS = {
    "Outdoor_3857": _WEB_MERCATOR_LIMITS,
    "Light_3857": _WEB_MERCATOR_LIMITS,
    "Leisure_27700": {
        0: (0, 4, 0, 6),
        1: (0, 9, 0, 12),
        2: (0, 19, 0, 24),
        3: (0, 39, 0, 48),
        4: (0, 79, 0, 96),
        5: (0, 158, 0, 192),
        6: (0, 317, 0, 384),
        7: (0, 635, 0, 768),
        8: (0, 1270, 0, 1536),
        9: (0, 2541, 0, 3072),
    },
}

# Reuse httpx client with connection pooling for better performance
_http_client = None


def get_http_client() -> httpx.AsyncClient:
    """
    Get singleton httpx client with connection pooling.

    Reusing the client improves performance by maintaining persistent connections.
    """
    global _http_client
    if _http_client is None:
        _http_client = httpx.AsyncClient(
            timeout=10.0,  # Reduced from 30s for faster failures
            limits=httpx.Limits(
                max_keepalive_connections=20,
                max_connections=50,
                keepalive_expiry=30.0,
            ),
        )
    return _http_client


def _read_and_check_limit(
    path: Path, layer: str, z: int, client_ip: str, timings: TileTimings
) -> bytes | None:
    """Run the cache lookup and quota check together in one worker."""
    cached_tile = None
    with timings.stage("cache_read"):
        try:
            with open(path, "rb") as stream:
                cached_tile = stream.read()
            timings.cache = "hit"
        except FileNotFoundError:
            timings.cache = "miss"
        except OSError as exc:
            timings.cache = "error"
            logger.error("Failed to read cached tile %s: %s", path, exc)

    if cached_tile is None and not settings.OS_API_KEY:
        raise HTTPException(status_code=500, detail="OS API key not configured")

    # Charge hits as free and count upstream attempts before issuing them.
    # A refusal must never fall through to an OS fetch.
    with timings.stage("quota"):
        tracker = get_tile_usage_tracker()
        allowed, error_message = tracker.consume(
            layer, z, cached_tile is not None, client_ip
        )
    if not allowed:
        logger.warning(
            f"Tile request blocked: {error_message} "
            f"(layer={layer}, z={z}, ip={client_ip})"
        )
        raise HTTPException(status_code=429, detail=error_message)
    return cached_tile


def _write_tile(path: Path, data: bytes, timings: TileTimings) -> None:
    try:
        with timings.stage("cache_write"):
            write_cached_tile(path, data)
    except OSError as exc:
        # A failed cache fill must not lose the successful upstream response.
        logger.error("Failed to cache tile to %s: %s", path, exc)


async def _fetch_tile(layer: str, z: int, x: int, y: int) -> bytes:
    # The key goes in the `key` header that OS supports, never in the URL, so
    # the URL can appear in our logs (and httpx's request log) without the key.
    os_url = f"https://api.os.uk/maps/raster/v1/zxy/{layer}/{z}/{x}/{y}.png"

    try:
        client = get_http_client()
        response = await client.get(os_url, headers={"key": settings.OS_API_KEY})
        response.raise_for_status()
        return response.content
    except httpx.HTTPStatusError as e:
        logger.error(f"OS API returned error {e.response.status_code} for {os_url}")
        raise HTTPException(
            status_code=502,
            detail=f"Failed to fetch tile from OS API: HTTP {e.response.status_code}",
        )
    except httpx.RequestError as e:
        logger.error(f"Failed to connect to OS API: {e}")
        raise HTTPException(
            status_code=502,
            detail="Failed to connect to OS Maps API",
        )


@router.get("/{layer}/{z}/{x}/{y}.png")
async def proxy_os_tile(
    layer: str,
    z: int,
    x: int,
    y: int,
    request: Request,
    current_user=Depends(get_current_user_optional),
):
    """
    Proxy OS Maps API tiles with caching and rate limiting.

    Serves tiles from EFS cache if available (counts as FREE),
    otherwise proxies from OS API (counts as premium/free based on zoom).

    Enforces usage limits across multiple dimensions to control costs.

    Args:
        layer: OS Maps layer name (Outdoor_3857, Light_3857, Leisure_27700)
        z: Zoom level
        x: Tile X coordinate
        y: Tile Y coordinate
        request: FastAPI request (for IP extraction)
        current_user: Optional authenticated user

    Returns:
        PNG tile image

    Raises:
        HTTPException: 400 for invalid layer, 404 outside coverage,
            429 for rate limit exceeded, 502 for OS API errors
    """
    if layer not in _TILE_LIMITS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid layer. Allowed: {', '.join(_TILE_LIMITS)}",
        )

    limits = _TILE_LIMITS[layer].get(z)
    if limits is None or not (
        limits[0] <= x <= limits[1] and limits[2] <= y <= limits[3]
    ):
        raise HTTPException(status_code=404, detail="Tile outside OS map coverage")

    # Get client IP (user authentication not used - browser image requests don't send auth headers)
    client_ip = get_client_ip(request)

    # Construct tile path
    tile_path = Path(settings.TILE_CACHE_DIR) / layer / str(z) / str(x) / f"{y}.png"

    timings = TileTimings(layer, z)
    status = 500
    try:
        data = await timings.run_worker(
            "lookup",
            lambda: _read_and_check_limit(tile_path, layer, z, client_ip, timings),
        )
        from_cache = data is not None
        if data is None:
            # Don't occupy a worker while waiting on the async HTTP connection.
            with timings.stage("upstream"):
                data = await _fetch_tile(layer, z, x, y)
            await timings.run_worker(
                "write", lambda: _write_tile(tile_path, data, timings)
            )

        premium = is_premium_tile(layer, z, from_cache)
        status = 200
        return Response(
            content=data,
            media_type="image/png",
            headers={
                "Cache-Control": "public, max-age=31536000",
                "Vary": "Origin",
                "X-Tile-Source": "cache" if from_cache else "os-api",
                "X-Tile-Type": "premium" if premium else "free",
            },
        )
    except HTTPException as exc:
        status = exc.status_code
        raise
    finally:
        timings.record(status)


@router.get("/usage")
def get_tile_usage(
    request: Request,
    _admin=Depends(require_admin()),
):
    """
    Get tile usage statistics (admin-only).

    Returns current week's usage across all tracked dimensions.

    Requires the api:admin scope.

    Returns:
        Usage statistics with counts and limits

    Raises:
        HTTPException: 401 if not authenticated, 403 if not admin
    """
    client_ip = get_client_ip(request)

    tracker = get_tile_usage_tracker()
    stats = tracker.get_usage_stats(client_ip=client_ip)

    return stats
