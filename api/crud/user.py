"""
CRUD operations for users.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.core.logging import get_logger
from api.models.user import TLog, User
from api.services.cache_invalidator import invalidate_user_caches

logger = get_logger(__name__)


def get_user_by_id(db: Session, user_id: int) -> Optional[User]:
    """
    Get a user by ID.

    Args:
        db: Database session
        user_id: User ID

    Returns:
        User object or None if not found
    """
    return db.query(User).filter(User.id == user_id).first()


def get_user_by_email(db: Session, email: str) -> Optional[User]:
    """
    Get a user by email.

    Args:
        db: Database session
        email: Email address

    Returns:
        User object or None if not found
    """
    return db.query(User).filter(User.email == email).first()


def get_user_by_name(db: Session, name: str) -> Optional[User]:
    """
    Get a user by username.

    Args:
        db: Database session
        name: Username

    Returns:
        User object or None if not found
    """
    return db.query(User).filter(User.name == name).first()


def get_user_by_name_any_case(
    db: Session, name: str, exclude_user_id: Optional[int] = None
) -> Optional[User]:
    """
    Get a user whose name matches, ignoring letter case and spacing.

    New usernames must be unique on this basis, so "Alex" and "alex", or
    "Peter Rose" and " Peter Rose", cannot both be created. Pairs made before
    the rule are kept (the database constraint stays exact), and
    scripts/list_case_duplicate_usernames.py lists them; it groups names with
    the same key as here.

    Args:
        db: Database session
        name: Proposed username
        exclude_user_id: A member renaming themselves, who may change the case
            or spacing of their own name

    Returns:
        A clashing User, or None
    """
    key = " ".join(name.split())
    stored_key = func.lower(
        func.regexp_replace(
            func.regexp_replace(User.name, r"^\s+|\s+$", "", "g"), r"\s+", " ", "g"
        )
    )
    query = db.query(User).filter(stored_key == func.lower(key))
    if exclude_user_id is not None:
        query = query.filter(User.id != exclude_user_id)
    return query.order_by(User.id).first()


def is_admin(user: User) -> bool:
    """
    Check if user has admin privileges.

    Admin functionality is now handled via Auth0 roles/scopes.
    This function always returns False for legacy compatibility.

    Args:
        user: User object

    Returns:
        Always False - admin checks should use Auth0 scopes
    """
    return False


def is_public_profile(user: User) -> bool:
    """
    Check if user has a public profile.

    Args:
        user: User object

    Returns:
        True if profile is public, False otherwise
    """
    return str(user.public_ind) == "Y"


def search_users_by_name(
    db: Session, name_pattern: str, skip: int = 0, limit: int = 100
) -> list[User]:
    """
    Search users by name pattern.

    Args:
        db: Database session
        name_pattern: Name pattern to search for (case-insensitive)
        skip: Number of records to skip
        limit: Maximum number of records to return

    Returns:
        List of User objects
    """
    return (
        db.query(User)
        .filter(User.name.ilike(f"%{name_pattern}%"))
        .offset(skip)
        .limit(limit)
        .all()
    )


def search_users_by_name_or_email(
    db: Session, query: str, limit: int = 20
) -> List[User]:
    """
    Search users by partial match on username or email address.

    Args:
        db: Database session
        query: Fragment of username or email address to search for
        limit: Maximum number of results to return (default: 20)

    Returns:
        List of User objects ordered by username
    """
    pattern = f"%{query.strip()}%"
    return (
        db.query(User)
        .filter(
            or_(
                User.name.ilike(pattern),
                User.email.ilike(pattern),
            )
        )
        .order_by(func.lower(User.name))
        .limit(limit)
        .all()
    )


def get_users_count(db: Session) -> int:
    """
    Get total number of users.

    Args:
        db: Database session

    Returns:
        Total count of users
    """
    return db.query(User).count()


def is_email_validated(user: User) -> bool:
    """
    Check if user's email is validated.

    Args:
        user: User object

    Returns:
        True if email is validated, False otherwise
    """
    return str(user.email_valid) == "Y"


def get_all_usernames(db: Session) -> List[str]:
    """
    Get all usernames from the legacy database.

    Args:
        db: Database session

    Returns:
        List of all usernames in the database
    """
    users = db.query(User).all()
    return [str(user.name) for user in users if user.name]


def get_user_log_stats(db: Session, user_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """
    Get log statistics for a list of user IDs.
    Returns a dictionary mapping user_id to log count and latest log timestamp.

    Args:
        db: Database session
        user_ids: List of user IDs to get log stats for

    Returns:
        Dictionary mapping user_id to log statistics
    """
    if not user_ids:
        return {}

    # Get log count and latest log timestamp for each user
    log_stats = (
        db.query(
            TLog.user_id,
            func.count(TLog.id).label("log_count"),
            func.max(func.concat(TLog.date, " ", TLog.time)).label(
                "latest_log_timestamp"
            ),
        )
        .filter(TLog.user_id.in_(user_ids))
        .group_by(TLog.user_id)
        .all()
    )

    # Convert to dictionary
    result = {}
    for user_id, log_count, latest_log_timestamp in log_stats:
        result[user_id] = {
            "log_count": log_count,
            "latest_log_timestamp": latest_log_timestamp,
        }

    return result


def get_all_emails(db: Session) -> List[str]:
    """
    Get all email addresses from the legacy database.

    Args:
        db: Database session

    Returns:
        List of all email addresses in the database
    """
    users = db.query(User).all()
    return [str(user.email) for user in users if user.email]


def find_duplicate_emails(emails: List[str]) -> Dict[str, List[str]]:
    """
    Find duplicate email addresses (case-insensitive).

    Args:
        emails: List of email addresses

    Returns:
        Dictionary mapping email addresses to lists of original email addresses
        that are duplicates (case-insensitive). Only includes entries where
        multiple email addresses map to the same normalized email.
    """
    email_to_originals: Dict[str, List[str]] = {}

    for email in emails:
        if not email:
            continue
        # Normalize email to lowercase for comparison
        normalized = email.lower().strip()
        if normalized not in email_to_originals:
            email_to_originals[normalized] = []
        email_to_originals[normalized].append(email)

    # Return only duplicates
    duplicates = {
        normalized: originals
        for normalized, originals in email_to_originals.items()
        if len(originals) > 1
    }
    return duplicates


def get_users_by_email(db: Session, email: str) -> List[User]:
    """
    Get all users with a specific email address (case-insensitive).

    Args:
        db: Database session
        email: Email address to search for

    Returns:
        List of User objects with the specified email address
    """
    return db.query(User).filter(func.lower(User.email) == email.lower()).all()


def get_user_by_auth0_id(db: Session, auth0_user_id: str) -> Optional[User]:
    """
    Get a user by Auth0 user ID.

    Args:
        db: Database session
        auth0_user_id: Auth0 user ID

    Returns:
        User object or None if not found
    """
    return db.query(User).filter(User.auth0_user_id == auth0_user_id).first()


def create_user(
    db: Session,
    username: str,
    email: str,
    auth0_user_id: str,
    email_verified: bool = False,
) -> User:
    """
    Create a new user in the database (called from Auth0 webhook).

    This function creates a user with Auth0 as the authentication provider.
    Firstname and surname are left empty for the user to fill in later.

    Args:
        db: Database session
        username: Username/nickname from Auth0
        email: Email address from Auth0
        auth0_user_id: Auth0 user ID
        email_verified: Auth0's email_verified flag at registration. Database
            sign-ups are unverified until the member follows Auth0's link.

    Returns:
        Created User object

    Raises:
        ValueError: If username, email, or auth0_user_id already exists
    """
    # Validate uniqueness (usernames ignoring case and spacing)
    if get_user_by_name_any_case(db, username):
        raise ValueError(f"Username '{username}' already exists")

    if get_users_by_email(db, email):
        raise ValueError(f"Email '{email}' already exists")

    if get_user_by_auth0_id(db, auth0_user_id):
        raise ValueError(f"Auth0 user ID '{auth0_user_id}' already exists")

    # Get current date and time
    now = datetime.now()
    current_date = now.date()
    current_time = now.time()

    # Create new user with sensible defaults
    new_user = User(
        name=username,
        email=email,
        auth0_user_id=auth0_user_id,
        firstname="",  # Database-only field, user sets later
        surname="",  # Database-only field, user sets later
        email_valid="Y" if email_verified else "N",
        email_ind="N",  # Default: don't send emails
        public_ind="N",  # Default: profile not public
        homepage="",
        distance_ind="K",  # Default: kilometres
        archive_frequency="Y",  # Default: yearly archive, first on the anniversary
        about="",
        crt_date=current_date,
        crt_time=current_time,
    )

    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    logger.info(
        "User created via Auth0 webhook",
        extra={
            "user_id": new_user.id,
            "username": username,
            "email": email,
            "auth0_user_id": auth0_user_id,
        },
    )

    # Invalidate user-related caches
    invalidate_user_caches(user_id=int(new_user.id))

    return new_user


def get_user_auth0_id(db: Session, user_id: int) -> Optional[str]:
    """
    Get Auth0 user ID for a database user.

    Args:
        db: Database session
        user_id: Database user ID

    Returns:
        Auth0 user ID or None if not found
    """
    user = get_user_by_id(db, user_id=user_id)
    if not user:
        return None
    return user.auth0_user_id  # type: ignore
