"""Sentry must stay opt-in and exclude sensitive request data."""

from unittest.mock import patch

import pytest

from api.core.config import settings
from api.core.sentry import initialize_sentry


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
    assert options["data_collection"]["stack_frame_variables"] is False
    assert options["data_collection"]["http_bodies"] == []
    assert options["data_collection"]["url_query_params"] == {"mode": "off"}
