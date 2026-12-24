"""
Tests for ?limit= on /v1/trigs/export and /v1/trigs/geojson.

A limited request is for testing: the limit is bounded to 1-100, the response
is never cached, and limited requests to both routes share one global
allowance of 10 a minute.
"""

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api.api.v1.endpoints import trigs as trigs_endpoint
from api.core.config import settings
from api.models.trig_type import TrigCategory, TrigType
from api.services import rate_limiter

EXPORT_URL = f"{settings.API_V1_STR}/trigs/export"
GEOJSON_URL = f"{settings.API_V1_STR}/trigs/geojson"


@pytest.fixture(autouse=True)
def _isolated_rate_limiter(monkeypatch):
    """
    Use fresh in-process counters so tests don't share the allowance.

    The limiter's clock is pinned, as a test that ran across the end of a
    minute would start a new window and get its allowance back.
    """
    monkeypatch.setattr(rate_limiter, "get_redis_client", lambda: None)
    monkeypatch.setattr(
        rate_limiter, "time", SimpleNamespace(time=lambda: 1_800_000_015.0)
    )
    rate_limiter._local_counts.clear()
    yield
    rate_limiter._local_counts.clear()


@pytest.fixture
def cache_writes(monkeypatch):
    """Record every cache write the trig endpoints make."""
    writes: list[str] = []

    def record_write(key, *args, **kwargs):
        writes.append(key)
        return True

    monkeypatch.setattr(trigs_endpoint, "cache_set", record_write)
    return writes


@pytest.fixture
def make_typed_trigs(db: Session, make_trig):
    """Create trigs with a type and category, as /geojson inner-joins both."""

    def _make(count: int) -> None:
        suffix = uuid.uuid4().hex[:8]
        category = TrigCategory(
            code=f"LIMIT_{suffix}", name="Limit test category", sort_order=900
        )
        db.add(category)
        db.flush()
        trig_type = TrigType(
            category_id=category.id,
            code=f"LIMIT_TYPE_{suffix}",
            name="Limit test type",
            sort_order=1,
        )
        db.add(trig_type)
        db.flush()
        for _ in range(count):
            make_trig(type_id=trig_type.id)

    return _make


class TestLimitBounds:
    @pytest.mark.parametrize("url", [EXPORT_URL, GEOJSON_URL])
    @pytest.mark.parametrize("limit", [0, -1, 101, 50000])
    def test_out_of_range_limit_is_rejected(
        self, client: TestClient, db: Session, url: str, limit: int
    ):
        response = client.get(url, params={"limit": limit})
        assert response.status_code == 422

    def test_rejected_limits_do_not_use_the_allowance(
        self, client: TestClient, db: Session
    ):
        for _ in range(trigs_endpoint.EXPORT_TEST_LIMITED_PER_MINUTE + 5):
            assert client.get(EXPORT_URL, params={"limit": 0}).status_code == 422
        assert client.get(EXPORT_URL, params={"limit": 1}).status_code == 200


class TestLimitedResponses:
    def test_export_limit_caps_items(
        self, client: TestClient, db: Session, make_typed_trigs
    ):
        make_typed_trigs(3)

        response = client.get(EXPORT_URL, params={"limit": 2})

        assert response.status_code == 200
        data = response.json()
        assert len(data["items"]) == 2
        assert data["total"] == 2

    def test_geojson_limit_caps_trigs(
        self, client: TestClient, db: Session, make_typed_trigs
    ):
        make_typed_trigs(3)

        response = client.get(GEOJSON_URL, params={"limit": 2})

        assert response.status_code == 200
        data = response.json()
        # The limit caps rows before grouping, so count the features in every
        # group plus the trigs reported as unmapped.
        features = [
            feature
            for value in data.values()
            if isinstance(value, dict) and value.get("type") == "FeatureCollection"
            for feature in value.get("features", [])
        ]
        unmapped = data.get("_warning", {}).get("unmapped_count", 0)
        assert len(features) + unmapped == 2

    @pytest.mark.parametrize("url", [EXPORT_URL, GEOJSON_URL])
    def test_limited_response_is_not_cached(
        self, client: TestClient, db: Session, cache_writes, url: str
    ):
        response = client.get(url, params={"limit": 100})

        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Cache-Status"] == "BYPASS"
        assert "ETag" not in response.headers
        assert cache_writes == []

    @pytest.mark.parametrize("url", [EXPORT_URL, GEOJSON_URL])
    def test_limited_response_ignores_the_cached_full_export(
        self, client: TestClient, db: Session, monkeypatch, url: str
    ):
        def fail_cache_get(*args, **kwargs):
            raise AssertionError("a limited request must not read the cache")

        monkeypatch.setattr(trigs_endpoint, "cache_get", fail_cache_get)

        assert client.get(url, params={"limit": 5}).status_code == 200


class TestGlobalAllowance:
    def test_allowance_is_shared_by_both_routes(self, client: TestClient, db: Session):
        allowed = trigs_endpoint.EXPORT_TEST_LIMITED_PER_MINUTE
        for i in range(allowed):
            url = EXPORT_URL if i % 2 == 0 else GEOJSON_URL
            assert client.get(url, params={"limit": 1}).status_code == 200

        for url in (EXPORT_URL, GEOJSON_URL):
            response = client.get(url, params={"limit": 1})
            assert response.status_code == 429
            assert int(response.headers["Retry-After"]) >= 1

    def test_refused_request_does_no_export_work(
        self, client: TestClient, db: Session, monkeypatch
    ):
        for _ in range(trigs_endpoint.EXPORT_TEST_LIMITED_PER_MINUTE):
            assert client.get(EXPORT_URL, params={"limit": 1}).status_code == 200

        def fail_generate(*args, **kwargs):
            raise AssertionError("a refused request must not query the trigs")

        monkeypatch.setattr(trigs_endpoint, "_generate_export_payload", fail_generate)
        monkeypatch.setattr(trigs_endpoint, "_generate_geojson_payload", fail_generate)

        assert client.get(EXPORT_URL, params={"limit": 1}).status_code == 429
        assert client.get(GEOJSON_URL, params={"limit": 1}).status_code == 429

    def test_unlimited_requests_are_not_rate_limited(
        self, client: TestClient, db: Session
    ):
        for _ in range(trigs_endpoint.EXPORT_TEST_LIMITED_PER_MINUTE + 1):
            client.get(EXPORT_URL, params={"limit": 1})

        assert client.get(EXPORT_URL).status_code == 200
        assert client.get(GEOJSON_URL).status_code == 200
