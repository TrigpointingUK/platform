"""default archive_frequency to yearly for new users

Revision ID: 93c3df6e8e26
Revises: d8b2f0e7a913
Create Date: 2026-12-14 20:00:00.000000

New members now get a yearly data archive unless they opt out. The API sets
archive_frequency='Y' explicitly when it creates a user; this changes the
column default to match, for any insert that leaves it out.

Existing rows are not touched. Which existing members move from 'N' to 'Y'
is a separate, data-only migration.

Deploy the API release whose send_archives job skips members with no
published logs and holds a new member's first yearly archive until the
account's anniversary BEFORE running this migration, or new members would be
mailed an archive the night they join.
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "93c3df6e8e26"
down_revision: Union[str, Sequence[str], None] = "d8b2f0e7a913"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("user", "archive_frequency", server_default="Y")


def downgrade() -> None:
    op.alter_column("user", "archive_frequency", server_default="N")
