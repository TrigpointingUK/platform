"""Sentry must stay opt-in and exclude sensitive request data."""

import asyncio
from contextlib import contextmanager
from unittest.mock import patch

import pytest
import sentry_sdk
from fastapi import FastAPI, HTTPException, Request
from httpx import ASGITransport, AsyncClient
from sentry_sdk.integrations.asgi import SentryAsgiMiddleware
from sqlalchemy import create_engine, text
from starlette.routing import Route

from api.core.config import settings
from api.core.sentry import (
    _APIClient,
    identify_member,
    initialize_sentry,
    instrument_database,
    mark_request,
    record_cache_operation,
    record_request,
    sample_distributions,
)

CRAWLER = (
    b"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    b"Chrome/143.0.7499.4 Safari/537.36"
)


@contextmanager
def _mock_client():
    with (
        patch("api.core.sentry._APIClient") as client,
        patch("api.core.sentry.sentry_sdk.get_global_scope"),
    ):
        yield client


def test_sentry_disabled_without_dsn():
    with _mock_client() as init:
        initialize_sentry(settings.model_copy(update={"SENTRY_DSN": ""}))
        init.assert_not_called()


@pytest.mark.parametrize(
    "environment, rate", [("development", 1.0), ("staging", 0.1), ("production", 0.1)]
)
def test_sentry_config(environment, rate):
    config = settings.model_copy(
        update={
            "SENTRY_DSN": "https://test@example.invalid/1",
            "ENVIRONMENT": environment,
            "SENTRY_RELEASE": "test-release",
        }
    )
    with _mock_client() as init:
        initialize_sentry(config)

    options = init.call_args.kwargs
    assert options["dsn"] == config.SENTRY_DSN
    assert options["environment"] == environment
    assert options["release"] == "test-release"
    sample = options["traces_sampler"]
    assert sample({}) == rate
    assert sample({"parent_sampled": False}) == 0
    assert sample({"parent_sampled": True}) == 1
    assert sample({"asgi_scope": {"headers": [(b"user-agent", CRAWLER)]}}) == 0
    ordinary = [(b"user-agent", CRAWLER.replace(b"7499.4", b"7499.5"))]
    assert sample({"asgi_scope": {"headers": ordinary}}) == rate
    # Profiling is off to spare the single API process
    assert not any(option.startswith("profile") for option in options)
    assert options["data_collection"]["stack_frame_variables"] is False
    assert options["data_collection"]["http_bodies"] == []
    assert options["data_collection"]["url_query_params"] == {"mode": "off"}


def test_unknown_routes_skip_even_parent_sampled_traces():
    from api.main import app

    with _mock_client() as init:
        initialize_sentry(
            settings.model_copy(
                update={"SENTRY_DSN": "https://test@example.invalid/1"}
            ),
            app.router,
        )
    sample = init.call_args.kwargs["traces_sampler"]

    def rate(path, method="GET"):
        scope = {"type": "http", "path": path, "method": method, "headers": []}
        return sample({"asgi_scope": scope, "parent_sampled": True})

    assert rate("/v1/config") == 0
    assert rate("/v1/trigs/42") == 1
    assert rate("/health/") == 1  # redirect
    assert rate("/health", "POST") == 1  # method not allowed
    assert rate("/unknown", "OPTIONS") == 1  # possible CORS preflight


async def test_404_suppresses_all_request_spans_even_after_an_early_flush():
    app = FastAPI()
    sent = []

    class Capture(sentry_sdk.Transport):
        def capture_envelope(self, envelope):
            for item in envelope.items:
                if item.type == "span":
                    sent.extend(item.payload.json["items"])

    @app.get("/resource/{status}")
    async def resource(status: int):
        # A downstream 404 alone must not suppress a successful API request.
        with sentry_sdk.start_span(
            name=f"lookup-{status}",
            attributes={"sentry.op": "http.client", "http.response.status_code": 404},
        ):
            await asyncio.sleep(0)
        sentry_sdk.flush()
        if status != 200:
            raise HTTPException(status_code=status)
        return {}

    with _mock_client() as init:
        initialize_sentry(
            settings.model_copy(
                update={
                    "SENTRY_DSN": "https://test@example.invalid/1",
                    "ENVIRONMENT": "development",
                }
            ),
            app.router,
        )
    options = init.call_args.kwargs
    options.update(
        transport=Capture(), default_integrations=False, profile_session_sample_rate=0
    )
    client = _APIClient(**options)
    transport = ASGITransport(app=SentryAsgiMiddleware(app, mechanism_type="starlette"))
    with sentry_sdk.isolation_scope() as scope:
        scope.set_client(client)
        try:
            async with AsyncClient(transport=transport, base_url="http://test") as http:
                responses = await asyncio.gather(
                    http.get("/v1/config"),
                    http.get("/resource/404"),
                    http.get("/resource/200"),
                    http.get("/resource/500"),
                )
                assert [r.status_code for r in responses] == [404, 404, 200, 500]
        finally:
            client.close()
    assert sorted(span["name"] for span in sent) == [
        "/resource/{status}",
        "/resource/{status}",
        "lookup-200",
        "lookup-500",
    ]


@pytest.mark.parametrize(
    "header, reason",
    [
        ((b"user-agent", CRAWLER), "suspected_crawler"),
        ((b"user-agent", b"Mozilla/5.0 (compatible; BINGBOT/2.0)"), "known_crawler"),
        ((b"user-agent", b"HeadlessChrome/145.0.0"), "headless_chrome"),
        ((b"baggage", b"sentry-sampled=false, sentry-webdriver=1"), "webdriver"),
    ],
)
def test_bot_telemetry(header, reason):
    request = Request(
        {
            "type": "http",
            "headers": [header],
            "route": Route("/search", endpoint=lambda request: None, name="search_all"),
            "query_string": b"q=private",
        }
    )
    with _mock_client() as init:
        initialize_sentry(
            settings.model_copy(update={"SENTRY_DSN": "https://test@example.invalid/1"})
        )
    options = init.call_args.kwargs
    context = {"asgi_scope": request.scope, "parent_sampled": True}
    assert options["traces_sampler"](context) == 0

    with (
        sentry_sdk.isolation_scope() as scope,
        patch("api.core.sentry.sentry_sdk.metrics") as metrics,
        patch("api.core.sentry.sentry_sdk.set_tag") as set_tag,
    ):
        mark_request(request)
        set_tag.assert_any_call("bot.reason", reason)
        record_request(request, 200, 15.0)
        metrics.distribution.assert_not_called()
        metrics.count.assert_called_once_with(
            "trigpointing.bot_requests",
            1,
            attributes={"route": "search_all", "bot.reason": reason},
        )
        metric = {
            "name": "db.query.duration",
            "attributes": {"user_agent.original": "UA"},
        }
        scope.apply_to_telemetry(metric)
        before_send = options["before_send_metric"]
        assert before_send(metric, {}) is None
        metric["name"] = "trigpointing.bot_requests"
        assert "user_agent.original" not in before_send(metric, {})["attributes"]

    normal = {"name": "db.query.duration", "attributes": {}}
    sentry_sdk.get_isolation_scope().apply_to_telemetry(normal)
    assert before_send(normal, {}) is normal


@pytest.mark.parametrize("version", ["150", "152"])
def test_observed_crawlers_keep_normal_traces_and_metrics(version):
    ua = CRAWLER.replace(b"143.0.7499.4", f"{version}.0.0.0".encode())
    request = Request({"type": "http", "headers": [(b"user-agent", ua)]})
    reason = f"suspected_linux_chrome_{version}"
    with _mock_client() as init:
        initialize_sentry(
            settings.model_copy(
                update={
                    "SENTRY_DSN": "https://test@example.invalid/1",
                    "ENVIRONMENT": "production",
                }
            )
        )
    options = init.call_args.kwargs
    context = {"asgi_scope": request.scope}
    assert options["traces_sampler"](context) == 0.1
    assert options["traces_sampler"]({**context, "parent_sampled": True}) == 1
    assert options["traces_sampler"]({**context, "parent_sampled": False}) == 0
    with sentry_sdk.isolation_scope() as scope:
        mark_request(request)
        assert not hasattr(request.state, "sentry_bot_reason")
        assert scope.apply_to_event({}, {}).get("tags", {})["bot.reason"] == reason
        metric = {"name": "http.server.request.duration", "attributes": {}}
        scope.apply_to_telemetry(metric)
        assert metric["attributes"]["bot.reason"] == reason
        assert options["before_send_metric"](metric, {}) is metric

    with sentry_sdk.isolation_scope() as scope:
        neighbour = ua.replace(b".0.0.0", b".0.0.1")
        mark_request(Request({"type": "http", "headers": [(b"user-agent", neighbour)]}))
        assert "bot.reason" not in scope.apply_to_event({}, {}).get("tags", {})


def test_request_visitor_type_is_scoped_and_follows_verified_identity():
    request = Request({"type": "http", "headers": []})
    with sentry_sdk.isolation_scope() as scope:
        mark_request(request)
        assert (
            scope.apply_to_event({}, {}).get("tags", {})["visitor.type"] == "anonymous"
        )
        metric = {"attributes": {}}
        scope.apply_to_telemetry(metric)
        assert metric["attributes"]["visitor.type"] == "anonymous"
        identify_member("42", "Hiker")
        assert scope.apply_to_event({}, {}).get("tags", {})["visitor.type"] == "member"
        metric = {"attributes": {}}
        scope.apply_to_telemetry(metric)
        assert metric["attributes"]["visitor.type"] == "member"
    assert "visitor.type" not in sentry_sdk.get_isolation_scope().apply_to_event(
        {}, {}
    ).get("tags", {})


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_distribution_sampling_boundary(environment, monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", environment)
    with patch("api.core.sentry.random", side_effect=[0.0999, 0.1]):
        assert sample_distributions()
        assert not sample_distributions()


def test_development_keeps_all_distributions(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    with patch("api.core.sentry.random", return_value=0.99):
        assert sample_distributions()


def test_sampling_keeps_cache_size_and_timing_together(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with (
        patch("api.core.sentry.random", side_effect=[0.5, 0.01]),
        patch("api.core.sentry.sentry_sdk.metrics") as metrics,
    ):
        record_cache_operation("trig", "get", "hit", 2.0, 42)
        metrics.distribution.assert_not_called()
        record_cache_operation("trig", "get", "hit", 3.0, 54)
    assert [call.args for call in metrics.distribution.call_args_list] == [
        ("trigpointing.cache.duration", 3.0),
        ("trigpointing.cache.item_size", 54),
    ]


@pytest.mark.parametrize("sampled", [True, False])
@pytest.mark.parametrize("status", [200, 422, 500])
def test_search_metrics_use_route_names_and_count_only_success(status, sampled):
    route = Route("/search", endpoint=lambda request: None, name="search_all")
    request = Request({"type": "http", "route": route, "query_string": b"q=private"})
    with (
        patch("api.core.sentry.sample_distributions", return_value=sampled),
        patch("api.core.sentry.sentry_sdk.metrics") as metrics,
    ):
        record_request(request, status, 15.0)
    if sampled:
        metrics.distribution.assert_called_once_with(
            "http.server.request.duration",
            15.0,
            unit="millisecond",
            attributes={"route": "search_all", "status": status},
        )
    else:
        metrics.distribution.assert_not_called()
    if status == 200:
        metrics.count.assert_called_once_with(
            "trigpointing.trigs.searched", 1, attributes={"route": "search_all"}
        )
    else:
        metrics.count.assert_not_called()


def test_database_metric_only_contains_elapsed_time():
    engine = create_engine("sqlite://")
    instrument_database(engine)
    with (
        engine.connect() as conn,
        patch("api.core.sentry.sample_distributions", side_effect=[False, True]),
        patch("api.core.sentry.sentry_sdk.metrics.distribution") as distribution,
    ):
        conn.execute(text("SELECT 1"))
        distribution.assert_not_called()
        conn.execute(text("SELECT :value"), {"value": "private"})
    distribution.assert_called_once()
    name, duration = distribution.call_args.args
    assert name == "db.query.duration"
    assert duration >= 0
    assert distribution.call_args.kwargs == {"unit": "millisecond"}


@pytest.mark.parametrize("username", ["user@example.invalid", "auth0|example"])
def test_member_identity_excludes_email_and_auth0_names(username):
    with (
        sentry_sdk.isolation_scope(),
        patch("api.core.sentry.sentry_sdk.set_user") as set_user,
        patch("api.core.sentry.sentry_sdk.get_current_span", return_value=None),
    ):
        identify_member("42", username)
    set_user.assert_called_once_with({"id": "42"})


@pytest.mark.parametrize(
    "status",
    [
        "HIT",
        "MISS",
        "BYPASS",
        "REVALIDATED",
        "REFRESHED",
        "STALE",
        "NOT-MODIFIED",
        "MISS-NO-CACHE",
        "private:42",
    ],
)
async def test_cache_status_reaches_request_metric_without_cache_key(status):
    from starlette.responses import Response

    from api.main import AccessLoggingMiddleware

    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/trigs/42",
            "headers": [],
            "route": Route(
                "/trigs/{id}", endpoint=lambda request: None, name="get_trig"
            ),
        }
    )

    async def respond(request):
        return Response(headers={"X-Cache-Status": status, "X-Cache-Key": "private:42"})

    with (
        patch.object(settings, "SENTRY_DSN", "https://test@example.invalid/1"),
        patch.object(settings, "ENVIRONMENT", "development"),
        patch("api.core.sentry.sentry_sdk.metrics") as metrics,
    ):
        await AccessLoggingMiddleware(respond).dispatch(request, respond)
    attributes = {"route": "get_trig", "status": 200}
    if status != "private:42":
        attributes["cache.status"] = status
    assert metrics.distribution.call_args.kwargs["attributes"] == attributes
