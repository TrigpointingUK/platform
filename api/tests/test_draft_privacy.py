"""
Draft logs, and the photos uploaded to them, must not be public.

A member creates a draft log (status 'D') so they can upload photos before
they publish. Until then, public routes must behave as if the draft and its
photos do not exist. Only the owner can list the draft's photos, through the
uncached GET /v1/logs/{id}/photos (the log form uses it).

Security audit run-2 findings #19, #23, #25 (see test_user_area_breakdown.py)
and #51.
"""

import uuid
from datetime import UTC, date, datetime, time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.core.config import settings
from api.crud import tlog as tlog_crud
from api.crud import tphoto as tphoto_crud
from api.models.tphoto import TPhoto
from api.models.trig import Trig
from api.models.trig_type import TrigCategory, TrigType
from api.models.user import TLog, User
from api.services.badge_service import BadgeService

V1 = settings.API_V1_STR


def _photo(db: Session, tlog_id: int, name: str) -> TPhoto:
    suffix = uuid.uuid4().hex[:8]
    photo = TPhoto(
        tlog_id=tlog_id,
        server_id=1,
        type="T",
        filename=f"000/P{suffix}.jpg",
        filesize=100,
        height=100,
        width=100,
        icon_filename=f"000/I{suffix}.jpg",
        icon_filesize=10,
        icon_height=10,
        icon_width=10,
        name=name,
        text_desc="",
        ip_addr="127.0.0.1",
        public_ind="Y",
        deleted_ind="N",
        source="W",
        crt_timestamp=datetime.now(UTC),
    )
    db.add(photo)
    db.flush()
    return photo


@pytest.fixture
def scene(db: Session, make_user, make_trig) -> dict:
    """One member with a published log on one trig and a draft on another.

    Each log has one photo. The draft is on its own trig, so any count that
    includes it is visibly off by one.
    """
    suffix = uuid.uuid4().hex[:8]
    max_order = db.query(func.coalesce(func.max(TrigCategory.sort_order), 0)).scalar()
    category = TrigCategory(
        code=f"DRAFTCAT_{suffix}", name="Draft Category", sort_order=max_order + 1
    )
    db.add(category)
    db.flush()
    trig_type = TrigType(
        category_id=category.id,
        code=f"DRAFTTYPE_{suffix}",
        name="Draft Type",
        sort_order=1,
    )
    db.add(trig_type)
    db.flush()

    member: User = make_user()
    published_trig: Trig = make_trig(name="Published Trig", type_id=trig_type.id)
    draft_trig: Trig = make_trig(name="Draft Trig", type_id=trig_type.id)

    published = TLog(
        trig_id=published_trig.id,
        user_id=member.id,
        date=date(2024, 1, 15),
        time=time(12, 0, 0),
        condition="G",
        comment="Published",
        score=7,
        status="P",
    )
    draft = TLog(trig_id=draft_trig.id, user_id=member.id, status="D")
    db.add_all([published, draft])
    db.flush()

    return {
        "member": member,
        "published_trig": published_trig,
        "draft_trig": draft_trig,
        "published": published,
        "draft": draft,
        "published_photo": _photo(db, int(published.id), "published photo"),
        "draft_photo": _photo(db, int(draft.id), "draft photo"),
    }


def _ids(response) -> set[int]:
    assert response.status_code == 200, response.text
    return {item["id"] for item in response.json()["items"]}


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer auth0_user_{user.id}"}


class TestCrud:
    def test_list_and_count_exclude_draft_photos(self, db: Session, scene):
        member_id = int(scene["member"].id)
        items = tphoto_crud.list_photos_filtered(db, user_id=member_id)
        assert [p.id for p in items] == [scene["published_photo"].id]
        assert tphoto_crud.count_photos_filtered(db, user_id=member_id) == 1

    def test_include_drafts_returns_draft_photos(self, db: Session, scene):
        draft_id = int(scene["draft"].id)
        items = tphoto_crud.list_photos_filtered(
            db, log_id=draft_id, include_drafts=True
        )
        assert [p.id for p in items] == [scene["draft_photo"].id]

    def test_user_and_trig_filters_together(self, db: Session, scene):
        """Both filters used to join tlog twice."""
        items = tphoto_crud.list_photos_filtered(
            db,
            user_id=int(scene["member"].id),
            trig_id=int(scene["published_trig"].id),
        )
        assert [p.id for p in items] == [scene["published_photo"].id]

    def test_badge_statistics_exclude_drafts(self, db: Session, scene):
        trigs, photos = BadgeService().get_user_statistics(db, int(scene["member"].id))
        assert (trigs, photos) == (1, 1)

    def test_publish_clears_photo_list_caches(self, db: Session, scene):
        with patch("api.crud.tlog.invalidate_patterns") as invalidate:
            tlog_crud.publish_draft_log(
                db,
                log_id=int(scene["draft"].id),
                updates={"date": date(2024, 2, 1), "condition": "G"},
            )
        invalidate.assert_any_call(["photos:list:*"])


class TestLogRoutes:
    """Finding #19."""

    def test_get_draft_log_is_404(self, client: TestClient, scene):
        assert client.get(f"{V1}/logs/{scene['draft'].id}").status_code == 404
        response = client.get(f"{V1}/logs/{scene['draft'].id}?include=photos")
        assert response.status_code == 404

    def test_get_draft_log_is_404_for_owner(self, client: TestClient, scene):
        """The response is cached for every caller, so no owner exception."""
        response = client.get(
            f"{V1}/logs/{scene['draft'].id}", headers=_auth(scene["member"])
        )
        assert response.status_code == 404

    def test_get_published_log_still_works(self, client: TestClient, scene):
        response = client.get(f"{V1}/logs/{scene['published'].id}?include=photos")
        assert response.status_code == 200
        photo_ids = {p["id"] for p in response.json()["photos"]}
        assert photo_ids == {scene["published_photo"].id}

    def test_draft_photos_hidden_from_anonymous(self, client: TestClient, scene):
        response = client.get(f"{V1}/logs/{scene['draft'].id}/photos")
        assert _ids(response) == set()
        assert response.json()["pagination"]["total"] == 0

    def test_draft_photos_hidden_from_other_member(
        self, client: TestClient, make_user, scene
    ):
        other = make_user()
        response = client.get(
            f"{V1}/logs/{scene['draft'].id}/photos", headers=_auth(other)
        )
        assert _ids(response) == set()

    def test_draft_photos_visible_to_owner(self, client: TestClient, scene):
        response = client.get(
            f"{V1}/logs/{scene['draft'].id}/photos", headers=_auth(scene["member"])
        )
        assert _ids(response) == {scene["draft_photo"].id}
        assert response.json()["pagination"]["total"] == 1


class TestPhotoRoutes:
    """Finding #51, plus the single-photo route."""

    @pytest.mark.parametrize("key", ["log_id", "user_id", "trig_id"])
    def test_listing_excludes_draft_photos(self, client: TestClient, scene, key):
        value = {
            "log_id": scene["draft"].id,
            "user_id": scene["member"].id,
            "trig_id": scene["draft_trig"].id,
        }[key]
        ids = _ids(client.get(f"{V1}/photos?{key}={value}"))
        assert scene["draft_photo"].id not in ids

    def test_listing_total_excludes_draft_photos(self, client: TestClient, scene):
        """With a full page the total comes from the count query."""
        response = client.get(f"{V1}/photos?user_id={scene['member'].id}&limit=1")
        assert _ids(response) == {scene["published_photo"].id}
        assert response.json()["pagination"]["total"] == 1
        assert response.json()["pagination"]["has_more"] is False

    def test_get_draft_photo_is_404(self, client: TestClient, scene):
        response = client.get(f"{V1}/photos/{scene['draft_photo'].id}")
        assert response.status_code == 404

    def test_trig_photos_exclude_draft_photos(self, client: TestClient, scene):
        response = client.get(f"{V1}/trigs/{scene['draft_trig'].id}/photos")
        assert _ids(response) == set()
        assert response.json()["pagination"]["total"] == 0


class TestUserRoutes:
    """Finding #23."""

    def test_user_photos_exclude_draft_photos(self, client: TestClient, scene):
        response = client.get(f"{V1}/users/{scene['member'].id}/photos")
        assert _ids(response) == {scene["published_photo"].id}
        assert response.json()["pagination"]["total"] == 1

    def test_stats_exclude_drafts(self, client: TestClient, scene):
        response = client.get(f"{V1}/users/{scene['member'].id}?include=stats")
        assert response.status_code == 200, response.text
        assert response.json()["stats"] == {
            "total_logs": 1,
            "total_trigs_logged": 1,
            "total_photos": 1,
        }

    def test_breakdown_excludes_drafts(self, client: TestClient, scene):
        response = client.get(f"{V1}/users/{scene['member'].id}?include=breakdown")
        assert response.status_code == 200, response.text
        breakdown = response.json()["breakdown"]
        assert sum(breakdown["by_current_use"].values()) == 1
        assert sum(breakdown["by_historic_use"].values()) == 1
        ours = [
            c
            for c in breakdown["by_type"]
            if c["category_code"].startswith("DRAFTCAT_")
        ]
        assert [[t["count"] for t in c["types"]] for c in ours] == [[1]]

    def test_timeline_excludes_drafts(self, client: TestClient, scene):
        response = client.get(f"{V1}/users/{scene['member'].id}/log-timeline")
        assert response.status_code == 200, response.text
        assert len(response.json()) == 1


class TestPhotosBeforeId:
    """GET /v1/photos paged by photo ID, as the photo album uses it."""

    @staticmethod
    def _page(client: TestClient, query: str) -> dict:
        response = client.get(f"{V1}/photos?{query}")
        assert response.status_code == 200, response.text
        return response.json()

    def test_pages_follow_on_without_counting(
        self, client: TestClient, db: Session, scene, count_queries
    ):
        log_id = int(scene["published"].id)
        ids = [int(_photo(db, log_id, f"photo {i}").id) for i in range(4)]
        newest_first = [*reversed(ids), int(scene["published_photo"].id)]
        query = f"limit=2&include_total=false&log_id={log_id}"

        with count_queries() as statements:
            first = self._page(client, query)
        assert not [s for s in statements if "count(" in s.lower()]
        # A photo uploaded meanwhile doesn't move the later pages
        _photo(db, log_id, "uploaded later")
        second = self._page(client, first["links"]["next"].split("?")[1])
        third = self._page(
            client, f"{query}&before_id={second['pagination']['next_before_id']}"
        )

        pages = [first, second, third]
        assert [p["id"] for page in pages for p in page["items"]] == newest_first
        assert [page["pagination"]["has_more"] for page in pages] == [True, True, False]
        assert [page["pagination"]["total"] for page in pages] == [None] * 3
        assert third["pagination"]["next_before_id"] is None
        assert third["links"]["next"] is None

    def test_full_last_page_has_no_next(self, client: TestClient, db: Session, scene):
        log_id = int(scene["published"].id)
        _photo(db, log_id, "second")
        page = self._page(client, f"limit=2&include_total=false&log_id={log_id}")
        assert len(page["items"]) == 2
        assert page["pagination"]["has_more"] is False

    def test_leaves_out_draft_photos(self, client: TestClient, scene):
        draft_id = int(scene["draft_photo"].id)
        page = self._page(client, f"limit=100&before_id={draft_id + 1}")
        ids = {item["id"] for item in page["items"]}
        assert int(scene["published_photo"].id) in ids
        assert draft_id not in ids

    def test_paging_by_skip_is_unchanged(self, client: TestClient, scene):
        page = self._page(client, f"limit=1&log_id={int(scene['published'].id)}")
        assert page["pagination"] == {
            "total": 1,
            "limit": 1,
            "offset": 0,
            "has_more": False,
        }

    @pytest.mark.parametrize("before_id", ["0", "-1", "x", str(2**31)])
    def test_rejects_an_invalid_id(self, client: TestClient, before_id):
        assert client.get(f"{V1}/photos?before_id={before_id}").status_code == 422
