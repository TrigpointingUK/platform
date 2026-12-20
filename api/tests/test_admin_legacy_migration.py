"""
Tests for admin-driven legacy user migration endpoints.
"""

from typing import Dict
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import api.api.v1.endpoints.admin as admin_endpoints
from api.models.user import User
from api.services.auth0_service import Auth0EmailAlreadyExistsError


def _create_user(
    db: Session,
    *,
    username: str,
    email: str,
    email_valid: str = "N",
    auth0_user_id: str | None = None,
) -> User:
    """Create and persist a legacy user for testing."""
    user = User(
        name=username,
        firstname="Test",
        surname="User",
        email=email,
        email_valid=email_valid,
        public_ind="N",
        homepage="",
        about="",
    )
    if auth0_user_id:
        user.auth0_user_id = auth0_user_id  # type: ignore
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _admin_headers(admin_user: User) -> Dict[str, str]:
    """Return headers for an admin-scoped request."""
    return {"Authorization": f"Bearer admin-token-{admin_user.id}"}


@pytest.fixture
def admin_user(db: Session) -> User:
    """Create an admin legacy user record with unique name."""
    import uuid

    unique_name = f"adminuser_{uuid.uuid4().hex[:8]}"
    admin = _create_user(
        db,
        username=unique_name,
        email=f"{unique_name}@example.com",
        email_valid="Y",
    )
    admin.auth0_user_id = f"auth0|{admin.id}"  # type: ignore
    db.commit()
    db.refresh(admin)
    return admin


@pytest.fixture(autouse=True)
def auth0_blocking():
    """Default the old Auth0 account to active and blocking to succeed."""
    with patch.object(
        admin_endpoints.auth0_service,
        "get_user_blocked_state",
        return_value="active",
    ) as mock_state, patch.object(
        admin_endpoints.auth0_service,
        "set_user_blocked",
        return_value=True,
    ) as mock_block:
        yield mock_state, mock_block


@pytest.fixture
def admin_auth_patch(admin_user: User):
    """Patch Auth0 token validation to impersonate an admin-scoped user."""
    payload = {
        "token_type": "auth0",
        "auth0_user_id": f"auth0|{admin_user.id}",
        "sub": f"auth0|{admin_user.id}",
        "scope": "openid profile api:write api:admin",
    }
    with patch("api.api.deps.auth0_validator.validate_auth0_token") as mock:
        mock.return_value = payload
        yield mock


def test_search_returns_matching_users(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch
):
    """Ensure legacy search endpoint returns matching usernames or emails."""
    import uuid

    suffix = uuid.uuid4().hex[:6]
    _create_user(db, username=f"alice_{suffix}", email=f"alice_{suffix}@example.com")
    _create_user(db, username=f"bob_{suffix}", email=f"bob_{suffix}@example.net")

    response = client.get(
        f"/v1/admin/legacy-migration/users?q=alice_{suffix[:3]}",
        headers=_admin_headers(admin_user),
    )

    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) >= 1
    assert any(item["name"] == f"alice_{suffix}" for item in body["items"])
    assert any(item["has_auth0_account"] is False for item in body["items"])


def test_search_requires_two_characters(
    client: TestClient, admin_user: User, admin_auth_patch
):
    """Search endpoint should reject short queries."""
    response = client.get(
        "/v1/admin/legacy-migration/users?q=a ",
        headers=_admin_headers(admin_user),
    )
    assert response.status_code == 400
    assert "at least two" in response.json()["detail"]


def test_migrate_user_success(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch
):
    """Successful migration should update Auth0 mapping and email."""
    import uuid

    suffix = uuid.uuid4().hex[:6]
    target_user = _create_user(
        db, username=f"charlie_{suffix}", email=f"old_{suffix}@example.com"
    )

    with patch.object(
        admin_endpoints.auth0_service,
        "create_user_for_admin_migration",
        return_value={"user_id": f"auth0|charlie_{suffix}"},
    ) as mock_create:
        response = client.post(
            "/v1/admin/legacy-migration/migrate",
            json={"user_id": target_user.id, "email": f"new_{suffix}@example.com"},
            headers=_admin_headers(admin_user),
        )

    assert response.status_code == 200
    body = response.json()
    assert body["auth0_user_id"] == f"auth0|charlie_{suffix}"
    assert f"Hi charlie_{suffix}!" in body["message"]
    assert f'"new_{suffix}@example.com"' in body["message"]

    db.refresh(target_user)
    assert target_user.auth0_user_id == f"auth0|charlie_{suffix}"
    assert target_user.email == f"new_{suffix}@example.com"
    assert target_user.email_valid == "Y"
    mock_create.assert_called_once()


def test_migrate_user_prevent_when_already_migrated(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch
):
    """Migration should fail if the user already has an Auth0 identifier."""
    import uuid

    suffix = uuid.uuid4().hex[:6]
    migrated_user = _create_user(
        db,
        username=f"dan_{suffix}",
        email=f"dan_{suffix}@example.com",
        auth0_user_id="auth0|existing",
        email_valid="Y",
    )

    response = client.post(
        "/v1/admin/legacy-migration/migrate",
        json={"user_id": migrated_user.id, "email": f"dan_{suffix}@example.com"},
        headers=_admin_headers(admin_user),
    )

    assert response.status_code == 400
    assert "already has an Auth0 account" in response.json()["detail"]


def test_migrate_user_email_conflict_in_database(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch
):
    """Migration should fail if another user already owns the email."""
    import uuid

    suffix = uuid.uuid4().hex[:6]
    other_user = _create_user(
        db, username=f"eva_{suffix}", email=f"shared_{suffix}@example.com"
    )
    target_user = _create_user(
        db, username=f"frank_{suffix}", email=f"frank_{suffix}@example.com"
    )

    response = client.post(
        "/v1/admin/legacy-migration/migrate",
        # Differs only in case from the other member's address
        json={"user_id": target_user.id, "email": other_user.email.upper()},
        headers=_admin_headers(admin_user),
    )

    assert response.status_code == 400
    assert "already in use by another user" in response.json()["detail"]


def test_migrate_user_email_conflict_in_auth0(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch
):
    """Migration should fail when Auth0 reports an existing user with the email."""
    import uuid

    suffix = uuid.uuid4().hex[:6]
    target_user = _create_user(
        db, username=f"gail_{suffix}", email=f"gail_{suffix}@example.com"
    )

    with patch.object(
        admin_endpoints.auth0_service,
        "create_user_for_admin_migration",
        side_effect=Auth0EmailAlreadyExistsError(f"gail_{suffix}@example.com"),
    ):
        response = client.post(
            "/v1/admin/legacy-migration/migrate",
            json={"user_id": target_user.id, "email": f"gail_{suffix}@example.com"},
            headers=_admin_headers(admin_user),
        )

    assert response.status_code == 400
    assert "already registered in Auth0" in response.json()["detail"]


def test_migrate_user_missing_auth0_id(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch
):
    """Migration should fail if Auth0 response lacks a user identifier."""
    import uuid

    suffix = uuid.uuid4().hex[:6]
    target_user = _create_user(
        db, username=f"hugh_{suffix}", email=f"hugh_{suffix}@example.com"
    )

    with patch.object(
        admin_endpoints.auth0_service,
        "create_user_for_admin_migration",
        return_value={},
    ):
        response = client.post(
            "/v1/admin/legacy-migration/migrate",
            json={"user_id": target_user.id, "email": f"hugh_{suffix}@example.com"},
            headers=_admin_headers(admin_user),
        )

    assert response.status_code == 502
    assert "did not return a user identifier" in response.json()["detail"]


def test_migrate_user_database_failure_returns_500(
    db: Session,
    client: TestClient,
    admin_user: User,
    admin_auth_patch,
    monkeypatch,
):
    """Migration should return 500 if the database commit fails."""
    import uuid

    suffix = uuid.uuid4().hex[:6]
    target_user = _create_user(
        db, username=f"ivan_{suffix}", email=f"ivan_{suffix}@example.com"
    )
    target_user_id = int(target_user.id)

    def failing_commit(self):
        raise RuntimeError("db commit failed")

    monkeypatch.setattr(Session, "commit", failing_commit, raising=False)

    with patch.object(
        admin_endpoints.auth0_service,
        "create_user_for_admin_migration",
        return_value={"user_id": f"auth0|ivan_{suffix}"},
    ), patch.object(
        admin_endpoints.auth0_service,
        "delete_user",
        return_value=True,
    ) as mock_delete:
        response = client.post(
            "/v1/admin/legacy-migration/migrate",
            json={"user_id": target_user_id, "email": f"ivan_{suffix}_new@example.com"},
            headers=_admin_headers(admin_user),
        )

    assert response.status_code == 500
    assert "Failed to persist Auth0 migration details" in response.json()["detail"]
    mock_delete.assert_called_once_with(f"auth0|ivan_{suffix}")

    db.expire_all()
    refreshed = db.get(User, target_user_id)
    assert refreshed is None or refreshed.auth0_user_id is None


def test_reissue_email_success(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch
):
    """Re-issue should swap Auth0 mapping, update email, and delete old Auth0 account."""
    import uuid

    suffix = uuid.uuid4().hex[:6]
    target_user = _create_user(
        db,
        username=f"jess_{suffix}",
        email=f"old_{suffix}@example.com",
        auth0_user_id="auth0|old-id",
        email_valid="Y",
    )

    with patch.object(
        admin_endpoints.auth0_service,
        "create_user_for_admin_migration",
        return_value={"user_id": "auth0|new-id"},
    ) as mock_create, patch.object(
        admin_endpoints.auth0_service,
        "delete_user",
        return_value=True,
    ) as mock_delete:
        response = client.post(
            "/v1/admin/legacy-migration/reissue-email",
            json={"user_id": target_user.id, "email": f"new_{suffix}@example.com"},
            headers=_admin_headers(admin_user),
        )

    assert response.status_code == 200
    body = response.json()
    assert body["auth0_user_id"] == "auth0|new-id"
    assert body["email"] == f"new_{suffix}@example.com"

    db.refresh(target_user)
    assert target_user.auth0_user_id == "auth0|new-id"
    assert target_user.email == f"new_{suffix}@example.com"
    assert target_user.email_valid == "Y"
    mock_create.assert_called_once()
    mock_delete.assert_called_once_with("auth0|old-id")


def test_reissue_email_requires_existing_auth0(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch
):
    """Re-issue should fail if the user has no Auth0 account."""
    import uuid

    suffix = uuid.uuid4().hex[:6]
    target_user = _create_user(
        db, username=f"karl_{suffix}", email=f"karl_{suffix}@example.com"
    )

    response = client.post(
        "/v1/admin/legacy-migration/reissue-email",
        json={"user_id": target_user.id, "email": f"new_{suffix}@example.com"},
        headers=_admin_headers(admin_user),
    )

    assert response.status_code == 400
    assert "does not have an Auth0 account" in response.json()["detail"]


def test_reissue_email_rejects_unchanged_email(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch
):
    """Re-issue should reject when the new email matches the current one (case-insensitive)."""
    import uuid

    suffix = uuid.uuid4().hex[:6]
    target_user = _create_user(
        db,
        username=f"lara_{suffix}",
        email=f"lara_{suffix}@example.com",
        auth0_user_id="auth0|lara-old",
        email_valid="Y",
    )

    response = client.post(
        "/v1/admin/legacy-migration/reissue-email",
        json={"user_id": target_user.id, "email": f"LARA_{suffix}@example.com"},
        headers=_admin_headers(admin_user),
    )

    assert response.status_code == 400
    assert "differ from the current address" in response.json()["detail"]


def test_reissue_email_conflict_in_database(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch
):
    """Re-issue should fail when another user owns the new email."""
    import uuid

    suffix = uuid.uuid4().hex[:6]
    other_user = _create_user(
        db, username=f"mary_{suffix}", email=f"shared_{suffix}@example.com"
    )
    target_user = _create_user(
        db,
        username=f"nina_{suffix}",
        email=f"nina_{suffix}@example.com",
        auth0_user_id="auth0|nina-old",
        email_valid="Y",
    )

    response = client.post(
        "/v1/admin/legacy-migration/reissue-email",
        json={"user_id": target_user.id, "email": other_user.email},
        headers=_admin_headers(admin_user),
    )

    assert response.status_code == 400
    assert "already in use by another user" in response.json()["detail"]


def test_reissue_email_conflict_in_auth0(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch
):
    """Re-issue should fail when Auth0 reports the new email already exists; old account untouched."""
    import uuid

    suffix = uuid.uuid4().hex[:6]
    target_user = _create_user(
        db,
        username=f"olga_{suffix}",
        email=f"olga_{suffix}@example.com",
        auth0_user_id="auth0|olga-old",
        email_valid="Y",
    )

    with patch.object(
        admin_endpoints.auth0_service,
        "create_user_for_admin_migration",
        side_effect=Auth0EmailAlreadyExistsError(f"new_{suffix}@example.com"),
    ), patch.object(
        admin_endpoints.auth0_service,
        "delete_user",
        return_value=True,
    ) as mock_delete:
        response = client.post(
            "/v1/admin/legacy-migration/reissue-email",
            json={"user_id": target_user.id, "email": f"new_{suffix}@example.com"},
            headers=_admin_headers(admin_user),
        )

    assert response.status_code == 400
    assert "already registered in Auth0" in response.json()["detail"]
    mock_delete.assert_not_called()

    db.refresh(target_user)
    assert target_user.auth0_user_id == "auth0|olga-old"
    assert target_user.email == f"olga_{suffix}@example.com"


def test_reissue_email_old_auth0_delete_failure_does_not_rollback(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch
):
    """If post-commit deletion of the old Auth0 user fails, the DB change must stand."""
    import uuid

    suffix = uuid.uuid4().hex[:6]
    target_user = _create_user(
        db,
        username=f"pete_{suffix}",
        email=f"old_{suffix}@example.com",
        auth0_user_id="auth0|pete-old",
        email_valid="Y",
    )
    target_user_id = int(target_user.id)

    def delete_side_effect(user_id: str):
        if user_id == "auth0|pete-old":
            raise RuntimeError("auth0 transient failure")
        return True

    with patch.object(
        admin_endpoints.auth0_service,
        "create_user_for_admin_migration",
        return_value={"user_id": "auth0|pete-new"},
    ), patch.object(
        admin_endpoints.auth0_service,
        "delete_user",
        side_effect=delete_side_effect,
    ):
        response = client.post(
            "/v1/admin/legacy-migration/reissue-email",
            json={"user_id": target_user_id, "email": f"new_{suffix}@example.com"},
            headers=_admin_headers(admin_user),
        )

    assert response.status_code == 200
    body = response.json()
    assert body["auth0_user_id"] == "auth0|pete-new"
    assert "auth0|pete-old is blocked but could not be deleted" in body["warning"]

    db.refresh(target_user)
    assert target_user.auth0_user_id == "auth0|pete-new"
    assert target_user.email == f"new_{suffix}@example.com"


def test_reissue_email_database_failure_cleans_up_new_auth0(
    db: Session,
    client: TestClient,
    admin_user: User,
    admin_auth_patch,
    monkeypatch,
):
    """If the DB commit fails, the freshly-created Auth0 account must be cleaned up and the old one preserved."""
    import uuid

    suffix = uuid.uuid4().hex[:6]
    target_user = _create_user(
        db,
        username=f"quin_{suffix}",
        email=f"old_{suffix}@example.com",
        auth0_user_id="auth0|quin-old",
        email_valid="Y",
    )
    target_user_id = int(target_user.id)

    def failing_commit(self):
        raise RuntimeError("db commit failed")

    monkeypatch.setattr(Session, "commit", failing_commit, raising=False)

    with patch.object(
        admin_endpoints.auth0_service,
        "create_user_for_admin_migration",
        return_value={"user_id": "auth0|quin-new"},
    ), patch.object(
        admin_endpoints.auth0_service,
        "delete_user",
        return_value=True,
    ) as mock_delete:
        response = client.post(
            "/v1/admin/legacy-migration/reissue-email",
            json={"user_id": target_user_id, "email": f"new_{suffix}@example.com"},
            headers=_admin_headers(admin_user),
        )

    assert response.status_code == 500
    assert "Failed to persist Auth0 re-issue details" in response.json()["detail"]
    mock_delete.assert_called_once_with("auth0|quin-new")


# ---------------------------------------------------------------------------
# Old identity is blocked before the rebind (security audit run-2 #6)
# ---------------------------------------------------------------------------


def _reissue_target(db: Session, name: str) -> User:
    import uuid

    suffix = uuid.uuid4().hex[:6]
    return _create_user(
        db,
        username=f"{name}_{suffix}",
        email=f"{name}_old_{suffix}@example.com",
        auth0_user_id=f"auth0|{name}-old",
        email_valid="Y",
    )


def _reissue(client: TestClient, admin_user: User, target: User):
    return client.post(
        "/v1/admin/legacy-migration/reissue-email",
        json={"user_id": target.id, "email": f"new_{target.name}@example.com"},
        headers=_admin_headers(admin_user),
    )


def test_reissue_blocks_old_identity_before_creating_new(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch, auth0_blocking
):
    from unittest.mock import MagicMock, call

    _, mock_block = auth0_blocking
    target = _reissue_target(db, "rhea")
    order = MagicMock()
    order.attach_mock(mock_block, "set_user_blocked")

    with patch.object(
        admin_endpoints.auth0_service,
        "create_user_for_admin_migration",
        return_value={"user_id": "auth0|rhea-new"},
    ) as mock_create, patch.object(
        admin_endpoints.auth0_service, "delete_user", return_value=True
    ) as mock_delete:
        order.attach_mock(mock_create, "create")
        order.attach_mock(mock_delete, "delete")
        response = _reissue(client, admin_user, target)

    assert response.status_code == 200
    assert response.json()["warning"] is None
    names = [c[0] for c in order.mock_calls]
    assert names == ["set_user_blocked", "create", "delete"]
    assert order.mock_calls[0] == call.set_user_blocked("auth0|rhea-old", True)
    assert order.mock_calls[2] == call.delete("auth0|rhea-old")


@pytest.mark.parametrize(
    "state, blocked, detail",
    [
        (None, True, "Could not check the existing Auth0 account"),
        ("active", False, "Could not block the existing Auth0 account"),
    ],
)
def test_reissue_aborts_when_old_identity_cannot_be_blocked(
    db: Session,
    client: TestClient,
    admin_user: User,
    admin_auth_patch,
    auth0_blocking,
    state,
    blocked,
    detail,
):
    mock_state, mock_block = auth0_blocking
    mock_state.return_value = state
    mock_block.return_value = blocked
    target = _reissue_target(db, "sian")

    with patch.object(
        admin_endpoints.auth0_service, "create_user_for_admin_migration"
    ) as mock_create, patch.object(
        admin_endpoints.auth0_service, "delete_user"
    ) as mock_delete:
        response = _reissue(client, admin_user, target)

    assert response.status_code == 502
    assert detail in response.json()["detail"]
    assert "Nothing was changed" in response.json()["detail"]
    mock_create.assert_not_called()
    mock_delete.assert_not_called()
    db.refresh(target)
    assert target.auth0_user_id == "auth0|sian-old"


def test_reissue_unblocks_old_identity_when_new_account_fails(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch, auth0_blocking
):
    from unittest.mock import call

    _, mock_block = auth0_blocking
    target = _reissue_target(db, "tess")

    with patch.object(
        admin_endpoints.auth0_service,
        "create_user_for_admin_migration",
        side_effect=Auth0EmailAlreadyExistsError("taken@example.com"),
    ):
        response = _reissue(client, admin_user, target)

    assert response.status_code == 400
    assert mock_block.call_args_list == [
        call("auth0|tess-old", True),
        call("auth0|tess-old", False),
    ]
    db.refresh(target)
    assert target.auth0_user_id == "auth0|tess-old"


def test_reissue_unblocks_old_identity_when_commit_fails(
    db: Session,
    client: TestClient,
    admin_user: User,
    admin_auth_patch,
    auth0_blocking,
    monkeypatch,
):
    from unittest.mock import call

    _, mock_block = auth0_blocking
    target = _reissue_target(db, "uma")

    def failing_commit(self):
        raise RuntimeError("db commit failed")

    monkeypatch.setattr(Session, "commit", failing_commit, raising=False)

    with patch.object(
        admin_endpoints.auth0_service,
        "create_user_for_admin_migration",
        return_value={"user_id": "auth0|uma-new"},
    ), patch.object(
        admin_endpoints.auth0_service, "delete_user", return_value=True
    ) as mock_delete:
        response = _reissue(client, admin_user, target)

    assert response.status_code == 500
    mock_delete.assert_called_once_with("auth0|uma-new")
    assert mock_block.call_args_list[-1] == call("auth0|uma-old", False)


def test_reissue_leaves_already_blocked_identity_blocked_on_failure(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch, auth0_blocking
):
    """An account blocked before the re-issue (say, by an admin) is never unblocked."""
    mock_state, mock_block = auth0_blocking
    mock_state.return_value = "blocked"
    target = _reissue_target(db, "vera")

    with patch.object(
        admin_endpoints.auth0_service,
        "create_user_for_admin_migration",
        side_effect=Auth0EmailAlreadyExistsError("taken@example.com"),
    ):
        response = _reissue(client, admin_user, target)

    assert response.status_code == 400
    mock_block.assert_not_called()


def test_reissue_warns_when_old_delete_returns_false(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch
):
    target = _reissue_target(db, "wren")

    with patch.object(
        admin_endpoints.auth0_service,
        "create_user_for_admin_migration",
        return_value={"user_id": "auth0|wren-new"},
    ), patch.object(admin_endpoints.auth0_service, "delete_user", return_value=False):
        response = _reissue(client, admin_user, target)

    assert response.status_code == 200
    body = response.json()
    assert "auth0|wren-old is blocked but could not be deleted" in body["warning"]
    db.refresh(target)
    assert target.auth0_user_id == "auth0|wren-new"


def test_reissue_skips_delete_when_old_identity_already_gone(
    db: Session, client: TestClient, admin_user: User, admin_auth_patch, auth0_blocking
):
    mock_state, mock_block = auth0_blocking
    mock_state.return_value = "missing"
    target = _reissue_target(db, "xena")

    with patch.object(
        admin_endpoints.auth0_service,
        "create_user_for_admin_migration",
        return_value={"user_id": "auth0|xena-new"},
    ), patch.object(admin_endpoints.auth0_service, "delete_user") as mock_delete:
        response = _reissue(client, admin_user, target)

    assert response.status_code == 200
    assert response.json()["warning"] is None
    mock_block.assert_not_called()
    mock_delete.assert_not_called()
