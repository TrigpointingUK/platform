"""
Auth dependencies must never bind an unknown Auth0 identity to an existing member.

An Auth0 identity that has no TUK row used to be linked to whichever member had
the same email address or username. Neither value is verified, so anyone could
register an Auth0 account with a member's email or username and take over that
member's account. These tests pin the safe behaviour: only an exact
auth0_user_id match resolves to a member, and nothing is written.
"""

import uuid
from unittest.mock import patch

import pytest
import sentry_sdk
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from api.api.deps import get_current_user, get_current_user_optional
from api.models.user import User


def _bearer() -> HTTPAuthorizationCredentials:
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials="token")


def _token_for(sub: str):
    return patch(
        "api.core.security.auth0_validator.validate_auth0_token",
        return_value={"token_type": "auth0", "auth0_user_id": sub},
    )


@pytest.fixture
def victim(make_user) -> User:
    """A member whose email and username an attacker can copy into Auth0."""
    suffix = uuid.uuid4().hex[:8]
    return make_user(
        name=f"victim_{suffix}",
        email=f"victim_{suffix}@example.com",
        auth0_user_id=None,
    )


@pytest.fixture
def bound_victim(make_user) -> User:
    """A member who already has their own Auth0 identity."""
    suffix = uuid.uuid4().hex[:8]
    return make_user(
        name=f"bound_{suffix}",
        email=f"bound_{suffix}@example.com",
        auth0_user_id=f"auth0|victim-{suffix}",
    )


def _attacker_profile(member: User, sub: str) -> dict:
    """The Auth0 profile an attacker would register to impersonate a member."""
    return {
        "user_id": sub,
        "email": member.email,
        "email_verified": False,
        "nickname": member.name,
        "name": member.name,
    }


@pytest.mark.parametrize("member_fixture", ["victim", "bound_victim"])
def test_get_current_user_rejects_unknown_identity(
    request, member_fixture: str, db: Session
):
    member: User = request.getfixturevalue(member_fixture)
    original_binding = member.auth0_user_id
    sub = f"auth0|attacker-{uuid.uuid4().hex[:8]}"

    with (
        _token_for(sub),
        patch(
            "api.services.auth0_service.auth0_service.find_user_by_auth0_id",
            return_value=_attacker_profile(member, sub),
        ) as auth0_lookup,
    ):
        with pytest.raises(HTTPException) as exc:
            get_current_user(db=db, credentials=_bearer())

    assert exc.value.status_code == 401
    auth0_lookup.assert_not_called()
    db.refresh(member)
    assert member.auth0_user_id == original_binding


@pytest.mark.parametrize("member_fixture", ["victim", "bound_victim"])
def test_get_current_user_optional_rejects_unknown_identity(
    request, member_fixture: str, db: Session
):
    member: User = request.getfixturevalue(member_fixture)
    original_binding = member.auth0_user_id
    sub = f"auth0|attacker-{uuid.uuid4().hex[:8]}"

    with (
        _token_for(sub),
        patch(
            "api.services.auth0_service.auth0_service.find_user_by_auth0_id",
            return_value=_attacker_profile(member, sub),
        ) as auth0_lookup,
    ):
        result = get_current_user_optional(db=db, credentials=_bearer())

    assert result is None
    auth0_lookup.assert_not_called()
    db.refresh(member)
    assert member.auth0_user_id == original_binding


def test_get_current_user_resolves_exact_binding(bound_victim: User, db: Session):
    with _token_for(str(bound_victim.auth0_user_id)):
        user = get_current_user(db=db, credentials=_bearer())

    assert user.id == bound_victim.id


def test_get_current_user_optional_resolves_exact_binding(
    bound_victim: User, db: Session
):
    with _token_for(str(bound_victim.auth0_user_id)):
        user = get_current_user_optional(db=db, credentials=_bearer())

    assert user is not None
    assert user.id == bound_victim.id


def test_get_user_auth0_id_helper(bound_victim: User, db: Session):
    from api.crud.user import get_user_auth0_id

    assert get_user_auth0_id(db, int(bound_victim.id)) == bound_victim.auth0_user_id


@pytest.mark.parametrize("mode", ["required", "optional", "scoped"])
def test_sentry_receives_only_verified_member_identity(db, bound_victim, mode):
    from api.api.deps import get_token_context, require_scopes

    # Direct dependency calls bypass the SDK's per-request ASGI scope.
    with (
        sentry_sdk.isolation_scope() as scope,
        _token_for(bound_victim.auth0_user_id),
        patch("api.core.sentry.sentry_sdk.is_initialized", return_value=True),
        patch("api.core.sentry.sentry_sdk.set_user") as set_user,
        patch("api.core.sentry.sentry_sdk.get_current_span") as span,
    ):
        if mode == "scoped":
            require_scopes()(ctx=get_token_context(_bearer()), db=db)
        elif mode == "required":
            get_current_user(db=db, credentials=_bearer())
        else:
            get_current_user_optional(db=db, credentials=_bearer())
        assert scope.apply_to_event({}, {}).get("tags", {})["visitor.type"] == "member"

    set_user.assert_called_once_with(
        {"id": str(bound_victim.id), "username": bound_victim.name}
    )
    span.return_value.set_attribute.assert_any_call("user.id", str(bound_victim.id))
    span.return_value.set_attribute.assert_any_call("user.name", bound_victim.name)


def test_anonymous_and_unlinked_requests_do_not_identify_members(db):
    with (
        _token_for("auth0|unknown"),
        patch("api.core.sentry.sentry_sdk.is_initialized", return_value=True),
        patch("api.core.sentry.sentry_sdk.set_user") as set_user,
    ):
        assert get_current_user_optional(db=db, credentials=None) is None
        assert get_current_user_optional(db=db, credentials=_bearer()) is None
        with pytest.raises(HTTPException):
            get_current_user(db=db, credentials=_bearer())
    set_user.assert_not_called()
