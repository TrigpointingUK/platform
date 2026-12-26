"""
Tests for limits on a log's own OSGB coordinates.

Coordinates far outside the grid convert to an infinite latitude and longitude.
One such log used to make every list that contained it, including the home page
feed, return a 500 for everyone.
"""

from datetime import date, time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api.core.config import settings
from api.models.user import TLog

LOGS = f"{settings.API_V1_STR}/logs"


def _payload(**overrides) -> dict:
    return {
        "date": date.today().isoformat(),
        "time": "14:30:00",
        "osgb_eastings": 530005,
        "osgb_northings": 180433,
        "condition": "G",
        "comment": "Coordinate limits",
        **overrides,
    }


def _auth(user) -> dict:
    return {"Authorization": f"Bearer auth0_user_{user.id}"}


@pytest.mark.parametrize(
    "bad",
    [
        {"osgb_eastings": 100_000_000},
        {"osgb_northings": 100_000_000},
        {"osgb_eastings": -500_001},
        {"osgb_northings": 1_500_001},
    ],
)
class TestOutOfRangeRefused:
    def test_create(self, client: TestClient, test_trig, test_user, bad):
        resp = client.post(
            f"{LOGS}?trig_id={test_trig.id}",
            json=_payload(**bad),
            headers=_auth(test_user),
        )
        assert resp.status_code == 422, resp.text

    def test_update(self, client: TestClient, test_trig, test_user, bad):
        created = client.post(
            f"{LOGS}?trig_id={test_trig.id}",
            json=_payload(),
            headers=_auth(test_user),
        )
        assert created.status_code == 201, created.text
        resp = client.patch(
            f"{LOGS}/{created.json()['id']}", json=bad, headers=_auth(test_user)
        )
        assert resp.status_code == 422, resp.text


@pytest.mark.parametrize(
    "eastings,northings",
    [
        (392_716, -77_764),  # Jersey
        (-181_643, 278_830),  # Dingle, County Kerry
        (465_310, 1_219_171),  # Shetland
    ],
)
def test_positions_outside_the_osgb_grid_letters_are_accepted(
    client: TestClient, test_trig, test_user, eastings, northings
):
    resp = client.post(
        f"{LOGS}?trig_id={test_trig.id}",
        json=_payload(osgb_eastings=eastings, osgb_northings=northings),
        headers=_auth(test_user),
    )
    assert resp.status_code == 201, resp.text


@pytest.mark.parametrize(
    "query", ["", "?mode=recent", "?trig_id={trig_id}", "/{log_id}"]
)
def test_stored_out_of_range_log_does_not_break_reads(
    client: TestClient, db: Session, test_trig, test_user, query
):
    """A row from before the limits, or written another way."""
    log = TLog(
        trig_id=test_trig.id,
        user_id=test_user.id,
        date=date.today(),
        time=time(12, 0),
        osgb_eastings=100_000_000,
        osgb_northings=100_000_000,
        osgb_gridref="",
        fb_number="",
        condition="G",
        comment="Stored before the limits",
        score=5,
        source="W",
        status="P",
    )
    db.add(log)
    db.commit()

    resp = client.get(LOGS + query.format(trig_id=test_trig.id, log_id=log.id))

    assert resp.status_code == 200, resp.text
    body = resp.json()
    items = [body] if "id" in body else body["items"]
    found = [item for item in items if item["id"] == log.id]
    assert len(found) == 1
    assert found[0]["location_distance_m"] is None
