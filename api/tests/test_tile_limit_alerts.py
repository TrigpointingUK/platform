"""
Tile limit breach alerts: one email per client a day, at most five a day in all.

IPv6 clients are counted per /64 (and per /48) for the limits, so the alert
dedupes per /64 (or /48) too.
"""

from unittest.mock import MagicMock, patch

import pytest
from redis.exceptions import RedisError

from api.services import tile_usage
from api.services.tile_usage import (
    ALERT_WINDOW_SECONDS,
    IP_BREACH_EMAILS_PER_DAY,
    TileUsageTracker,
)
from api.services.tile_usage import _send_ip_breach_email as real_send_ip_breach_email
from api.tests.tile_helpers import FakeRedis

PREMIUM = ("Outdoor_3857", 20, False)


@pytest.fixture
def tracker():
    with patch.object(TileUsageTracker, "__init__", lambda self: None):
        t = TileUsageTracker()
    t.redis_client = FakeRedis()
    t.limits = {
        "global_premium": 1000,
        "global_free": 1000,
        "per_ip_premium": 10,
        "per_ip_free": 10,
        "per_wide_prefix_premium": 100,
        "per_wide_prefix_free": 100,
    }
    return t


@pytest.fixture
def send():
    with patch.object(tile_usage, "_send_ip_breach_email") as mock:
        yield mock


def _exhaust(tracker, ip, tile_type="premium"):
    tracker.redis_client.data[tracker._ip_key(ip, tile_type)] = str(
        tracker.limits[f"per_ip_{tile_type}"]
    )


def test_breach_emails_once_per_client(tracker, send):
    _exhaust(tracker, "198.51.100.1")

    for _ in range(3):
        allowed, _msg = tracker.consume(*PREMIUM, "198.51.100.1")
        assert allowed is False

    send.assert_called_once()
    kwargs = send.call_args.kwargs
    assert kwargs["bucket"] == "198.51.100.1"
    assert kwargs["tile_type"] == "premium"
    assert kwargs["source"] == "map tile proxy"
    assert kwargs["sent"] == 1


def test_ipv6_addresses_in_one_64_are_one_client(tracker, send):
    _exhaust(tracker, "2001:db8:1:2::1")

    tracker.consume(*PREMIUM, "2001:db8:1:2::1")
    tracker.consume(*PREMIUM, "2001:db8:1:2:ffff::9")

    send.assert_called_once()
    assert send.call_args.kwargs["bucket"] == "2001:db8:1:2::/64"


def test_at_most_five_emails_a_day(tracker, send):
    for i in range(IP_BREACH_EMAILS_PER_DAY + 3):
        ip = f"198.51.100.{i + 1}"
        _exhaust(tracker, ip)
        tracker.consume(*PREMIUM, ip)

    assert send.call_count == IP_BREACH_EMAILS_PER_DAY
    sent_keys = [k for k in tracker.redis_client.data if k.endswith(":alerts:sent")]
    assert len(sent_keys) == 1
    assert tracker.redis_client.ttl[sent_keys[0]] == ALERT_WINDOW_SECONDS
    alert_keys = [k for k in tracker.redis_client.data if ":alerts:ip:" in k]
    assert all(tracker.redis_client.ttl[k] == ALERT_WINDOW_SECONDS for k in alert_keys)


def test_global_breach_alone_does_not_email(tracker, send):
    tracker.redis_client.data[tracker._get_key("total:premium")] = "1000"

    allowed, msg = tracker.consume(*PREMIUM, "198.51.100.1")

    assert allowed is False
    assert "Global" in msg
    send.assert_not_called()


def test_opengraph_source_is_reported(tracker, send):
    _exhaust(tracker, "198.51.100.1")

    tracker.consume(*PREMIUM, "198.51.100.1", source="OpenGraph card")

    assert send.call_args.kwargs["source"] == "OpenGraph card"


def test_redis_failure_still_refuses_and_sends_nothing(tracker, send):
    _exhaust(tracker, "198.51.100.1")
    tracker.redis_client.set = MagicMock(side_effect=RedisError("down"))

    allowed, _msg = tracker.consume(*PREMIUM, "198.51.100.1")

    assert allowed is False
    send.assert_not_called()


@patch.object(tile_usage.settings, "ENVIRONMENT", "staging")
@patch.object(tile_usage.settings, "OPS_EMAIL", "ops@example.test")
def test_email_names_the_64_and_says_when_alerts_stop():
    with patch(
        "api.services.email_service.email_service.send_contact_email",
        return_value=True,
    ) as mock_email:
        real_send_ip_breach_email(
            bucket="2001:db8:1:2::/64",
            tile_type="premium",
            count=10,
            limit=10,
            source="OpenGraph card",
            sent=IP_BREACH_EMAILS_PER_DAY,
        )

    kwargs = mock_email.call_args.kwargs
    assert kwargs["to_email"] == "ops@example.test"
    assert kwargs["subject"] == "[staging] Tile limit breached by 2001:db8:1:2::/64"
    body = kwargs["message"]
    assert "counted per /64" in body
    assert "OpenGraph card" in body
    assert f"alert {IP_BREACH_EMAILS_PER_DAY} of at most" in body
    assert "tile_limit_alert_suppressed" in body


@patch.object(tile_usage.settings, "ENVIRONMENT", "production")
@patch.object(tile_usage.settings, "OPS_EMAIL", "ops@example.test")
def test_email_for_a_48_says_its_64s_count_together():
    with patch(
        "api.services.email_service.email_service.send_contact_email",
        return_value=True,
    ) as mock_email:
        real_send_ip_breach_email(
            bucket="2001:db8:1::/48",
            tile_type="free",
            count=100,
            limit=100,
            source="map tile proxy",
            sent=1,
        )

    kwargs = mock_email.call_args.kwargs
    assert kwargs["subject"] == "Tile limit breached by 2001:db8:1::/48"
    body = kwargs["message"]
    assert "weekly per-/48 free OS tile limit" in body
    assert "every /64 in this network counted together" in body
