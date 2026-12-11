"""
Authorisation tests for the admin cache endpoints.

Both routes once used ``Depends(require_admin)`` without calling the factory,
so FastAPI injected the inner function as the "user" and ran no check at all.
"""

from unittest.mock import MagicMock, patch

import pytest

CACHE_ROUTES = [
    ("get", "/v1/admin/cache/stats"),
    ("delete", "/v1/admin/cache/trigs/export"),
]


@pytest.mark.parametrize("method,path", CACHE_ROUTES)
def test_admin_cache_route_rejects_anonymous(client, method, path):
    with (
        patch("api.api.v1.endpoints.admin.get_redis_client") as redis_client,
        patch("api.api.v1.endpoints.admin.invalidate_patterns") as invalidate,
    ):
        response = getattr(client, method)(path)

    assert response.status_code == 401
    redis_client.assert_not_called()
    invalidate.assert_not_called()


@pytest.mark.parametrize("method,path", CACHE_ROUTES)
def test_admin_cache_route_rejects_member_without_admin_scope(
    client, test_user, method, path
):
    with (
        patch("api.api.v1.endpoints.admin.get_redis_client") as redis_client,
        patch("api.api.v1.endpoints.admin.invalidate_patterns") as invalidate,
    ):
        response = getattr(client, method)(
            path, headers={"Authorization": f"Bearer auth0_user_{test_user.id}"}
        )

    assert response.status_code == 403
    redis_client.assert_not_called()
    invalidate.assert_not_called()


def test_admin_cache_stats_allows_admin(client, test_user):
    redis = MagicMock()
    redis.info.return_value = {"redis_version": "8.0", "db0": {"keys": 3}}
    redis.keys.return_value = ["a", "b"]

    with patch("api.api.v1.endpoints.admin.get_redis_client", return_value=redis):
        response = client.get(
            "/v1/admin/cache/stats", headers={"Authorization": "Bearer auth0_admin"}
        )

    assert response.status_code == 200
    assert response.json()["app_env_keys_count"] == 2


def test_admin_clear_export_cache_allows_admin(client, test_user):
    with patch(
        "api.api.v1.endpoints.admin.invalidate_patterns", return_value=4
    ) as invalidate:
        response = client.delete(
            "/v1/admin/cache/trigs/export",
            headers={"Authorization": "Bearer auth0_admin"},
        )

    assert response.status_code == 200
    assert response.json()["deleted_count"] == 4
    invalidate.assert_called_once_with(["trigs:export:*"])
