"""
Orchestration for account deletion and anonymisation (user or admin initiated).
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from typing import Optional, Tuple

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.core.config import settings
from api.core.logging import get_logger
from api.crud import news as news_crud
from api.models.tphoto import TPhoto
from api.models.user import TLog, TPhotoVote, User, UserArchive
from api.schemas.account_deletion import (
    AccountDeletionExecuteResponse,
    AccountDeletionMode,
    AccountDeletionSummaryResponse,
)
from api.services.auth0_service import auth0_service
from api.services.avatar_service import AvatarService
from api.services.cache_invalidator import invalidate_patterns, invalidate_user_caches
from api.services.email_service import email_service
from api.services.photo_storage import PhotoStorage, forget_opengraph_cards

logger = get_logger(__name__)

DELETION_BACKUP_FORMAT_FLAG = "D"


def get_account_deletion_summary(
    db: Session, user: User
) -> AccountDeletionSummaryResponse:
    """Build overview counts for the deletion confirmation UI."""
    user_id = int(user.id)
    log_count = (
        db.query(func.count(TLog.id)).filter(TLog.user_id == user_id).scalar() or 0
    )
    photo_count = (
        db.query(func.count(TPhoto.id))
        .join(TLog, TPhoto.tlog_id == TLog.id)
        .filter(TLog.user_id == user_id, TPhoto.deleted_ind == "N")
        .scalar()
        or 0
    )
    fn = str(user.firstname or "").strip()
    sn = str(user.surname or "").strip()
    full_name = " ".join(p for p in (fn, sn) if p)
    return AccountDeletionSummaryResponse(
        user_id=user_id,
        username=str(user.name or ""),
        full_name=full_name,
        email=str(user.email or ""),
        log_count=int(log_count),
        photo_count=int(photo_count),
    )


def _pick_deleted_username(db: Session) -> str:
    """Return a unique username ``Deleted-XXXXXX`` (six digits)."""
    for _ in range(100):
        suffix = f"{secrets.randbelow(1_000_000):06d}"
        candidate = f"Deleted-{suffix}"
        exists = db.query(User.id).filter(User.name == candidate).first()
        if not exists:
            return candidate
    raise RuntimeError("Could not allocate a unique anonymised username")


def _user_photos_query(db: Session, user_id: int):
    """Every photo the member uploaded, whatever its state.

    Matches on tphoto.user_id and, for rows written before that column existed, on
    the log. Includes photos the member already deleted and photos left without a
    log, which earlier versions of account deletion missed (#4, #50).
    """
    log_ids = db.query(TLog.id).filter(TLog.user_id == user_id)
    return db.query(TPhoto).filter(
        or_(TPhoto.user_id == user_id, TPhoto.tlog_id.in_(log_ids))
    )


def _collect_log_ids_for_user(db: Session, user_id: int) -> list[int]:
    rows = db.query(TLog.id).filter(TLog.user_id == user_id).order_by(TLog.id).all()
    return [int(r[0]) for r in rows]


def _collect_trig_ids_for_user(db: Session, user_id: int) -> list[int]:
    rows = (
        db.query(TLog.trig_id)
        .filter(TLog.user_id == user_id, TLog.trig_id.isnot(None))
        .distinct()
        .all()
    )
    return sorted(int(r[0]) for r in rows)


def _soft_delete_and_hide_user_photos(db: Session, user_id: int) -> Tuple[int, int]:
    """
    Mark all of the member's photos deleted and hide their S3 objects.

    Nothing is erased: the photos stay restorable for the deletion period and are
    then listed by the hard-delete job. Rows are kept even if hiding fails, so the
    scheduled photo task can retry (#35).

    Returns (photos_newly_deleted, photos_not_yet_hidden).
    """
    photos = _user_photos_query(db, user_id).order_by(TPhoto.id).all()
    now = datetime.now(UTC)
    newly_deleted = 0
    for photo in photos:
        if photo.user_id is None:
            setattr(photo, "user_id", user_id)
        if photo.deleted_ind == "N":
            setattr(photo, "deleted_ind", "Y")
            setattr(photo, "deleted_at", now)
            newly_deleted += 1
        db.add(photo)
    db.commit()

    to_hide = [p for p in photos if p.storage_state == "public"]
    not_hidden = 0
    if to_hide:
        try:
            result = PhotoStorage().hide_photos(db, to_hide, reason="account_deleted")
            not_hidden = len(result.failed_photo_ids)
        except Exception:
            logger.exception(
                "Hiding photos during account deletion failed",
                extra={"user_id": user_id},
            )
            not_hidden = len(to_hide)
    return newly_deleted, not_hidden


def _purge_user_logs_and_photos(db: Session, user_id: int) -> Tuple[int, int, int]:
    """
    Soft-delete and hide all photos, then hard-delete all logs for the user.

    The photo rows survive the logs (tlog_id becomes NULL, user_id is kept) so the
    photos can still be restored, and are erased later by the hard-delete job.

    Returns (logs_deleted, photos_deleted, photos_not_yet_hidden).
    """
    from api.crud import tlog as tlog_crud

    photos_deleted, not_hidden = _soft_delete_and_hide_user_photos(db, user_id)
    log_ids = _collect_log_ids_for_user(db, user_id)
    for log_id in log_ids:
        tlog_crud.delete_log_hard(db, log_id=log_id)
    return len(log_ids), photos_deleted, not_hidden


def _forget_member_everywhere(
    db: Session, user_id: int, log_ids: list[int], photo_trig_ids: list[int]
) -> None:
    """Remove derived copies of the member's identity after deletion (#32, #33).

    Deletes the OG cards of their logs (name and avatar) and, when their photos
    were deleted, the cards of the trigs they logged and of every log on those
    trigs, any of which may show their photos. Then clears every cached response
    that can embed their username. This is a rare operation, so clearing whole
    resource families is acceptable.
    """
    forget_opengraph_cards(db, log_ids=log_ids, trig_ids=photo_trig_ids)
    invalidate_user_caches(user_id=user_id)
    invalidate_user_caches()
    invalidate_patterns(
        [
            "log:*",
            "logs:*",
            "photo:*",
            "photos:*",
            "trig:*",
            "search_users*",
            "search_logs*",
            "unified_search*",
            "sitemap:photos*",
        ]
    )


def _send_ops_email(
    *,
    target_user_id: int,
    previous_username: str,
    previous_email: str,
    mode: AccountDeletionMode,
    feedback: Optional[str],
    actor_label: str,
    details_lines: list[str],
) -> None:
    body_lines = [
        "Account deletion report",
        "",
        f"Target user id: {target_user_id}",
        f"Previous username: {previous_username}",
        f"Previous email (if any): {previous_email}",
        f"Mode: {mode.value}",
        f"Actor: {actor_label}",
        f"Time (UTC): {datetime.now(UTC).isoformat()}",
        "",
        "Details:",
        *details_lines,
        "",
    ]
    if feedback and feedback.strip():
        body_lines.extend(["Feedback from user:", feedback.strip(), ""])

    message = "\n".join(body_lines)
    reply_to = (
        previous_email.strip() if previous_email.strip() else "contact@trigpointing.uk"
    )
    ok = email_service.send_contact_email(
        to_email=settings.OPS_EMAIL,
        reply_to=reply_to,
        subject=f"Account deletion: {previous_username} (user {target_user_id})",
        message=message,
        name="TrigpointingUK account system",
        user_id=target_user_id,
        username=previous_username,
    )
    if not ok:
        logger.error(
            "Failed to send account deletion ops email",
            extra={"target_user_id": target_user_id},
        )


def execute_account_deletion(
    db: Session,
    *,
    target_user: User,
    mode: AccountDeletionMode,
    feedback: Optional[str],
    actor_user: User,
    is_admin_action: bool,
) -> AccountDeletionExecuteResponse:
    """
    Apply the chosen deletion policy.

    Auth0 is removed before anonymising local rows (when keeping a placeholder user).
    For full purge, the database user is removed first, then Auth0.
    """
    avatar = AvatarService()

    user_id = int(target_user.id)
    previous_username = str(target_user.name or "")
    previous_email = str(target_user.email or "")
    auth0_id = (
        str(target_user.auth0_user_id).strip() if target_user.auth0_user_id else None
    )

    actor_label = (
        f"admin user_id={int(actor_user.id)}"
        if is_admin_action
        else f"self user_id={int(actor_user.id)}"
    )

    if mode == AccountDeletionMode.purge_all:
        member_log_ids = _collect_log_ids_for_user(db, user_id)
        member_trig_ids = _collect_trig_ids_for_user(db, user_id)
        logs_deleted, photos_deleted, s3_failures = _purge_user_logs_and_photos(
            db, user_id
        )
        db.query(TPhotoVote).filter(TPhotoVote.user_id == user_id).delete(
            synchronize_session=False
        )
        db.query(User).filter(User.id == user_id).delete(synchronize_session=False)
        db.commit()

        if auth0_id and not auth0_service.delete_user(auth0_id):
            logger.warning(
                "Auth0 delete failed after user purge (database user already removed)",
                extra={"auth0_user_id": auth0_id, "user_id": user_id},
            )

        try:
            avatar.delete(user_id)  # avatars bucket is versioned, so recoverable (#34)
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning(
                "Avatar delete failed during purge", extra={"error": str(exc)}
            )
        _forget_member_everywhere(db, user_id, member_log_ids, member_trig_ids)

        details = [
            "User row deleted: yes",
            f"Logs deleted: {logs_deleted}",
            f"Photos deleted (hidden, erasable after "
            f"{settings.PHOTO_DELETION_PERIOD_DAYS} days): {photos_deleted}",
            f"Photos not yet hidden (retried by the photo task): {s3_failures}",
        ]
        _send_ops_email(
            target_user_id=user_id,
            previous_username=previous_username,
            previous_email=previous_email,
            mode=mode,
            feedback=feedback,
            actor_label=actor_label,
            details_lines=details,
        )

        return AccountDeletionExecuteResponse(
            mode=mode,
            user_id=user_id,
            previous_username=previous_username,
            new_username=None,
            logs_anonymised=0,
            photos_deleted=photos_deleted,
            logs_deleted=logs_deleted,
            s3_photo_delete_failures=s3_failures,
            user_row_deleted=True,
        )

    # Anonymise paths: remove Auth0 first so we do not commit DB changes if IdP removal fails.
    if auth0_id and not auth0_service.delete_user(auth0_id):
        logger.error(
            "Auth0 user delete failed; aborting account anonymisation",
            extra={"auth0_user_id": auth0_id, "user_id": user_id},
        )
        raise RuntimeError(
            "Could not remove the login profile from Auth0. No changes were made."
        )

    photos_deleted = 0
    s3_failures = 0

    if mode == AccountDeletionMode.anonymise_delete_photos:
        photos_deleted, s3_failures = _soft_delete_and_hide_user_photos(db, user_id)

    new_name_final = ""
    for attempt in range(100):
        candidate = _pick_deleted_username(db)
        try:
            u = db.query(User).filter(User.id == user_id).with_for_update().one()
            u.name = candidate  # type: ignore[assignment]
            u.firstname = ""  # type: ignore[assignment]
            u.surname = ""  # type: ignore[assignment]
            u.email = ""  # type: ignore[assignment]
            u.homepage = ""  # type: ignore[assignment]
            u.about = ""  # type: ignore[assignment]
            u.auth0_user_id = None  # type: ignore[assignment]
            u.email_valid = "N"  # type: ignore[assignment]
            u.email_ind = "N"  # type: ignore[assignment]
            u.has_avatar = False  # type: ignore[assignment]
            u.ui_prefs = {}  # type: ignore[assignment]
            u.archive_frequency = "N"  # type: ignore[assignment]
            db.query(TLog).filter(TLog.user_id == user_id).update(
                {TLog.ip_addr: None}, synchronize_session=False
            )
            news_crud.delete_dismissals_for_user(db, user_id)
            db.commit()
            new_name_final = candidate
            break
        except IntegrityError:
            db.rollback()
            logger.warning(
                "Anonymised username collision; retrying",
                extra={"attempt": attempt, "candidate": candidate, "user_id": user_id},
            )
    else:
        raise RuntimeError(
            "Failed to anonymise user after repeated username collisions"
        )

    try:
        avatar.delete(user_id)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning(
            "Avatar delete failed during anonymisation", extra={"error": str(exc)}
        )

    logs_anonymised = (
        db.query(func.count(TLog.id)).filter(TLog.user_id == user_id).scalar() or 0
    )

    _forget_member_everywhere(
        db,
        user_id,
        _collect_log_ids_for_user(db, user_id),
        (
            _collect_trig_ids_for_user(db, user_id)
            if mode == AccountDeletionMode.anonymise_delete_photos
            else []
        ),
    )

    details = [
        "User row deleted: no",
        f"New username: {new_name_final}",
        f"Logs retained with ip_addr cleared: {int(logs_anonymised)}",
        f"Photos deleted (hidden, erasable after "
        f"{settings.PHOTO_DELETION_PERIOD_DAYS} days): {photos_deleted}",
        f"Photos not yet hidden (retried by the photo task): {s3_failures}",
    ]
    _send_ops_email(
        target_user_id=user_id,
        previous_username=previous_username,
        previous_email=previous_email,
        mode=mode,
        feedback=feedback,
        actor_label=actor_label,
        details_lines=details,
    )

    return AccountDeletionExecuteResponse(
        mode=mode,
        user_id=user_id,
        previous_username=previous_username,
        new_username=new_name_final,
        logs_anonymised=int(logs_anonymised),
        photos_deleted=photos_deleted,
        logs_deleted=0,
        s3_photo_delete_failures=s3_failures,
        user_row_deleted=False,
    )


def deletion_backup_is_allowed(db: Session, user_id: int, *, is_admin: bool) -> bool:
    """Return False when a non-admin user has already received a deletion backup in 24 hours."""
    if is_admin:
        return True
    cutoff = datetime.now(UTC) - timedelta(hours=24)
    recent = (
        db.query(UserArchive.id)
        .filter(
            UserArchive.user_id == user_id,
            UserArchive.status == "S",
            UserArchive.format_at_send == DELETION_BACKUP_FORMAT_FLAG,
            UserArchive.created_at >= cutoff,
        )
        .first()
    )
    return recent is None


def send_account_deletion_log_backup_email(db: Session, user: User) -> bool:
    """
    Build a published-log zip for ``user`` and email it; record ``user_archive`` for auditing.

    Returns True if the email was accepted by SES. Caller should enforce rate limits.
    """
    from api.services.archive_service import generate_archive_zip

    user_id = int(user.id)
    email_addr = str(user.email or "").strip()
    if not email_addr:
        return False

    archive_format = str(user.archive_format or "R")
    try:
        zip_bytes = generate_archive_zip(db, user, archive_format)
    except Exception as exc:
        logger.error(
            "Deletion backup zip generation failed",
            extra={"user_id": user_id, "error": str(exc)},
        )
        db.add(
            UserArchive(
                user_id=user_id,
                status="F",
                frequency_at_send="N",
                format_at_send=DELETION_BACKUP_FORMAT_FLAG,
                error_message=str(exc)[:2000],
            )
        )
        db.commit()
        return False

    log_count = (
        db.query(func.count(TLog.id))
        .filter(TLog.user_id == user_id, TLog.status == "P")
        .scalar()
        or 0
    )
    username = str(user.name or f"user_{user_id}")
    ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    filename = f"trigpointinguk_{username}_{ts}_pre_deletion.zip"

    fn = (str(user.firstname).strip() if user.firstname else None) or None  # type: ignore[arg-type]
    sn = (str(user.surname).strip() if user.surname else None) or None  # type: ignore[arg-type]

    ok = email_service.send_deletion_backup_email(
        to_email=email_addr,
        username=username,
        zip_bytes=zip_bytes,
        filename=filename,
        log_count=int(log_count),
        user_id=user_id,
        firstname=fn,
        surname=sn,
    )
    db.add(
        UserArchive(
            user_id=user_id,
            status="S" if ok else "F",
            frequency_at_send="N",
            format_at_send=DELETION_BACKUP_FORMAT_FLAG,
            log_count=int(log_count),
            file_size_bytes=len(zip_bytes) if ok else None,
            error_message=None if ok else "Email send failed",
        )
    )
    db.commit()
    return ok
