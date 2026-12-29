"""
Tests for site news: /v1/news, members' dismissals and /v1/admin/news.
"""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy.orm import Session

from api.core.config import settings
from api.crud import news as news_crud
from api.models.news import NewsDismissal, NewsItem
from api.models.user import User
from api.services.photo_storage import HideResult

NEWS_URL = f"{settings.API_V1_STR}/news"
DISMISSALS_URL = f"{NEWS_URL}/dismissals"
ADMIN_URL = f"{settings.API_V1_STR}/admin/news"
ADMIN_AUTH = {"Authorization": "Bearer auth0_admin"}

TODAY = news_crud.uk_today()
DAY = timedelta(days=1)


@pytest.fixture(autouse=True)
def _admin_user(test_user):
    """The auth0_admin token resolves to any existing user."""
    return test_user


@pytest.fixture
def make_news(db: Session):
    def _make(title="News", publish_on=TODAY, **values) -> NewsItem:
        item = NewsItem(
            title=title, summary="Something new", publish_on=publish_on, **values
        )
        db.add(item)
        db.commit()
        return item

    return _make


@pytest.fixture
def world(make_news):
    """One item in each state."""
    return {
        "live": make_news("live", expires_on=TODAY),
        "endless": make_news("endless", TODAY - DAY),
        "expired": make_news("expired", TODAY - 9 * DAY, expires_on=TODAY - DAY),
        "scheduled": make_news("scheduled", TODAY + DAY),
        "draft": make_news("draft", is_draft=True),
    }


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer auth0_user_{user.id}"}


def _titles(resp) -> list[str]:
    assert resp.status_code == 200, resp.json()
    return [item["title"] for item in resp.json()]


def _dismissed(db: Session, user_id: int) -> set[int]:
    rows = db.query(NewsDismissal.news_id).filter(NewsDismissal.user_id == user_id)
    return {row.news_id for row in rows}


class TestPublicNews:
    def test_live_items_newest_first(self, client, world):
        assert _titles(client.get(NEWS_URL)) == ["live", "endless"]

    def test_archive_adds_expired_items_only(self, client, world):
        resp = client.get(NEWS_URL, params={"include_expired": True})
        assert _titles(resp) == ["live", "endless", "expired"]

    def test_says_nothing_about_who_posted_it(self, client, world):
        assert set(client.get(NEWS_URL).json()[0]) == {
            "id",
            "title",
            "summary",
            "link",
            "is_important",
            "publish_on",
            "expires_on",
        }

    @pytest.mark.parametrize(
        "now, expected",
        [
            # 23:30 UTC in summer is already tomorrow in the UK; in winter it isn't
            (datetime(2026, 7, 1, 23, 30, tzinfo=UTC), date(2026, 7, 2)),
            (datetime(2026, 12, 1, 23, 30, tzinfo=UTC), date(2026, 12, 1)),
        ],
    )
    def test_days_change_at_midnight_in_the_uk(self, now, expected):
        with patch("api.crud.news.datetime") as mock_datetime:
            mock_datetime.now.side_effect = now.astimezone
            assert news_crud.uk_today() == expected


class TestDismissals:
    def test_require_sign_in(self, client):
        assert client.get(DISMISSALS_URL).status_code == 401
        resp = client.post(DISMISSALS_URL, json={"news_ids": [1]})
        assert resp.status_code == 401

    def test_dismissing_is_per_member_and_repeatable(self, client, world, make_user):
        first, second = make_user(), make_user()
        live = world["live"].id
        for _ in range(2):
            resp = client.post(
                DISMISSALS_URL, json={"news_ids": [live]}, headers=_auth(first)
            )
            assert resp.status_code == 200
            assert resp.json() == {"news_ids": [live]}

        assert client.get(DISMISSALS_URL, headers=_auth(first)).json() == {
            "news_ids": [live]
        }
        assert client.get(DISMISSALS_URL, headers=_auth(second)).json() == {
            "news_ids": []
        }

    def test_ignores_ids_that_are_not_published(self, client, db, world, make_user):
        user = make_user()
        ids = [item.id for item in world.values()] + [2_147_483_647]
        resp = client.post(DISMISSALS_URL, json={"news_ids": ids}, headers=_auth(user))
        assert resp.json() == {"news_ids": [world["live"].id, world["endless"].id]}
        assert _dismissed(db, user.id) == {
            world["live"].id,
            world["endless"].id,
            world["expired"].id,
        }

    @pytest.mark.parametrize(
        "news_ids", [[], [0], [2_147_483_648], list(range(1, 102))]
    )
    def test_rejects_bad_ids(self, client, make_user, news_ids):
        resp = client.post(
            DISMISSALS_URL, json={"news_ids": news_ids}, headers=_auth(make_user())
        )
        assert resp.status_code == 422


class TestAdmin:
    @pytest.mark.parametrize(
        "method, path",
        [("GET", ""), ("POST", ""), ("PATCH", "/1"), ("DELETE", "/1")],
    )
    def test_requires_admin(self, client, test_user, method, path):
        url = ADMIN_URL + path
        assert client.request(method, url, json={}).status_code == 401
        resp = client.request(method, url, json={}, headers=_auth(test_user))
        assert resp.status_code == 403

    def test_lists_everything_with_its_status(self, client, world):
        resp = client.get(ADMIN_URL, headers=ADMIN_AUTH)
        assert resp.status_code == 200
        status = {item["title"]: item["status"] for item in resp.json()}
        assert status == {
            "live": "live",
            "endless": "live",
            "expired": "expired",
            "scheduled": "scheduled",
            "draft": "draft",
        }

    def test_create_defaults_to_live_today(self, client, db, test_user):
        resp = client.post(
            ADMIN_URL,
            json={"title": "  Hello ", "summary": " World ", "link": " "},
            headers=ADMIN_AUTH,
        )
        assert resp.status_code == 201, resp.json()
        data = resp.json()
        assert (data["title"], data["summary"], data["link"]) == (
            "Hello",
            "World",
            None,
        )
        assert data["publish_on"] == TODAY.isoformat()
        assert data["expires_on"] is None
        assert data["status"] == "live"
        item = db.query(NewsItem).filter(NewsItem.id == data["id"]).one()
        assert item.created_by == item.updated_by is not None
        assert _titles(client.get(NEWS_URL)) == ["Hello"]

    def test_edit_changes_only_the_fields_given(self, client, make_news):
        item = make_news(link="/map", expires_on=TODAY, is_draft=True)
        url = f"{ADMIN_URL}/{item.id}"

        data = client.patch(url, json={"is_draft": False}, headers=ADMIN_AUTH).json()
        assert data["status"] == "live"
        assert (data["link"], data["expires_on"]) == ("/map", TODAY.isoformat())

        data = client.patch(
            url, json={"link": None, "expires_on": None}, headers=ADMIN_AUTH
        ).json()
        assert (data["title"], data["link"], data["expires_on"]) == ("News", None, None)

    def test_edit_keeps_dismissals_and_delete_removes_them(
        self, client, db, make_news, make_user
    ):
        user, item = make_user(), make_news()
        news_id = item.id
        news_crud.dismiss_news(db, user.id, [news_id])
        url = f"{ADMIN_URL}/{news_id}"

        client.patch(url, json={"title": "Changed"}, headers=ADMIN_AUTH)
        assert _dismissed(db, user.id) == {news_id}

        assert client.delete(url, headers=ADMIN_AUTH).status_code == 204
        assert _dismissed(db, user.id) == set()
        assert client.delete(url, headers=ADMIN_AUTH).status_code == 404

    def test_edit_unknown_item(self, client):
        resp = client.patch(
            f"{ADMIN_URL}/2147483647", json={"title": "x"}, headers=ADMIN_AUTH
        )
        assert resp.status_code == 404

    def test_expiry_cannot_be_before_publishing(self, client, make_news):
        yesterday = (TODAY - DAY).isoformat()
        resp = client.post(
            ADMIN_URL,
            json={"title": "x", "summary": "y", "expires_on": yesterday},
            headers=ADMIN_AUTH,
        )
        assert resp.status_code == 400
        # Checked against the stored publish date too
        resp = client.patch(
            f"{ADMIN_URL}/{make_news().id}",
            json={"expires_on": yesterday},
            headers=ADMIN_AUTH,
        )
        assert resp.status_code == 400

    @pytest.mark.parametrize(
        "changes",
        [
            {"title": " "},
            {"title": "x" * 81},
            {"title": None},
            {"summary": "x" * 501},
            {"is_draft": None},
            {"publish_on": None},
        ],
    )
    def test_edit_rejects_invalid_values(self, client, make_news, changes):
        resp = client.patch(
            f"{ADMIN_URL}/{make_news().id}", json=changes, headers=ADMIN_AUTH
        )
        assert resp.status_code == 422

    @pytest.mark.parametrize(
        "link",
        [
            "/trigs/1",
            "/",
            "https://forum.trigpointing.uk/viewtopic.php?t=465",
            "http://example.com",
        ],
    )
    def test_accepts_web_and_site_links(self, client, link):
        resp = client.post(
            ADMIN_URL,
            json={"title": "x", "summary": "y", "link": link},
            headers=ADMIN_AUTH,
        )
        assert resp.status_code == 201
        assert resp.json()["link"] == link

    @pytest.mark.parametrize(
        "link",
        [
            "javascript:alert(1)",
            "JavaScript:alert(1)",
            "java\nscript:alert(1)",
            "data:text/html,x",
            "//evil.example",
            "/\\evil.example",
            "/\t/evil.example",
            "https://",
            "https://[",
            "trigpointing.uk",
        ],
    )
    def test_rejects_other_links(self, client, link):
        resp = client.post(
            ADMIN_URL,
            json={"title": "x", "summary": "y", "link": link},
            headers=ADMIN_AUTH,
        )
        assert resp.status_code == 422

    def test_every_change_clears_the_cache(self, client):
        with patch("api.api.v1.endpoints.news_admin.invalidate_patterns") as mock:
            data = client.post(
                ADMIN_URL, json={"title": "x", "summary": "y"}, headers=ADMIN_AUTH
            ).json()
            url = f"{ADMIN_URL}/{data['id']}"
            client.patch(url, json={"title": "z"}, headers=ADMIN_AUTH)
            client.delete(url, headers=ADMIN_AUTH)
        assert [call.args for call in mock.call_args_list] == [(["news:*"],)] * 3


class TestAccountDeletion:
    @pytest.mark.parametrize(
        "mode", ["anonymise_keep_photos", "anonymise_delete_photos", "purge_all"]
    )
    def test_forgets_dismissals(self, client, db, make_news, make_user, mode):
        user, other, item = make_user(), make_user(), make_news()
        user.auth0_user_id = f"auth0|{user.id}"
        db.commit()
        user_id, other_id, news_id = user.id, other.id, item.id
        for member in (user_id, other_id):
            news_crud.dismiss_news(db, member, [news_id])

        service = "api.services.account_deletion_service"
        with (
            patch(f"{service}.email_service.send_contact_email", return_value=True),
            patch(f"{service}.auth0_service.delete_user", return_value=True),
            patch(f"{service}.AvatarService.delete", return_value=True),
            patch(
                f"{service}.PhotoStorage.hide_photos", return_value=HideResult(photos=0)
            ),
        ):
            resp = client.post(
                f"{settings.API_V1_STR}/users/me/account-deletion",
                headers=_auth(user),
                json={"mode": mode},
            )
        assert resp.status_code == 200, resp.json()
        assert _dismissed(db, user_id) == set()
        assert _dismissed(db, other_id) == {news_id}
