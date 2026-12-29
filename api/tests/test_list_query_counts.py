"""List endpoints must run the same number of queries however many rows they return."""

import uuid
from datetime import date, time

import pytest

from api.crud import area as area_crud
from api.crud import tphoto as tphoto_crud
from api.models.area import Area, AreaType
from api.models.condition import Condition
from api.models.server import Server
from api.models.tphoto import TPhoto
from api.models.user import TLog


@pytest.fixture
def add_log(db):
    def add(trig, user, day=1, condition="G"):
        log = TLog(
            trig_id=trig.id,
            user_id=user.id,
            date=date(2024, 1, day),
            time=time(12, 0),
            fb_number="",
            condition=condition,
            comment="",
            score=0,
            ip_addr="127.0.0.1",
            source="W",
        )
        db.add(log)
        db.flush()
        return log

    return add


@pytest.fixture
def add_photo(db):
    def add(log, **values):
        key = uuid.uuid4().hex[:8]
        photo = TPhoto(
            **{
                "tlog_id": log.id,
                "server_id": 1,
                "type": "T",
                "filename": f"P{key}.jpg",
                "filesize": 100,
                "height": 100,
                "width": 100,
                "icon_filename": f"I{key}.jpg",
                "icon_filesize": 10,
                "icon_height": 10,
                "icon_width": 10,
                "name": "Photo",
                "text_desc": "",
                "ip_addr": "127.0.0.1",
                "public_ind": "Y",
                "deleted_ind": "N",
                "source": "W",
                **values,
            }
        )
        db.add(photo)
        db.flush()
        return photo

    return add


@pytest.fixture
def servers(db):
    ids = (71001, 71002, 71003)
    db.add_all(
        Server(id=i, url=f"https://s{i}.invalid", path="/", name=str(i)) for i in ids
    )
    db.flush()
    return ids


@pytest.fixture
def get(client, db, count_queries):
    """GET a path with nothing loaded in the session, returning (json, query count)."""

    def fetch(path):
        db.flush()
        db.expire_all()
        with count_queries() as statements:
            response = client.get(path)
        assert response.status_code == 200, response.text
        return response.json(), len(statements)

    return fetch


def _trig(make_trig):
    """Trig names are looked up by id, so each one needs to be distinct."""
    key = uuid.uuid4().hex[:6]
    return make_trig(name=f"Trig {key}")


PHOTO_PATHS = [
    "/v1/trigs/{trig}/photos?limit=50",
    "/v1/users/{user}/photos?limit=50",
    "/v1/photos?limit=50&trig_id={trig}",
    "/v1/photos?limit=50&user_id={user}",
    "/v1/photos?limit=50&include_total=false",
    "/v1/logs/{log}/photos?limit=50",
    "/v1/logs/{log}?include=photos",
    "/v1/trigs/{trig}/logs?include=photos&limit=50",
    "/v1/users/{user}/logs?include=photos&limit=50",
    "/v1/logs?include=photos&limit=50&trig_id={trig}",
    "/v1/logs?include=photos&limit=50&user_id={user}",
    "/v1/logs?include=photos&mode=recent&limit=50",
]


def _photos(body):
    rows = body.get("items", [body])
    return [p for row in rows for p in row.get("photos", [row])]


@pytest.mark.parametrize("path", PHOTO_PATHS)
def test_query_count_is_constant(
    path, get, add_log, add_photo, servers, make_user, make_trig
):
    user, trig = make_user(), _trig(make_trig)
    log = add_log(trig, user)
    add_photo(log, server_id=servers[0])
    url = path.format(user=user.id, trig=trig.id, log=log.id)
    log_id = log.id
    before, queries_before = get(url)

    # More photos on the first log, and logs by other users and on other trigs
    for server_id in servers:
        add_photo(log, server_id=server_id)
        for new_log in (
            add_log(trig, make_user(), day=2),
            add_log(_trig(make_trig), user, day=3),
        ):
            add_photo(new_log, server_id=server_id)
    assert log.id == log_id
    after, queries_after = get(url)

    assert len(_photos(after)) >= len(_photos(before)) + 3
    assert queries_after == queries_before


@pytest.mark.parametrize("path", [*PHOTO_PATHS, "/v1/photos/{photo}"])
def test_missing_photo_details_are_not_returned_as_none(
    path, get, add_log, add_photo, servers, make_user, make_trig
):
    """Older photos can have no type, caption or description."""
    user, trig = make_user(), _trig(make_trig)
    log = add_log(trig, user)
    photo = add_photo(log, server_id=servers[0], type=None, name=None, text_desc=None)
    url = path.format(user=user.id, trig=trig.id, log=log.id, photo=photo.id)
    photo_id = photo.id

    found = [p for p in _photos(get(url)[0]) if p["id"] == photo_id]

    assert [(p["type"], p["caption"], p["text_desc"]) for p in found] == [("O", "", "")]


def test_photo_lists_match_each_photo_to_its_own_rows(
    get, db, add_log, add_photo, servers, make_user, make_trig
):
    trig, other_trig = _trig(make_trig), _trig(make_trig)
    user, other_user = make_user(), make_user()
    expected = {}
    for log_trig, log_user, server_id, day in (
        (trig, user, servers[0], 1),
        (trig, other_user, servers[1], 2),
        (other_trig, user, servers[2], 3),
        (trig, user, None, 4),
    ):
        log = add_log(log_trig, log_user, day=day)
        photo = add_photo(log, server_id=server_id, type=" ")
        base = f"https://s{server_id}.invalid/" if server_id else ""
        expected[photo.id] = {
            "log_id": log.id,
            "user_id": log_user.id,
            "user_name": log_user.name,
            "trig_id": log_trig.id,
            "trig_name": log_trig.name,
            "log_date": f"2024-01-{day:02}",
            "photo_url": base + photo.filename,
            "icon_url": base + photo.icon_filename,
        }
    trig_id, user_id = trig.id, user.id

    for path, key, value in (
        (f"/v1/trigs/{trig_id}/photos", "trig_id", trig_id),
        (f"/v1/users/{user_id}/photos", "user_id", user_id),
        (f"/v1/photos?trig_id={trig_id}", "trig_id", trig_id),
        (f"/v1/photos?user_id={user_id}", "user_id", user_id),
    ):
        items = get(path)[0]["items"]
        wanted = {i: row for i, row in expected.items() if row[key] == value}
        assert [p["id"] for p in items] == sorted(wanted, reverse=True)
        for photo in items:
            row = wanted[photo["id"]]
            assert {k: photo[k] for k in row} == row
            assert photo["type"] == "O"


def test_log_lists_group_photos_newest_first(
    get, add_log, add_photo, servers, make_user, make_trig
):
    trig, user = _trig(make_trig), make_user()
    first, second, empty = (add_log(trig, user, day=day) for day in (1, 2, 3))
    first_ids = [add_photo(first, server_id=servers[i]).id for i in (0, 1)]
    second_ids = [add_photo(second, server_id=servers[2]).id]
    add_photo(first, deleted_ind="Y")
    expected = {first.id: first_ids[::-1], second.id: second_ids, empty.id: []}
    trig_id, trig_name, user_id = trig.id, trig.name, user.id

    for path, name in (
        (f"/v1/logs?trig_id={trig_id}", trig_name),
        ("/v1/logs?mode=recent", trig_name),
        # These two have never filled in the photo's trig name
        (f"/v1/trigs/{trig_id}/logs?limit=10", None),
        (f"/v1/users/{user_id}/logs?limit=10", None),
    ):
        joiner = "&" if "?" in path else "?"
        items = get(f"{path}{joiner}include=photos")[0]["items"]
        found = {log["id"]: log["photos"] for log in items if log["id"] in expected}
        assert {i: [p["id"] for p in ps] for i, ps in found.items()} == expected
        assert {p["trig_name"] for ps in found.values() for p in ps} == {name}


def test_empty_batches_run_no_queries(db, count_queries):
    with count_queries() as statements:
        assert tphoto_crud.list_photos_for_logs(db, []) == {}
        context = tphoto_crud.load_photo_context(db, [])
    assert (context.logs, context.base_urls) == ({}, {})
    assert statements == []


def test_user_breakdown_loads_condition_names_once(
    get, db, add_log, make_user, make_trig
):
    for order, code in enumerate("GSD"):
        if db.get(Condition, code) is None:
            db.add(Condition(code=code, name=f"Name {code}", sort_order=order))
    user, trig = make_user(), _trig(make_trig)
    add_log(trig, user, condition="G")
    user_id = user.id
    path = f"/v1/users/{user_id}?include=breakdown"
    before, queries_before = get(path)
    for code in "SD":
        add_log(trig, user, condition=code)
    after, queries_after = get(path)
    assert len(before["breakdown"]["by_condition"]) == 1
    assert len(after["breakdown"]["by_condition"]) == 3
    assert queries_after == queries_before


def test_area_query_can_use_the_geometry_index(db, count_queries):
    with count_queries() as statements:
        area_crud.get_areas_containing_point(db, lat=51.5, lon=-1)
    # Any other cast can't use ix_area_boundary_geom_gist
    assert "CAST(area.boundary AS geometry)" in statements[0]


def test_areas_containing_point_loads_types_with_areas(get, db):
    ring = "-2 51,0 51,0 52,-2 52,-2 51"
    for i in range(3):
        key = uuid.uuid4().hex[:8]
        area_type = AreaType(code=key, name=f"Type {i}")
        db.add(area_type)
        db.flush()
        db.add(
            Area(
                area_type_id=area_type.id,
                name=f"Area {i}",
                boundary=f"SRID=4326;MULTIPOLYGON((({ring})))",
            )
        )
    body, queries = get("/v1/areas/containing?lat=51.5&lon=-1")
    assert [g["area_type"]["name"] for g in body["groups"]] == [
        "Type 0",
        "Type 1",
        "Type 2",
    ]
    assert queries == 1
