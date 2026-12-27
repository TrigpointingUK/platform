"""Optional Sentry monitoring for the API."""

import json
from pathlib import Path
from random import random
from time import perf_counter
from typing import TYPE_CHECKING

import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration
from sqlalchemy import event
from sqlalchemy.engine import Engine
from starlette.datastructures import Headers
from starlette.requests import Request

from api.core.config import Settings, settings

if TYPE_CHECKING:
    from sentry_sdk._types import Hint, Metric, SamplingContext


_RULES = json.loads(
    (Path(__file__).resolve().parents[2] / "res/sentry_bots.json").read_text()
)
_CRAWLER_TOKENS = tuple(token.lower() for token in _RULES["crawlerTokens"])
_OBSERVED_AGENTS = {ua: reason for reason, ua in _RULES["observedUserAgents"].items()}
_BOT_REQUESTS = "trigpointing.bot_requests"
_DISTRIBUTION_SAMPLE_RATE = 0.1
_CACHE_STATUSES = {
    "HIT",
    "MISS",
    "BYPASS",
    "MISS-NO-CACHE",
    "NOT-MODIFIED",
    "REVALIDATED",
    "REFRESHED",
    "STALE",
}


def _bot_reason(headers: Headers) -> str | None:
    """Untrusted telemetry hints only. Never use these for access decisions."""
    user_agent = headers.get("user-agent", "")
    if user_agent == _RULES["suspectedUserAgent"]:
        return "suspected_crawler"
    ua = user_agent.lower()
    if "headlesschrome/" in ua:
        return "headless_chrome"
    if any(token in ua for token in _CRAWLER_TOKENS):
        return "known_crawler"
    for baggage in headers.getlist("baggage"):
        if any(item.strip() == "sentry-webdriver=1" for item in baggage.split(",")):
            return "webdriver"
    return None


def _set_dimension(key: str, value: str) -> None:
    """Tag errors and attach the same dimension to spans and metrics."""
    sentry_sdk.set_tag(key, value)
    sentry_sdk.set_attribute(key, value)


def mark_request(request: Request) -> None:
    """Start anonymous on the ASGI isolation scope until auth resolves a member."""
    _set_dimension("visitor.type", "anonymous")
    reason = _bot_reason(request.headers)
    if reason:
        request.state.sentry_bot_reason = reason
    else:
        # Observe these exact signatures without suppressing traces or counters.
        reason = _OBSERVED_AGENTS.get(request.headers.get("user-agent", ""))
    if reason:
        _set_dimension("bot.reason", reason)


def sample_distributions() -> bool:
    """Decide once per operation, independently of traces, outcomes and counters."""
    if settings.ENVIRONMENT == "development":
        return True
    return random() < _DISTRIBUTION_SAMPLE_RATE  # nosec B311


def _filter_metric(metric: "Metric", hint: "Hint") -> "Metric | None":
    reason = metric["attributes"].get("bot.reason")
    if reason and reason not in _RULES["observedUserAgents"]:
        if metric["name"] != _BOT_REQUESTS:
            return None
        metric["attributes"].pop("user_agent.original", None)
    return metric


def initialize_sentry(settings: Settings) -> None:
    if not settings.SENTRY_DSN:
        return

    def sample_trace(context: "SamplingContext") -> float:
        # Sampling happens before application middleware, even for direct API calls.
        scope = context.get("asgi_scope")
        if scope and _bot_reason(Headers(raw=scope.get("headers", []))):
            return 0.0
        parent = context.get("parent_sampled")
        if parent is not None:
            return float(parent)
        return 1.0 if settings.ENVIRONMENT == "development" else 0.1

    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.ENVIRONMENT,
        release=settings.SENTRY_RELEASE or None,
        traces_sampler=sample_trace,
        before_send_metric=_filter_metric,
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
    _set_dimension("visitor.type", "member")

    # With automatic user collection off, spans need explicit attributes.
    span = sentry_sdk.get_current_span()
    if span is not None:
        span.set_attribute("user.id", identity["id"])
        if "username" in identity:
            span.set_attribute("user.name", identity["username"])


def record_request(
    request: Request, status: int, duration_ms: float, cache_status: str | None = None
) -> None:
    """Use the matched route name, never the actual URL or search parameters."""
    route = getattr(request.scope.get("route"), "name", None) or "unmatched"
    if reason := getattr(request.state, "sentry_bot_reason", None):
        sentry_sdk.metrics.count(
            _BOT_REQUESTS, 1, attributes={"route": route, "bot.reason": reason}
        )
        return
    if sample_distributions():
        attributes: dict[str, str | int] = {"route": route, "status": status}
        if cache_status is not None and cache_status in _CACHE_STATUSES:
            attributes["cache.status"] = cache_status
        sentry_sdk.metrics.distribution(
            "http.server.request.duration",
            duration_ms,
            unit="millisecond",
            attributes=attributes,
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


def record_cache_operation(
    family: str, operation: str, outcome: str, duration_ms: float, size: int | None
) -> None:
    """Count duration samples by outcome to measure hit rate without a second counter."""
    if not sample_distributions():
        return
    attributes = {
        "cache.family": family,
        "cache.operation": operation,
        "cache.outcome": outcome,
    }
    sentry_sdk.metrics.distribution(
        "trigpointing.cache.duration",
        duration_ms,
        unit="millisecond",
        attributes=attributes,
    )
    if size is not None:
        sentry_sdk.metrics.distribution(
            "trigpointing.cache.item_size", size, unit="byte", attributes=attributes
        )


def instrument_database(engine: Engine) -> None:
    """Measure successful SQL executions without collecting SQL or parameters."""

    @event.listens_for(engine, "before_cursor_execute")
    def start_query(conn, cursor, statement, parameters, context, executemany):
        context._sentry_query_start = perf_counter() if sample_distributions() else None

    @event.listens_for(engine, "after_cursor_execute")
    def finish_query(conn, cursor, statement, parameters, context, executemany):
        if context._sentry_query_start is None:
            return
        sentry_sdk.metrics.distribution(
            "db.query.duration",
            (perf_counter() - context._sentry_query_start) * 1000,
            unit="millisecond",
        )
