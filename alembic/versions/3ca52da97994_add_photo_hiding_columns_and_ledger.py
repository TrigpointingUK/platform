"""add photo hiding columns, hidden-object ledger, and stop draft cleanup orphaning photos

Supports soft deletion by S3 object tag (terraform/common/photo-storage.tf):

- tphoto.user_id records the uploader directly, with no foreign key, so a photo keeps
  its owner after its log, or the member's account, is deleted. Filled in from tlog.
- tphoto.deleted_at starts the 30-day deletion period.
- tphoto.storage_state says whether the photo's S3 objects are still public or have
  been hidden by tag. A row with deleted_ind <> 'N' that is still 'public' is waiting
  for the scheduled task to hide its objects.
- photo_hidden_object lists every S3 key that has been hidden, including keys that
  have no tphoto row (files left behind by old deletions) and rotation revisions. The
  hard-delete report is built from it, and restoring a photo marks its keys restored.

The pg_cron job cleanup_abandoned_draft_logs deleted draft logs with raw SQL, so the
foreign key set tphoto.tlog_id to NULL and left the photos live (deleted_ind='N') and
public. It now marks those photos deleted first. pg_cron exists only in the production
database; elsewhere that step is skipped, as in a5b6c7d8e9f0.

Revision ID: 3ca52da97994
Revises: 93c3df6e8e26
Create Date: 2026-12-13 10:00:00.000000

"""

import logging
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

logger = logging.getLogger(__name__)

# revision identifiers, used by Alembic.
revision: str = "3ca52da97994"
down_revision: Union[str, Sequence[str], None] = "93c3df6e8e26"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JOB_NAME = "cleanup_abandoned_draft_logs"
CRON_EXPRESSION = "0 * * * *"  # Every hour

# Both statements run in one transaction, so NOW() is the same in each.
NEW_CLEANUP_SQL = (
    "UPDATE tphoto SET deleted_ind = 'Y', deleted_at = NOW() "
    "WHERE deleted_ind = 'N' AND tlog_id IN ("
    "SELECT id FROM tlog WHERE status = 'D' "
    "AND upd_timestamp < NOW() - INTERVAL '24 hours'); "
    "DELETE FROM tlog WHERE status = 'D' "
    "AND upd_timestamp < NOW() - INTERVAL '24 hours'"
)
OLD_CLEANUP_SQL = (
    "DELETE FROM tlog WHERE status = 'D' "
    "AND upd_timestamp < NOW() - INTERVAL '24 hours'"
)


def _cron_available(connection) -> bool:
    return bool(
        connection.execute(
            sa.text("SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'cron')")
        ).scalar()
    )


def _reschedule(connection, command: str) -> None:
    if not _cron_available(connection):
        logger.info("pg_cron not available; leaving %s unscheduled", JOB_NAME)
        return
    removed = connection.execute(
        sa.text(
            "SELECT cron.unschedule(jobid) FROM cron.job WHERE jobname = :jobname"
        ).bindparams(jobname=JOB_NAME)
    ).rowcount
    connection.execute(
        sa.text("SELECT cron.schedule(:jobname, :cron, :command)").bindparams(
            jobname=JOB_NAME, cron=CRON_EXPRESSION, command=command
        )
    )
    logger.info(
        "Rescheduled pg_cron job %s (%d previous job(s) removed)", JOB_NAME, removed
    )


def upgrade() -> None:
    connection = op.get_bind()

    op.add_column("tphoto", sa.Column("user_id", sa.Integer(), nullable=True))
    op.create_index("ix_tphoto_user_id", "tphoto", ["user_id"])
    op.add_column(
        "tphoto", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "tphoto",
        sa.Column(
            "storage_state",
            sa.String(10),
            nullable=False,
            server_default="public",
        ),
    )
    op.create_check_constraint(
        "ck_tphoto_storage_state",
        "tphoto",
        "storage_state IN ('public', 'hidden')",
    )
    # The scheduled task looks for rows that are deleted but still public.
    op.create_index(
        "ix_tphoto_pending_hide",
        "tphoto",
        ["id"],
        postgresql_where=sa.text("deleted_ind <> 'N' AND storage_state = 'public'"),
    )

    result = connection.execute(
        sa.text(
            "UPDATE tphoto p SET user_id = l.user_id "
            "FROM tlog l WHERE l.id = p.tlog_id AND p.user_id IS NULL"
        )
    )
    logger.info("Set tphoto.user_id from tlog: %d row(s) updated", result.rowcount)

    op.create_table(
        "photo_hidden_object",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bucket", sa.String(63), nullable=False),
        sa.Column("s3_key", sa.String(255), nullable=False),
        # No foreign keys: entries must outlive the photo and user rows.
        sa.Column("photo_id", sa.Integer(), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.String(40), nullable=False),
        sa.Column(
            "hidden_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("restored_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("erased_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_photo_hidden_object_photo_id", "photo_hidden_object", ["photo_id"]
    )
    # At most one open (neither restored nor erased) entry per object.
    op.create_index(
        "uq_photo_hidden_object_open_key",
        "photo_hidden_object",
        ["bucket", "s3_key"],
        unique=True,
        postgresql_where=sa.text("restored_at IS NULL AND erased_at IS NULL"),
    )

    _reschedule(connection, NEW_CLEANUP_SQL)


def downgrade() -> None:
    connection = op.get_bind()
    _reschedule(connection, OLD_CLEANUP_SQL)

    op.drop_index("uq_photo_hidden_object_open_key", table_name="photo_hidden_object")
    op.drop_index("ix_photo_hidden_object_photo_id", table_name="photo_hidden_object")
    op.drop_table("photo_hidden_object")
    op.drop_index("ix_tphoto_pending_hide", table_name="tphoto")
    op.drop_constraint("ck_tphoto_storage_state", "tphoto", type_="check")
    op.drop_column("tphoto", "storage_state")
    op.drop_column("tphoto", "deleted_at")
    op.drop_index("ix_tphoto_user_id", table_name="tphoto")
    op.drop_column("tphoto", "user_id")
