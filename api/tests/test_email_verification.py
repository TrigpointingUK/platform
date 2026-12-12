"""
Tests for recording when Auth0 has verified a member's email address.
"""

from unittest.mock import patch

from sqlalchemy.orm import Session

from api.core.config import settings
from api.services.email_verification import (
    adopt_auth0_email,
    ensure_email_verified,
    sync_email_verified_from_token,
)

NS = settings.AUTH0_CLAIMS_NAMESPACE


def _claims(email, verified):
    return {f"{NS}email": email, f"{NS}email_verified": verified}


class TestSyncFromToken:
    def test_verified_matching_email_marks_valid(self, db: Session, make_user):
        user = make_user(email="Member@Example.com", email_valid="N")
        sync_email_verified_from_token(db, user, _claims("member@example.com", True))
        db.refresh(user)
        assert user.email_valid == "Y"

    def test_verified_other_email_is_ignored(self, db: Session, make_user):
        """A token issued before an email change describes the old address."""
        user = make_user(email="new@example.com", email_valid="N")
        sync_email_verified_from_token(db, user, _claims("old@example.com", True))
        db.refresh(user)
        assert user.email_valid == "N"

    def test_unverified_claim_is_ignored(self, db: Session, make_user):
        user = make_user(email="member2@example.com", email_valid="N")
        sync_email_verified_from_token(db, user, _claims("member2@example.com", False))
        db.refresh(user)
        assert user.email_valid == "N"

    def test_string_true_is_not_verified(self, db: Session, make_user):
        user = make_user(email="member3@example.com", email_valid="N")
        sync_email_verified_from_token(db, user, _claims("member3@example.com", "true"))
        db.refresh(user)
        assert user.email_valid == "N"

    def test_missing_claims_are_ignored(self, db: Session, make_user):
        user = make_user(email="member4@example.com", email_valid="N")
        sync_email_verified_from_token(db, user, {"sub": "auth0|x"})
        db.refresh(user)
        assert user.email_valid == "N"

    def test_never_downgrades(self, db: Session, make_user):
        user = make_user(email="member5@example.com", email_valid="Y")
        sync_email_verified_from_token(db, user, _claims("member5@example.com", False))
        db.refresh(user)
        assert user.email_valid == "Y"


class TestEnsureEmailVerified:
    def test_already_valid_needs_no_lookup(self, db: Session, make_user):
        user = make_user(email_valid="Y", auth0_user_id="auth0|ev1")
        with patch("api.services.auth0_service.auth0_service") as svc:
            assert ensure_email_verified(db, user) is True
            svc.find_user_by_auth0_id.assert_not_called()

    def test_no_auth0_identity(self, db: Session, make_user):
        user = make_user(email_valid="N", auth0_user_id=None)
        assert ensure_email_verified(db, user) is False

    def test_auth0_error_is_treated_as_unverified(self, db: Session, make_user):
        user = make_user(email_valid="N", auth0_user_id="auth0|ev2")
        with patch("api.services.auth0_service.auth0_service") as svc:
            svc.find_user_by_auth0_id.side_effect = Exception("Auth0 down")
            assert ensure_email_verified(db, user) is False
        db.refresh(user)
        assert user.email_valid == "N"

    def test_auth0_verified_same_address(self, db: Session, make_user):
        user = make_user(
            email="ev3@example.com", email_valid="N", auth0_user_id="auth0|ev3"
        )
        with patch("api.services.auth0_service.auth0_service") as svc:
            svc.find_user_by_auth0_id.return_value = {
                "email": "EV3@example.com",
                "email_verified": True,
            }
            assert ensure_email_verified(db, user) is True
        db.refresh(user)
        assert user.email_valid == "Y"


class TestAdoptAuth0Email:
    def test_new_unverified_address_resets_valid(self, db: Session, make_user):
        """A verified old address must not vouch for a new, unverified one."""
        user = make_user(email="legacy@example.com", email_valid="Y")
        changed = adopt_auth0_email(
            user, {"email": "signup@example.com", "email_verified": False}
        )
        assert changed is True
        assert user.email == "signup@example.com"
        assert user.email_valid == "N"

    def test_missing_verified_flag_counts_as_unverified(self, db: Session, make_user):
        user = make_user(email="legacy2@example.com", email_valid="Y")
        adopt_auth0_email(user, {"email": "signup2@example.com"})
        assert user.email_valid == "N"

    def test_new_verified_address_is_valid(self, db: Session, make_user):
        user = make_user(email="legacy3@example.com", email_valid="N")
        adopt_auth0_email(
            user, {"email": "signup3@example.com", "email_verified": True}
        )
        assert user.email == "signup3@example.com"
        assert user.email_valid == "Y"

    def test_same_address_never_downgrades(self, db: Session, make_user):
        user = make_user(email="Same@Example.com", email_valid="Y")
        adopt_auth0_email(user, {"email": "same@example.com", "email_verified": False})
        assert user.email == "same@example.com"
        assert user.email_valid == "Y"

    def test_same_address_verified_upgrades(self, db: Session, make_user):
        user = make_user(email="same2@example.com", email_valid="N")
        changed = adopt_auth0_email(
            user, {"email": "same2@example.com", "email_verified": True}
        )
        assert changed is True
        assert user.email_valid == "Y"

    def test_no_email_leaves_user_alone(self, db: Session, make_user):
        user = make_user(email="keep@example.com", email_valid="Y")
        assert adopt_auth0_email(user, {"email_verified": True}) is False
        assert user.email == "keep@example.com"
        assert user.email_valid == "Y"


def test_get_current_user_records_verified_email(
    client, db: Session, make_user, monkeypatch
):
    """An authenticated request carrying the verified-email claims updates TUK."""
    user = make_user(email="viaToken@example.com", email_valid="N")
    user.auth0_user_id = f"auth0|{user.id}"
    db.commit()

    monkeypatch.setattr(
        "api.core.security.auth0_validator.validate_auth0_token",
        lambda _t: {
            "token_type": "auth0",
            "auth0_user_id": f"auth0|{user.id}",
            **_claims("viatoken@example.com", True),
        },
    )

    r = client.get("/v1/users/me", headers={"Authorization": "Bearer anything"})
    assert r.status_code == 200
    db.refresh(user)
    assert user.email_valid == "Y"
