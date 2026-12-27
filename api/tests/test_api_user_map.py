"""
Tests for GET /v1/users/{user_id}/map (static PNG of a user's finds).
"""

import io
from datetime import date, datetime, time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

from api.models import TLog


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


def _dot_colours(img: Image.Image) -> tuple[bool, bool]:
    """Identify translucent red and blue dots against the greyscale base map."""
    px = np.asarray(img.convert("RGBA"), dtype=np.int16)
    diff = px[..., 0] - px[..., 2]
    return bool((diff > 20).any()), bool((diff < -20).any())


@pytest.mark.parametrize(
    ("query", "height"),
    [("", 110), ("?height=400", 400), ("?height=1500&t=123", 1500)],
)
def test_user_map_defaults_and_android_requests_show_only_logged_trigs(
    client: TestClient, db: Session, test_user, make_trig, query, height
):
    found = make_trig(wgs_lat=52.9, wgs_long=-1.5)
    make_trig(wgs_lat=53.07, wgs_long=-4.08)  # Unlogged
    _log(db, test_user.id, found.id, "G")

    path = f"/v1/users/{test_user.id}/map"
    response = client.get(path + query)

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    img = Image.open(io.BytesIO(response.content))
    assert img.height == height
    assert _dot_colours(img) == (True, False)

    explicit = client.get(
        path,
        params={
            "height": height,
            "dot_diameter": 50,
            "dot_alpha": 40,
            "notlogged_colour": "none",
        },
    )
    assert explicit.status_code == 200
    assert response.content == explicit.content


def test_user_map_not_found_logs_are_blue(
    client: TestClient, db: Session, test_user, make_trig
):
    missing = make_trig(wgs_lat=52.9, wgs_long=-1.5)
    _log(db, test_user.id, missing.id, "N")

    response = client.get(f"/v1/users/{test_user.id}/map")

    assert response.status_code == 200
    assert _dot_colours(Image.open(io.BytesIO(response.content))) == (False, True)


def test_user_map_can_opt_in_to_unlogged_trigs(
    client: TestClient, db: Session, test_user, make_trig
):
    found = make_trig(wgs_lat=52.9, wgs_long=-1.5)
    make_trig(wgs_lat=53.07, wgs_long=-4.08)
    _log(db, test_user.id, found.id, "G")

    response = client.get(
        f"/v1/users/{test_user.id}/map",
        params={
            "notlogged_colour": "#0000ff",
            "dot_diameter": 3,
            "dot_alpha": 255,
            "height": 800,
        },
    )

    assert response.status_code == 200
    assert _dot_colours(Image.open(io.BytesIO(response.content))) == (True, True)
