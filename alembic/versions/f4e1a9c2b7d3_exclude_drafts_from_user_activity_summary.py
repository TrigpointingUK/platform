"""exclude draft logs from user_activity_summary

Security audit run-3 #35: the view counted draft logs, and photos on draft logs,
so the public member directory and the site member count showed how many drafts
a member had, and listed members whose only logs were drafts. Drafts are private
to their owner (see TLOG_NOT_DRAFT in api/models/user.py).

A materialised view can't be replaced in place, so it is dropped and created
again from api/db/user_activity_summary_view.py, with its indexes. The pg_cron
refresh job refers to the view by name and keeps working. The view is filled
when it is created (WITH DATA), so the directory never sees it empty.

Revision ID: f4e1a9c2b7d3
Revises: 3ca52da97994
Create Date: 2026-12-24 12:00:00.000000

"""

import logging
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op
from api.db.user_activity_summary_view import (
    CREATE_USER_ACTIVITY_SUMMARY_VIEW_STATEMENTS,
    DROP_USER_ACTIVITY_SUMMARY_VIEW_STATEMENTS,
)

logger = logging.getLogger("alembic.runtime.migration")

# revision identifiers, used by Alembic.
revision: str = "f4e1a9c2b7d3"
down_revision: Union[str, Sequence[str], None] = "3ca52da97994"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The definition before this revision, which counted drafts. Kept here so the
# downgrade doesn't depend on the shared module, which now holds the new one.
# The indexes are unchanged, so the downgrade takes them from the module.
_OLD_VIEW_SQL = """
    CREATE MATERIALIZED VIEW user_activity_summary AS
    WITH log_stats AS (
        SELECT
            user_id,
            COUNT(*) AS total_logs,
            COUNT(DISTINCT trig_id) AS total_trigs_logged
        FROM tlog
        GROUP BY user_id
    ),
    photo_counts AS (
        SELECT
            tl.user_id,
            COUNT(*) AS total_photos
        FROM tphoto tp
        JOIN tlog tl ON tl.id = tp.tlog_id
        WHERE tp.deleted_ind <> 'Y'
        GROUP BY tl.user_id
    )
    SELECT
        u.id AS user_id,
        u.crt_date AS member_since,
        COALESCE(log_stats.total_logs, 0) AS total_logs,
        COALESCE(log_stats.total_trigs_logged, 0) AS total_trigs_logged,
        COALESCE(photo_counts.total_photos, 0) AS total_photos
    FROM "user" u
    LEFT JOIN log_stats ON log_stats.user_id = u.id
    LEFT JOIN photo_counts ON photo_counts.user_id = u.id
    WHERE
        COALESCE(log_stats.total_logs, 0) > 0
        OR COALESCE(log_stats.total_trigs_logged, 0) > 0
        OR COALESCE(photo_counts.total_photos, 0) > 0
    WITH DATA;
"""


def _summary(label: str) -> None:
    row = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT COUNT(*), COALESCE(SUM(total_logs), 0), "
                "COALESCE(SUM(total_photos), 0) FROM user_activity_summary"
            )
        )
        .one()
    )
    logger.info(
        f"user_activity_summary {label}: {row[0]} members, "
        f"{row[1]} logs, {row[2]} photos"
    )


def _recreate(create_statements: Sequence[str]) -> None:
    _summary("before")
    for statement in DROP_USER_ACTIVITY_SUMMARY_VIEW_STATEMENTS:
        op.execute(sa.text(statement))
    for statement in create_statements:
        op.execute(sa.text(statement))
    _summary("after")


def upgrade() -> None:
    """Recreate the view without draft logs or photos on drafts."""
    _recreate(CREATE_USER_ACTIVITY_SUMMARY_VIEW_STATEMENTS)


def downgrade() -> None:
    """Recreate the view with drafts counted again."""
    _recreate([_OLD_VIEW_SQL, *CREATE_USER_ACTIVITY_SUMMARY_VIEW_STATEMENTS[1:]])
