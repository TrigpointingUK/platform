"""Optional Sentry monitoring for the API."""

from time import perf_counter

import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration
from sqlalchemy import event
from sqlalchemy.engine import Engine
from starlette.requests import Request

from api.core.config import Settings


def initialize_sentry(settings: Settings) -> None:
    if not settings.SENTRY_DSN:
        return

    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.ENVIRONMENT,
        release=settings.SENTRY_RELEASE or None,
        traces_sample_rate=1.0 if settings.ENVIRONMENT == "development" else 0.1,
        # The SDK decides once per process. Profile only during sampled traces.
        profile_session_sample_rate=1.0,
        profile_lifecycle="trace",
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


def identify_member(member_id: str, username: str) -> None:
    """Set identity only on the current FastAPI request's isolation scope."""
    identity = {"id": member_id}
    # A legacy username can itself be an email address.
    if username and "@" not in username and "|" not in username:
        identity["username"] = username
    sentry_sdk.set_user(identity)

    # With automatic user collection off, spans need explicit attributes.
    span = sentry_sdk.get_current_span()
    if span is not None:
        span.set_attribute("user.id", identity["id"])
        if "username" in identity:
            span.set_attribute("user.name", identity["username"])


def record_request(request: Request, status: int, duration_ms: float) -> None:
    """Use the matched route name, never the actual URL or search parameters."""
    route = getattr(request.scope.get("route"), "name", None) or "unmatched"
    sentry_sdk.metrics.distribution(
        "http.server.request.duration",
        duration_ms,
        unit="millisecond",
        attributes={"route": route, "status": status},
    )
    if status < 300 and route in {
        "list_trigs",
        "search_locations",
        "search_all",
        "search_trigpoints_only",
    }:
        sentry_sdk.metrics.count(
            "trigpointing.trigs.searched", 1, attributes={"route": route}
        )


def instrument_database(engine: Engine) -> None:
    """Measure successful SQL executions without collecting SQL or parameters."""

    @event.listens_for(engine, "before_cursor_execute")
    def start_query(conn, cursor, statement, parameters, context, executemany):
        context._sentry_query_start = perf_counter()

    @event.listens_for(engine, "after_cursor_execute")
    def finish_query(conn, cursor, statement, parameters, context, executemany):
        sentry_sdk.metrics.distribution(
            "db.query.duration",
            (perf_counter() - context._sentry_query_start) * 1000,
            unit="millisecond",
        )
