"""fix Alderney trig positions

The four Alderney trigs have WA grid references on the Channel Islands grid
(UTM zone 30N, WGS84), not the British National Grid. Their latitude and
longitude were never converted properly: two are stored at 0,0, one is in the
Atlantic and one is in northern France with its longitude's minus sign missing.

Sets wgs_lat, wgs_long and location from the grid reference. The
trig_location_update_areas trigger refreshes trig_area. The grid reference,
osgb_eastings/northings and original_* columns are unchanged.

A row is only updated if its grid reference is still the one the new position
was worked out from (staging and production differ by a metre for two of them).

Flush the API cache afterwards: trig details and the map's GeoJSON are cached.

Revision ID: d41b7f3e9c06
Revises: c58d2f9b7a14
Create Date: 2026-12-29 21:00:00.000000

"""

import logging
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d41b7f3e9c06"
down_revision: Union[str, Sequence[str], None] = "c58d2f9b7a14"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")

# (id, accepted grid references, latitude, longitude)
POSITIONS = [
    (25773, ["WA 57817 06736", "WA 57817 06737"], 49.710354, -2.198059),
    (25774, ["WA 55943 05920", "WA 55943 05921"], 49.703192, -2.224166),
    (25776, ["WA 55526 06559"], 49.708978, -2.229858),
    (25777, ["WA 59200 07440"], 49.716551, -2.178772),
]


def upgrade() -> None:
    conn = op.get_bind()
    for trig_id, gridrefs, lat, lon in POSITIONS:
        # Log the old position, as downgrade() can't restore it.
        old = conn.execute(
            sa.text("SELECT wgs_lat, wgs_long, osgb_gridref FROM trig WHERE id = :id"),
            {"id": trig_id},
        ).one_or_none()
        result = conn.execute(
            sa.text(
                "UPDATE trig SET wgs_lat = :lat, wgs_long = :lon, "
                "location = ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography "
                "WHERE id = :id AND osgb_gridref IN :gridrefs"
            ).bindparams(
                sa.bindparam("lat", type_=sa.Float),
                sa.bindparam("lon", type_=sa.Float),
                sa.bindparam("gridrefs", expanding=True),
            ),
            {"id": trig_id, "gridrefs": gridrefs, "lat": lat, "lon": lon},
        )
        logger.info(
            "Trig %d position %s -> %s, %s: updated %d row(s)",
            trig_id,
            (
                f"{old.wgs_lat}, {old.wgs_long} ({old.osgb_gridref})"
                if old
                else "(no such trig)"
            ),
            lat,
            lon,
            result.rowcount,
        )


def downgrade() -> None:
    # The old positions were wrong and differ between environments, so they
    # aren't restored. They are in the upgrade's log output.
    pass
