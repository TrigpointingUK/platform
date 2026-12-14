"""
Tests for POST /v1/admin/merge-users and its Auth0 email synchronisation.
"""

import uuid
from typing import Dict
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import api.api.v1.endpoints.admin as admin_endpoints
from api.models.user import User


def _admin_headers(admin_user: User) -> Dict[str, str]:
    return {"Authorization": f"Bearer admin-token-{admin_user.id}"}


@pytest.fixture
def admin_user(make_user) -> User:
    suffix = uuid.uuid4().hex[:8]
    return make_user(name=f"mergeadmin_{suffix}", auth0_user_id=f"auth0|adm_{suffix}")


@pytest.fixture
def admin_auth_patch(admin_user: User):
    payload = {
        "token_type": "auth0",
        "auth0_user_id": str(admin_user.auth0_user_id),
        "sub": str(admin_user.auth0_user_id),
        "scope": "openid profile api:write api:admin",
    }
    with patch("api.api.deps.auth0_validator.validate_auth0_token") as mock:
        mock.return_value = payload
        yield mock


def _merge_with_auth0_profile(
    client: TestClient, admin_user: User, target: User, source: User, profile: dict
):
    # Replace the whole service: without Auth0 config (as in CI) it is a
    # DisabledAuth0Service, which lacks some of the methods the merge calls.
    service = MagicMock()
    service.find_user_by_auth0_id.return_value = profile
    service.update_user_profile.return_value = True
    service.update_user_app_metadata.return_value = True
    with patch.object(admin_endpoints, "auth0_service", service):
        return client.post(
            "/v1/admin/merge-users",
            json={
                "target_user_id": target.id,
                "source_user_id": source.id,
                "dry_run": False,
            },
            headers=_admin_headers(admin_user),
        )


def test_unverified_auth0_email_resets_email_valid(
    db: Session, client: TestClient, make_user, admin_user: User, admin_auth_patch
):
    """
    A verified legacy target that adopts an unverified Auth0 address must not
    keep email_valid='Y', or archive mail would go to an unproven inbox.
    """
    suffix = uuid.uuid4().hex[:8]
    target = make_user(
        name=f"legacy_{suffix}", email=f"legacy_{suffix}@example.com", email_valid="Y"
    )
    source = make_user(
        name=f"signup_{suffix}",
        email=f"signup_{suffix}@example.com",
        email_valid="N",
        auth0_user_id=f"auth0|signup_{suffix}",
    )

    response = _merge_with_auth0_profile(
        client,
        admin_user,
        target,
        source,
        {"email": f"signup_{suffix}@example.com", "email_verified": False},
    )

    assert response.status_code == 200, response.text
    assert response.json()["auth0_updated"] is True
    db.refresh(target)
    assert target.auth0_user_id == f"auth0|signup_{suffix}"
    assert target.email == f"signup_{suffix}@example.com"
    assert target.email_valid == "N"


def test_verified_auth0_email_sets_email_valid(
    db: Session, client: TestClient, make_user, admin_user: User, admin_auth_patch
):
    suffix = uuid.uuid4().hex[:8]
    target = make_user(
        name=f"legacy_{suffix}", email=f"legacy_{suffix}@example.com", email_valid="N"
    )
    source = make_user(
        name=f"signup_{suffix}",
        email=f"signup_{suffix}@example.com",
        auth0_user_id=f"auth0|signup_{suffix}",
    )

    response = _merge_with_auth0_profile(
        client,
        admin_user,
        target,
        source,
        {"email": f"signup_{suffix}@example.com", "email_verified": True},
    )

    assert response.status_code == 200, response.text
    db.refresh(target)
    assert target.email == f"signup_{suffix}@example.com"
    assert target.email_valid == "Y"
