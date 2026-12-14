"""
Tests for PhotoStorage: hiding, restoring and purging photo objects.
"""

from datetime import datetime
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError
from sqlalchemy.orm import Session

from api.core.config import settings
from api.models.photo_hidden_object import PhotoHiddenObject
from api.models.server import Server
from api.models.tphoto import TPhoto
from api.services import photo_storage
from api.services.photo_storage import PhotoStorage, photo_id_from_key


class FakeS3:
    """Just enough of the S3 client for PhotoStorage."""

    def __init__(self, keys):
        self.tags: dict[str, dict[str, str]] = {k: {} for k in keys}
        self.fail_tagging: set[str] = set()

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        return self

    def paginate(self, Bucket, Prefix):
        yield {
            "Contents": [{"Key": k} for k in sorted(self.tags) if k.startswith(Prefix)]
        }

    def head_object(self, Bucket, Key):
        if Key not in self.tags:
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        return {}

    def put_object_tagging(self, Bucket, Key, Tagging):
        if Key in self.fail_tagging:
            raise ClientError({"Error": {"Code": "AccessDenied"}}, "PutObjectTagging")
        self.tags[Key] = {t["Key"]: t["Value"] for t in Tagging["TagSet"]}

    def delete_object_tagging(self, Bucket, Key):
        self.tags[Key] = {}


HIDDEN = {"state": "deleted"}


@pytest.fixture
def cdn(monkeypatch):
    """Configure both CDNs and capture purge and cache calls."""
    monkeypatch.setattr(settings, "PHOTOS_CLOUDFRONT_DISTRIBUTION_ID", "EDIST")
    monkeypatch.setattr(settings, "PHOTOS_CLOUDFLARE_ZONE_ID", "zone1")
    monkeypatch.setattr(settings, "PHOTOS_CLOUDFLARE_API_TOKEN", "tok")
    post = MagicMock()
    post.return_value.status_code = 200
    post.return_value.json.return_value = {"success": True}
    monkeypatch.setattr(photo_storage.requests, "post", post)
    patterns = MagicMock()
    monkeypatch.setattr(photo_storage, "invalidate_patterns", patterns)
    return {"cloudfront": MagicMock(), "cloudflare_post": post, "patterns": patterns}


@pytest.fixture
def photo_server(db: Session):
    server = db.query(Server).filter(Server.id == settings.PHOTOS_SERVER_ID).first()
    if server is None:
        server = Server(
            id=settings.PHOTOS_SERVER_ID,
            url="https://photos.example.test/",
            path="bucket",
            name="Test S3",
        )
        db.add(server)
        db.commit()
    return server


def _photo(db: Session, photo_id: int, *, server_id=None, **kw) -> TPhoto:
    folder = photo_id // 1000
    values = dict(
        id=photo_id,
        tlog_id=None,
        server_id=settings.PHOTOS_SERVER_ID if server_id is None else server_id,
        type="T",
        filename=f"{folder:03d}/P{photo_id:05d}.jpg",
        filesize=1,
        height=1,
        width=1,
        icon_filename=f"{folder:03d}/I{photo_id:05d}.jpg",
        icon_filesize=1,
        icon_height=1,
        icon_width=1,
        name="n",
        text_desc="",
        ip_addr="127.0.0.1",
        public_ind="Y",
        deleted_ind="Y",
        source="W",
        crt_timestamp=datetime.now(),
        user_id=7,
    )
    values.update(kw)
    photo = TPhoto(**values)
    db.add(photo)
    db.commit()
    db.refresh(photo)
    return photo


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
