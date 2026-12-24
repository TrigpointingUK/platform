"""Optional Sentry monitoring for the API."""

import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration

from api.core.config import Settings


def initialize_sentry(settings: Settings) -> None:
    if not settings.SENTRY_DSN:
        return

    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.ENVIRONMENT,
        release=settings.SENTRY_RELEASE or None,
        traces_sample_rate=1.0 if settings.ENVIRONMENT == "development" else 0.1,
        # Don't forward tracing headers to third-party services.
        trace_propagation_targets=[],
        # Access and database logs can contain personal data. Use explicit logs.
        disabled_integrations=[LoggingIntegration()],
        data_collection={
            "user_info": False,
            "cookies": {"mode": "off"},
            "http_headers": {"request": {"mode": "off"}},
            "http_bodies": [],
            "url_query_params": {"mode": "off"},
            "stack_frame_variables": False,
            "database_query_data": False,
            "gen_ai": {"inputs": False, "outputs": False},
        },
    )
    sentry_sdk.logger.info("API monitoring initialized")
