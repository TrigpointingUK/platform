"""
Cached routes that depend on the caller must vary their cache key on the user.

The @cached decorator leaves the caller out of the key unless
vary_on_user=True, so a route that reads current_user without it serves the
first caller's result to everyone. Tests run without Redis, so ordinary
endpoint tests never take the cached path; these tests check the routes
themselves and run one request sequence through a fake cache.
"""

import uuid
from datetime import date, time
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api.api import deps
from api.core.config import settings
from api.main import app
from api.models.user import TLog

LOGS_URL = f"{settings.API_V1_STR}/logs"


def _depends_on_caller(dependant: Dependant) -> bool:
    """True if any dependency in the tree reads the caller's credentials."""
    for sub in dependant.dependencies:
        call = sub.call
        if call is deps.security or getattr(call, "__module__", "") == deps.__name__:
            return True
        if _depends_on_caller(sub):
            return True
    return False


def _cached_routes() -> list[tuple[str | None, APIRoute]]:
    """(full path, route) for every @cached route, including included routers."""
    return [
        (ctx.path, ctx.original_route)
        for ctx in iter_route_contexts(app.routes)
        if isinstance(ctx.original_route, APIRoute)
        and hasattr(ctx.endpoint, "cache_vary_on_user")
    ]


def test_guard_finds_cached_and_caller_dependent_routes():
    """Sanity check, so the guard below can't pass by finding nothing."""
    routes = _cached_routes()
    assert len(routes) > 20
    caller_dependent = {
        route.endpoint.__name__
        for _, route in routes
        if _depends_on_caller(route.dependant)
    }
    assert {"list_trigs", "list_trig_points", "list_logs"} <= caller_dependent


def test_cached_routes_that_read_the_caller_vary_on_user():
    offenders = [
        f"{sorted(route.methods)} {path} ({route.endpoint.__name__})"
        for path, route in _cached_routes()
        if _depends_on_caller(route.dependant)
        and not getattr(route.endpoint, "cache_vary_on_user")
    ]
    assert offenders == [], (
        "These cached routes depend on the caller but don't set "
        f"vary_on_user=True: {offenders}"
    )


@pytest.fixture
def fake_cache():
    """In-memory stand-in for Redis behind the @cached decorator."""
    store: dict[str, Any] = {}

    def fake_get(key: str):
        return (store[key], 0) if key in store else (None, None)

    def fake_set(key: str, value: Any, ttl: int) -> bool:
        store[key] = value
        return True

    with (
        patch("api.utils.cache_decorator.cache_get", side_effect=fake_get),
        patch("api.utils.cache_decorator.cache_set", side_effect=fake_set),
    ):
        yield store


@pytest.fixture
def one_logged_trig(db: Session, make_user, make_trig):
    """A trig logged by `finder` and not by `other`."""
    trig = make_trig(name=f"Vary Trig {uuid.uuid4().hex[:8]}")
    finder = make_user()
    other = make_user()
    db.add(
        TLog(
            trig_id=trig.id,
            user_id=finder.id,
            date=date(2024, 6, 1),
            time=time(12, 0),
            osgb_eastings=0,
            osgb_northings=0,
            osgb_gridref="",
            fb_number="",
            condition="G",
            comment="",
            score=5,
            ip_addr="127.0.0.1",
            source="W",
            status="P",
        )
    )
    db.commit()
    return trig, finder, other


def _total(client: TestClient, trig_id: int, user=None, **params) -> int:
    headers = {"Authorization": f"Bearer auth0_user_{user.id}"} if user else {}
    resp = client.get(LOGS_URL, params={"trig_id": trig_id, **params}, headers=headers)
    assert resp.status_code == 200, resp.json()
    return resp.json()["pagination"]["total"]


def test_list_logs_found_filters_are_not_shared_between_callers(
    client: TestClient, fake_cache, one_logged_trig
):
    trig, finder, other = one_logged_trig

    # The finder asks first, filling the cache
    assert _total(client, trig.id, finder, only_found="true") == 1
    assert _total(client, trig.id, finder, exclude_found="true") == 0

    # Same parameters from someone who hasn't logged it
    assert _total(client, trig.id, other, only_found="true") == 0
    assert _total(client, trig.id, other, exclude_found="true") == 1

    # The finder's own entries are still served from the cache
    assert _total(client, trig.id, finder, only_found="true") == 1
    assert len(fake_cache) == 4
