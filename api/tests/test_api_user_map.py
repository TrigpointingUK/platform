"""
Tests for GET /v1/users/{user_id}/map (static PNG of a user's finds).
"""

import io
from datetime import date, datetime, time

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

from api.models import TLog

RED = (255, 0, 0)
BLUE = (0, 0, 255)


def _log(db: Session, user_id: int, trig_id: int, condition: str) -> None:
    db.add(
        TLog(
            trig_id=trig_id,
            user_id=user_id,
            date=date(2024, 6, 1),
            time=time(12, 0, 0),
            osgb_eastings=0,
            osgb_northings=0,
            osgb_gridref="",
            fb_number="",
            condition=condition,
            comment="",
            score=5,
            ip_addr="127.0.0.1",
            source="W",
            upd_timestamp=datetime(2024, 6, 1, 12, 0, 0),
        )
    )
    db.commit()


def _count_near(img: Image.Image, colour: tuple[int, int, int]) -> int:
    """Count pixels close to a pure dot colour (land is grey, sea transparent)."""
    px = np.asarray(img.convert("RGBA"), dtype=int)
    opaque = px[..., 3] >= 200
    close = (np.abs(px[..., :3] - np.array(colour)) < 60).all(axis=-1)
    return int((opaque & close).sum())


def test_user_map_defaults_show_found_red_and_unlogged_blue(
    client: TestClient, db: Session, test_user, make_trig
):
    found = make_trig(wgs_lat=52.9, wgs_long=-1.5)  # Derbyshire
    make_trig(wgs_lat=53.07, wgs_long=-4.08)  # Snowdonia, not logged
    _log(db, test_user.id, found.id, "G")

    response = client.get(f"/v1/users/{test_user.id}/map")

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    img = Image.open(io.BytesIO(response.content))
    assert img.height == 800
    assert _count_near(img, RED) > 0
    assert _count_near(img, BLUE) > 0


def test_user_map_not_found_logs_are_blue(
    client: TestClient, db: Session, test_user, make_trig
):
    missing = make_trig(wgs_lat=52.9, wgs_long=-1.5)
    _log(db, test_user.id, missing.id, "N")

    response = client.get(
        f"/v1/users/{test_user.id}/map", params={"notlogged_colour": "none"}
    )

    assert response.status_code == 200
    img = Image.open(io.BytesIO(response.content))
    assert _count_near(img, BLUE) > 0
    assert _count_near(img, RED) == 0


def test_user_map_notlogged_none_hides_unlogged_trigs(
    client: TestClient, db: Session, test_user, make_trig
):
    found = make_trig(wgs_lat=52.9, wgs_long=-1.5)
    make_trig(wgs_lat=53.07, wgs_long=-4.08)
    _log(db, test_user.id, found.id, "G")

    response = client.get(
        f"/v1/users/{test_user.id}/map", params={"notlogged_colour": "none"}
    )

    assert response.status_code == 200
    img = Image.open(io.BytesIO(response.content))
    assert _count_near(img, RED) > 0
    assert _count_near(img, BLUE) == 0
