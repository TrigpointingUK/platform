"""
Tests for api.services.tile_usage — tile usage tracking and weekly rate limiting.

The TileUsageTracker talks to Redis; these tests inject a mock client (or None)
so the premium classification, counter, limit-check and stats logic can be
exercised without a live Redis.
"""

from unittest.mock import MagicMock, patch

import pytest
from redis.exceptions import RedisError

from api.services import tile_usage
from api.services.tile_usage import (
    TileUsageTracker,
    get_redis_client,
    get_tile_usage_tracker,
    get_week_number,
    is_premium_tile,
)
from api.tests.tile_helpers import FakeRedis


class TestIsPremiumTile:
    def test_cached_tile_is_always_free(self):
        assert is_premium_tile("Outdoor_3857", 20, from_cache=True) is False

    def test_high_zoom_outdoor_is_premium(self):
        assert is_premium_tile("Outdoor_3857", 17, from_cache=False) is True

    def test_high_zoom_light_is_premium(self):
        assert is_premium_tile("Light_3857", 17, from_cache=False) is True

    def test_low_zoom_outdoor_is_free(self):
        assert is_premium_tile("Outdoor_3857", 16, from_cache=False) is False

    def test_leisure_above_zoom_5_is_premium(self):
        assert is_premium_tile("Leisure_27700", 6, from_cache=False) is True

    def test_leisure_at_zoom_5_is_free(self):
        assert is_premium_tile("Leisure_27700", 5, from_cache=False) is False

    def test_unknown_layer_is_free(self):
        assert is_premium_tile("SomeOtherLayer", 20, from_cache=False) is False


class TestGetWeekNumber:
    def test_format_is_year_dash_week(self):
        week = get_week_number()
        year, wk = week.split("-")
        assert len(year) == 4
        assert len(wk) == 2
        assert 1 <= int(wk) <= 53


class TestGetRedisClient:
    def test_returns_none_when_redis_url_unset(self):
        with patch.object(tile_usage.settings, "REDIS_URL", ""):
            assert get_redis_client() is None

    def test_returns_client_on_successful_ping(self):
        fake = MagicMock()
        with patch.object(tile_usage.settings, "REDIS_URL", "redis://localhost:6379"):
            with patch.object(tile_usage.redis, "from_url", return_value=fake):
                client = get_redis_client()
        assert client is fake
        fake.ping.assert_called_once()

    def test_returns_none_on_redis_error(self):
        fake = MagicMock()
        fake.ping.side_effect = RedisError("boom")
        with patch.object(tile_usage.settings, "REDIS_URL", "redis://localhost:6379"):
            with patch.object(tile_usage.redis, "from_url", return_value=fake):
                assert get_redis_client() is None


LIMITS = {
    "global_premium": 100,
    "global_free": 100,
    "per_ip_premium": 10,
    "per_ip_free": 10,
    "per_wide_prefix_premium": 30,
    "per_wide_prefix_free": 30,
}
PREMIUM = ("Outdoor_3857", 20, False)


def _bare_tracker(redis_client):
    with patch.object(TileUsageTracker, "__init__", lambda self: None):
        t = TileUsageTracker()
    t.redis_client = redis_client
    t.limits = dict(LIMITS)
    return t


@pytest.fixture
def tracker():
    """A TileUsageTracker with a mock Redis client and known small limits."""
    return _bare_tracker(MagicMock())


@pytest.fixture
def fake():
    """A TileUsageTracker on an in-memory Redis, with alert emails stubbed out."""
    with patch.object(tile_usage, "_send_ip_breach_email"):
        yield _bare_tracker(FakeRedis())


class TestCounters:
    def test_get_counter_returns_zero_without_client(self, tracker):
        tracker.redis_client = None
        assert tracker._get_counter("k") == 0

    def test_get_counter_parses_value(self, tracker):
        tracker.redis_client.get.return_value = "42"
        assert tracker._get_counter("k") == 42

    def test_get_counter_handles_missing_key(self, tracker):
        tracker.redis_client.get.return_value = None
        assert tracker._get_counter("k") == 0

    def test_get_counter_handles_redis_error(self, tracker):
        tracker.redis_client.get.side_effect = RedisError("down")
        assert tracker._get_counter("k") == 0


class TestKeyGeneration:
    def test_key_without_identifier(self, tracker):
        with patch.object(tile_usage.settings, "ENVIRONMENT", "staging"):
            with patch(
                "api.services.tile_usage.get_week_number", return_value="2025-45"
            ):
                key = tracker._get_key("total:free")
        assert key == "fastapi:staging:tiles:usage:weekly:2025-45:total:free"

    def test_key_with_identifier(self, tracker):
        with patch.object(tile_usage.settings, "ENVIRONMENT", "staging"):
            with patch(
                "api.services.tile_usage.get_week_number", return_value="2025-45"
            ):
                key = tracker._get_key("ip", "1.2.3.4")
        assert key == "fastapi:staging:tiles:usage:weekly:2025-45:ip:1.2.3.4"


class TestIpKey:
    @pytest.fixture(autouse=True)
    def _fixed_key_parts(self):
        with patch.object(tile_usage.settings, "ENVIRONMENT", "staging"):
            with patch(
                "api.services.tile_usage.get_week_number", return_value="2025-45"
            ):
                yield

    def test_ipv4_key_uses_full_address(self, tracker):
        assert (
            tracker._ip_key("1.2.3.4", "premium")
            == "fastapi:staging:tiles:usage:weekly:2025-45:ip:1.2.3.4:premium"
        )

    def test_ipv6_key_uses_64(self, tracker):
        assert (
            tracker._ip_key("2001:db8:1:2:aaaa:bbbb:cccc:dddd", "premium")
            == "fastapi:staging:tiles:usage:weekly:2025-45:ip:2001:db8:1:2::/64:premium"
        )

    def test_rotating_within_64_hits_the_same_limit(self, fake):
        """Audit run-2 #10: a new address in the same /64 is still limited."""
        for i in range(LIMITS["per_ip_premium"]):
            allowed, _ = fake.consume(*PREMIUM, f"2001:db8:1:2::{i + 1:x}")
            assert allowed is True

        allowed, msg = fake.consume(*PREMIUM, "2001:db8:1:2::beef")
        assert allowed is False
        assert "IP address premium" in msg

        # A different /64 has its own quota.
        allowed, _ = fake.consume(*PREMIUM, "2001:db8:1:3::1")
        assert allowed is True


class TestConsume:
    def test_fails_open_when_redis_unavailable(self, tracker):
        tracker.redis_client = None
        assert tracker.consume(*PREMIUM, "1.2.3.4") == (True, None)

    def test_fails_open_when_counters_error(self, fake):
        """Unchanged behaviour while #46 (Redis outage) is deferred."""
        fake.redis_client.fail_pipelines = True
        assert fake.consume(*PREMIUM, "1.2.3.4") == (True, None)

    def test_counts_global_and_ip_with_ttl(self, fake):
        assert fake.consume(*PREMIUM, "1.2.3.4") == (True, None)

        redis = fake.redis_client
        global_key = fake._get_key("total:premium")
        ip_key = fake._ip_key("1.2.3.4", "premium")
        assert redis.count(global_key) == 1
        assert redis.count(ip_key) == 1
        assert redis.ttl[global_key] == tile_usage.COUNTER_TTL_SECONDS
        assert redis.ttl[ip_key] == tile_usage.COUNTER_TTL_SECONDS
        # IPv4 has no /48 counter.
        assert not [k for k in redis.data if ":prefix:" in k]
        # All counters go up in one transaction.
        assert redis.pipelines_executed == 1

    def test_free_tile_uses_free_counters(self, fake):
        fake.consume("Outdoor_3857", 10, False, "1.2.3.4")
        assert fake.redis_client.count(fake._get_key("total:free")) == 1
        assert fake.redis_client.count(fake._get_key("total:premium")) == 0

    def test_cached_tile_is_counted_as_free(self, fake):
        fake.consume("Outdoor_3857", 20, True, "1.2.3.4")
        assert fake.redis_client.count(fake._get_key("total:free")) == 1

    def test_allows_exactly_the_limit(self, fake):
        """#25/#47/#48: the counter, not a stale read, decides; no overshoot."""
        results = [
            fake.consume(*PREMIUM, "1.2.3.4")[0]
            for _ in range(LIMITS["per_ip_premium"] + 5)
        ]
        assert results.count(True) == LIMITS["per_ip_premium"]
        assert results[: LIMITS["per_ip_premium"]] == [True] * LIMITS["per_ip_premium"]
        assert fake.redis_client.count(fake._ip_key("1.2.3.4", "premium")) == 10

    def test_blocks_when_global_limit_reached(self, fake):
        fake.redis_client.data[fake._get_key("total:premium")] = "100"
        allowed, msg = fake.consume(*PREMIUM, "1.2.3.4")
        assert allowed is False
        assert "Global premium" in msg

    def test_refusal_gives_its_counts_back(self, fake):
        """A client over its own limit must not use up the global quota."""
        redis = fake.redis_client
        redis.data[fake._ip_key("1.2.3.4", "premium")] = "10"
        redis.data[fake._get_key("total:premium")] = "50"

        for _ in range(20):
            allowed, msg = fake.consume(*PREMIUM, "1.2.3.4")
            assert allowed is False
            assert "IP address premium" in msg

        assert redis.count(fake._get_key("total:premium")) == 50
        assert redis.count(fake._ip_key("1.2.3.4", "premium")) == 10

    def test_breach_is_logged_with_the_count_before_this_request(self, fake):
        fake.redis_client.data[fake._ip_key("1.2.3.4", "premium")] = "10"
        with patch.object(fake, "_log_limit_breach") as log:
            fake.consume(*PREMIUM, "1.2.3.4")
        log.assert_called_once_with("ip", "premium", 10, 10, "1.2.3.4")

    def test_give_back_failure_still_refuses(self, fake):
        redis = fake.redis_client
        redis.data[fake._ip_key("1.2.3.4", "premium")] = "10"
        real_pipeline = redis.pipeline
        calls = {"n": 0}

        def pipeline():
            calls["n"] += 1
            if calls["n"] == 2:  # the give-back
                redis.fail_pipelines = True
            return real_pipeline()

        redis.pipeline = pipeline
        allowed, _ = fake.consume(*PREMIUM, "1.2.3.4")
        assert allowed is False


class TestWidePrefixLimit:
    """#63: every /64 in one IPv6 /48 is also capped together."""

    def test_many_64s_in_one_48_share_a_cap(self, fake):
        allowed_count = 0
        # Each /64 stays under its own cap of 10; the /48 cap is 30.
        for subnet in range(10):
            for host in range(5):
                ip = f"2001:db8:1:{subnet:x}::{host + 1:x}"
                allowed, msg = fake.consume(*PREMIUM, ip)
                if allowed:
                    allowed_count += 1
                else:
                    assert "IPv6 network premium" in msg
        assert allowed_count == LIMITS["per_wide_prefix_premium"]

        # Another /48 is unaffected.
        assert fake.consume(*PREMIUM, "2001:db8:2::1") == (True, None)

    def test_48_breach_is_alerted_by_network(self, fake):
        key = fake._get_key("prefix:2001:db8:1::/48:premium")
        fake.redis_client.data[key] = "30"
        allowed, _ = fake.consume(*PREMIUM, "2001:db8:1:99::1")
        assert allowed is False
        assert tile_usage._send_ip_breach_email.call_args.kwargs["bucket"] == (
            "2001:db8:1::/48"
        )

    def test_48_refusal_gives_back_the_64_and_global_counts(self, fake):
        redis = fake.redis_client
        redis.data[fake._get_key("prefix:2001:db8:1::/48:premium")] = "30"
        fake.consume(*PREMIUM, "2001:db8:1:99::1")
        assert redis.count(fake._get_key("total:premium")) == 0
        assert redis.count(fake._ip_key("2001:db8:1:99::1", "premium")) == 0


class TestUsageStats:
    def test_error_when_redis_unavailable(self, tracker):
        tracker.redis_client = None
        assert tracker.get_usage_stats() == {"error": "Redis not available"}

    def test_global_only_without_ip(self, tracker):
        tracker._get_counter = MagicMock(return_value=3)
        stats = tracker.get_usage_stats()
        assert "ip" not in stats
        assert stats["global"]["premium"]["used"] == 3
        assert stats["global"]["premium"]["limit"] == 100

    def test_includes_ip_stats_when_given(self, tracker):
        tracker._get_counter = MagicMock(return_value=2)
        stats = tracker.get_usage_stats(client_ip="1.2.3.4")
        assert stats["ip"]["free"]["used"] == 2
        assert stats["ip"]["free"]["limit"] == 10
        assert "wide_prefix" not in stats

    def test_includes_48_stats_for_ipv6(self, tracker):
        tracker._get_counter = MagicMock(return_value=4)
        stats = tracker.get_usage_stats(client_ip="2001:db8:1:2::7")
        assert stats["wide_prefix"]["network"] == "2001:db8:1::/48"
        assert stats["wide_prefix"]["premium"] == {"used": 4, "limit": 30}


class TestInit:
    def test_init_wires_client_and_limits(self):
        fake = MagicMock()
        with patch("api.services.tile_usage.get_redis_client", return_value=fake):
            t = TileUsageTracker()
        assert t.redis_client is fake
        assert "global_premium" in t.limits


class TestGetTrackerSingleton:
    def test_returns_same_instance(self):
        tile_usage._tracker = None
        with patch.object(TileUsageTracker, "__init__", lambda self: None):
            first = get_tile_usage_tracker()
            second = get_tile_usage_tracker()
        assert first is second
        tile_usage._tracker = None
