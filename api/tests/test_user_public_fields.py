"""
The public user routes must not reveal a member's Auth0 user ID; only /me may.
"""

import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.core.config import settings


def _member(make_user):
    suffix = uuid.uuid4().hex[:8]
    return make_user(unique_suffix=suffix, auth0_user_id=f"auth0|public_{suffix}")


def test_get_user_omits_auth0_user_id(client: TestClient, make_user):
    user = _member(make_user)

    res = client.get(f"{settings.API_V1_STR}/users/{user.id}?include=stats")

    assert res.status_code == 200
    data = res.json()
    assert data["id"] == user.id
    assert "auth0_user_id" not in data
    assert user.auth0_user_id not in res.text


def test_list_users_omits_auth0_user_id(client: TestClient, make_user):
    user = _member(make_user)

    res = client.get(f"{settings.API_V1_STR}/users?name={user.name}&include=stats")

    assert res.status_code == 200
    items = res.json()["items"]
    assert [item["id"] for item in items] == [user.id]
    assert "auth0_user_id" not in items[0]
    assert user.auth0_user_id not in res.text


def test_me_still_returns_auth0_user_id(client: TestClient, make_user):
    user = _member(make_user)

    with patch("api.api.deps.auth0_validator.validate_auth0_token") as mock:
        mock.return_value = {
            "token_type": "auth0",
            "auth0_user_id": user.auth0_user_id,
            "sub": user.auth0_user_id,
            "scope": "api:read",
        }
        res = client.get(
            f"{settings.API_V1_STR}/users/me",
            headers={"Authorization": "Bearer mock_token"},
        )

    assert res.status_code == 200
    assert res.json()["auth0_user_id"] == user.auth0_user_id
