"""
List cap alerts: one email per list a week, at most five a day in all,
nothing (but a log line) without Redis.
"""

from unittest.mock import patch

import pytest
from redis.exceptions import RedisError

from api.services import list_limits
from api.services.list_limits import (
    ALERT_WINDOW_SECONDS,
    CAP_ALERT_EMAILS_PER_DAY,
    alert_list_cap_breach,
)


class FakeRedis:
    def __init__(self):
        self.data: dict[str, str] = {}
        self.ttl: dict[str, int] = {}

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.data:
            return None
        self.data[key] = str(value)
        if ex:
            self.ttl[key] = ex
        return True

    def incr(self, key):
        self.data[key] = str(int(self.data.get(key, 0)) + 1)
        return int(self.data[key])


@pytest.fixture
def redis():
    fake = FakeRedis()
    with patch.object(list_limits, "get_redis_client", return_value=fake):
        yield fake


@pytest.fixture
def send():
    with patch.object(list_limits, "_send_cap_breach_email") as mock:
        yield mock


def _breach(list_id=1, **overrides):
    kwargs = dict(
        list_id=list_id,
        list_name="Marked",
        owner_id=17,
        owner_name="someone",
        actor_id=17,
        refused=3,
        source="default list sync",
    )
    kwargs.update(overrides)
    alert_list_cap_breach(**kwargs)


def test_emails_once_per_list_per_window(redis, send):
    for _ in range(3):
        _breach(list_id=1)
    assert send.call_count == 1
    key = f"fastapi:{list_limits.settings.ENVIRONMENT}:lists:cap_alerts:list:1"
    assert redis.ttl[key] == ALERT_WINDOW_SECONDS


def test_each_list_reported(redis, send):
    _breach(list_id=1)
    _breach(list_id=2)
    assert send.call_count == 2


def test_daily_cap_across_lists(redis, send):
    for list_id in range(CAP_ALERT_EMAILS_PER_DAY + 3):
        _breach(list_id=list_id)
    assert send.call_count == CAP_ALERT_EMAILS_PER_DAY


def test_no_redis_no_email(send):
    with patch.object(list_limits, "get_redis_client", return_value=None):
        _breach()
    send.assert_not_called()


def test_redis_error_swallowed(send):
    class Broken:
        def set(self, *a, **k):
            raise RedisError("down")

    with patch.object(list_limits, "get_redis_client", return_value=Broken()):
        _breach()
    send.assert_not_called()


def test_email_content(redis):
    with patch("api.services.email_service.email_service") as svc:
        svc.send_contact_email.return_value = True
        _breach(
            list_id=42,
            list_name="My\r\nList",
            owner_id=17,
            owner_name="owner",
            actor_id=99,
            refused=5,
        )

    kwargs = svc.send_contact_email.call_args.kwargs
    assert kwargs["to_email"] == list_limits.settings.OPS_EMAIL
    assert "\n" not in kwargs["subject"] and "\r" not in kwargs["subject"]
    assert "My List" in kwargs["subject"]
    body = kwargs["message"]
    assert "List: My List (id 42)" in body
    assert "Owner: owner (user id 17)" in body
    assert "Added by: user id 99" in body
    assert "Trigs refused: 5" in body
    assert "1000" in body
