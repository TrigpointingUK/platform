"""
Tests for the scheduled photo housekeeping task (api/commands/photo_housekeeping.py).
"""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import MagicMock
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from api.commands import photo_housekeeping
from api.commands.photo_housekeeping import (
    HousekeepingReport,
    format_report,
    run_housekeeping,
    send_report,
)
from api.core.config import settings
from api.models.photo_hidden_object import PhotoHiddenObject
from api.models.server import Server
from api.models.user import TLog
from api.services.photo_storage import PhotoStorage
from api.tests.photo_helpers import HIDDEN, FakeS3, make_photo

NOW = datetime(2027, 3, 1, 4, 30, tzinfo=UTC)


def _keys(*photo_ids: int) -> list[str]:
    return [
        f"{pid // 1000:03d}/{kind}{pid:05d}.jpg" for pid in photo_ids for kind in "PI"
    ]


def _log(db: Session, user_id: int, trig_id: int) -> TLog:
    log = TLog(
        trig_id=trig_id,
        user_id=user_id,
        comment="c",
        condition="G",
        date=date.today(),
        time=datetime.now().time(),
        osgb_eastings=1,
        osgb_northings=1,
        osgb_gridref="AA 00000 00000",
        fb_number="",
        score=0,
        ip_addr="127.0.0.1",
        source="W",
        status="P",
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


def _storage(s3: FakeS3, cdn) -> PhotoStorage:
    return PhotoStorage(s3_client=s3, cloudfront_client=cdn["cloudfront"])


def _ledger(db: Session, key: str, hidden_at: datetime, **kw) -> PhotoHiddenObject:
    entry = PhotoHiddenObject(
        bucket=settings.PHOTOS_S3_BUCKET,
        s3_key=key,
        photo_id=kw.pop("photo_id", None),
        reason=kw.pop("reason", "photo_deleted"),
        hidden_at=hidden_at,
        **kw,
    )
    db.add(entry)
    db.commit()
    return entry


def test_run_fills_owner_soft_deletes_orphans_and_hides(
    db: Session, cdn, photo_server, make_user, test_trig
):
    user = make_user()
    log = _log(db, user.id, test_trig.id)
    other_id = settings.PHOTOS_SERVER_ID + 100
    db.add(Server(id=other_id, url="https://other.test/", path="b", name="Other"))
    db.commit()

    live = make_photo(db, 910001, tlog_id=log.id, deleted_ind="N", user_id=None)
    orphan = make_photo(db, 910002, deleted_ind="N")  # its log was deleted by SQL
    deleted = make_photo(db, 910003, deleted_ind="Y")
    other = make_photo(db, 910004, deleted_ind="Y", server_id=other_id)
    s3 = FakeS3(_keys(910001, 910002, 910003, 910004))

    report = run_housekeeping(db, _storage(s3, cdn), now=NOW)

    for p in (live, orphan, deleted, other):
        db.refresh(p)
    assert live.user_id == user.id
    assert live.deleted_ind == "N" and live.storage_state == "public"
    assert orphan.deleted_ind == "Y" and orphan.storage_state == "hidden"
    assert deleted.storage_state == "hidden"
    assert other.storage_state == "public"  # never touch another bucket
    assert all(s3.tags[k] == HIDDEN for k in _keys(910002, 910003))
    assert all(s3.tags[k] == {} for k in _keys(910001, 910004))

    assert report.user_ids_filled >= 1
    assert report.orphans_soft_deleted >= 1
    assert report.photos_hidden >= 2
    assert report.still_public_other_bucket >= 1
    assert report.purge == "urls"
    purged = [
        u
        for c in cdn["cloudflare_post"].call_args_list
        for u in c.kwargs["json"]["files"]
    ]
    assert any(u.endswith("/910/P910002.jpg") for u in purged)
    assert report.worth_sending


def test_large_batch_purges_the_photo_hostname_once(
    db: Session, cdn, photo_server, monkeypatch
):
    monkeypatch.setattr(settings, "PHOTO_PURGE_BULK_THRESHOLD", 1)
    make_photo(db, 910101)
    make_photo(db, 910102)
    s3 = FakeS3(_keys(910101, 910102))

    report = run_housekeeping(db, _storage(s3, cdn), now=NOW)

    assert report.purge == "bulk"
    batch = cdn["cloudfront"].create_invalidation.call_args.kwargs["InvalidationBatch"]
    assert batch["Paths"]["Items"] == ["/*"]
    assert cdn["cloudfront"].create_invalidation.call_count == 1
    cloudflare = cdn["cloudflare_post"].call_args_list
    assert len(cloudflare) == 1
    assert cloudflare[0].kwargs["json"] == {
        "hosts": [urlparse(str(photo_server.url)).hostname]
    }


def test_due_report_in_dry_run_deletes_nothing(db: Session, cdn, photo_server):
    old = _ledger(db, "920/P920001.jpg", NOW - timedelta(days=31), photo_id=920001)
    _ledger(db, "920/P920002.jpg", NOW - timedelta(days=25), photo_id=920002)
    _ledger(
        db,
        "920/P920003.jpg",
        NOW - timedelta(days=40),
        photo_id=920003,
        restored_at=NOW - timedelta(days=35),
    )
    s3 = FakeS3(["920/P920001.jpg", "920/P920002.jpg", "920/P920003.jpg"])

    report = run_housekeeping(db, _storage(s3, cdn), now=NOW)

    assert report.dry_run
    assert report.due_objects == 1
    assert report.due_next_week == 1
    assert report.hidden_total == 2
    assert s3.delete_calls == []
    db.refresh(old)
    assert old.erased_at is None
    text = format_report(report)
    assert "DRY RUN" in text and "920/P920001.jpg" in text
    assert report.worth_sending


def test_live_mode_only_adds_delete_markers(
    db: Session, cdn, photo_server, monkeypatch
):
    monkeypatch.setattr(settings, "PHOTO_HARD_DELETE_DRY_RUN", False)
    old = _ledger(db, "930/P930001.jpg", NOW - timedelta(days=31), photo_id=930001)
    s3 = FakeS3(["930/P930001.jpg"])
    s3.tags["930/P930001.jpg"] = dict(HIDDEN)

    report = run_housekeeping(db, _storage(s3, cdn), now=NOW)

    # No VersionId: a delete marker, never a permanent deletion.
    assert s3.delete_calls == [
        {"Bucket": settings.PHOTOS_S3_BUCKET, "Key": "930/P930001.jpg"}
    ]
    assert report.erased == 1
    db.refresh(old)
    assert old.erased_at is not None


def test_live_mode_leaves_photos_restored_outside_the_api(
    db: Session, cdn, photo_server, monkeypatch, make_user, test_trig
):
    monkeypatch.setattr(settings, "PHOTO_HARD_DELETE_DRY_RUN", False)
    when = NOW - timedelta(days=31)
    # Tag removed by hand, ledger never told.
    untagged = _ledger(db, "931/P931001.jpg", when, photo_id=931001)
    # Row set live again with SQL, object still tagged.
    log = _log(db, make_user().id, test_trig.id)
    make_photo(db, 931002, deleted_ind="N", tlog_id=log.id, storage_state="hidden")
    revived = _ledger(db, "931/P931002.jpg", when, photo_id=931002)
    # Already deleted by hand.
    gone = _ledger(db, "931/P931003.jpg", when, photo_id=931003)
    s3 = FakeS3(["931/P931001.jpg", "931/P931002.jpg"])
    s3.tags["931/P931002.jpg"] = dict(HIDDEN)

    report = run_housekeeping(db, _storage(s3, cdn), now=NOW)

    assert s3.delete_calls == []
    assert sorted(report.erase_skipped) == ["931/P931001.jpg", "931/P931002.jpg"]
    assert report.already_gone == 1
    for entry in (untagged, revived, gone):
        db.refresh(entry)
    assert untagged.erased_at is None and revived.erased_at is None
    assert gone.erased_at is not None
    assert "SKIPPED" in format_report(report)


def test_report_only_changes_nothing(db: Session, cdn, photo_server, monkeypatch):
    monkeypatch.setattr(settings, "PHOTO_HARD_DELETE_DRY_RUN", False)
    orphan = make_photo(db, 940001, deleted_ind="N")
    deleted = make_photo(db, 940002, deleted_ind="Y")
    old = _ledger(db, "940/P940009.jpg", NOW - timedelta(days=31))
    s3 = FakeS3(_keys(940001, 940002) + ["940/P940009.jpg"])

    report = run_housekeeping(db, _storage(s3, cdn), report_only=True, now=NOW)

    db.refresh(orphan)
    db.refresh(deleted)
    db.refresh(old)
    assert orphan.deleted_ind == "N"
    assert deleted.storage_state == "public"
    assert old.erased_at is None
    assert all(t == {} for t in s3.tags.values())
    assert s3.delete_calls == []
    assert not cdn["cloudfront"].create_invalidation.called
    assert report.orphans_soft_deleted >= 1 and report.photos_hidden >= 1
    assert "REPORT ONLY" in format_report(report)


def test_quiet_run_is_not_emailed_and_reports_go_to_ops(monkeypatch):
    assert not HousekeepingReport(report_only=False, dry_run=True).worth_sending

    send = MagicMock(return_value=True)
    monkeypatch.setattr(photo_housekeeping.email_service, "send_contact_email", send)
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    report = HousekeepingReport(report_only=False, dry_run=True, due_objects=3)

    assert send_report(report)
    kwargs = send.call_args.kwargs
    assert kwargs["to_email"] == settings.OPS_EMAIL
    assert kwargs["subject"] == "[staging] Photo housekeeping: 3 objects due"

    # Orphans soft-deleted in a run are hidden in it too: count them once.
    report = HousekeepingReport(
        report_only=False, dry_run=True, orphans_soft_deleted=1, photos_hidden=12
    )
    send_report(report)
    assert send.call_args.kwargs["subject"] == (
        "[staging] Photo housekeeping: 12 photos hidden"
    )
