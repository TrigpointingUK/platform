"""
Track whether a member has proved they own the email address on their account.

``user.email_valid`` is 'Y' only once Auth0 reports ``email_verified`` for the
same address TUK holds. Auth0 is the only party that sends the verification
link, so TUK learns about it in two ways:

* passively, from the ``<namespace>email`` / ``<namespace>email_verified``
  claims the post-login Action adds to access tokens (no extra API calls);
* on demand, from the Auth0 Management API, just before TUK mails the member.

Anything that emails a member's own address should call
``ensure_email_verified`` first, so an unverified address never receives mail.
"""

from typing import Any, Mapping, Optional

from sqlalchemy.orm import Session

from api.core.config import settings
from api.core.logging import get_logger
from api.models.user import User

logger = get_logger(__name__)


def _same_address(a: Optional[str], b: Optional[str]) -> bool:
    a_norm = (a or "").strip().lower()
    b_norm = (b or "").strip().lower()
    return a_norm != "" and a_norm == b_norm


def adopt_auth0_email(user: User, profile: Mapping[str, Any]) -> bool:
    """
    Copy the email from an Auth0 user profile onto ``user`` without committing.

    When the address changes, ``email_valid`` follows Auth0's
    ``email_verified`` for the new address, because a verification of the old
    address says nothing about the new one. When only the case or whitespace
    differs, a verified Auth0 answer can upgrade ``email_valid`` but an
    unverified one never downgrades it. Returns True if ``user`` changed.
    """
    new_email = str(profile.get("email") or "").strip()
    if not new_email:
        return False

    verified = profile.get("email_verified") is True
    if _same_address(new_email, str(user.email or "")):
        changed = str(user.email) != new_email
        user.email = new_email  # type: ignore[assignment]
        if verified and str(user.email_valid) != "Y":
            user.email_valid = "Y"  # type: ignore[assignment]
            changed = True
        return changed

    user.email = new_email  # type: ignore[assignment]
    user.email_valid = "Y" if verified else "N"  # type: ignore[assignment]
    return True


def _mark_valid(db: Session, user: User, source: str) -> None:
    user.email_valid = "Y"  # type: ignore[assignment]
    db.commit()
    logger.info(
        "Member email confirmed as verified by Auth0",
        extra={"user_id": user.id, "source": source},
    )


def sync_email_verified_from_token(
    db: Session, user: User, token_payload: Mapping[str, Any]
) -> None:
    """
    Set ``email_valid='Y'`` when the access token says Auth0 has verified the
    address TUK holds. Never downgrades, and never raises.
    """
    if str(user.email_valid) == "Y":
        return
    ns = settings.AUTH0_CLAIMS_NAMESPACE
    if token_payload.get(f"{ns}email_verified") is not True:
        return
    # A token issued before an email change still describes the old address.
    if not _same_address(token_payload.get(f"{ns}email"), str(user.email or "")):
        return
    try:
        _mark_valid(db, user, "token")
    except Exception as e:
        db.rollback()
        logger.warning(
            "Could not record verified email from token",
            extra={"user_id": user.id, "error": str(e)},
        )


def ensure_email_verified(db: Session, user: User) -> bool:
    """
    Return True if the member's current email is verified, asking Auth0 when
    TUK does not yet know. Records a positive answer in ``email_valid``.
    """
    if str(user.email_valid) == "Y":
        return True
    if not user.auth0_user_id or not str(user.email or "").strip():
        return False

    from api.services.auth0_service import auth0_service

    try:
        profile = auth0_service.find_user_by_auth0_id(str(user.auth0_user_id))
    except Exception as e:
        logger.warning(
            "Auth0 lookup for email verification failed",
            extra={"user_id": user.id, "error": str(e)},
        )
        return False

    if not profile or profile.get("email_verified") is not True:
        return False
    if not _same_address(profile.get("email"), str(user.email or "")):
        return False

    _mark_valid(db, user, "auth0_management_api")
    return True
