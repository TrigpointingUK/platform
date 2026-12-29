"""make usernames unique

The model has always declared user.name as unique, but the constraint was missing from
PostgreSQL. The API checks for clashes before saving, so only simultaneous requests
could have created a duplicate, and there were none in either database in December 2026.

Only exact matches are refused. Names that differ by case or spacing are left to the
API's check (crud.user.get_user_by_name_any_case), because pairs made before that check
existed are kept.

The constraint's own index replaces ix_user_name.

Revision ID: b27e6c84f1d9
Revises: a93f5d17c2e8
Create Date: 2026-12-29 12:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b27e6c84f1d9"
down_revision: Union[str, Sequence[str], None] = "a93f5d17c2e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_unique_constraint("user_name_key", "user", ["name"])
    op.drop_index("ix_user_name", table_name="user")


def downgrade() -> None:
    op.create_index("ix_user_name", "user", ["name"])
    op.drop_constraint("user_name_key", "user", type_="unique")
