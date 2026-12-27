"""
Tests for OS tile proxy endpoint and usage tracking.
"""

from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from api.core.config import settings
from api.main import app
from api.services.tile_usage import TileUsageTracker, is_premium_tile
from api.tests.tile_helpers import FakeRedis


class TestPremiumTileClassification:
    """Test premium tile classification logic."""

    def test_cached_tiles_always_free(self):
        """Cached tiles are always free regardless of layer or zoom."""
        assert is_premium_tile("Outdoor_3857", 20, True) is False
        assert is_premium_tile("Light_3857", 20, True) is False
        assert is_premium_tile("Leisure_27700", 10, True) is False

    def test_outdoor_premium_above_zoom_16(self):
        """Outdoor_3857 tiles are premium above zoom 16."""
        assert is_premium_tile("Outdoor_3857", 16, False) is False
        assert is_premium_tile("Outdoor_3857", 17, False) is True
        assert is_premium_tile("Outdoor_3857", 20, False) is True

    def test_light_premium_above_zoom_16(self):
        """Light_3857 tiles are premium above zoom 16."""
        assert is_premium_tile("Light_3857", 16, False) is False
        assert is_premium_tile("Light_3857", 17, False) is True
        assert is_premium_tile("Light_3857", 20, False) is True

    def test_leisure_premium_above_zoom_5(self):
        """Leisure_27700 tiles are premium above zoom 5."""
        assert is_premium_tile("Leisure_27700", 5, False) is False
        assert is_premium_tile("Leisure_27700", 6, False) is True
        assert is_premium_tile("Leisure_27700", 10, False) is True

    def test_low_zoom_always_free(self):
        """Low zoom tiles are free for all layers."""
        assert is_premium_tile("Outdoor_3857", 10, False) is False
        assert is_premium_tile("Light_3857", 10, False) is False
        assert is_premium_tile("Leisure_27700", 3, False) is False


class TestTileUsageTracker:
    """Test tile usage tracking and limit enforcement with production limits."""

    @pytest.fixture
    def redis(self):
        """In-memory Redis behind a real TileUsageTracker."""
        fake = FakeRedis()
        with (
            patch("api.services.tile_usage.get_redis_client", return_value=fake),
            patch.object(settings, "ENVIRONMENT", "production"),
        ):
            yield fake

    def test_consume_allows_when_under_limit(self, redis):
        """Consume allows a request under all limits."""
        tracker = TileUsageTracker()
        allowed, error = tracker.consume("Outdoor_3857", 17, False, "1.2.3.4")

        assert allowed is True
        assert error is None

    def test_consume_blocks_when_global_exceeded(self, redis):
        """Consume refuses when the global limit is used up."""
        tracker = TileUsageTracker()
        redis.data[tracker._get_key("total:premium")] = "7000000"  # At limit

        allowed, error = tracker.consume("Outdoor_3857", 17, False, "1.2.3.4")

        assert allowed is False
        assert "Global premium tile limit exceeded" in error

    def test_consume_blocks_when_ip_exceeded(self, redis):
        """Consume refuses when the per-IP limit is used up."""
        tracker = TileUsageTracker()
        redis.data[tracker._ip_key("1.2.3.4", "premium")] = "70000"  # 1% of 7M

        allowed, error = tracker.consume("Outdoor_3857", 17, False, "1.2.3.4")

        assert allowed is False
        assert "IP address premium tile limit exceeded" in error

    def test_consume_increments_counters(self, redis):
        """Consume counts the tile against the global and IP counters."""
        tracker = TileUsageTracker()
        tracker.consume("Outdoor_3857", 17, False, "1.2.3.4")

        assert sorted(k.split(":weekly:")[1].split(":", 1)[1] for k in redis.data) == [
            "ip:1.2.3.4:premium",
            "total:premium",
        ]


class TestTileProxyEndpoint:
    """Test tile proxy API endpoint."""

    @pytest.fixture
    def client(self):
        """Test client."""
        return TestClient(app)

    @pytest.fixture
    def mock_os_api(self):
        """Mock OS Maps API responses."""
        with patch("httpx.AsyncClient") as mock:
            yield mock

    @pytest.fixture
    def mock_tracker(self):
        """Mock tile usage tracker."""
        with patch("api.api.v1.endpoints.tiles.get_tile_usage_tracker") as mock:
            tracker = Mock()
            tracker.consume.return_value = (True, None)
            mock.return_value = tracker
            yield tracker

    def test_invalid_layer_returns_400(self, client, mock_tracker):
        """Invalid layer returns 400 Bad Request."""
        response = client.get("/v1/tiles/os/InvalidLayer/10/100/200.png")
        assert response.status_code == 400
        assert "Invalid layer" in response.json()["detail"]

    def test_limit_exceeded_returns_429(self, client, mock_tracker):
        """Rate limit exceeded returns 429 Too Many Requests."""
        mock_tracker.consume.return_value = (
            False,
            "Global premium tile limit exceeded for this week",
        )

        # A key must be set: without one the endpoint answers 500 before counting
        with patch("api.api.v1.endpoints.tiles.settings.OS_API_KEY", "k"):
            response = client.get("/v1/tiles/os/Outdoor_3857/17/64000/40000.png")
        assert response.status_code == 429
        assert "limit exceeded" in response.json()["detail"]

    @patch("api.api.v1.endpoints.tiles.Path.exists")
    def test_cached_tile_served_from_efs(self, mock_exists, client, mock_tracker):
        """Cached tiles are served from EFS with appropriate headers."""
        mock_exists.return_value = True

        # Mock file reading
        with patch("builtins.open", create=True) as mock_open:
            mock_open.return_value.__enter__.return_value.read.return_value = (
                b"fake_png_data"
            )

            response = client.get("/v1/tiles/os/Outdoor_3857/10/500/320.png")

            assert response.status_code == 200
            assert response.headers["content-type"] == "image/png"
            assert response.headers["x-tile-source"] == "cache"
            assert response.headers["x-tile-type"] == "free"
            assert "max-age=31536000" in response.headers["cache-control"]
            assert response.headers["vary"] == "Origin"  # Required for CORS caching

    @pytest.fixture
    def as_user(self):
        """Override get_current_user with a stub carrying the given scopes."""
        from types import SimpleNamespace

        from api.api.deps import get_current_user

        def _set(scope: str):
            user = SimpleNamespace(id=1, _token_payload={"scope": scope})
            app.dependency_overrides[get_current_user] = lambda: user

        yield _set
        app.dependency_overrides.pop(get_current_user, None)

    def test_usage_endpoint_rejects_non_admin(self, client, mock_tracker, as_user):
        """Signed-in members without api:admin cannot read usage stats."""
        as_user("api:write")

        response = client.get("/v1/tiles/os/usage")

        assert response.status_code == 403
        mock_tracker.get_usage_stats.assert_not_called()

    def test_usage_endpoint_allows_admin(self, client, mock_tracker, as_user):
        """Admins can read usage stats."""
        as_user("api:write api:admin")
        mock_tracker.get_usage_stats.return_value = {"global": {}}

        response = client.get("/v1/tiles/os/usage")

        assert response.status_code == 200
        assert response.json() == {"global": {}}


@pytest.mark.integration
class TestTileProxyIntegration:
    """Integration tests for tile proxy (requires Redis)."""

    @pytest.fixture
    def client(self):
        """Test client."""
        return TestClient(app)

    def test_usage_endpoint_requires_auth(self, client):
        """Usage endpoint requires authentication."""
        response = client.get("/v1/tiles/os/usage")
        assert response.status_code == 401


class TestOsApiKeyHandling:
    """The OS key goes in the `key` header and never into a URL or a log line."""

    KEY = "test-os-key-0123456789"

    @pytest.fixture
    def upstream(self, tmp_path):
        """Uncached tile, limits pass, and a stub httpx client for OS."""
        import httpx

        tracker = Mock()
        tracker.consume.return_value = (True, None)
        client = Mock()

        def _respond(status: int):
            async def _get(url, headers=None):
                request = httpx.Request("GET", url, headers=headers)
                return httpx.Response(status, content=b"png", request=request)

            client.get = Mock(side_effect=_get)
            return client

        with (
            patch("api.api.v1.endpoints.tiles.settings.TILE_CACHE_DIR", str(tmp_path)),
            patch("api.api.v1.endpoints.tiles.settings.OS_API_KEY", self.KEY),
            patch(
                "api.api.v1.endpoints.tiles.get_tile_usage_tracker",
                return_value=tracker,
            ),
            patch("api.api.v1.endpoints.tiles.get_http_client", return_value=client),
        ):
            yield _respond

    def test_key_sent_as_header_not_in_url(self, upstream):
        client = upstream(200)

        response = TestClient(app).get("/v1/tiles/os/Outdoor_3857/10/500/320.png")

        assert response.status_code == 200
        url = client.get.call_args.args[0]
        assert url == "https://api.os.uk/maps/raster/v1/zxy/Outdoor_3857/10/500/320.png"
        assert self.KEY not in url
        assert client.get.call_args.kwargs["headers"] == {"key": self.KEY}

    def test_upstream_error_does_not_log_key(self, upstream, caplog):
        upstream(400)

        with caplog.at_level("DEBUG"):
            response = TestClient(app).get("/v1/tiles/os/Outdoor_3857/7/64/40.png")

        assert response.status_code == 502
        assert "OS API returned error 400" in caplog.text
        assert self.KEY not in caplog.text

    def test_httpx_request_log_is_quietened(self):
        import logging

        from api.core.logging import setup_logging

        setup_logging("INFO")

        assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
        assert logging.getLogger("httpcore").getEffectiveLevel() >= logging.WARNING


class TestTileLimitsAtTheEndpoint:
    """#27/#28 and #25/#47/#48 through the real endpoint and tracker."""

    @pytest.fixture
    def env(self, tmp_path):
        """Real tracker on an in-memory Redis, a tmp cache and a stub OS client."""
        import httpx

        redis = FakeRedis()
        with patch("api.services.tile_usage.get_redis_client", return_value=redis):
            tracker = TileUsageTracker()
        tracker.limits = {
            "global_premium": 100,
            "global_free": 100,
            "per_ip_premium": 3,
            "per_ip_free": 3,
            "per_wide_prefix_premium": 30,
            "per_wide_prefix_free": 30,
        }
        state = {"status": 200, "counts_at_fetch": []}
        client = Mock()

        async def _get(url, headers=None):
            state["counts_at_fetch"].append(
                redis.count(tracker._get_key("total:premium"))
            )
            request = httpx.Request("GET", url, headers=headers)
            return httpx.Response(state["status"], content=b"png", request=request)

        client.get = Mock(side_effect=_get)

        with (
            patch("api.api.v1.endpoints.tiles.settings.TILE_CACHE_DIR", str(tmp_path)),
            patch("api.api.v1.endpoints.tiles.settings.OS_API_KEY", "k"),
            patch(
                "api.api.v1.endpoints.tiles.get_tile_usage_tracker",
                return_value=tracker,
            ),
            patch("api.api.v1.endpoints.tiles.get_http_client", return_value=client),
            patch("api.services.tile_usage._send_ip_breach_email"),
        ):
            yield SimpleNamespace(
                tracker=tracker,
                redis=redis,
                client=client,
                state=state,
                cache=tmp_path,
                http=TestClient(app),
            )

    def _cache(self, env, layer, z, x, y):
        path = env.cache / layer / str(z) / str(x) / f"{y}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"cached")
        return path

    @pytest.mark.parametrize(
        "tile",
        [
            "Outdoor_3857/7/65/40",  # PLATFORM-API-5, east edge
            "Outdoor_3857/7/63/35",  # north edge
            "Outdoor_3857/7/59/40",
            "Outdoor_3857/7/63/44",
            "Outdoor_3857/6/31/20",
            "Light_3857/21/1000000/640000",
            "Light_3857/8/130/71",
            "Leisure_27700/0/-1/0",
            "Leisure_27700/9/2542/0",
            "Leisure_27700/10/1/2",
        ],
    )
    def test_outside_coverage_skips_cache_quota_and_os(self, env, tile):
        with patch("api.api.v1.endpoints.tiles._read_and_check_limit") as lookup:
            response = env.http.get(f"/v1/tiles/os/{tile}.png")

        assert response.status_code == 404
        lookup.assert_not_called()
        assert not env.redis.data
        env.client.get.assert_not_called()

    @pytest.mark.parametrize(
        "tile",
        [
            "Outdoor_3857/7/60/36",
            "Outdoor_3857/7/64/43",
            "Light_3857/8/129/71",
            "Outdoor_3857/20/530532/357745",
            "Leisure_27700/0/0/0",
            "Leisure_27700/9/2541/3072",
        ],
    )
    def test_coverage_includes_edge_tiles(self, env, tile):
        response = env.http.get(f"/v1/tiles/os/{tile}.png")

        assert response.status_code == 200
        env.client.get.assert_called_once()

    def test_cached_tile_over_free_limit_is_refused_not_fetched(self, env):
        """#27/#28: the 429 on a cached tile is not turned into a paid fetch."""
        self._cache(env, "Leisure_27700", 8, 1, 2)
        env.redis.data[env.tracker._get_key("total:free")] = "100"

        response = env.http.get("/v1/tiles/os/Leisure_27700/8/1/2.png")

        assert response.status_code == 429
        assert "Global free" in response.json()["detail"]
        env.client.get.assert_not_called()
        assert env.redis.count(env.tracker._get_key("total:premium")) == 0

    def test_cached_tile_is_served_and_counted_free(self, env):
        self._cache(env, "Leisure_27700", 8, 1, 2)

        response = env.http.get("/v1/tiles/os/Leisure_27700/8/1/2.png")

        assert response.status_code == 200
        assert response.content == b"cached"
        assert response.headers["x-tile-source"] == "cache"
        env.client.get.assert_not_called()
        assert env.redis.count(env.tracker._get_key("total:free")) == 1

    def test_unreadable_cache_entry_falls_through_to_os(self, env):
        """A cache read error (not a limit) still fetches from OS."""
        (env.cache / "Leisure_27700" / "8" / "1" / "2.png").mkdir(parents=True)

        response = env.http.get("/v1/tiles/os/Leisure_27700/8/1/2.png")

        assert response.status_code == 200
        assert response.headers["x-tile-source"] == "os-api"
        env.client.get.assert_called_once()

    def test_fetch_is_counted_before_it_is_made(self, env):
        """#25/#47/#48: requests in flight cannot all pass the same check."""
        response = env.http.get("/v1/tiles/os/Leisure_27700/8/1/2.png")

        assert response.status_code == 200
        assert env.state["counts_at_fetch"] == [1]

    def test_failed_fetches_stay_counted(self, env):
        """A failing upstream cannot be retried past the per-IP limit."""
        env.state["status"] = 503

        statuses = [
            env.http.get(f"/v1/tiles/os/Leisure_27700/8/1/{y}.png").status_code
            for y in range(5)
        ]

        assert statuses == [502, 502, 502, 429, 429]
        assert env.client.get.call_count == 3
        assert env.redis.count(env.tracker._get_key("total:premium")) == 3
