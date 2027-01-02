"""
Core configuration settings for the FastAPI application.
"""

import json
import logging
from typing import List, Optional, Union
from urllib.parse import quote_plus

from pydantic import AnyHttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    API_V1_STR: str = "/v1"
    PROJECT_NAME: str = "TrigpointingUK API"
    ENVIRONMENT: str = "development"  # staging, production, development
    DEBUG: bool = False
    SENTRY_DSN: Optional[str] = None
    SENTRY_RELEASE: Optional[str] = None

    # Base URL for the API (used for logout redirects, etc.)
    FASTAPI_URL: str = "http://localhost:8000"

    # Optional overrides for links in outbound email (defaults inferred from ENVIRONMENT)
    PUBLIC_WEB_BASE_URL: Optional[str] = None  # e.g. https://trigpointing.uk
    PUBLIC_API_BASE_URL: Optional[str] = None  # e.g. https://api.trigpointing.uk

    # Database - constructed from individual components
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432  # PostgreSQL default port
    DB_USER: str = "user"
    DB_PASSWORD: str = "pass"
    DB_NAME: str = "db"

    # Database Pool Configuration
    DATABASE_POOL_SIZE: int = 5
    DATABASE_POOL_MAX_OVERFLOW: int = 10  # Additional connections beyond pool_size
    DATABASE_POOL_RECYCLE: int = 300

    @property
    def DATABASE_URL(self) -> str:
        """Construct DATABASE_URL from individual database components with URL-encoded credentials."""
        # URL-encode username and password to handle special characters
        encoded_user = quote_plus(self.DB_USER)
        encoded_password = quote_plus(self.DB_PASSWORD)
        return f"postgresql+psycopg2://{encoded_user}:{encoded_password}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}?sslmode=require"

    # CORS
    BACKEND_CORS_ORIGINS: List[AnyHttpUrl] = []

    # Auth0 Configuration
    AUTH0_CUSTOM_DOMAIN: Optional[str] = (
        None  # User-facing domain (e.g., auth.trigpointing.me)
    )
    AUTH0_TENANT_DOMAIN: Optional[str] = (
        None  # Tenant domain for Management API (e.g., trigpointing-me.eu.auth0.com)
    )
    AUTH0_SECRET_NAME: Optional[str] = None
    AUTH0_CONNECTION: Optional[str] = None

    # Auth0 Client IDs
    AUTH0_SPA_CLIENT_ID: Optional[str] = None  # SPA client for Swagger OAuth2 (PKCE)
    AUTH0_M2M_CLIENT_ID: Optional[str] = (
        None  # M2M client for Management API and webhooks
    )
    AUTH0_M2M_CLIENT_SECRET: Optional[str] = None

    # Auth0 API Audience
    # This is your API identifier - used for both:
    # - Validating tokens from your API clients (users)
    # - Validating M2M tokens from Auth0 Actions (webhooks)
    AUTH0_API_AUDIENCE: Optional[str] = None  # e.g., "https://api.trigpointing.me/"

    # Auth0 Custom Claims Namespace
    # Used for extracting custom claims (like roles) from tokens
    AUTH0_CLAIMS_NAMESPACE: str = "https://trigpointing.uk/"

    # Webhook Shared Secret (fallback authentication for Auth0 Actions)
    # Used when M2M token quota is exhausted
    WEBHOOK_SHARED_SECRET: Optional[str] = None

    # Logging Configuration
    LOG_LEVEL: str = "INFO"

    # Profiling Configuration
    PROFILING_ENABLED: bool = False  # Enable profiling middleware
    PROFILING_DEFAULT_FORMAT: str = "html"  # Options: "html" or "speedscope"

    # Pyroscope Configuration (for continuous profiling)
    PYROSCOPE_ENABLED: bool = False  # Enable Pyroscope continuous profiling
    PYROSCOPE_SERVER_ADDRESS: Optional[str] = None  # Pyroscope server URL
    PYROSCOPE_AUTH_TOKEN: Optional[str] = None  # Pyroscope auth token
    PYROSCOPE_APPLICATION_NAME: Optional[str] = (
        None  # App name (auto-generated if not set)
    )

    # OpenTelemetry Configuration (for distributed tracing and performance monitoring)
    OTEL_ENABLED: bool = False  # Enable OpenTelemetry tracing
    OTEL_METRICS_ENABLED: bool = False  # Enable OpenTelemetry metrics
    OTEL_EXPORTER_OTLP_ENDPOINT: Optional[str] = (
        None  # OTLP endpoint (e.g., Grafana Cloud)
    )
    OTEL_EXPORTER_OTLP_HEADERS: Optional[str] = (
        None  # OTLP auth headers (e.g., API key)
    )
    OTEL_SERVICE_NAME: Optional[str] = None  # Service name (auto-generated if not set)

    # Orientation model (ONNX) configuration
    ORIENTATION_MODEL_ENABLED: bool = False
    ORIENTATION_MODEL_PATH: Optional[str] = None
    ORIENTATION_MODEL_THRESHOLD: float = 0.65

    # Photo upload configuration
    PHOTOS_SERVER_ID: int = 1  # Default to S3 server (server.id = 1)
    PHOTOS_S3_BUCKET: str = "trigpointinguk-photos"
    MAX_IMAGE_SIZE: int = 20 * 1024 * 1024  # 20MB
    MAX_IMAGE_DIMENSION: int = 4000  # keep web/src/lib/shrinkPhoto.ts the same
    # Reject photo uploads whose header declares more pixels than this, before
    # decoding. Allows 50MP phone cameras (e.g. 8160x6144) with headroom.
    MAX_IMAGE_PIXELS: int = 64_000_000
    THUMBNAIL_SIZE: int = 120

    # Photo hiding and CDN purging (api/services/photo_storage.py). Empty values
    # skip that purge step; the bucket policy still refuses hidden objects.
    PHOTOS_CLOUDFRONT_DISTRIBUTION_ID: str = ""
    PHOTOS_CLOUDFLARE_ZONE_ID: str = ""
    PHOTOS_CLOUDFLARE_API_TOKEN: str = ""
    # Days a soft-deleted photo stays restorable before it is due for hard deletion.
    PHOTO_DELETION_PERIOD_DAYS: int = 30
    # While True, the hard-delete job only reports what it would delete.
    PHOTO_HARD_DELETE_DRY_RUN: bool = True
    # A batch job purging more objects than this purges the photo hostname instead
    # of each URL (Cloudflare rate-limits purge requests).
    PHOTO_PURGE_BULK_THRESHOLD: int = 300

    # Where account-deletion and photo housekeeping reports are sent.
    OPS_EMAIL: str = "trigpointing@teasel.org"

    # Avatar upload configuration
    AVATARS_S3_BUCKET: str = "trigpointinguk-avatars"
    # Cloudflare in front of the bucket; staging and production share both
    AVATARS_BASE_URL: str = "https://avatars.trigpointing.uk"
    AVATAR_MAX_SIZE: int = 2 * 1024 * 1024  # 2MB
    AVATAR_DIMENSION: int = 200  # Output as 200x200 square
    # Reject images whose header declares more pixels than this, before decoding.
    # Bounds per-request memory (a 2MB PNG can otherwise decode to ~179M pixels).
    AVATAR_MAX_PIXELS: int = 40_000_000

    # Open Graph image configuration
    OPENGRAPH_S3_BUCKET: str = "trigpointinguk-opengraph"
    OPENGRAPH_IMAGE_TTL_DAYS: int = 7

    # Archive email configuration
    DRY_RUN_ARCHIVES: bool = False

    # Redis/ElastiCache Configuration
    REDIS_URL: Optional[str] = None  # e.g., redis://host:6379
    CACHE_ENABLED: bool = True  # Enable/disable caching globally

    # OS Maps API Configuration
    OS_API_KEY: str = ""  # From Secrets Manager

    # OpenAI Configuration (RAG Chat Agent)
    OPENAI_API_KEY: Optional[str] = None

    # Tile caching configuration
    TILE_CACHE_DIR: str = "/mnt/tiles"

    # Tile usage limits - Production
    # Global weekly premium: 15 transactions/sec * 1,904,762 sec/week / 4 requests per transaction
    # = 15 * 1,904,762 / 4 = 7,142,857 ≈ 7,000,000 (rounded to 1 sig fig)
    TILE_LIMIT_GLOBAL_PREMIUM_WEEKLY: int = 7_000_000

    # Global weekly free: caps the AWS egress bandwidth we pay for sending tiles
    # to users. It counts free tiles fetched from the OS API and every tile
    # served from our EFS cache, cached premium-zoom tiles included. (A tile
    # fetched from OS at premium zoom counts only against the premium limit.)
    # 100GB egress / 15KB average tile size
    # = 100 * 1024 * 1024 / 15 = 6,990,506 ≈ 7,000,000 (rounded to 1 sig fig)
    TILE_LIMIT_GLOBAL_FREE_WEEKLY: int = 7_000_000

    # Percentage-based limits for per-IP (all tiles are anonymous)
    TILE_LIMIT_PERCENTAGE_PER_IP: float = 0.01  # 1% of global per IP

    # An IPv6 /48 (every /64 in it together) may use this many per-IP quotas
    TILE_LIMIT_WIDE_PREFIX_MULTIPLIER: int = 10

    @property
    def tile_limits(self) -> dict:
        """
        Calculate tile usage limits based on environment.

        Staging uses low limits for testing, production uses calculated limits.
        Note: All tiles are anonymous (browser image requests don't send auth headers).
        Tracks global, per-IP (IPv6 per /64) and per-IPv6-/48 limits.
        """
        if self.ENVIRONMENT == "staging":
            # Low limits for staging to prevent accidental costs during testing
            limits = {
                "global_premium": 10000,
                "global_free": 10000,
                "per_ip_premium": 1000,
                "per_ip_free": 1000,
            }
        else:
            # Production limits based on OS API quotas and bandwidth
            limits = {
                "global_premium": self.TILE_LIMIT_GLOBAL_PREMIUM_WEEKLY,
                "global_free": self.TILE_LIMIT_GLOBAL_FREE_WEEKLY,
                "per_ip_premium": int(
                    self.TILE_LIMIT_GLOBAL_PREMIUM_WEEKLY
                    * self.TILE_LIMIT_PERCENTAGE_PER_IP
                ),
                "per_ip_free": int(
                    self.TILE_LIMIT_GLOBAL_FREE_WEEKLY
                    * self.TILE_LIMIT_PERCENTAGE_PER_IP
                ),
            }
        for tile_type in ("premium", "free"):
            limits[f"per_wide_prefix_{tile_type}"] = (
                limits[f"per_ip_{tile_type}"] * self.TILE_LIMIT_WIDE_PREFIX_MULTIPLIER
            )
        return limits

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> Union[List[str], str]:
        """Parse CORS origins from environment variable."""
        if isinstance(v, str):
            if not v:
                return []
            if v.startswith("["):
                try:
                    data = json.loads(v)
                except json.JSONDecodeError as exc:  # pragma: no cover - guard rail
                    logger.warning(
                        "Failed to decode BACKEND_CORS_ORIGINS JSON: %s", exc
                    )
                    return []
                if isinstance(data, list):
                    return [str(i).strip() for i in data]
                return data
            return [i.strip() for i in v.split(",") if i.strip()]
        if isinstance(v, list):
            return v
        raise ValueError(v)

    model_config = SettingsConfigDict(case_sensitive=True, env_file=".env")


settings = Settings()
