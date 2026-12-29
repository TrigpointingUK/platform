"""require a username on every member

The model has always declared user.name as NOT NULL, but the column in PostgreSQL
allows NULL, and the import from MySQL in 2025 turned blank names into NULL. A member
without a name makes GET /v1/users/{id} fail (PLATFORM-API-H) and appears as "None"
in the member directory.

Gives those members the name user_<id>, the fallback already used for archives and
downloads, then makes the column NOT NULL.

Revision ID: a93f5d17c2e8
Revises: e7a42c90d3b6
Create Date: 2026-12-29 11:00:00.000000

"""

import logging
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

logger = logging.getLogger(__name__)

# revision identifiers, used by Alembic.
revision: str = "a93f5d17c2e8"
down_revision: Union[str, Sequence[str], None] = "e7a42c90d3b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    result = op.get_bind().execute(
        sa.text(
            "UPDATE \"user\" SET name = 'user_' || id "
            "WHERE name IS NULL OR btrim(name) = ''"
        )
    )
    logger.info("Named members without a username: %d row(s) updated", result.rowcount)

    op.alter_column("user", "name", existing_type=sa.String(30), nullable=False)


def downgrade() -> None:
    # The placeholder names are kept: there was no name to go back to.
    op.alter_column("user", "name", existing_type=sa.String(30), nullable=True)
