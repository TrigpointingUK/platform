"""Tests for the total on GET /v1/logs, which is slow to count."""

from datetime import date, time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api.core.config import settings
from api.crud import tlog as tlog_crud
from api.models.user import TLog, User

URL = f"{settings.API_V1_STR}/logs"
DAY = date(1931, 5, 4)  # no other test logs anything on this day
ON_DAY = {"from_date": DAY.isoformat(), "to_date": DAY.isoformat()}


@pytest.fixture
def five_logs(db: Session, test_user: User):
    logs = [
        TLog(
            trig_id=None,
            user_id=test_user.id,
            date=DAY,
            time=time(12, i),
            osgb_eastings=1,
            osgb_northings=1,
            osgb_gridref="AA 00000 00000",
            fb_number="",
            condition="G",
            comment="",
            score=0,
            ip_addr="127.0.0.1",
            source="W",
        )
        for i in range(5)
    ]
    db.add_all(logs)
    db.commit()
    yield logs
    for log in logs:
        db.delete(log)
    db.commit()


def test_without_total_still_says_whether_there_is_more(client: TestClient, five_logs):
    with patch.object(tlog_crud, "count_logs_filtered") as count:
        for skip, size, more in ((0, 2, True), (2, 2, True), (4, 1, False)):
            body = client.get(
                URL, params={**ON_DAY, "limit": 2, "skip": skip, "include_total": False}
            ).json()
            assert len(body["items"]) == size
            assert body["pagination"]["total"] is None
            assert body["pagination"]["has_more"] is more
            assert (body["links"]["next"] is not None) is more
            assert "include_total=false" in body["links"]["self"]
    count.assert_not_called()


def test_exact_fit_has_no_next_page(client: TestClient, five_logs):
    body = client.get(URL, params={**ON_DAY, "limit": 5}).json()
    assert body["pagination"]["total"] == 5
    assert body["pagination"]["has_more"] is False


def test_total_by_default(client: TestClient, five_logs):
    body = client.get(URL, params={**ON_DAY, "limit": 2}).json()
    assert body["pagination"]["total"] == 5
    assert body["pagination"]["has_more"] is True


def test_past_the_end_still_counts(client: TestClient, five_logs):
    body = client.get(URL, params={**ON_DAY, "limit": 2, "skip": 50}).json()
    assert body["items"] == []
    assert body["pagination"]["total"] == 5
    assert body["pagination"]["has_more"] is False


def test_an_old_cached_total_never_contradicts_the_page(client: TestClient, five_logs):
    with patch("api.api.v1.endpoints.logs.cache_get", return_value=(1, 0)):
        body = client.get(URL, params={**ON_DAY, "limit": 2}).json()
    assert body["pagination"]["total"] == 3  # this page and at least one more


def test_one_members_total_is_never_cached(
    client: TestClient, five_logs, test_user: User
):
    with patch("api.api.v1.endpoints.logs.cache_get", return_value=(1, 0)) as get:
        body = client.get(
            URL, params={**ON_DAY, "limit": 2, "user_id": int(test_user.id)}
        ).json()
    assert body["pagination"]["total"] == 5
    get.assert_not_called()
