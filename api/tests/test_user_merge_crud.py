"""
Tests for crud/user_merge.py — user merge CRUD operations.
"""

from datetime import date, datetime, time

import pytest

from api.crud.user_merge import (
    count_records_for_user,
    merge_users_admin,
)
from api.models.user import TLog, User


@pytest.fixture
def two_users(db, make_user):
    """Create two users with the same email."""
    u1 = make_user(email="dup@example.com", name="user_alpha")
    u2 = make_user(email="dup@example.com", name="user_beta")
    return u1, u2


@pytest.fixture
def user_with_logs(db, make_user, make_trig):
    user = make_user()
    trig = make_trig()
    log = TLog(
        trig_id=trig.id,
        user_id=user.id,
        date=date(2024, 1, 15),
        time=time(10, 0),
        osgb_eastings=100000,
        osgb_northings=200000,
        osgb_gridref="TQ 00000 00000",
        fb_number="",
        condition="G",
        comment="Test",
        score=5,
        ip_addr="127.0.0.1",
        source="W",
        upd_timestamp=datetime(2024, 1, 15, 10, 0),
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return user, trig, log


class TestCountRecordsForUser:
    def test_returns_zero_for_user_without_records(self, db, make_user):
        user = make_user()
        counts = count_records_for_user(db, user.id)
        assert counts["tlog"] == 0
        assert counts["tphoto"] == 0
        assert counts["tphotovote"] == 0

    def test_counts_tlog_records(self, db, user_with_logs):
        user, _, _ = user_with_logs
        counts = count_records_for_user(db, user.id)
        assert counts["tlog"] == 1


class TestMergeUsersAdmin:
    def test_dry_run_returns_preview(self, db, two_users):
        target, source = two_users
        result = merge_users_admin(db, target.id, source.id, dry_run=True)
        assert result["dry_run"] is True
        assert result["target_user"]["id"] == target.id
        assert result["source_user"]["id"] == source.id
        assert "estimated_records" in result

    def test_raises_for_nonexistent_target(self, db, make_user):
        source = make_user()
        with pytest.raises(ValueError, match="Target user"):
            merge_users_admin(db, 999999, source.id)

    def test_raises_for_nonexistent_source(self, db, make_user):
        target = make_user()
        with pytest.raises(ValueError, match="Source user"):
            merge_users_admin(db, target.id, 999999)

    def test_raises_for_same_user(self, db, make_user):
        user = make_user()
        with pytest.raises(ValueError, match="different"):
            merge_users_admin(db, user.id, user.id)

    def test_execute_merge_moves_logs(self, db, make_user, make_trig):
        target = make_user(name="target_merge")
        source = make_user(name="source_merge")
        source_id = source.id
        trig = make_trig()

        log = TLog(
            trig_id=trig.id,
            user_id=source.id,
            date=date(2024, 3, 1),
            time=time(12, 0),
            osgb_eastings=100000,
            osgb_northings=200000,
            osgb_gridref="TQ 00000 00000",
            fb_number="",
            condition="G",
            comment="Merge test",
            score=5,
            ip_addr="127.0.0.1",
            source="W",
            upd_timestamp=datetime(2024, 3, 1, 12, 0),
        )
        db.add(log)
        db.commit()

        result = merge_users_admin(db, target.id, source_id, dry_run=False)
        assert result["success"] is True
        assert result["updated_records"]["tlog"] == 1

        remaining_source = db.query(User).filter(User.id == source_id).first()
        assert remaining_source is None

    def test_execute_merge_copies_profile_fields(self, db, make_user):
        target = make_user(name="tgt_profile", firstname="", surname="", about="")
        source = make_user(
            name="src_profile",
            firstname="Alice",
            surname="Smith",
            about="Keen walker",
        )

        result = merge_users_admin(db, target.id, source.id, dry_run=False)
        assert result["profile_updated"] is True

        db.refresh(target)
        assert target.firstname == "Alice"
        assert target.surname == "Smith"

    def test_copied_email_brings_source_verification_state(self, db, make_user):
        """The target's email_valid described its blank email, not the copy."""
        target = make_user(name="tgt_blank_email", email="", email_valid="Y")
        source = make_user(
            name="src_unverified", email="unverified@example.com", email_valid="N"
        )

        merge_users_admin(db, target.id, source.id, dry_run=False)

        db.refresh(target)
        assert target.email == "unverified@example.com"
        assert target.email_valid == "N"

    def test_kept_email_keeps_target_verification_state(self, db, make_user):
        target = make_user(name="tgt_has_email", email_valid="Y")
        source = make_user(name="src_other_email", email_valid="N")
        original_email = target.email

        merge_users_admin(db, target.id, source.id, dry_run=False)

        db.refresh(target)
        assert target.email == original_email
        assert target.email_valid == "Y"

    def test_merge_uses_earliest_crt_date_time(self, db, make_user):
        target = make_user(
            name="tgt_date",
            crt_date=date(2020, 6, 15),
            crt_time=time(14, 30, 0),
        )
        source = make_user(
            name="src_date",
            crt_date=date(2018, 3, 1),
            crt_time=time(9, 0, 0),
        )

        result = merge_users_admin(db, target.id, source.id, dry_run=False)
        assert result["success"] is True
        db.refresh(target)
        assert target.crt_date == date(2018, 3, 1)
        assert target.crt_time == time(9, 0, 0)

    def test_merge_keeps_target_crt_date_when_earlier(self, db, make_user):
        target = make_user(
            name="tgt_early",
            crt_date=date(2015, 1, 1),
            crt_time=time(0, 0, 0),
        )
        source = make_user(
            name="src_late",
            crt_date=date(2022, 12, 31),
            crt_time=time(23, 59, 59),
        )

        result = merge_users_admin(db, target.id, source.id, dry_run=False)
        assert result["success"] is True
        db.refresh(target)
        assert target.crt_date == date(2015, 1, 1)
        assert target.crt_time == time(0, 0, 0)

    def test_dry_run_includes_member_since(self, db, make_user):
        target = make_user(
            name="tgt_since",
            crt_date=date(2020, 6, 15),
            crt_time=time(14, 30, 0),
        )
        source = make_user(
            name="src_since",
            crt_date=date(2018, 3, 1),
            crt_time=time(9, 0, 0),
        )

        result = merge_users_admin(db, target.id, source.id, dry_run=True)
        assert result["target_user"]["crt_date"] == "2020-06-15"
        assert result["target_user"]["crt_time"] == "14:30:00"
        assert result["source_user"]["crt_date"] == "2018-03-01"
        assert result["source_user"]["crt_time"] == "09:00:00"
        assert result["member_since"] == "2018-03-01 09:00:00"

    def test_dry_run_shows_auth0_will_update(self, db, make_user):
        target = make_user(name="tgt_auth", auth0_user_id=None)
        source = make_user(name="src_auth", auth0_user_id="auth0|12345")

        result = merge_users_admin(db, target.id, source.id, dry_run=True)
        assert result["auth0_will_update"] is True
