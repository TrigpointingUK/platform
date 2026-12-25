"""Sentry must stay opt-in and exclude sensitive request data."""

from unittest.mock import patch

import pytest
from fastapi import Request
from sqlalchemy import create_engine, text
from starlette.routing import Route

from api.core.config import settings
from api.core.sentry import initialize_sentry, instrument_database, record_request


def test_sentry_disabled_without_dsn():
    with patch("api.core.sentry.sentry_sdk.init") as init:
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
    with patch("api.core.sentry.sentry_sdk.init") as init:
        initialize_sentry(config)

    options = init.call_args.kwargs
    assert options["dsn"] == config.SENTRY_DSN
    assert options["environment"] == environment
    assert options["release"] == "test-release"
    assert options["traces_sample_rate"] == rate
    assert options["profile_lifecycle"] == "trace"
    assert options["profile_session_sample_rate"] == 1.0
    assert options["data_collection"]["stack_frame_variables"] is False
    assert options["data_collection"]["http_bodies"] == []
    assert options["data_collection"]["url_query_params"] == {"mode": "off"}


@pytest.mark.parametrize("status", [200, 422, 500])
def test_search_metrics_use_route_names_and_count_only_success(status):
    route = Route("/search", endpoint=lambda request: None, name="search_all")
    request = Request({"type": "http", "route": route, "query_string": b"q=private"})
    with patch("api.core.sentry.sentry_sdk.metrics") as metrics:
        record_request(request, status, 15.0)
    metrics.distribution.assert_called_once_with(
        "http.server.request.duration",
        15.0,
        unit="millisecond",
        attributes={"route": "search_all", "status": status},
    )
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
        patch("api.core.sentry.sentry_sdk.metrics.distribution") as distribution,
    ):
        conn.execute(text("SELECT :value"), {"value": "private"})
    name, duration = distribution.call_args.args
    assert name == "db.query.duration"
    assert duration >= 0
    assert distribution.call_args.kwargs == {"unit": "millisecond"}


@pytest.mark.parametrize("username", ["user@example.invalid", "auth0|example"])
def test_member_identity_excludes_email_and_auth0_names(username):
    from api.core.sentry import identify_member

    with (
        patch("api.core.sentry.sentry_sdk.set_user") as set_user,
        patch("api.core.sentry.sentry_sdk.get_current_span", return_value=None),
    ):
        identify_member("42", username)
    set_user.assert_called_once_with({"id": "42"})
