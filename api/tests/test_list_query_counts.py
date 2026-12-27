"""List endpoints must run the same number of queries however many rows they return."""

import uuid
from datetime import date, time

import pytest

from api.crud import tphoto as tphoto_crud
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


@pytest.mark.parametrize(
    "path",
    [
        "/v1/trigs/{trig}/photos?limit=50",
        "/v1/users/{user}/photos?limit=50",
        "/v1/photos?limit=50&trig_id={trig}",
        "/v1/photos?limit=50&user_id={user}",
        "/v1/logs/{log}/photos?limit=50",
        "/v1/logs/{log}?include=photos",
        "/v1/trigs/{trig}/logs?include=photos&limit=50",
        "/v1/users/{user}/logs?include=photos&limit=50",
        "/v1/logs?include=photos&limit=50&trig_id={trig}",
        "/v1/logs?include=photos&limit=50&user_id={user}",
        "/v1/logs?include=photos&mode=recent&limit=50",
    ],
)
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

    def photos(body):
        rows = body.get("items", [body])
        return [p for row in rows for p in row.get("photos", [row])]

    assert len(photos(after)) >= len(photos(before)) + 3
    assert queries_after == queries_before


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

    for path, key, value, blank_type in (
        (f"/v1/trigs/{trig_id}/photos", "trig_id", trig_id, "O"),
        (f"/v1/users/{user_id}/photos", "user_id", user_id, "O"),
        (f"/v1/photos?trig_id={trig_id}", "trig_id", trig_id, " "),
        (f"/v1/photos?user_id={user_id}", "user_id", user_id, " "),
    ):
        items = get(path)[0]["items"]
        wanted = {i: row for i, row in expected.items() if row[key] == value}
        assert [p["id"] for p in items] == sorted(wanted, reverse=True)
        for photo in items:
            row = wanted[photo["id"]]
            assert {k: photo[k] for k in row} == row
            assert photo["type"] == blank_type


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
