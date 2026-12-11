"""make user.auth0_user_id unique

Revision ID: c41e8a9d2f6b
Revises: 0fa25efd1fbf
Create Date: 2026-12-11 12:00:00.000000

One Auth0 identity must map to at most one member. Until now the column had a
plain index, and the API's sign-in fallback could copy an identity onto a
second member (security audit findings 2-5). The fallback is gone; this makes
the database refuse such a binding as well.

- Empty strings are cleared to NULL first. An empty auth0_user_id means "not
  linked", and NULLs do not collide in a unique index. The user table's
  upd_timestamp trigger is disabled around that UPDATE, because clearing a
  blank binding is not an edit to the member.
- If any real value is still shared by more than one member, the migration
  aborts and lists the values and user ids, so they can be resolved with the
  admin tools first. It never picks a winner itself.
- ix_user_auth0_user_id is then recreated as a unique index under the same
  name, so the model (unique=True, index=True) and autogenerate agree.

The downgrade restores the plain index. Cleared empty strings stay NULL.

Row counts are logged for the `make migrate-*` audit trail.
"""

import logging
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c41e8a9d2f6b"
down_revision: Union[str, Sequence[str], None] = "0fa25efd1fbf"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")

_INDEX = "ix_user_auth0_user_id"
_TRIGGER = "set_upd_timestamp_utc"


def _trigger_enabled(conn: sa.engine.Connection) -> bool:
    state = conn.execute(
        sa.text("""
            SELECT tgenabled
            FROM pg_trigger
            WHERE tgrelid = '"user"'::regclass AND tgname = :name
            """),
        {"name": _TRIGGER},
    ).scalar()
    return state == "O"


def _has_index(conn: sa.engine.Connection) -> bool:
    return (
        conn.execute(
            sa.text("SELECT 1 FROM pg_indexes WHERE indexname = :name"),
            {"name": _INDEX},
        ).scalar()
        is not None
    )


def upgrade() -> None:
    conn = op.get_bind()

    toggle_trigger = _trigger_enabled(conn)
    if toggle_trigger:
        op.execute(f'ALTER TABLE "user" DISABLE TRIGGER {_TRIGGER}')
    result = conn.execute(
        sa.text('UPDATE "user" SET auth0_user_id = NULL WHERE auth0_user_id = \'\'')
    )
    if toggle_trigger:
        op.execute(f'ALTER TABLE "user" ENABLE TRIGGER {_TRIGGER}')
    logger.info(
        "Cleared empty user.auth0_user_id to NULL: %d row(s) updated", result.rowcount
    )

    duplicates = conn.execute(sa.text("""
            SELECT auth0_user_id, array_agg(id ORDER BY id) AS user_ids
            FROM "user"
            WHERE auth0_user_id IS NOT NULL
            GROUP BY auth0_user_id
            HAVING count(*) > 1
            ORDER BY auth0_user_id
            """)).fetchall()
    if duplicates:
        for row in duplicates:
            logger.error(
                "auth0_user_id %s is shared by user ids %s",
                row.auth0_user_id,
                list(row.user_ids),
            )
        raise RuntimeError(
            f"{len(duplicates)} auth0_user_id value(s) are shared by more than "
            "one member (listed above). Resolve them with the admin tools, "
            "then rerun the migration."
        )
    logger.info("No shared auth0_user_id values found")

    if _has_index(conn):
        op.drop_index(_INDEX, table_name="user")
    op.create_index(_INDEX, "user", ["auth0_user_id"], unique=True)
    logger.info("Created unique index %s on user(auth0_user_id)", _INDEX)


def downgrade() -> None:
    conn = op.get_bind()
    if _has_index(conn):
        op.drop_index(_INDEX, table_name="user")
    op.create_index(_INDEX, "user", ["auth0_user_id"], unique=False)
    logger.info("Restored non-unique index %s on user(auth0_user_id)", _INDEX)
