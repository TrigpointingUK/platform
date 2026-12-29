"""
Pyroscope is initialised inside a broad try/except, so a keyword the installed
pyroscope-io no longer accepts only logs an error and profiling silently stops
(pyroscope-io 2.0 dropped detect_subprocesses and auth_token). These tests call
_initialize_pyroscope against an autospec of the real pyroscope.configure, so a
signature change fails here instead.
"""

from unittest.mock import create_autospec, patch

import pytest

pyroscope = pytest.importorskip("pyroscope")

from api.core.telemetry import (  # noqa: E402
    _initialize_pyroscope,
    initialize_telemetry,
)


def _configure_kwargs(server_address: str, auth_token: str) -> dict:
    spec = create_autospec(pyroscope.configure)
    with patch.object(pyroscope, "configure", spec), patch(
        "api.core.telemetry.logger"
    ) as log:
        _initialize_pyroscope(
            pyroscope_enabled=True,
            pyroscope_server_address=server_address,
            pyroscope_auth_token=auth_token,
            pyroscope_application_name=None,
            service_name="trigpointing-api",
            environment="production",
        )
    log.error.assert_not_called()
    spec.assert_called_once()
    return spec.call_args.kwargs


def test_grafana_cloud_uses_basic_auth():
    kwargs = _configure_kwargs(
        "https://profiles-prod-023.grafana.net", "glc_example_token"
    )
    assert kwargs["basic_auth_username"] == "23"
    assert kwargs["basic_auth_password"] == "glc_example_token"


def test_other_servers_send_bearer_token_header():
    kwargs = _configure_kwargs("https://pyroscope.example.org", "tok123")
    assert kwargs["http_headers"] == {"Authorization": "Bearer tok123"}
    assert "basic_auth_username" not in kwargs


def test_pyroscope_starts_with_opentelemetry_off():
    with patch("api.core.telemetry._initialize_pyroscope") as start, patch(
        "opentelemetry.trace.set_tracer_provider"
    ) as set_tracer:
        initialize_telemetry(
            enabled=False,
            metrics_enabled=False,
            pyroscope_enabled=True,
            pyroscope_server_address="https://pyroscope.example.org",
        )
    start.assert_called_once()
    assert start.call_args.args[:2] == (True, "https://pyroscope.example.org")
    set_tracer.assert_not_called()
