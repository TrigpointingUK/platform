"""
Shared fakes and fixtures for tests of photo hiding and housekeeping.

The ``cdn`` and ``photo_server`` fixtures live in conftest.py.
"""

from datetime import datetime

from botocore.exceptions import ClientError
from sqlalchemy.orm import Session

from api.core.config import settings
from api.models.tphoto import TPhoto

HIDDEN = {"state": "deleted"}


class FakeS3:
    """Just enough of the S3 client for PhotoStorage."""

    def __init__(self, keys):
        self.tags: dict[str, dict[str, str]] = {k: {} for k in keys}
        self.fail_tagging: set[str] = set()
        self.delete_calls: list[dict] = []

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

    def get_object_tagging(self, Bucket, Key):
        if Key not in self.tags:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObjectTagging")
        return {"TagSet": [{"Key": k, "Value": v} for k, v in self.tags[Key].items()]}

    def delete_object_tagging(self, Bucket, Key):
        self.tags[Key] = {}

    def delete_object(self, **kwargs):
        self.delete_calls.append(kwargs)
        self.tags.pop(kwargs["Key"], None)
        return {"DeleteMarker": True}


def make_photo(db: Session, photo_id: int, *, server_id=None, **kw) -> TPhoto:
    """A photo row with the usual key layout; deleted and unattached by default."""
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
