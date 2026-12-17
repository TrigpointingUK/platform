"""
Tests for PhotoStorage: hiding, restoring and purging photo objects.
"""

from sqlalchemy.orm import Session

from api.core.config import settings
from api.models.photo_hidden_object import PhotoHiddenObject
from api.models.server import Server
from api.services.photo_storage import PhotoStorage, photo_id_from_key
from api.tests.photo_helpers import HIDDEN, FakeS3
from api.tests.photo_helpers import make_photo as _photo


def _open_entries(db: Session, photo_id: int) -> list[PhotoHiddenObject]:
    return (
        db.query(PhotoHiddenObject)
        .filter(
            PhotoHiddenObject.photo_id == photo_id,
            PhotoHiddenObject.restored_at.is_(None),
        )
        .all()
    )


def test_photo_id_from_key():
    assert photo_id_from_key("012/P12345.jpg") == 12345
    assert photo_id_from_key("012/I12345_r3.jpg") == 12345
    assert photo_id_from_key("000/.mirror") is None


def test_list_keys_finds_every_revision_and_nothing_else():
    s3 = FakeS3(
        [
            "900/P900012.jpg",
            "900/P900012_r1.jpg",
            "900/P900012_r2.jpg",
            "900/I900012.jpg",
            "900/I900012_r2.jpg",
            "900/P900012_backup.jpg",  # not a revision name
            "900/P900013.jpg",  # another photo
        ]
    )
    keys = PhotoStorage(s3_client=s3).list_keys(900012)
    assert keys == [
        "900/I900012.jpg",
        "900/I900012_r2.jpg",
        "900/P900012.jpg",
        "900/P900012_r1.jpg",
        "900/P900012_r2.jpg",
    ]


def test_hide_tags_records_purges_and_clears_caches(db: Session, cdn, photo_server):
    photo = _photo(db, 900101, filename="900/P900101_r1.jpg")
    keys = ["900/P900101.jpg", "900/P900101_r1.jpg", "900/I900101.jpg"]
    s3 = FakeS3(keys + ["900/P900102.jpg"])

    result = PhotoStorage(
        s3_client=s3, cloudfront_client=cdn["cloudfront"]
    ).hide_photos(db, [photo], reason="photo_deleted")

    assert result.photos == 1 and result.objects == 3
    assert all(s3.tags[k] == HIDDEN for k in keys)
    assert s3.tags["900/P900102.jpg"] == {}  # neighbour untouched

    db.refresh(photo)
    assert photo.storage_state == "hidden"
    assert photo.deleted_at is not None
    entries = _open_entries(db, 900101)
    assert sorted(e.s3_key for e in entries) == sorted(keys)
    assert {e.reason for e in entries} == {"photo_deleted"}
    assert {e.user_id for e in entries} == {7}

    batch = cdn["cloudfront"].create_invalidation.call_args.kwargs["InvalidationBatch"]
    assert sorted(batch["Paths"]["Items"]) == sorted(f"/{k}" for k in keys)
    purged = cdn["cloudflare_post"].call_args.kwargs["json"]["files"]
    assert sorted(purged) == sorted(f"{photo_server.url.rstrip('/')}/{k}" for k in keys)
    assert "photo:900101:*" in cdn["patterns"].call_args.args[0]


def test_hide_never_touches_another_environments_bucket(db: Session, cdn):
    # Staging rows can point at the production bucket (server 1 vs 3).
    other_id = settings.PHOTOS_SERVER_ID + 100
    if db.query(Server).filter(Server.id == other_id).first() is None:
        db.add(Server(id=other_id, url="https://other.test/", path="b", name="Other"))
        db.commit()
    photo = _photo(db, 900201, server_id=other_id)
    s3 = FakeS3(["900/P900201.jpg", "900/I900201.jpg"])

    result = PhotoStorage(
        s3_client=s3, cloudfront_client=cdn["cloudfront"]
    ).hide_photos(db, [photo], reason="photo_deleted")

    assert result.other_bucket_photo_ids == [900201]
    assert all(t == {} for t in s3.tags.values())
    db.refresh(photo)
    assert photo.storage_state == "public"
    assert not cdn["cloudfront"].create_invalidation.called


def test_hide_failure_leaves_photo_public_for_retry(db: Session, cdn):
    photo = _photo(db, 900301)
    s3 = FakeS3(["900/P900301.jpg", "900/I900301.jpg"])
    s3.fail_tagging.add("900/I900301.jpg")

    result = PhotoStorage(
        s3_client=s3, cloudfront_client=cdn["cloudfront"]
    ).hide_photos(db, [photo], reason="photo_deleted")

    assert result.failed_photo_ids == [900301]
    db.refresh(photo)
    assert photo.storage_state == "public"
    assert _open_entries(db, 900301) == []


def test_rehiding_does_not_duplicate_ledger_entries(db: Session, cdn):
    photo = _photo(db, 900401)
    s3 = FakeS3(["900/P900401.jpg", "900/I900401.jpg"])
    storage = PhotoStorage(s3_client=s3, cloudfront_client=cdn["cloudfront"])

    storage.hide_photos(db, [photo], reason="photo_deleted")
    storage.hide_photos(db, [photo], reason="safety_net")

    assert len(_open_entries(db, 900401)) == 2


def test_restore_untags_and_marks_photo_live(db: Session, cdn, photo_server):
    photo = _photo(db, 900501, tlog_id=None)
    s3 = FakeS3(["900/P900501.jpg", "900/I900501.jpg"])
    storage = PhotoStorage(s3_client=s3, cloudfront_client=cdn["cloudfront"])
    storage.hide_photos(db, [photo], reason="photo_deleted")
    cdn["cloudfront"].reset_mock()

    result = storage.restore_photo(db, photo)

    assert result.photos == 1 and result.objects == 2
    assert all(t == {} for t in s3.tags.values())
    db.refresh(photo)
    assert photo.storage_state == "public"
    # No log to show it on, so it stays deleted in the database.
    assert photo.deleted_ind == "Y"
    assert _open_entries(db, 900501) == []
    # Edge caches may hold the 403 served while hidden.
    assert cdn["cloudfront"].create_invalidation.called


def test_hide_keys_records_rowless_objects(db: Session, cdn, photo_server):
    s3 = FakeS3(["900/P900601.jpg", "900/I900601_r1.jpg"])

    n = PhotoStorage(s3_client=s3, cloudfront_client=cdn["cloudfront"]).hide_keys(
        db, ["900/P900601.jpg", "900/I900601_r1.jpg"], reason="backfill_no_row"
    )

    assert n == 2
    assert all(t == HIDDEN for t in s3.tags.values())
    entries = _open_entries(db, 900601)
    assert {e.reason for e in entries} == {"backfill_no_row"}


def test_cloudflare_skipped_without_token(db: Session, cdn, monkeypatch):
    monkeypatch.setattr(settings, "PHOTOS_CLOUDFLARE_API_TOKEN", "")
    photo = _photo(db, 900701)
    s3 = FakeS3(["900/P900701.jpg"])

    PhotoStorage(s3_client=s3, cloudfront_client=cdn["cloudfront"]).hide_photos(
        db, [photo], reason="photo_deleted"
    )

    assert s3.tags["900/P900701.jpg"] == HIDDEN
    assert not cdn["cloudflare_post"].called


def _covers(patterns, key: str) -> bool:
    from fnmatch import fnmatch

    prefix = key.split(":logs:")[0] + ":"
    return any(fnmatch(key, prefix + p) for p in patterns)


def test_photo_changes_clear_cached_log_lists(db: Session, cdn, monkeypatch):
    """/v1/logs?include=photos embeds photos, so its cache must go too."""
    from unittest.mock import MagicMock

    from api.services import cache_invalidator
    from api.services.cache_service import generate_cache_key

    key = generate_cache_key(
        "logs",
        subresource="list",
        params={"trig_id": 10077, "user_id": 1, "include": "photos"},
    )

    photo = _photo(db, 900111)
    PhotoStorage(
        s3_client=FakeS3(["900/P900111.jpg"]), cloudfront_client=cdn["cloudfront"]
    ).hide_photos(db, [photo], reason="photo_deleted")
    assert _covers(cdn["patterns"].call_args.args[0], key)

    invalidate = MagicMock()
    monkeypatch.setattr(cache_invalidator, "invalidate_patterns", invalidate)
    cache_invalidator.invalidate_photo_caches(
        trig_id=10077, user_id=1, log_id=150638, photo_id=143487
    )
    assert _covers(invalidate.call_args.args[0], key)
