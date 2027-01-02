"""
Tests for services/cache_service.py — Redis cache operations.
"""

import hashlib
import json
from unittest.mock import MagicMock, patch

import pytest
from redis.exceptions import RedisError

from api.services.cache_service import (
    cache_delete,
    cache_delete_pattern,
    cache_delete_patterns_batched,
    cache_flush_all,
    cache_get,
    cache_get_stats,
    cache_set,
    generate_cache_key,
)


class TestGenerateCacheKey:
    def test_basic_key(self):
        key = generate_cache_key("trig")
        assert "trig" in key
        assert key.endswith(":v1")

    def test_key_with_resource_id(self):
        key = generate_cache_key("trig", resource_id="123")
        assert ":123:" in key

    def test_key_with_subresource(self):
        key = generate_cache_key("trig", resource_id="123", subresource="logs")
        assert ":logs:" in key

    def test_key_with_params(self):
        key = generate_cache_key("trig", params={"skip": 0, "limit": 10})
        assert "params_" in key

    def test_params_order_independent(self):
        k1 = generate_cache_key("trig", params={"a": 1, "b": 2})
        k2 = generate_cache_key("trig", params={"b": 2, "a": 1})
        assert k1 == k2

    def test_params_hash_is_full_sha256(self):
        params = {"skip": 0, "limit": 10}
        key = generate_cache_key("trig", params=params)
        expected = hashlib.sha256(
            json.dumps(params, sort_keys=True).encode()
        ).hexdigest()
        assert f":params_{expected}:" in key

    def test_params_colliding_under_truncated_md5_get_distinct_keys(self):
        # These two filters share the first 8 hex chars of their MD5 (c2452547),
        # so the old 32-bit key put them in one cache entry.
        p1 = {"name": "n9957"}
        p2 = {"name": "n59034"}
        md5_prefixes = {
            hashlib.md5(
                json.dumps(p, sort_keys=True).encode(), usedforsecurity=False
            ).hexdigest()[:8]
            for p in (p1, p2)
        }
        assert md5_prefixes == {"c2452547"}

        assert generate_cache_key("trigs", params=p1) != generate_cache_key(
            "trigs", params=p2
        )

    def test_custom_version(self):
        key = generate_cache_key("trig", version="v2")
        assert key.endswith(":v2")


class TestCacheGetNoRedis:
    @patch("api.services.cache_service.get_redis_client", return_value=None)
    def test_returns_none_tuple(self, mock_client):
        val, age = cache_get("key")
        assert val is None
        assert age is None


class TestCacheGetWithRedis:
    def test_returns_value_and_age(self):
        mock_client = MagicMock()
        mock_pipe = MagicMock()
        cached_data = json.dumps(
            {"value": {"name": "Test"}, "ttl": 300, "cached_at": 1000}
        )
        mock_pipe.execute.return_value = [cached_data, 200]
        mock_client.pipeline.return_value = mock_pipe

        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            val, age = cache_get("key")
            assert val == {"name": "Test"}
            assert age == 100  # 300 - 200

    def test_returns_none_for_cache_miss(self):
        mock_client = MagicMock()
        mock_pipe = MagicMock()
        mock_pipe.execute.return_value = [None, -2]
        mock_client.pipeline.return_value = mock_pipe

        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            val, age = cache_get("key")
            assert val is None

    def test_returns_none_on_json_decode_error(self):
        mock_client = MagicMock()
        mock_pipe = MagicMock()
        mock_pipe.execute.return_value = ["not-json", 100]
        mock_client.pipeline.return_value = mock_pipe

        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            val, age = cache_get("key")
            assert val is None

    def test_returns_none_on_redis_error(self):
        mock_client = MagicMock()
        mock_client.pipeline.side_effect = RedisError("fail")

        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            val, age = cache_get("key")
            assert val is None


class TestCacheSet:
    @patch("api.services.cache_service.get_redis_client", return_value=None)
    def test_returns_false_without_redis(self, mock_client):
        assert cache_set("key", "value") is False

    def test_sets_with_ttl(self):
        mock_client = MagicMock()
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            result = cache_set("key", {"data": 1}, ttl=300)
            assert result is True
            mock_client.setex.assert_called_once()

    def test_sets_without_ttl(self):
        mock_client = MagicMock()
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            result = cache_set("key", {"data": 1}, ttl=None)
            assert result is True
            mock_client.set.assert_called_once()

    def test_returns_false_on_redis_error(self):
        mock_client = MagicMock()
        mock_client.setex.side_effect = RedisError("fail")
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            assert cache_set("key", "val", ttl=100) is False


class TestCacheDelete:
    @patch("api.services.cache_service.get_redis_client", return_value=None)
    def test_returns_false_without_redis(self, _):
        assert cache_delete("key") is False

    def test_returns_true_on_delete(self):
        mock_client = MagicMock()
        mock_client.delete.return_value = 1
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            assert cache_delete("key") is True

    def test_returns_false_when_key_missing(self):
        mock_client = MagicMock()
        mock_client.delete.return_value = 0
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            assert cache_delete("key") is False

    def test_returns_false_on_redis_error(self):
        mock_client = MagicMock()
        mock_client.delete.side_effect = RedisError("fail")
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            assert cache_delete("key") is False


class TestCacheDeletePattern:
    @patch("api.services.cache_service.get_redis_client", return_value=None)
    def test_returns_neg_one_without_redis(self, _):
        assert cache_delete_pattern("*") == -1

    def test_deletes_matching_keys(self):
        mock_client = MagicMock()
        mock_client.scan.return_value = (0, ["key1", "key2"])
        mock_client.delete.return_value = 2
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            assert cache_delete_pattern("key*") == 2

    def test_returns_neg_one_on_error(self):
        mock_client = MagicMock()
        mock_client.scan.side_effect = RedisError("fail")
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            assert cache_delete_pattern("*") == -1


class TestCacheDeletePatternsBatched:
    @patch("api.services.cache_service.get_redis_client", return_value=None)
    def test_returns_neg_one_without_redis(self, _):
        assert cache_delete_patterns_batched(["*"]) == -1

    def test_returns_zero_for_empty_patterns(self):
        mock_client = MagicMock()
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            assert cache_delete_patterns_batched([]) == 0

    def test_deletes_matching_patterns(self):
        mock_client = MagicMock()
        mock_client.scan.return_value = (
            0,
            ["fastapi:dev:trig:1", "fastapi:dev:user:1"],
        )
        mock_client.delete.return_value = 1
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            result = cache_delete_patterns_batched(["fastapi:dev:trig:*"])
            assert result >= 0

    def test_returns_neg_one_on_error(self):
        mock_client = MagicMock()
        mock_client.scan.side_effect = RedisError("fail")
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            assert cache_delete_patterns_batched(["*"]) == -1


class FakeRedis:
    """Just enough of Redis to follow entries and group tokens (TTLs ignored)."""

    def __init__(self):
        self.data = {}
        self.scans = 0

    def pipeline(self):
        return FakePipeline(self)

    def set(self, key, value, nx=False, ex=None):
        if not (nx and key in self.data):
            self.data[key] = value

    def setex(self, key, ttl, value):
        self.data[key] = value

    def get(self, key):
        return self.data.get(key)

    def ttl(self, key):
        return 60 if key in self.data else -2

    def expire(self, key, ttl, gt=False):
        pass

    def persist(self, key):
        pass

    def delete(self, *keys):
        return sum(self.data.pop(k, None) is not None for k in keys)

    def scan(self, cursor, match=None, count=None):
        self.scans += 1
        return 0, list(self.data)


class FakePipeline:
    def __init__(self, client):
        self.client = client
        self.calls = []

    def __getattr__(self, name):
        return lambda *a, **k: self.calls.append((name, a, k))

    def execute(self):
        return [getattr(self.client, n)(*a, **k) for n, a, k in self.calls]


class TestCacheGroups:
    """Writes clear a group of entries without looking through every key."""

    LOGS = "fastapi:test:trig:1:logs:v1"
    MAP = "fastapi:test:trig:1:map:v1"
    OTHER = "fastapi:test:trig:12:logs:v1"
    NEWS = "fastapi:test:news:v1"

    @pytest.fixture
    def redis(self):
        client = FakeRedis()
        with patch("api.services.cache_service.get_redis_client", return_value=client):
            yield client

    def test_clears_only_its_group_without_a_scan(self, redis):
        for key in (self.LOGS, self.MAP, self.OTHER):
            cache_set(key, [1], 60)

        cache_delete_patterns_batched(["fastapi:test:trig:1:*"])

        assert cache_get(self.LOGS) == (None, None)
        assert cache_get(self.MAP) == (None, None)
        assert cache_get(self.OTHER)[0] == [1]
        assert redis.scans == 0

    def test_entries_from_before_a_clear_stay_cleared(self, redis):
        cache_set(self.LOGS, ["old"], 60)
        cache_set(self.MAP, ["old"], 60)
        cache_delete_patterns_batched(["fastapi:test:trig:1:*"])

        cache_set(self.LOGS, ["new"], 60)  # gives the group a new token

        assert cache_get(self.LOGS)[0] == ["new"]
        assert cache_get(self.MAP) == (None, None)

    def test_entry_stored_by_an_older_version_is_a_miss(self, redis):
        redis.data[self.LOGS] = json.dumps({"value": [1], "ttl": 60})
        assert cache_get(self.LOGS) == (None, None)

    def test_losing_a_token_is_a_miss_not_an_error(self, redis):
        cache_set(self.LOGS, [1], 60)
        redis.delete("fastapi:test:cachegroup:trig:1")
        assert cache_get(self.LOGS) == (None, None)

    def test_wider_patterns_still_scan(self, redis):
        cache_set(self.LOGS, [1], 60)
        cache_set(self.NEWS, [1], 60)
        cache_delete_patterns_batched(["fastapi:test:trig:*", "fastapi:test:news:*"])
        assert cache_get(self.LOGS) == (None, None)
        assert cache_get(self.NEWS) == (None, None)
        assert redis.scans == 1

    def test_every_write_path_pattern_avoids_the_scan(self, redis):
        from api.services import cache_invalidator as inv

        inv.invalidate_log_caches(trig_id=1, user_id=2, log_id=3)
        inv.invalidate_photo_caches(trig_id=1, user_id=2, log_id=3, photo_id=4)
        inv.invalidate_user_caches(user_id=2)
        inv.invalidate_trig_caches(trig_id=1)
        assert redis.scans == 0


class TestCacheFlushAll:
    @patch("api.services.cache_service.get_redis_client", return_value=None)
    def test_returns_false_without_redis(self, _):
        assert cache_flush_all() is False

    def test_flushes_successfully(self):
        mock_client = MagicMock()
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            assert cache_flush_all() is True
            mock_client.flushdb.assert_called_once()

    def test_returns_false_on_error(self):
        mock_client = MagicMock()
        mock_client.flushdb.side_effect = RedisError("fail")
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            assert cache_flush_all() is False


class TestCacheGetStats:
    @patch("api.services.cache_service.get_redis_client", return_value=None)
    def test_returns_none_without_redis(self, _):
        assert cache_get_stats() is None

    def test_returns_stats(self):
        mock_client = MagicMock()
        mock_client.info.side_effect = [
            {"keyspace_hits": 100, "keyspace_misses": 20, "connected_clients": 3},
            {"used_memory": 1024, "used_memory_human": "1K"},
            {"db0": {"keys": 50}},
        ]
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            stats = cache_get_stats()
            assert stats is not None
            assert stats["total_keys"] == 50
            assert stats["keyspace_hits"] == 100
            assert stats["hit_rate_percent"] > 0

    def test_returns_none_on_error(self):
        mock_client = MagicMock()
        mock_client.info.side_effect = RedisError("fail")
        with patch(
            "api.services.cache_service.get_redis_client", return_value=mock_client
        ):
            assert cache_get_stats() is None


class TestGetRedisClient:
    @patch("api.services.cache_service._redis_client", None)
    @patch("api.services.cache_service._redis_available", True)
    @patch("api.services.cache_service.settings")
    def test_returns_none_when_cache_disabled(self, mock_settings):
        mock_settings.CACHE_ENABLED = False
        from api.services.cache_service import get_redis_client

        assert get_redis_client() is None

    @patch("api.services.cache_service._redis_client", None)
    @patch("api.services.cache_service._redis_available", True)
    @patch("api.services.cache_service.settings")
    def test_returns_none_when_no_redis_url(self, mock_settings):
        mock_settings.CACHE_ENABLED = True
        mock_settings.REDIS_URL = None
        from api.services.cache_service import get_redis_client

        assert get_redis_client() is None
