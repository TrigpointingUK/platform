"""
POST /v1/lists/default/sync: idempotent adds and removes on the default list,
for clients that queue marks offline (the Android app), plus the list cap
handling and ops alert shared with the other add routes.
"""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from api.crud import trig_list as trig_list_crud
from api.models.trig_list import TrigList, TrigListItem

SYNC = "/v1/lists/default/sync"


def auth(user) -> dict:
    return {"Authorization": f"Bearer auth0_user_{user.id}"}


@pytest.fixture
def alert():
    with patch("api.api.v1.endpoints.lists.alert_list_cap_breach") as mock:
        yield mock


def _sync(client, user, add=(), remove=()):
    resp = client.post(
        SYNC, json={"add": list(add), "remove": list(remove)}, headers=auth(user)
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


class TestSyncBasics:
    def test_requires_authentication(self, client: TestClient):
        assert client.post(SYNC, json={"add": [1]}).status_code == 401

    def test_empty_request_reads_without_creating_a_list(
        self, client: TestClient, db, test_user
    ):
        data = _sync(client, test_user)
        assert data == {
            "list_id": None,
            "list_name": None,
            "trig_ids": [],
            "skipped": [],
        }
        assert db.query(TrigList).filter_by(owner_id=test_user.id).count() == 0

    def test_remove_only_does_not_create_a_list(
        self, client: TestClient, db, test_user, make_trig
    ):
        trig = make_trig()
        data = _sync(client, test_user, remove=[trig.id])
        assert data["list_id"] is None
        assert db.query(TrigList).filter_by(owner_id=test_user.id).count() == 0

    def test_add_creates_marked_default_list_in_request_order(
        self, client: TestClient, db, test_user, make_trig
    ):
        t1, t2, t3 = make_trig(), make_trig(), make_trig()
        data = _sync(client, test_user, add=[t3.id, t1.id, t2.id])

        assert data["list_name"] == "Marked"
        assert data["trig_ids"] == [t3.id, t1.id, t2.id]
        assert data["skipped"] == []
        db.refresh(test_user)
        assert test_user.default_list_id == data["list_id"]

    def test_retry_is_idempotent(self, client: TestClient, db, test_user, make_trig):
        t1, t2 = make_trig(), make_trig()
        first = _sync(client, test_user, add=[t1.id, t2.id])
        second = _sync(client, test_user, add=[t1.id, t2.id])

        assert second == first
        assert db.query(TrigListItem).filter_by(list_id=first["list_id"]).count() == 2

    def test_duplicate_ids_in_one_request(
        self, client: TestClient, test_user, make_trig
    ):
        t1 = make_trig()
        data = _sync(client, test_user, add=[t1.id, t1.id, t1.id])
        assert data["trig_ids"] == [t1.id]

    def test_remove_then_add(self, client: TestClient, test_user, make_trig):
        t1, t2, t3 = make_trig(), make_trig(), make_trig()
        _sync(client, test_user, add=[t1.id, t2.id])

        # t2 removed; t3 added; t1 named in both ends up on the list;
        # removing a trig that isn't there is a no-op
        data = _sync(
            client, test_user, add=[t3.id, t1.id], remove=[t2.id, t1.id, t3.id + 999]
        )
        assert sorted(data["trig_ids"]) == sorted([t1.id, t3.id])

    def test_unknown_trig_skipped(self, client: TestClient, test_user, make_trig):
        t1 = make_trig()
        missing = t1.id + 100000
        data = _sync(client, test_user, add=[missing, t1.id])

        assert data["trig_ids"] == [t1.id]
        assert data["skipped"] == [{"trig_id": missing, "reason": "unknown_trig"}]

    def test_only_unknown_trigs_does_not_create_a_list(
        self, client: TestClient, db, test_user
    ):
        data = _sync(client, test_user, add=[987654321])
        assert data["list_id"] is None
        assert data["skipped"] == [{"trig_id": 987654321, "reason": "unknown_trig"}]
        assert db.query(TrigList).filter_by(owner_id=test_user.id).count() == 0

    def test_follows_whichever_list_is_default(
        self, client: TestClient, test_user, make_trig
    ):
        t1, t2 = make_trig(), make_trig()
        _sync(client, test_user, add=[t1.id])

        resp = client.post("/v1/lists", json={"name": "Next"}, headers=auth(test_user))
        other_id = resp.json()["id"]
        client.post(f"/v1/lists/{other_id}/set-default", headers=auth(test_user))

        data = _sync(client, test_user, add=[t2.id])
        assert data["list_id"] == other_id
        assert data["list_name"] == "Next"
        assert data["trig_ids"] == [t2.id]

    def test_other_users_lists_untouched(
        self, client: TestClient, make_user, make_trig
    ):
        alice, bob = make_user(), make_user()
        t1, t2 = make_trig(), make_trig()
        a = _sync(client, alice, add=[t1.id])
        b = _sync(client, bob, add=[t2.id])

        assert a["list_id"] != b["list_id"]
        assert _sync(client, alice)["trig_ids"] == [t1.id]

    def test_trig_ids_endpoint_sees_the_changes(
        self, client: TestClient, test_user, make_trig
    ):
        t1 = make_trig()
        # Prime the cached read before the sync
        client.get("/v1/lists/default/trig-ids", headers=auth(test_user))
        _sync(client, test_user, add=[t1.id])

        resp = client.get("/v1/lists/default/trig-ids", headers=auth(test_user))
        assert resp.json()["trig_ids"] == [t1.id]


class TestSyncValidation:
    @pytest.mark.parametrize("bad", [[0], [-5], ["x"]])
    def test_rejects_non_positive_or_non_integer_ids(
        self, client: TestClient, test_user, bad
    ):
        resp = client.post(SYNC, json={"add": bad}, headers=auth(test_user))
        assert resp.status_code == 422

    def test_rejects_oversized_requests(self, client: TestClient, test_user):
        resp = client.post(
            SYNC, json={"add": list(range(1, 5002))}, headers=auth(test_user)
        )
        assert resp.status_code == 422


class TestSyncLimits:
    def test_list_full_accepts_up_to_cap_and_alerts(
        self, client: TestClient, test_user, make_trig, alert
    ):
        t1, t2, t3, t4 = (make_trig() for _ in range(4))
        with patch.object(trig_list_crud, "MAX_ITEMS_PER_LIST", 3):
            _sync(client, test_user, add=[t1.id])
            alert.assert_not_called()

            data = _sync(client, test_user, add=[t1.id, t2.id, t3.id, t4.id])

        assert data["trig_ids"] == [t1.id, t2.id, t3.id]
        assert data["skipped"] == [{"trig_id": t4.id, "reason": "list_full"}]
        alert.assert_called_once()
        kwargs = alert.call_args.kwargs
        assert kwargs["list_id"] == data["list_id"]
        assert kwargs["owner_id"] == test_user.id
        assert kwargs["actor_id"] == test_user.id
        assert kwargs["owner_name"] == test_user.name
        assert kwargs["refused"] == 1
        assert kwargs["source"] == "default list sync"

    def test_resending_trigs_already_on_a_full_list_does_not_alert(
        self, client: TestClient, test_user, make_trig, alert
    ):
        t1, t2 = make_trig(), make_trig()
        with patch.object(trig_list_crud, "MAX_ITEMS_PER_LIST", 2):
            _sync(client, test_user, add=[t1.id, t2.id])
            data = _sync(client, test_user, add=[t1.id, t2.id])

        assert data["skipped"] == []
        alert.assert_not_called()

    def test_removes_make_room_before_adds(
        self, client: TestClient, test_user, make_trig, alert
    ):
        t1, t2, t3 = make_trig(), make_trig(), make_trig()
        with patch.object(trig_list_crud, "MAX_ITEMS_PER_LIST", 2):
            _sync(client, test_user, add=[t1.id, t2.id])
            data = _sync(client, test_user, add=[t3.id], remove=[t1.id])

        assert sorted(data["trig_ids"]) == sorted([t2.id, t3.id])
        alert.assert_not_called()

    def test_no_default_list_when_at_max_lists(
        self, client: TestClient, db, test_user, make_trig
    ):
        for i in range(trig_list_crud.MAX_LISTS_PER_USER):
            trig_list_crud.create_list(db, test_user.id, name=f"L{i}")
        db.commit()
        t1 = make_trig()

        data = _sync(client, test_user, add=[t1.id])
        assert data["list_id"] is None
        assert data["skipped"] == [{"trig_id": t1.id, "reason": "no_default_list"}]


class TestCapOnOtherRoutes:
    """The toggles used to return 500 at the cap; now 400 plus an ops alert."""

    def test_default_toggle_at_cap(
        self, client: TestClient, test_user, make_trig, alert
    ):
        t1, t2 = make_trig(), make_trig()
        with patch.object(trig_list_crud, "MAX_ITEMS_PER_LIST", 1):
            client.post(f"/v1/lists/default/toggle/{t1.id}", headers=auth(test_user))
            resp = client.post(
                f"/v1/lists/default/toggle/{t2.id}", headers=auth(test_user)
            )

        assert resp.status_code == 400
        assert "maximum" in resp.json()["detail"]
        assert alert.call_args.kwargs["source"] == "default toggle"

    def test_default_toggle_at_max_lists_is_400(
        self, client: TestClient, db, test_user, make_trig
    ):
        for i in range(trig_list_crud.MAX_LISTS_PER_USER):
            trig_list_crud.create_list(db, test_user.id, name=f"L{i}")
        db.commit()
        t1 = make_trig()
        resp = client.post(f"/v1/lists/default/toggle/{t1.id}", headers=auth(test_user))
        assert resp.status_code == 400

    def test_list_toggle_at_cap(self, client: TestClient, test_user, make_trig, alert):
        t1, t2 = make_trig(), make_trig()
        list_id = client.post(
            "/v1/lists", json={"name": "Small"}, headers=auth(test_user)
        ).json()["id"]
        with patch.object(trig_list_crud, "MAX_ITEMS_PER_LIST", 1):
            client.post(f"/v1/lists/{list_id}/toggle/{t1.id}", headers=auth(test_user))
            resp = client.post(
                f"/v1/lists/{list_id}/toggle/{t2.id}", headers=auth(test_user)
            )

        assert resp.status_code == 400
        assert alert.call_args.kwargs["source"] == "list toggle"

    def test_add_item_at_cap_alerts_with_owner_and_actor(
        self, client: TestClient, db, make_user, make_trig, alert
    ):
        owner, editor = make_user(), make_user()
        t1, t2 = make_trig(), make_trig()
        # Only admins can make a list publicly editable, so set it directly
        shared = trig_list_crud.create_list(
            db, owner.id, name="Shared", editability="public"
        )
        db.commit()
        list_id = shared.id
        with patch.object(trig_list_crud, "MAX_ITEMS_PER_LIST", 1):
            client.post(
                f"/v1/lists/{list_id}/items",
                json={"trig_id": t1.id},
                headers=auth(owner),
            )
            resp = client.post(
                f"/v1/lists/{list_id}/items",
                json={"trig_id": t2.id},
                headers=auth(editor),
            )

        assert resp.status_code == 400
        kwargs = alert.call_args.kwargs
        assert kwargs["owner_id"] == owner.id
        assert kwargs["actor_id"] == editor.id
        assert kwargs["owner_name"] == owner.name
        assert kwargs["source"] == "add list item"

    def test_readding_existing_trig_to_full_list_is_a_no_op(
        self, db, test_user, make_trig
    ):
        trig_list = trig_list_crud.create_list(db, test_user.id, name="Full")
        t1 = make_trig()
        db.flush()
        first = trig_list_crud.add_item(db, trig_list.id, t1.id, test_user.id)
        with patch.object(trig_list_crud, "MAX_ITEMS_PER_LIST", 1):
            again = trig_list_crud.add_item(db, trig_list.id, t1.id, test_user.id)
        assert again.id == first.id
