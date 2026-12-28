"""Tests for the CORS set-up in api/main.py."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.main import add_cors

ORIGIN = "https://trigpointing.uk"


@pytest.fixture
def client():
    app = FastAPI()

    @app.get("/v1/lists")
    def lists():
        return []

    # Settings hold AnyHttpUrl values, which end in a slash
    add_cors(app, [f"{ORIGIN}/"])
    return TestClient(app)


def preflight(client: TestClient, origin: str):
    return client.options(
        "/v1/lists",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )


def test_preflight_is_cached_for_two_hours(client):
    response = preflight(client, ORIGIN)
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert response.headers["access-control-allow-headers"] == "authorization"
    assert response.headers["access-control-max-age"] == "7200"


def test_other_origins_are_refused(client):
    response = preflight(client, "https://example.com")
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers
