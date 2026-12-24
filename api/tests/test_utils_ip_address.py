"""Tests for IP address utilities."""

from unittest.mock import Mock

from api.utils.ip_address import (
    get_client_ip,
    get_client_ip_for_storage,
    get_client_ip_normalized,
    normalize_ip_for_storage,
    rate_limit_ip_bucket,
    rate_limit_ip_wide_bucket,
)


class TestNormalizeIpForStorage:
    """Tests for normalize_ip_for_storage function."""

    def test_ipv4_address(self):
        """IPv4 addresses are returned unchanged."""
        assert normalize_ip_for_storage("192.168.1.1") == "192.168.1.1"

    def test_ipv4_max_length(self):
        """IPv4 addresses fit within 15 chars."""
        result = normalize_ip_for_storage("255.255.255.255")
        assert result == "255.255.255.255"
        assert len(result) <= 15

    def test_ipv4_mapped_ipv6(self):
        """IPv4-mapped IPv6 addresses extract the IPv4 portion."""
        assert normalize_ip_for_storage("::ffff:192.168.1.1") == "192.168.1.1"

    def test_pure_ipv6_truncated(self):
        """Pure IPv6 addresses are truncated with marker."""
        result = normalize_ip_for_storage("2001:0db8:85a3::8a2e:0370:7334")
        assert len(result) <= 15
        assert result.endswith(":")  # Truncation marker

    def test_short_ipv6(self):
        """Short IPv6 addresses that fit are returned as-is."""
        # ::1 compresses to "::1" which is 3 chars
        result = normalize_ip_for_storage("::1")
        assert result == "::1"
        assert len(result) <= 15

    def test_empty_string(self):
        """Empty string returns empty string."""
        assert normalize_ip_for_storage("") == ""

    def test_unknown_string(self):
        """'unknown' string is handled."""
        assert normalize_ip_for_storage("unknown") == "unknown"

    def test_invalid_ip_short(self):
        """Invalid IP strings within length are returned as-is."""
        assert normalize_ip_for_storage("not-an-ip") == "not-an-ip"

    def test_invalid_ip_long(self):
        """Invalid IP strings exceeding length are truncated with ellipsis."""
        result = normalize_ip_for_storage("this-is-not-a-valid-ip-address")
        assert len(result) <= 15
        assert result.endswith("…")

    def test_custom_max_length(self):
        """Custom max_length is respected for invalid strings."""
        # IPv4 addresses don't get truncated (they're always <= 15 chars)
        # But invalid strings do respect max_length
        result = normalize_ip_for_storage("this-is-invalid", max_length=10)
        assert len(result) <= 10
        assert result.endswith("…")


class TestGetClientIpNormalized:
    """Tests for get_client_ip_normalized convenience wrapper."""

    def test_ipv4(self):
        """IPv4 addresses work through the wrapper."""
        assert get_client_ip_normalized("10.0.0.1") == "10.0.0.1"

    def test_ipv6_mapped(self):
        """IPv4-mapped IPv6 addresses work through the wrapper."""
        assert get_client_ip_normalized("::ffff:10.0.0.1") == "10.0.0.1"

    def test_empty(self):
        """Empty string works through the wrapper."""
        assert get_client_ip_normalized("") == ""


class TestGetClientIp:
    """Per-IP limits must key on a client IP the client cannot forge."""

    @staticmethod
    def _request(headers, host="10.0.0.5"):
        request = Mock()
        request.headers = headers
        request.client = Mock(host=host)
        return request

    def test_uses_cf_connecting_ip(self):
        request = self._request({"cf-connecting-ip": "203.0.113.7"})
        assert get_client_ip(request) == "203.0.113.7"

    def test_ignores_spoofed_x_forwarded_for(self):
        request = self._request(
            {
                "x-forwarded-for": "1.2.3.4, 203.0.113.7",
                "cf-connecting-ip": "203.0.113.7",
            }
        )
        assert get_client_ip(request) == "203.0.113.7"

    def test_x_forwarded_for_alone_falls_back_to_peer(self):
        request = self._request({"x-forwarded-for": "1.2.3.4"})
        assert get_client_ip(request) == "10.0.0.5"

    def test_x_real_ip_ignored(self):
        request = self._request({"x-real-ip": "1.2.3.4"})
        assert get_client_ip(request) == "10.0.0.5"

    def test_malformed_cf_connecting_ip_falls_back_to_peer(self):
        request = self._request({"cf-connecting-ip": "not-an-ip, 1.2.3.4"})
        assert get_client_ip(request) == "10.0.0.5"

    def test_ipv6_cf_connecting_ip(self):
        request = self._request({"cf-connecting-ip": "2001:db8::1"})
        assert get_client_ip(request) == "2001:db8::1"

    def test_for_storage_normalises_to_fit_varchar15(self):
        request = self._request(
            {"cf-connecting-ip": "2001:db8:85a3:1234:5678:8a2e:370:7334"}
        )
        stored = get_client_ip_for_storage(request)
        assert len(stored) <= 15
        assert stored.startswith("2001:db8:85a3")

    def test_for_storage_ipv4(self):
        request = self._request({"cf-connecting-ip": "203.0.113.7"})
        assert get_client_ip_for_storage(request) == "203.0.113.7"

    def test_no_client_returns_unknown(self):
        request = self._request({})
        request.client = None
        assert get_client_ip(request) == "unknown"


class TestRateLimitIpBucket:
    """IPv6 clients share one per-IP quota across their /64."""

    def test_ipv4_unchanged(self):
        assert rate_limit_ip_bucket("203.0.113.7") == "203.0.113.7"

    def test_ipv6_reduced_to_64(self):
        assert (
            rate_limit_ip_bucket("2001:db8:1:2:aaaa:bbbb:cccc:dddd")
            == "2001:db8:1:2::/64"
        )

    def test_addresses_in_one_64_share_a_bucket(self):
        a = rate_limit_ip_bucket("2001:db8:1:2::1")
        b = rate_limit_ip_bucket("2001:db8:1:2:ffff:ffff:ffff:ffff")
        assert a == b

    def test_neighbouring_64s_are_separate(self):
        assert rate_limit_ip_bucket("2001:db8:1:2::1") != rate_limit_ip_bucket(
            "2001:db8:1:3::1"
        )

    def test_ipv4_mapped_ipv6_uses_ipv4(self):
        assert rate_limit_ip_bucket("::ffff:203.0.113.7") == "203.0.113.7"

    def test_unparseable_returned_unchanged(self):
        assert rate_limit_ip_bucket("unknown") == "unknown"


class TestRateLimitIpWideBucket:
    """Audit run-3 #63: an IPv6 /48 is also capped as a whole."""

    def test_ipv6_reduced_to_48(self):
        assert (
            rate_limit_ip_wide_bucket("2001:db8:1:2:aaaa:bbbb:cccc:dddd")
            == "2001:db8:1::/48"
        )

    def test_64s_in_one_48_share_a_bucket(self):
        assert rate_limit_ip_wide_bucket(
            "2001:db8:1:0::1"
        ) == rate_limit_ip_wide_bucket("2001:db8:1:ffff::1")

    def test_neighbouring_48s_are_separate(self):
        assert rate_limit_ip_wide_bucket("2001:db8:1::1") != rate_limit_ip_wide_bucket(
            "2001:db8:2::1"
        )

    def test_ipv4_has_no_wide_bucket(self):
        assert rate_limit_ip_wide_bucket("203.0.113.7") is None

    def test_ipv4_mapped_ipv6_has_no_wide_bucket(self):
        assert rate_limit_ip_wide_bucket("::ffff:203.0.113.7") is None

    def test_unparseable_has_no_wide_bucket(self):
        assert rate_limit_ip_wide_bucket("unknown") is None
