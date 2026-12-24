"""
Tests for the rules on new usernames (api/utils/username.py), on both routes
that set one: a member's own PATCH /v1/users/me and the sign-up webhook.
"""

import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api.crud.user import create_user
from api.main import app
from api.models.user import User
from api.utils.username import normalise_username

client = TestClient(app)


# --- normalise_username ------------------------------------------------------


@pytest.mark.parametrize(
    "proposed, stored",
    [
        ("KJ", "KJ"),
        ("Nick & Ali", "Nick & Ali"),
        ("Sar/Bex", "Sar/Bex"),
        ("2E0ICJ/P", "2E0ICJ/P"),
        ("O'Brien", "O'Brien"),
        ("O’Brien", "O’Brien"),
        ("Admin (Deego)", "Admin (Deego)"),
        ("Seth7, CLJ + RLJ!", "Seth7, CLJ + RLJ!"),
        ("Przemysław", "Przemysław"),
        ("Zoë", "Zoë"),
        ("Ελένη", "Ελένη"),
        ("a" * 30, "a" * 30),
        # Outer whitespace is trimmed and inner runs collapse
        ("  Steve  Hawley ", "Steve Hawley"),
        ("Joanne\t\nAshford", "Joanne Ashford"),
        # Decomposed e + U+0301 becomes the single composed U+00E9
        ("Zoe\u0301", "Zo\u00e9"),
    ],
)
def test_accepted_names(proposed, stored):
    assert normalise_username(proposed) == stored


@pytest.mark.parametrize(
    "proposed, message",
    [
        ("<svg/onload=import('//x.y')>", "cannot contain"),
        ('"><img src=x>', "cannot contain"),
        ('Duncan "McC"', 'cannot contain "'),
        ("back`tick", "cannot contain `"),
        ("bob@example.org", "cannot contain @"),
        ("Twinkle*Twinkle*", "cannot contain *"),
        ("Lougood27##", "cannot contain #"),
        ("PathFinder10?", "cannot contain ?"),
        ("1 AND 3030=3030", "cannot contain ="),
        ("semi;colon", "cannot contain ;"),
        ("zero\u200bwidth", "U+200B"),
        ("bidi\u202eflip", "U+202E"),
        ("bell\x07", "U+0007"),
        ("z", "at least 2"),
        ("   z   ", "at least 2"),
        ("", "at least 2"),
        ("a" * 31, "at most 30"),
        ("--", "at least one letter or number"),
        ("()", "at least one letter or number"),
    ],
)
def test_refused_names(proposed, message):
    with pytest.raises(ValueError) as caught:
        normalise_username(proposed)
    assert message in str(caught.value)


def test_refusal_lists_each_character_once_and_says_what_is_allowed():
    with pytest.raises(ValueError) as caught:
        normalise_username("<<a>>")
    assert str(caught.value) == (
        "Username cannot contain < >. Use letters, numbers, spaces "
        "and . - _ ' & ( ) , ! + /"
    )


# --- PATCH /v1/users/me ------------------------------------------------------


@pytest.fixture
def member(db: Session):
    """A member whose existing name breaks the new rules."""
    suffix = uuid.uuid4().hex[:8]
    return create_user(
        db=db,
        username=f"Lou{suffix}##",
        email=f"lou_{suffix}@example.com",
        auth0_user_id=f"auth0|lou_{suffix}",
    )


@pytest.fixture
def as_member(member):
    with patch("api.api.deps.auth0_validator.validate_auth0_token") as validate:
        validate.return_value = {
            "token_type": "auth0",
            "auth0_user_id": member.auth0_user_id,
            "sub": member.auth0_user_id,
            "scope": "api:write api:read-pii",
        }
        yield


def patch_me(payload):
    return client.patch(
        "/v1/users/me", json=payload, headers={"Authorization": "Bearer t"}
    )


def test_existing_name_that_breaks_the_rules_is_kept_on_other_edits(
    db: Session, member, as_member
):
    old_name = member.name
    with patch("api.services.auth0_service.auth0_service"):
        response = patch_me({"firstname": "Lou", "about": "Hello"})

    assert response.status_code == 200
    db.refresh(member)
    assert member.name == old_name


def test_rename_to_a_refused_name_is_rejected_with_the_reason(
    db: Session, member, as_member
):
    old_name = member.name
    with patch("api.services.auth0_service.auth0_service") as auth0:
        response = patch_me({"name": "<svg/onload=alert(1)>"})

    assert response.status_code == 422
    assert "Username cannot contain" in response.text
    auth0.update_user_profile.assert_not_called()
    db.refresh(member)
    assert member.name == old_name


def test_rename_is_tidied_before_it_is_stored_and_synced(
    db: Session, member, as_member
):
    tidy = f"Lou & Sam {uuid.uuid4().hex[:6]}"
    with patch("api.services.auth0_service.auth0_service") as auth0:
        auth0.update_user_profile.return_value = True
        response = patch_me({"name": f"  {tidy.replace(' ', '   ')}  "})

    assert response.status_code == 200
    db.refresh(member)
    assert member.name == tidy
    auth0.update_user_profile.assert_called_once_with(
        user_id=member.auth0_user_id, nickname=tidy
    )


# --- POST /v1/users (sign-up webhook) ------------------------------------------


@pytest.fixture
def webhook_secret(monkeypatch):
    secret = "test_webhook_secret_12345"
    monkeypatch.setattr("api.core.config.settings.WEBHOOK_SHARED_SECRET", secret)
    return secret


def sign_up(secret, username):
    suffix = uuid.uuid4().hex[:8]
    return client.post(
        "/v1/users",
        json={
            "username": username,
            "email": f"signup_{suffix}@example.com",
            "auth0_user_id": f"auth0|signup_{suffix}",
        },
        headers={"X-Webhook-Secret": secret},
    )


def test_sign_up_refuses_a_name_that_breaks_the_rules(db: Session, webhook_secret):
    response = sign_up(webhook_secret, "j*************l")
    assert response.status_code == 422
    assert "Username cannot contain *" in response.text


def test_sign_up_stores_the_tidied_name(db: Session, webhook_secret):
    tidy = f"Nick & Ali {uuid.uuid4().hex[:6]}"
    response = sign_up(webhook_secret, f" {tidy.replace(' ', '  ')} ")

    assert response.status_code == 201
    assert response.json()["name"] == tidy
    assert db.query(User).filter(User.id == response.json()["id"]).one().name == tidy


# --- uniqueness ignoring case and spacing ------------------------------------


def make_raw_user(db: Session, name: str) -> User:
    """A user inserted directly, as legacy rows were, bypassing the API checks."""
    user = User(name=name, email=f"raw_{uuid.uuid4().hex[:8]}@example.com")
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_lookup_ignores_case_and_spacing(db: Session):
    from api.crud.user import get_user_by_name_any_case

    suffix = uuid.uuid4().hex[:6]
    stored = make_raw_user(db, f"  Peter   Rose{suffix} ")

    def found_id(name, exclude=None):
        user = get_user_by_name_any_case(db, name, exclude_user_id=exclude)
        return user.id if user else None

    assert found_id(f"peter rose{suffix.upper()}") == stored.id
    assert found_id(f"PETER ROSE{suffix}") == stored.id
    assert found_id(f"Peter Rose{suffix}x") is None
    assert found_id(f"peter rose{suffix}", exclude=int(stored.id)) is None


def test_rename_to_another_members_name_in_other_capitals_is_refused(
    db: Session, member, as_member
):
    other = make_raw_user(db, f"Alex{uuid.uuid4().hex[:6]}")
    with patch("api.services.auth0_service.auth0_service") as auth0:
        response = patch_me({"name": other.name.lower()})

    assert response.status_code == 409
    assert "differ only in capitals" in response.json()["detail"]
    auth0.update_user_profile.assert_not_called()


def test_member_may_change_the_capitals_of_their_own_name(
    db: Session, member, as_member
):
    tidy = f"Lou Sam {uuid.uuid4().hex[:6]}"
    with patch("api.services.auth0_service.auth0_service") as auth0:
        auth0.update_user_profile.return_value = True
        assert patch_me({"name": tidy}).status_code == 200
        response = patch_me({"name": tidy.upper()})

    assert response.status_code == 200
    db.refresh(member)
    assert member.name == tidy.upper()


def test_existing_case_pairs_are_kept(db: Session, member, as_member):
    # A pair from before the rule: both rows stay, and editing other fields works
    make_raw_user(db, member.name.lower())
    with patch("api.services.auth0_service.auth0_service"):
        response = patch_me({"firstname": "Lou"})
    assert response.status_code == 200


def test_sign_up_with_an_existing_name_in_other_capitals_gets_409(
    db: Session, webhook_secret
):
    # The Auth0 Action retries a 409 that mentions the username with a suffix
    other = make_raw_user(db, f"Gemma{uuid.uuid4().hex[:6]}")
    response = sign_up(webhook_secret, f" {other.name.upper()} ")

    assert response.status_code == 409
    assert "username" in response.json()["detail"].lower()
