"""
Scheduled task: keep deleted photos hidden, and report what is due for hard deletion.

Run as: python -m api.commands.photo_housekeeping [--report-only] [--no-email]

Invoked daily by an EventBridge schedule that runs the API's own task definition with
this command (terraform/modules/scheduled-command). Every step is idempotent, so a
missed or repeated run does no harm:

1. Fill tphoto.user_id from the photo's log where it is missing.
2. Soft-delete live photos that have no log. The FK on tphoto.tlog_id sets it NULL
   when a log row is deleted directly (the old pg_cron draft clean-up did this),
   which left the photo live and public with nothing to show it on.
3. Hide every deleted photo whose objects are still public. This catches anything a
   request handler failed to hide, and photos deleted by SQL rather than the API.
   Only photos in this environment's bucket are touched.
4. Hard-delete report: hidden objects older than PHOTO_DELETION_PERIOD_DAYS. While
   PHOTO_HARD_DELETE_DRY_RUN is true (the default) nothing is deleted. Otherwise each
   due object gets a delete marker (DeleteObject without a VersionId); the older
   versions stay in the versioned bucket until a lifecycle rule expires them, so even
   a "live" run can be undone by removing the marker.
5. Email the report to OPS_EMAIL when there is anything to report.

--report-only changes nothing at all (no database writes, no tagging, no purges) and
prints what each step would do. Use it for a first run against a real database.
Locally, .env may point PHOTOS_S3_BUCKET and PHOTOS_SERVER_ID at staging; set both
explicitly when reporting on production, or every row counts as another bucket's.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Optional

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from api.core.config import settings
from api.core.logging import get_logger, setup_logging
from api.models.photo_hidden_object import PhotoHiddenObject
from api.models.tphoto import TPhoto
from api.models.user import TLog
from api.services.email_service import email_service
from api.services.photo_storage import (
    HIDDEN_TAG_KEY,
    HIDDEN_TAG_VALUE,
    PhotoStorage,
    forget_opengraph_cards,
)

logger = get_logger(__name__)

HIDE_BATCH = 200
REPORT_SAMPLE = 50
# S3 error codes for a key whose current version is a delete marker or absent.
GONE_CODES = {"NoSuchKey", "404", "MethodNotAllowed"}

FILL_USER_IDS_SQL = """
    UPDATE tphoto p SET user_id = l.user_id
    FROM tlog l
    WHERE l.id = p.tlog_id AND p.user_id IS NULL
"""
COUNT_MISSING_USER_IDS_SQL = """
    SELECT count(*) FROM tphoto p JOIN tlog l ON l.id = p.tlog_id
    WHERE p.user_id IS NULL
"""


@dataclass
class HousekeepingReport:
    """What one run did (or, with report_only, would do)."""

    report_only: bool
    dry_run: bool
    user_ids_filled: int = 0
    orphans_soft_deleted: int = 0
    photos_hidden: int = 0
    objects_hidden: int = 0
    hide_failed: list[int] = field(default_factory=list)
    still_public_other_bucket: int = 0
    purge: str = "none"
    due_objects: int = 0
    due_photos: int = 0
    due_bytes: int = 0
    due_by_reason: Counter = field(default_factory=Counter)
    due_sample: list[tuple[str, Optional[int], str, datetime]] = field(
        default_factory=list
    )
    due_next_week: int = 0
    hidden_total: int = 0
    erased: int = 0
    erase_failed: int = 0
    already_gone: int = 0
    # Due but no longer hidden: left alone and reported for a person to check.
    erase_skipped: list[str] = field(default_factory=list)

    @property
    def worth_sending(self) -> bool:
        return bool(
            self.orphans_soft_deleted
            or self.photos_hidden
            or self.hide_failed
            or self.due_objects
            or self.erased
            or self.erase_failed
            or self.erase_skipped
        )


def _pending_hide_query(db: Session):
    return db.query(TPhoto).filter(
        TPhoto.deleted_ind != "N",
        TPhoto.storage_state == "public",
    )


def fill_user_ids(db: Session, report: HousekeepingReport) -> None:
    if report.report_only:
        report.user_ids_filled = int(
            db.execute(text(COUNT_MISSING_USER_IDS_SQL)).scalar() or 0
        )
        return
    result = db.execute(text(FILL_USER_IDS_SQL))
    db.commit()
    report.user_ids_filled = int(result.rowcount or 0)  # type: ignore[attr-defined]
    logger.info(f"Filled tphoto.user_id from tlog: {report.user_ids_filled} rows")


def soft_delete_orphans(db: Session, report: HousekeepingReport, now: datetime):
    orphans = db.query(TPhoto).filter(
        TPhoto.deleted_ind == "N", TPhoto.tlog_id.is_(None)
    )
    if report.report_only:
        report.orphans_soft_deleted = orphans.count()
        return
    rowcount = orphans.update(
        {TPhoto.deleted_ind: "Y", TPhoto.deleted_at: now},
        synchronize_session=False,
    )
    db.commit()
    report.orphans_soft_deleted = int(rowcount or 0)
    logger.info(
        f"Soft-deleted live photos with no log: {report.orphans_soft_deleted} rows"
    )


def _forget_cards_showing(db: Session, photo_ids: list[int]) -> None:
    """Delete the OG cards that may show these photos (I10).

    These photos were deleted without a request handler forgetting their cards
    (by SQL, or a handler that failed). A photo whose log is gone has no known
    trig, and no new card can select it, so only photos still on a log count.
    """
    if not photo_ids:
        return
    rows = (
        db.query(TLog.id, TLog.trig_id)
        .join(TPhoto, TPhoto.tlog_id == TLog.id)
        .filter(TPhoto.id.in_(photo_ids))
        .distinct()
        .all()
    )
    forget_opengraph_cards(
        db, log_ids=[int(lid) for lid, _ in rows], trig_ids=[t for _, t in rows]
    )


def hide_pending(db: Session, storage: PhotoStorage, report: HousekeepingReport):
    own = _pending_hide_query(db).filter(TPhoto.server_id == storage.server_id)
    report.still_public_other_bucket = (
        _pending_hide_query(db).filter(TPhoto.server_id != storage.server_id).count()
    )
    if report.report_only:
        report.photos_hidden = own.count()
        return

    # Ids first: hiding changes storage_state, which would shift an offset query.
    ids = [int(pid) for (pid,) in own.with_entities(TPhoto.id).order_by(TPhoto.id)]
    for i in range(0, len(ids), HIDE_BATCH):
        batch = db.query(TPhoto).filter(TPhoto.id.in_(ids[i : i + HIDE_BATCH])).all()
        result = storage.hide_photos(db, batch, reason="housekeeping")
        report.photos_hidden += result.photos
        report.objects_hidden += result.objects
        report.hide_failed.extend(result.failed_photo_ids)
    _forget_cards_showing(db, ids)
    report.purge = storage.flush_purges(
        db, bulk_threshold=settings.PHOTO_PURGE_BULK_THRESHOLD
    )


def _due_query(db: Session, bucket: str, cutoff: datetime):
    return db.query(PhotoHiddenObject).filter(
        PhotoHiddenObject.bucket == bucket,
        PhotoHiddenObject.restored_at.is_(None),
        PhotoHiddenObject.erased_at.is_(None),
        PhotoHiddenObject.hidden_at < cutoff,
    )


def report_due(
    db: Session, storage: PhotoStorage, report: HousekeepingReport, now: datetime
) -> list[PhotoHiddenObject]:
    period = timedelta(days=settings.PHOTO_DELETION_PERIOD_DAYS)
    cutoff = now - period
    due = _due_query(db, storage.bucket, cutoff).order_by(
        PhotoHiddenObject.hidden_at, PhotoHiddenObject.id
    )
    entries = due.all()
    report.due_objects = len(entries)
    report.due_by_reason = Counter(str(e.reason) for e in entries)
    photo_ids = {int(e.photo_id) for e in entries if e.photo_id is not None}
    report.due_photos = len(photo_ids)
    if photo_ids:
        report.due_bytes = int(
            db.query(
                func.coalesce(
                    func.sum(
                        func.coalesce(TPhoto.filesize, 0)
                        + func.coalesce(TPhoto.icon_filesize, 0)
                    ),
                    0,
                )
            )
            .filter(TPhoto.id.in_(photo_ids))
            .scalar()
            or 0
        )
    report.due_sample = [
        (str(e.s3_key), e.photo_id, str(e.reason), e.hidden_at)
        for e in entries[:REPORT_SAMPLE]
    ]
    report.due_next_week = (
        _due_query(db, storage.bucket, cutoff + timedelta(days=7)).count()
        - report.due_objects
    )
    report.hidden_total = (
        db.query(PhotoHiddenObject)
        .filter(
            PhotoHiddenObject.bucket == storage.bucket,
            PhotoHiddenObject.restored_at.is_(None),
            PhotoHiddenObject.erased_at.is_(None),
        )
        .count()
    )
    return entries


def erase_due(
    db: Session,
    storage: PhotoStorage,
    entries: list[PhotoHiddenObject],
    report: HousekeepingReport,
    now: datetime,
) -> None:
    """
    Add a delete marker to each due object. Never deletes a version.

    The ledger alone is not trusted: an object is deleted only while it still
    carries the hidden tag and its photo row (if any) is still deleted. Anything
    else means the photo was brought back outside PhotoStorage.restore_photo, so
    the object is left alone and listed in the report.
    """
    photo_ids = {int(e.photo_id) for e in entries if e.photo_id is not None}
    live_photo_ids = (
        {
            int(pid)
            for (pid,) in db.query(TPhoto.id).filter(
                TPhoto.id.in_(photo_ids), TPhoto.deleted_ind == "N"
            )
        }
        if photo_ids
        else set()
    )
    for entry in entries:
        key = str(entry.s3_key)
        if entry.photo_id is not None and int(entry.photo_id) in live_photo_ids:
            report.erase_skipped.append(key)
            continue
        try:
            tags = storage.s3.get_object_tagging(Bucket=storage.bucket, Key=key)
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in GONE_CODES:
                # Already deleted (e.g. by hand): nothing left to do.
                setattr(entry, "erased_at", now)
                report.already_gone += 1
                continue
            logger.error(
                "Failed to read tags of hidden photo object",
                extra={"key": key, "error": str(e)},
            )
            report.erase_failed += 1
            continue
        except BotoCoreError as e:
            logger.error(
                "Failed to read tags of hidden photo object",
                extra={"key": key, "error": str(e)},
            )
            report.erase_failed += 1
            continue
        tag_set = {t["Key"]: t["Value"] for t in tags.get("TagSet", [])}
        if tag_set.get(HIDDEN_TAG_KEY) != HIDDEN_TAG_VALUE:
            report.erase_skipped.append(key)
            continue
        try:
            # No VersionId: in a versioned bucket this only adds a delete marker.
            storage.s3.delete_object(Bucket=storage.bucket, Key=key)
        except (ClientError, BotoCoreError) as e:
            logger.error(
                "Failed to delete hidden photo object",
                extra={"key": key, "error": str(e)},
            )
            report.erase_failed += 1
            continue
        setattr(entry, "erased_at", now)
        report.erased += 1
    db.commit()


def run_housekeeping(
    db: Session,
    storage: Optional[PhotoStorage] = None,
    *,
    report_only: bool = False,
    now: Optional[datetime] = None,
) -> HousekeepingReport:
    now = now or datetime.now(UTC)
    storage = storage or PhotoStorage(defer_purge=True)
    storage.defer_purge = True
    report = HousekeepingReport(
        report_only=report_only, dry_run=settings.PHOTO_HARD_DELETE_DRY_RUN
    )

    fill_user_ids(db, report)
    soft_delete_orphans(db, report, now)
    hide_pending(db, storage, report)
    entries = report_due(db, storage, report, now)
    if entries and not report.report_only and not report.dry_run:
        erase_due(db, storage, entries, report, now)
    return report


def _size(n: int) -> str:
    size = float(n)
    for unit in ("bytes", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def format_report(report: HousekeepingReport) -> str:
    env = settings.ENVIRONMENT
    days = settings.PHOTO_DELETION_PERIOD_DAYS
    would = " (would be)" if report.report_only else ""
    lines = [
        f"Photo housekeeping report ({env}, bucket {settings.PHOTOS_S3_BUCKET})",
        f"Time (UTC): {datetime.now(UTC).isoformat(timespec='seconds')}",
    ]
    if report.report_only:
        lines.append("REPORT ONLY: nothing was changed.")
    lines += [
        "",
        "Clean-up",
        f"  Photos given their uploader from the log{would}: {report.user_ids_filled}",
        f"  Live photos with no log, soft-deleted{would}: {report.orphans_soft_deleted}",
        f"  Deleted photos hidden{would}: {report.photos_hidden}"
        + (f" ({report.objects_hidden} objects)" if report.objects_hidden else ""),
    ]
    if report.hide_failed:
        ids = ", ".join(str(i) for i in report.hide_failed[:REPORT_SAMPLE])
        lines.append(
            f"  FAILED to hide (still public, retried tomorrow): "
            f"{len(report.hide_failed)}: {ids}"
        )
    if report.still_public_other_bucket:
        lines.append(
            f"  Deleted photos in another environment's bucket (not touched): "
            f"{report.still_public_other_bucket}"
        )
    if report.purge != "none":
        lines.append(
            "  CDN purge: "
            + (
                "whole photo hostname (too many URLs)"
                if report.purge == "bulk"
                else "per URL"
            )
        )

    mode = "DRY RUN, nothing deleted" if report.dry_run else "LIVE"
    lines += [
        "",
        f"Hard delete ({mode})",
        f"  Hidden objects in total: {report.hidden_total}",
        f"  Hidden more than {days} days, due for deletion: {report.due_objects} "
        f"objects from {report.due_photos} photos (about {_size(report.due_bytes)} "
        "of photos with rows)",
        f"  Becoming due in the next 7 days: {report.due_next_week} objects",
    ]
    for reason, n in sorted(report.due_by_reason.items()):
        lines.append(f"    {reason}: {n}")
    if not report.dry_run and not report.report_only:
        lines.append(
            f"  Delete markers added: {report.erased}"
            + (f", FAILED: {report.erase_failed}" if report.erase_failed else "")
        )
        if report.already_gone:
            lines.append(f"  Already deleted, ledger closed: {report.already_gone}")
        if report.erase_skipped:
            keys = ", ".join(report.erase_skipped[:REPORT_SAMPLE])
            lines.append(
                f"  SKIPPED, no longer hidden (photo restored outside the API? "
                f"please check): {len(report.erase_skipped)}: {keys}"
            )
        lines.append(
            "  Older versions are kept by bucket versioning; remove a delete marker "
            "to bring an object back."
        )
    if report.due_sample:
        lines += ["", f"Due objects (oldest {len(report.due_sample)}):"]
        for key, photo_id, reason, hidden_at in report.due_sample:
            lines.append(
                f"  {key}  photo {photo_id if photo_id is not None else '-'}  "
                f"{reason}  hidden {hidden_at:%Y-%m-%d}"
            )
    return "\n".join(lines) + "\n"


def send_report(report: HousekeepingReport) -> bool:
    env = settings.ENVIRONMENT
    prefix = "" if env == "production" else f"[{env}] "
    if report.hide_failed or report.erase_failed:
        summary = "failures"
    elif report.erase_skipped:
        summary = f"{len(report.erase_skipped)} objects need checking"
    elif report.due_objects:
        verb = "due" if report.dry_run else "deleted"
        n = report.due_objects if report.dry_run else report.erased
        summary = f"{n} objects {verb}"
    else:
        # Orphans soft-deleted in this run are hidden in the same run, so they
        # are already counted in photos_hidden.
        summary = f"{report.photos_hidden} photos hidden"
    return email_service.send_contact_email(
        to_email=settings.OPS_EMAIL,
        reply_to="contact@trigpointing.uk",
        subject=f"{prefix}Photo housekeeping: {summary}",
        message=format_report(report),
        name="TrigpointingUK photo housekeeping",
    )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="change nothing; print what each step would do",
    )
    parser.add_argument("--no-email", action="store_true", help="print, do not email")
    args = parser.parse_args(argv)
    # Without this, info lines and purge warnings never reach CloudWatch.
    setup_logging()

    from api.db.database import get_session_local

    db: Session = get_session_local()()
    try:
        report = run_housekeeping(db, report_only=args.report_only)
    except Exception:
        logger.exception("Photo housekeeping failed")
        return 1
    finally:
        db.close()

    text_report = format_report(report)
    print(text_report)
    if report.worth_sending and not args.no_email and not args.report_only:
        if not send_report(report):
            logger.error("Failed to send photo housekeeping report")
            return 1
    return 1 if (report.hide_failed or report.erase_failed) else 0


if __name__ == "__main__":
    sys.exit(main())
