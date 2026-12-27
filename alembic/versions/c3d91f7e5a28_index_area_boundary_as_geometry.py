"""index area boundary as geometry

Revision ID: c3d91f7e5a28
Revises: b6a618d49225
Create Date: 2026-12-27 19:45:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3d91f7e5a28"
down_revision: Union[str, Sequence[str], None] = "b6a618d49225"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Index the geometry cast that point-in-area queries filter on.

    ix_area_boundary_gist covers the geography column, so it can't serve them.
    Keep it: api/services/grid_system.py still compares geographies.
    """
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY ix_area_boundary_geom_gist "
            "ON area USING gist ((boundary::geometry))"
        )
        # The planner has no statistics for a new index expression until then
        op.execute("ANALYZE area")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY ix_area_boundary_geom_gist")
