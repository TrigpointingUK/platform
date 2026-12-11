"""
Tests for the fixed-window rate limiter service.
"""

from unittest.mock import MagicMock

import pytest
from redis.exceptions import RedisError

from api.services import rate_limiter


@pytest.fixture(autouse=True)
def _fresh_local_counts():
    rate_limiter._local_counts.clear()
    yield
    rate_limiter._local_counts.clear()


@pytest.fixture
def fixed_time(monkeypatch):
    """Pin the clock 15 seconds into a 60-second window."""
    now = {"t": 1_800_000_000.0 + 15}  # 1_800_000_000 is a multiple of 60
    monkeypatch.setattr(rate_limiter.time, "time", lambda: now["t"])
    return now


def _no_redis(monkeypatch):
    monkeypatch.setattr(rate_limiter, "get_redis_client", lambda: None)


class TestInProcessFallback:
    def test_allows_up_to_limit_then_refuses(self, monkeypatch, fixed_time):
        _no_redis(monkeypatch)
        results = [rate_limiter.hit("scope", "u1", 3, 60) for _ in range(4)]

        assert [r.allowed for r in results] == [True, True, True, False]
        assert [r.count for r in results] == [1, 2, 3, 4]
        assert results[-1].retry_after == 45

    def test_counts_are_per_identifier_and_scope(self, monkeypatch, fixed_time):
        _no_redis(monkeypatch)
        rate_limiter.hit("scope", "u1", 1, 60)

        assert rate_limiter.hit("scope", "u2", 1, 60).allowed
        assert rate_limiter.hit("other", "u1", 1, 60).allowed
        assert not rate_limiter.hit("scope", "u1", 1, 60).allowed

    def test_new_window_resets_and_prunes(self, monkeypatch, fixed_time):
        _no_redis(monkeypatch)
        rate_limiter.hit("scope", "u1", 1, 60)
        assert not rate_limiter.hit("scope", "u1", 1, 60).allowed

        fixed_time["t"] += 60
        assert rate_limiter.hit("scope", "u1", 1, 60).allowed
        assert len(rate_limiter._local_counts) == 1


class TestRedis:
    def _client(self, count):
        client = MagicMock()
        pipe = client.pipeline.return_value
        pipe.execute.return_value = [count, True]
        return client, pipe

    def test_uses_redis_counter(self, monkeypatch, fixed_time):
        client, pipe = self._client(61)
        monkeypatch.setattr(rate_limiter, "get_redis_client", lambda: client)

        result = rate_limiter.hit("photo_rotate", "42", 60, 60)

        assert not result.allowed
        assert result.count == 61
        key = pipe.incr.call_args.args[0]
        assert key.endswith(":ratelimit:photo_rotate:42:1800000000")
        pipe.expire.assert_called_once_with(key, 120)
        assert rate_limiter._local_counts == {}

    def test_falls_back_when_redis_errors(self, monkeypatch, fixed_time):
        client, pipe = self._client(0)
        pipe.execute.side_effect = RedisError("down")
        monkeypatch.setattr(rate_limiter, "get_redis_client", lambda: client)

        assert rate_limiter.hit("scope", "u1", 1, 60).allowed
        assert not rate_limiter.hit("scope", "u1", 1, 60).allowed
