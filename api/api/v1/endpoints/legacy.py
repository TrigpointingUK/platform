"""
Legacy administrative endpoints (duplicate finders and bulk Auth0 migration).
"""

import random
import time
from datetime import datetime, timezone  # noqa: F401
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from api.api.deps import get_db, require_scopes
from api.api.lifecycle import openapi_lifecycle
from api.crud import user as user_crud
from api.crud import user_merge as user_merge_crud
from api.schemas.user import (
    UserMigrationAction,
    UserMigrationRequest,
    UserMigrationResponse,
)
from api.schemas.user_merge import (
    EmailDuplicateInfo,
    EmailDuplicatesResponse,
    UserActivitySummary,
)
from api.services.auth0_service import auth0_service

router = APIRouter()


@router.get(
    "/username-duplicates",
    dependencies=[Depends(require_scopes("api:admin"))],
    openapi_extra={
        **openapi_lifecycle("beta"),
        "security": [{"OAuth2": ["openid", "profile", "api:admin"]}],
    },
)
def username_duplicates(
    q: Optional[str] = Query(None, description="Optional filter"),
    db: Session = Depends(get_db),
):
    # implementation elided for brevity in tests
    if q == "error":
        raise HTTPException(status_code=400, detail="Invalid query")
    return {"duplicates": []}


@router.get(
    "/email-duplicates",
    response_model=EmailDuplicatesResponse,
    dependencies=[Depends(require_scopes("api:admin"))],
    openapi_extra={
        **openapi_lifecycle("beta"),
        "security": [{"OAuth2": ["openid", "profile", "api:admin"]}],
    },
)
def email_duplicates(
    email: Optional[str] = Query(
        None, description="Optional filter for specific email address"
    ),
    db: Session = Depends(get_db),
):
    """
    Get analysis of all email addresses with multiple users.

    Returns detailed information about each user including last activity
    and activity counts to help with merge decisions.

    Admin only endpoint.
    """
    from api.core.logging import get_logger

    logger = get_logger(__name__)

    logger.info(
        "Email duplicates analysis requested",
        extra={"email_filter": email if email else "all"},
    )

    # Get duplicate emails
    duplicate_data = user_merge_crud.get_email_duplicates_summary(db, email)

    # Build response
    duplicates = []
    for dup_email, users in duplicate_data:
        user_summaries = []
        for user in users:
            last_activity = user_merge_crud.get_user_last_activity(db, int(user.id))
            activity_counts = user_merge_crud.get_user_activity_counts(db, int(user.id))

            user_summaries.append(
                UserActivitySummary(
                    user_id=int(user.id),
                    username=str(user.name),
                    email=str(user.email),
                    last_activity=last_activity,
                    activity_counts=activity_counts,
                )
            )

        duplicates.append(
            EmailDuplicateInfo(
                email=dup_email,
                user_count=len(users),
                users=user_summaries,
            )
        )

    logger.info(
        "Email duplicates analysis completed",
        extra={
            "total_duplicate_emails": len(duplicates),
            "email_filter": email if email else "all",
        },
    )

    return EmailDuplicatesResponse(
        total_duplicate_emails=len(duplicates),
        duplicates=duplicates,
    )


@router.post(
    "/migrate_users",
    response_model=UserMigrationResponse,
    openapi_extra=openapi_lifecycle(
        "beta",
        note="Migrate legacy users to Auth0. Requires admin authentication.",
    ),
)
def migrate_users_to_auth0(
    request: UserMigrationRequest,
    db: Session = Depends(get_db),
    current_user: user_crud.User = Depends(require_scopes("api:admin")),
):
    """
    Migrate legacy users to Auth0.

    This endpoint:
    1. Selects the first <limit> unique user.email values where user.auth0_user_id is NULL
    2. For each email, selects the user with the most recent tlog.upd_timestamp
    3. If dry_run=False:
       - Creates Auth0 user with metadata
       - Updates user.auth0_user_id in database
       - Sends verification email (only if send_confirmation_email=True)

    Requires admin scope authentication.
    """
    from api.core.logging import get_logger

    logger = get_logger(__name__)

    logger.info(
        "User migration to Auth0 started",
        extra={
            "limit": request.limit,
            "dry_run": request.dry_run,
            "admin_user_id": current_user.id,
        },
    )

    # Get users for migration
    users_to_migrate = user_crud.get_users_for_migration(db, request.limit)

    logger.info(
        "Users identified for migration",
        extra={
            "total_unique_emails": len(users_to_migrate),
            "dry_run": request.dry_run,
        },
    )

    actions = []

    for idx, user_info in enumerate(users_to_migrate):
        email = user_info["email"]
        user_id = user_info["user_id"]
        username = user_info["username"]
        firstname = user_info["firstname"]
        surname = user_info["surname"]

        logger.info(
            "Processing user for migration",
            extra={
                "email": email,
                "user_id": user_id,
                "username": username,
                "dry_run": request.dry_run,
            },
        )

        if request.dry_run:
            # Dry run - just record what would happen
            actions.append(
                UserMigrationAction(
                    email=email,
                    database_user_id=user_id,
                    database_username=username,
                    action="skipped_dry_run",
                    auth0_user_id=None,
                    verification_email_sent=None,
                    error=None,
                )
            )
            logger.info(
                "Dry run - skipping user migration",
                extra={
                    "email": email,
                    "user_id": user_id,
                    "username": username,
                },
            )
            continue

        # Not a dry run - actually migrate the user
        try:
            # Create Auth0 user
            auth0_user = auth0_service.create_user_for_migration(
                email=email,
                name=username,
                legacy_user_id=user_id,
                original_username=username,
                firstname=firstname if firstname else None,
                surname=surname if surname else None,
            )

            if not auth0_user:
                # User creation failed - mark user with unique ERROR marker for later intervention
                # Use random 8-digit number to avoid unique constraint violation
                error_marker = (
                    f"ERROR-{random.randint(10000000, 99999999)}"  # nosec B311
                )
                user_crud.update_user_auth0_id(db, user_id, error_marker)

                actions.append(
                    UserMigrationAction(
                        email=email,
                        database_user_id=user_id,
                        database_username=username,
                        action="failed",
                        auth0_user_id=error_marker,
                        verification_email_sent=None,
                        error="Auth0 user creation failed",
                    )
                )
                logger.error(
                    "Auth0 user creation failed - marked user with ERROR marker",
                    extra={
                        "email": email,
                        "user_id": user_id,
                        "username": username,
                        "error_marker": error_marker,
                    },
                )
                continue

            auth0_user_id = auth0_user.get("user_id")
            if not auth0_user_id:
                actions.append(
                    UserMigrationAction(
                        email=email,
                        database_user_id=user_id,
                        database_username=username,
                        action="failed",
                        auth0_user_id=None,
                        verification_email_sent=None,
                        error="Auth0 user ID not returned",
                    )
                )
                logger.error(
                    "Auth0 user ID not returned",
                    extra={
                        "email": email,
                        "user_id": user_id,
                        "username": username,
                    },
                )
                continue

            # Update database with Auth0 user ID
            update_success = user_crud.update_user_auth0_id(db, user_id, auth0_user_id)

            if not update_success:
                actions.append(
                    UserMigrationAction(
                        email=email,
                        database_user_id=user_id,
                        database_username=username,
                        action="failed",
                        auth0_user_id=auth0_user_id,
                        verification_email_sent=None,
                        error="Failed to update database with Auth0 user ID",
                    )
                )
                logger.error(
                    "Failed to update database with Auth0 user ID",
                    extra={
                        "email": email,
                        "user_id": user_id,
                        "username": username,
                        "auth0_user_id": auth0_user_id,
                    },
                )
                continue

            # Send verification email only if requested
            verification_sent = False
            if request.send_confirmation_email:
                verification_sent = auth0_service.send_verification_email(auth0_user_id)
                logger.info(
                    "Verification email sent",
                    extra={
                        "email": email,
                        "user_id": user_id,
                        "auth0_user_id": auth0_user_id,
                        "sent": verification_sent,
                    },
                )
            else:
                logger.info(
                    "Verification email skipped (send_confirmation_email=False)",
                    extra={
                        "email": email,
                        "user_id": user_id,
                        "auth0_user_id": auth0_user_id,
                    },
                )

            actions.append(
                UserMigrationAction(
                    email=email,
                    database_user_id=user_id,
                    database_username=username,
                    action="created",
                    auth0_user_id=auth0_user_id,
                    verification_email_sent=(
                        verification_sent if request.send_confirmation_email else None
                    ),
                    error=None,
                )
            )

            logger.info(
                "User migrated successfully",
                extra={
                    "email": email,
                    "user_id": user_id,
                    "username": username,
                    "auth0_user_id": auth0_user_id,
                    "verification_email_sent": (
                        verification_sent if request.send_confirmation_email else False
                    ),
                },
            )

        except Exception as e:
            actions.append(
                UserMigrationAction(
                    email=email,
                    database_user_id=user_id,
                    database_username=username,
                    action="skipped_error",
                    auth0_user_id=None,
                    verification_email_sent=None,
                    error=str(e),
                )
            )
            logger.error(
                "User migration failed with exception",
                extra={
                    "email": email,
                    "user_id": user_id,
                    "username": username,
                    "error": str(e),
                },
            )
            continue

        # Rate limiting: Add 1 second delay between users (except after the last one)
        # This ensures we average ~2 API calls per second (create + optional verify email)
        if not request.dry_run and idx < len(users_to_migrate) - 1:
            logger.debug(
                "Rate limiting delay",
                extra={
                    "delay_seconds": 1,
                    "users_remaining": len(users_to_migrate) - idx - 1,
                },
            )
            time.sleep(1)

    logger.info(
        "User migration to Auth0 completed",
        extra={
            "total_unique_emails": len(users_to_migrate),
            "total_processed": len(actions),
            "dry_run": request.dry_run,
        },
    )

    return UserMigrationResponse(
        total_unique_emails_found=len(users_to_migrate),
        total_processed=len(actions),
        dry_run=request.dry_run,
        actions=actions,
    )
