"""add trigram indexes for trig waypoint and station number search

Revision ID: e7a42c90d3b6
Revises: c3d91f7e5a28
Create Date: 2026-12-28 22:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e7a42c90d3b6"
down_revision: Union[str, Sequence[str], None] = "c3d91f7e5a28"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Let the location searches in api/crud/locations.py avoid scanning trig.

    They match "name ILIKE ... OR waypoint ILIKE ...", and an OR over four
    station number columns. Postgres can only use indexes for an OR if every
    branch has one, so ix_trig_name_trgm alone doesn't help the first.
    """
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY ix_trig_waypoint_trgm "
            "ON trig USING gin (waypoint gin_trgm_ops)"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY ix_trig_station_numbers_trgm "
            "ON trig USING gin (fb_number gin_trgm_ops, "
            "stn_number_active gin_trgm_ops, "
            "stn_number_passive gin_trgm_ops, "
            "stn_number_osgb36 gin_trgm_ops)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY ix_trig_station_numbers_trgm")
        op.execute("DROP INDEX CONCURRENTLY ix_trig_waypoint_trgm")
