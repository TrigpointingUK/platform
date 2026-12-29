"""Tests for GET /v1/trigs/{trig_id}/areas."""

import uuid

import pytest

from api.models.area import TRIG_AREA, Area, AreaType


@pytest.fixture
def add_area(db):
    """The test schema has no spatial triggers, so seed trig_area explicitly."""

    def add(trig, area_type, name, code=None):
        area = Area(
            area_type=area_type, name=name, code=code, boundary="MULTIPOLYGON EMPTY"
        )
        db.add(area)
        db.flush()
        db.execute(
            TRIG_AREA.insert().values(
                trig_id=trig.id,
                area_id=area.id,
                area_type_id=area_type.id,
                area_type_code=area_type.code,
            )
        )
        return area

    return add


@pytest.fixture
def add_type(db):
    def add(name):
        area_type = AreaType(code=uuid.uuid4().hex[:8], name=name)
        db.add(area_type)
        db.flush()
        return area_type

    return add


def test_areas_are_grouped_and_sorted(
    client, db, make_trig, add_type, add_area, count_queries
):
    trig, other = make_trig(), make_trig()
    region, county = add_type("Region"), add_type("County")
    north = add_area(trig, region, "North", code="N1")
    # A trig on a shared boundary is in both areas
    second = add_area(trig, county, "Second")
    first = add_area(trig, county, "First")
    add_area(other, county, "Elsewhere")
    trig_id = trig.id
    expected = [("County", [first.id, second.id]), ("Region", [north.id])]
    db.expire_all()

    with count_queries() as statements:
        response = client.get(f"/v1/trigs/{trig_id}/areas")

    assert response.status_code == 200
    body = response.json()
    assert body["trig_id"] == trig_id
    assert body["total_areas"] == 3
    assert [
        (g["area_type"]["name"], [a["id"] for a in g["areas"]]) for g in body["groups"]
    ] == expected
    area = body["groups"][1]["areas"][0]
    assert (area["name"], area["code"]) == ("North", "N1")
    assert area["area_type"] == body["groups"][1]["area_type"]
    # One query for the trig and one for all its areas, with no boundary tests
    assert sum("trig_area" in sql for sql in statements) == 1
    assert not any("ST_Covers" in sql for sql in statements)


def test_trig_outside_every_area(client, make_trig):
    trig = make_trig()
    response = client.get(f"/v1/trigs/{trig.id}/areas")
    assert response.status_code == 200
    assert response.json() == {"trig_id": trig.id, "groups": [], "total_areas": 0}


def test_unknown_trig(client, db):
    assert client.get("/v1/trigs/999999999/areas").status_code == 404
