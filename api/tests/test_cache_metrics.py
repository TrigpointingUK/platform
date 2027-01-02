"""Check Sentry cache measurements without connecting to Redis or Sentry."""

import json
from unittest.mock import MagicMock, patch

import pytest
from redis.exceptions import RedisError

from api.core.config import settings
from api.services.cache_service import cache_get, cache_set, generate_cache_key


@pytest.fixture
def monitored_cache():
    client = MagicMock()
    with (
        patch.object(settings, "SENTRY_DSN", "https://test@example.invalid/1"),
        patch.object(settings, "ENVIRONMENT", "development"),
        patch("api.services.cache_service.get_redis_client", return_value=client),
        patch("api.core.sentry.sentry_sdk.metrics") as metrics,
    ):
        yield client, metrics


def assert_measurements(metrics, family, operation, outcome, size=None):
    attrs = {
        "cache.family": family,
        "cache.operation": operation,
        "cache.outcome": outcome,
    }
    calls = metrics.distribution.call_args_list
    assert len(calls) == (2 if size is not None else 1)
    assert calls[0].args[0] == "trigpointing.cache.duration"
    assert calls[0].args[1] >= 0
    assert calls[0].kwargs == {"unit": "millisecond", "attributes": attrs}
    if size is not None:
        assert calls[1].args == ("trigpointing.cache.item_size", size)
        assert calls[1].kwargs == {"unit": "byte", "attributes": attrs}
    metrics.count.assert_not_called()


@pytest.mark.parametrize(
    "key, family",
    [
        (generate_cache_key("user", "42", "photos", {"q": "secret"}), "user.photos"),
        (
            generate_cache_key("trigs", subresource="list", params={"_user_id": 42}),
            "trigs.list",
        ),
        (generate_cache_key("trig", "123"), "trig"),
        (
            generate_cache_key("trigs", subresource="geojson") + ":meta",
            "trigs.geojson.meta",
        ),
        ("triglist:default_trig_ids:v1:42", "triglist.default_trig_ids"),
        ("fastapi:staging:private:42:v1", "other"),
        ("private:unknown", "other"),
    ],
)
def test_cache_hit_reports_only_family_and_serialized_size(
    monitored_cache, key, family
):
    client, metrics = monitored_cache
    raw = json.dumps({"value": [], "ttl": 90, "token": "t"})
    pipe = client.pipeline.return_value
    pipe.execute.return_value = [raw, 60, "t"]
    assert cache_get(key) == ([], 30)
    assert pipe.get.call_args_list[0].args == (key,)
    pipe.ttl.assert_called_once_with(key)
    pipe.execute.assert_called_once()
    assert_measurements(metrics, family, "get", "hit", len(raw))


@pytest.mark.parametrize(
    "value, outcome", [(None, "miss"), ("not JSON", "error"), (RedisError(), "error")]
)
def test_cache_miss_and_errors_are_distinct(monitored_cache, value, outcome):
    client, metrics = monitored_cache
    execute = client.pipeline.return_value.execute
    if isinstance(value, RedisError):
        execute.side_effect = value
    else:
        execute.return_value = [value, -2]
    assert cache_get(generate_cache_key("stats", subresource="site")) == (None, None)
    assert_measurements(metrics, "stats.site", "get", outcome)


@pytest.mark.parametrize("ttl", [None, 120])
def test_cache_store_uses_bytes_of_existing_serialization(monitored_cache, ttl):
    client, metrics = monitored_cache
    key = generate_cache_key("trigs", subresource="export")
    assert cache_set(key, "Café", ttl)
    method = client.set if ttl is None else client.setex
    size = len(method.call_args.args[-1].encode())
    assert_measurements(metrics, "trigs.export", "set", "stored", size)


def test_failed_store_has_no_item_size(monitored_cache):
    client, metrics = monitored_cache
    client.set.side_effect = RedisError()
    assert not cache_set(generate_cache_key("user", "42"), "private")
    assert_measurements(metrics, "user", "set", "error")


def test_no_cache_measurements_when_disabled(monitored_cache):
    client, metrics = monitored_cache
    client.pipeline.return_value.execute.return_value = [None, -2]
    with patch.object(settings, "SENTRY_DSN", ""):
        assert cache_get("key") == (None, None)
        assert cache_set("key", "value")
    with patch("api.services.cache_service.get_redis_client", return_value=None):
        assert cache_get("key") == (None, None)
        assert not cache_set("key", "value")
    metrics.distribution.assert_not_called()
