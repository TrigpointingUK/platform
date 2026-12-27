"""index postcode prefixes in C collation

Revision ID: b6a618d49225
Revises: f4e1a9c2b7d3
Create Date: 2026-12-27 17:12:38.654832

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b6a618d49225"
down_revision: Union[str, Sequence[str], None] = "f4e1a9c2b7d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Support LIKE 'prefix%' and ORDER BY code even in a non-C database."""
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY idx_postcodes_code_c "
            'ON postcodes (code COLLATE "C")'
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY idx_postcodes_code_c")
