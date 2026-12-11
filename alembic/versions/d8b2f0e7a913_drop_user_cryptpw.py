"""drop user.cryptpw

Revision ID: d8b2f0e7a913
Revises: c41e8a9d2f6b
Create Date: 2026-12-11 12:05:00.000000

user.cryptpw held the pre-Auth0 Unix crypt password hashes. Its only reader
was POST /v1/legacy/login, which has been removed now that sign-in has been
Auth0-only for over a year. Keeping the hashes was a standing liability: they
still unlocked that endpoint, and anything that could read the user table
could take them (security audit findings 1, 13 and 21).

Deploy the API release that no longer maps this column BEFORE running this
migration. An older task still selects user.cryptpw on every user query and
would fail once the column is gone.

This is irreversible by design. The downgrade re-adds the column empty, so
older code can run again, but the hashes are not restored.
"""

import logging
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d8b2f0e7a913"
down_revision: Union[str, Sequence[str], None] = "c41e8a9d2f6b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")


def upgrade() -> None:
    conn = op.get_bind()
    with_hash = conn.execute(
        sa.text("""SELECT count(*) FROM "user" WHERE coalesce(cryptpw, '') <> ''""")
    ).scalar()
    logger.info("Dropping user.cryptpw: %d row(s) held a value", with_hash)
    op.drop_column("user", "cryptpw")


def downgrade() -> None:
    op.add_column(
        "user",
        sa.Column(
            "cryptpw",
            sa.String(length=100),
            nullable=True,
            server_default=sa.text("''::character varying"),
        ),
    )
    logger.info("Re-added user.cryptpw empty; the old hashes are not restored")
