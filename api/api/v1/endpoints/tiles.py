"""
OS Maps tile proxy endpoint with caching and usage tracking.

Proxies requests to OS Maps API while:
- Hiding API key from client
- Caching tiles in EFS for cost savings
- Tracking usage across multiple dimensions
- Enforcing rate limits to control costs
"""

from pathlib import Path
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from api.api.deps import get_current_user_optional, require_admin
from api.core.config import settings
from api.core.logging import get_logger
from api.services.tile_usage import get_tile_usage_tracker, is_premium_tile
from api.utils.ip_address import get_client_ip

logger = get_logger(__name__)

router = APIRouter()

# Allowed OS Maps layers
ALLOWED_LAYERS = ["Outdoor_3857", "Light_3857", "Leisure_27700"]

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
        HTTPException: 400 for invalid layer, 429 for rate limit exceeded, 502 for OS API errors
    """
    # Validate layer
    if layer not in ALLOWED_LAYERS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid layer. Allowed: {', '.join(ALLOWED_LAYERS)}",
        )

    # Get client IP (user authentication not used - browser image requests don't send auth headers)
    client_ip = get_client_ip(request)

    # Construct tile path
    tile_path = Path(settings.TILE_CACHE_DIR) / layer / str(z) / str(x) / f"{y}.png"

    tracker = get_tile_usage_tracker()

    # Try to serve from cache first (faster than exists() check). Only the read
    # is guarded: a limit refusal below must end the request, never fall
    # through to a paid OS fetch for a tile we already hold.
    cached_tile: Optional[bytes] = None
    try:
        with open(tile_path, "rb") as f:
            cached_tile = f.read()
    except FileNotFoundError:
        pass  # Tile not cached - proxy from OS API below
    except Exception as e:
        logger.error(f"Failed to read cached tile {tile_path}: {e}")
        # Fall through to proxy if cache read fails

    if cached_tile is not None:
        # Cached tile = free, counted against the free limits
        allowed, error_message = tracker.consume(layer, z, True, client_ip)
        if not allowed:
            logger.warning(
                f"Tile request blocked: {error_message} "
                f"(layer={layer}, z={z}, ip={client_ip})"
            )
            raise HTTPException(status_code=429, detail=error_message)

        return Response(
            content=cached_tile,
            media_type="image/png",
            headers={
                "Cache-Control": "public, max-age=31536000",  # 1 year for Cloudflare
                "Vary": "Origin",  # Required for Cloudflare to cache CORS correctly
                "X-Tile-Source": "cache",
                "X-Tile-Type": "free",  # Cached tiles are always free
            },
        )

    if not settings.OS_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="OS API key not configured",
        )

    # Count the upstream attempt before making it, whether or not it succeeds,
    # so requests in flight cannot all pass the same check and failures cannot
    # be retried without limit.
    allowed, error_message = tracker.consume(layer, z, False, client_ip)
    if not allowed:
        logger.warning(
            f"Tile request blocked: {error_message} "
            f"(layer={layer}, z={z}, ip={client_ip})"
        )
        raise HTTPException(status_code=429, detail=error_message)

    # The key goes in the `key` header that OS supports, never in the URL, so
    # the URL can appear in our logs (and httpx's request log) without the key.
    os_url = f"https://api.os.uk/maps/raster/v1/zxy/{layer}/{z}/{x}/{y}.png"

    # Use singleton httpx client for connection pooling
    client = get_http_client()
    try:
        response = await client.get(os_url, headers={"key": settings.OS_API_KEY})
        response.raise_for_status()

        tile_data = response.content

        # Save to EFS cache for future requests (don't wait for this)
        try:
            tile_path.parent.mkdir(parents=True, exist_ok=True)
            with open(tile_path, "wb") as f:
                f.write(tile_data)
        except Exception as e:
            logger.error(f"Failed to cache tile to {tile_path}: {e}")
            # Continue even if caching fails

        # Determine if this was a premium tile
        premium = is_premium_tile(layer, z, False)

        return Response(
            content=tile_data,
            media_type="image/png",
            headers={
                "Cache-Control": "public, max-age=31536000",  # 1 year for Cloudflare
                "Vary": "Origin",  # Required for Cloudflare to cache CORS correctly
                "X-Tile-Source": "os-api",
                "X-Tile-Type": "premium" if premium else "free",
            },
        )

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


@router.get("/usage")
async def get_tile_usage(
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
