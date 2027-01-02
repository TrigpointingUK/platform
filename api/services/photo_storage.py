"""
Hide, restore and purge the S3 objects of photos.

A photo is hidden by tagging every one of its objects (original, thumbnail and each
_rN rotation revision) with state=deleted. The bucket policy in
terraform/common/photo-storage.tf then refuses those objects to anyone outside the
AWS account: browsers, direct S3 links and CloudFront alike. Removing the tag restores
the photo. Each hidden key is recorded in photo_hidden_object, which the hard-delete
report reads.

After the origin refuses an object, the copies already cached by CloudFront and by
Cloudflare are purged so the photo disappears within minutes. Browsers may keep their
own copy for up to the Cloudflare browser TTL (7 days); that cannot be recalled.

Only photos stored in this environment's own bucket are touched (server_id equal to
settings.PHOTOS_SERVER_ID). The staging database holds rows that point at the
production bucket, and staging must never hide production photos.

Every operation here is reversible: objects are tagged and untagged, never deleted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Iterable, Optional
from urllib.parse import urlparse

import boto3
import requests
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy.orm import Session

from api.core.config import settings
from api.core.logging import get_logger
from api.models.photo_hidden_object import PhotoHiddenObject
from api.models.server import Server
from api.models.tphoto import TPhoto
from api.models.user import TLog
from api.services.cache_invalidator import invalidate_patterns

logger = get_logger(__name__)

HIDDEN_TAG_KEY = "state"
HIDDEN_TAG_VALUE = "deleted"

# Cloudflare purge-by-URL accepts a limited number of URLs per request; 30 is within
# the limit on every plan.
CLOUDFLARE_PURGE_BATCH = 30
# CloudFront allows up to 3,000 non-wildcard paths in progress at once.
CLOUDFRONT_PATHS_PER_INVALIDATION = 1000

_PHOTO_KEY_RE = re.compile(
    r"^(?P<folder>\d{3})/(?P<kind>[PI])(?P<id>\d+)(_r\d+)?\.\w+$"
)


def photo_id_from_key(key: str) -> Optional[int]:
    """Return the photo id encoded in an S3 key such as 012/P12345_r2.jpg."""
    m = _PHOTO_KEY_RE.match(key)
    return int(m.group("id")) if m else None


def _key_prefixes(photo_id: int) -> list[str]:
    folder = photo_id // 1000
    return [f"{folder:03d}/P{photo_id:05d}", f"{folder:03d}/I{photo_id:05d}"]


@dataclass
class HideResult:
    """Outcome of a hide or restore call."""

    photos: int = 0
    objects: int = 0
    failed_photo_ids: list[int] = field(default_factory=list)
    other_bucket_photo_ids: list[int] = field(default_factory=list)


class PhotoStorage:
    """Hide and restore photo objects in this environment's photo bucket."""

    def __init__(
        self, s3_client=None, cloudfront_client=None, *, defer_purge: bool = False
    ) -> None:
        """``defer_purge`` collects CDN purges until flush_purges() is called, so a
        batch job can switch to one bulk purge instead of thousands of URLs."""
        self.bucket = settings.PHOTOS_S3_BUCKET
        self.server_id = int(settings.PHOTOS_SERVER_ID)
        self.s3 = s3_client if s3_client is not None else boto3.client("s3")
        self._cloudfront = cloudfront_client
        self.defer_purge = defer_purge
        self.pending_purge: list[str] = []

    # ------------------------------------------------------------------ keys

    def owns(self, photo: TPhoto) -> bool:
        """True when the photo's files live in this environment's bucket."""
        return photo.server_id is not None and int(photo.server_id) == self.server_id

    def list_keys(self, photo_id: int, extra_keys: Iterable[str] = ()) -> list[str]:
        """Every existing object of a photo: original, thumbnail and all revisions.

        Lists by prefix rather than trusting the stored filenames, so revisions that
        are no longer referenced are found too. ``extra_keys`` (the stored filenames)
        are added in case a legacy name does not follow the usual pattern.
        """
        keys: set[str] = set()
        for prefix in _key_prefixes(photo_id):
            paginator = self.s3.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                for obj in page.get("Contents", []):
                    key = obj["Key"]
                    if photo_id_from_key(key) == photo_id:
                        keys.add(key)
        for key in extra_keys:
            if key and key not in keys and self._exists(key):
                keys.add(key)
        return sorted(keys)

    def _exists(self, key: str) -> bool:
        try:
            self.s3.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey"):
                return False
            raise

    def _tag(self, key: str) -> None:
        self.s3.put_object_tagging(
            Bucket=self.bucket,
            Key=key,
            Tagging={"TagSet": [{"Key": HIDDEN_TAG_KEY, "Value": HIDDEN_TAG_VALUE}]},
        )

    def _untag(self, key: str) -> None:
        self.s3.delete_object_tagging(Bucket=self.bucket, Key=key)

    # ------------------------------------------------------------------ hide

    def hide_photos(
        self, db: Session, photos: Iterable[TPhoto], *, reason: str
    ) -> HideResult:
        """Hide the objects of photos that are already marked deleted in the database.

        The caller sets deleted_ind first. A photo whose objects cannot all be tagged
        keeps storage_state='public', so the scheduled task tries again later.
        """
        result = HideResult()
        purge_keys: list[str] = []
        hidden: list[TPhoto] = []
        now = datetime.now(UTC)

        for photo in photos:
            pid = int(photo.id)
            if not self.owns(photo):
                result.other_bucket_photo_ids.append(pid)
                continue
            try:
                keys = self.list_keys(
                    pid, extra_keys=(str(photo.filename), str(photo.icon_filename))
                )
                for key in keys:
                    self._tag(key)
            except (ClientError, BotoCoreError) as e:
                logger.error(
                    "Failed to hide photo objects",
                    extra={"photo_id": pid, "error": str(e)},
                )
                result.failed_photo_ids.append(pid)
                continue

            user_id = int(photo.user_id) if photo.user_id is not None else None
            self._record_hidden(db, keys, photo_id=pid, user_id=user_id, reason=reason)
            setattr(photo, "storage_state", "hidden")
            if photo.deleted_at is None:
                setattr(photo, "deleted_at", now)
            db.add(photo)
            hidden.append(photo)
            purge_keys.extend(keys)
            result.photos += 1
            result.objects += len(keys)

        db.commit()
        if purge_keys:
            self.purge_cdn(db, purge_keys)
        if hidden:
            self.invalidate_caches(db, hidden)
        if result.photos or result.failed_photo_ids:
            logger.info(
                "Hid photo objects",
                extra={
                    "reason": reason,
                    "photos": result.photos,
                    "objects": result.objects,
                    "failed": result.failed_photo_ids,
                    "other_bucket": len(result.other_bucket_photo_ids),
                },
            )
        return result

    def hide_keys(self, db: Session, keys: Iterable[str], *, reason: str) -> int:
        """Hide objects that have no tphoto row (files left behind by old deletions)."""
        done: list[str] = []
        for key in keys:
            try:
                self._tag(key)
            except (ClientError, BotoCoreError) as e:
                logger.error(
                    "Failed to hide object", extra={"key": key, "error": str(e)}
                )
                continue
            self._record_hidden(
                db, [key], photo_id=photo_id_from_key(key), user_id=None, reason=reason
            )
            done.append(key)
        db.commit()
        if done:
            self.purge_cdn(db, done)
        return len(done)

    def _record_hidden(
        self,
        db: Session,
        keys: Iterable[str],
        *,
        photo_id: Optional[int],
        user_id: Optional[int],
        reason: str,
    ) -> None:
        for key in keys:
            open_entry = (
                db.query(PhotoHiddenObject.id)
                .filter(
                    PhotoHiddenObject.bucket == self.bucket,
                    PhotoHiddenObject.s3_key == key,
                    PhotoHiddenObject.restored_at.is_(None),
                    PhotoHiddenObject.erased_at.is_(None),
                )
                .first()
            )
            if open_entry:
                continue
            db.add(
                PhotoHiddenObject(
                    bucket=self.bucket,
                    s3_key=key,
                    photo_id=photo_id,
                    user_id=user_id,
                    reason=reason,
                )
            )

    # ------------------------------------------------------------------ restore

    def restore_photo(self, db: Session, photo: TPhoto) -> HideResult:
        """Undo a soft delete: untag the objects and mark the photo live again.

        A photo whose log has since been deleted (tlog_id NULL) is untagged but stays
        deleted in the database, because there is nothing to show it on; reattach it
        to a log first if it should be visible again.
        """
        result = HideResult()
        pid = int(photo.id)
        if not self.owns(photo):
            result.other_bucket_photo_ids.append(pid)
            return result

        entries = (
            db.query(PhotoHiddenObject)
            .filter(
                PhotoHiddenObject.photo_id == pid,
                PhotoHiddenObject.bucket == self.bucket,
                PhotoHiddenObject.restored_at.is_(None),
                PhotoHiddenObject.erased_at.is_(None),
            )
            .all()
        )
        now = datetime.now(UTC)
        keys: list[str] = []
        try:
            for entry in entries:
                self._untag(str(entry.s3_key))
                setattr(entry, "restored_at", now)
                keys.append(str(entry.s3_key))
        except (ClientError, BotoCoreError) as e:
            db.rollback()
            logger.error(
                "Failed to restore photo objects",
                extra={"photo_id": pid, "error": str(e)},
            )
            result.failed_photo_ids.append(pid)
            return result

        setattr(photo, "storage_state", "public")
        if photo.tlog_id is not None:
            setattr(photo, "deleted_ind", "N")
            setattr(photo, "deleted_at", None)
        db.add(photo)
        db.commit()

        # CloudFront and Cloudflare may hold the 403 they were given while hidden.
        if keys:
            self.purge_cdn(db, keys)
        self.invalidate_caches(db, [photo])
        result.photos = 1
        result.objects = len(keys)
        return result

    # ------------------------------------------------------------------ CDN

    def purge_cdn(self, db: Session, keys: list[str]) -> None:
        """Best-effort purge of keys from CloudFront and Cloudflare.

        A failure is logged and otherwise ignored: the origin already refuses hidden
        objects, so a missed purge only lets an edge copy live until it expires.
        """
        if self.defer_purge:
            self.pending_purge.extend(keys)
            return
        self._invalidate_cloudfront(keys)
        self._purge_cloudflare(db, keys)

    def flush_purges(self, db: Session, *, bulk_threshold: int) -> str:
        """Purge everything collected while defer_purge was set.

        Up to ``bulk_threshold`` keys are purged one URL at a time. Beyond that the
        whole photo hostname is purged instead: Cloudflare limits purge requests, and
        thousands of URL purges would be cut off part way. Returns "none", "urls" or
        "bulk".
        """
        keys, self.pending_purge = self.pending_purge, []
        if not keys:
            return "none"
        if len(keys) > bulk_threshold:
            self.purge_everything(db)
            return "bulk"
        self._invalidate_cloudfront(keys)
        self._purge_cloudflare(db, keys)
        return "urls"

    def purge_everything(self, db: Session) -> None:
        """Empty the CloudFront and Cloudflare caches of this environment's photos.

        Only the photo hostname is purged on Cloudflare, not the whole zone, so the
        long-lived map tile cache is kept. Edges refill from the origin on demand.
        """
        distribution = settings.PHOTOS_CLOUDFRONT_DISTRIBUTION_ID
        if distribution:
            client = self._cloudfront or boto3.client("cloudfront")
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
            try:
                client.create_invalidation(
                    DistributionId=distribution,
                    InvalidationBatch={
                        "Paths": {"Quantity": 1, "Items": ["/*"]},
                        "CallerReference": f"photo-purge-all-{stamp}",
                    },
                )
            except (ClientError, BotoCoreError) as e:
                logger.warning(
                    "CloudFront full invalidation failed", extra={"error": str(e)}
                )
        base = self._public_base_url(db)
        host = urlparse(base).hostname if base else None
        if host:
            self.cloudflare_purge({"hosts": [host]}, what=f"host {host}")

    @staticmethod
    def cloudflare_purge(payload: dict, *, what: str) -> bool:
        zone = settings.PHOTOS_CLOUDFLARE_ZONE_ID
        token = settings.PHOTOS_CLOUDFLARE_API_TOKEN
        if not zone or not token:
            if zone:
                logger.warning(
                    "Cloudflare photo purge skipped: no API token configured"
                )
            return False
        try:
            resp = requests.post(
                f"https://api.cloudflare.com/client/v4/zones/{zone}/purge_cache",
                headers={"Authorization": f"Bearer {token}"},
                json=payload,
                timeout=10,
            )
            if resp.status_code == 200 and resp.json().get("success"):
                return True
            logger.warning(
                "Cloudflare photo purge failed",
                extra={"status": resp.status_code, "what": what},
            )
        except (requests.RequestException, ValueError) as e:
            logger.warning(
                "Cloudflare photo purge failed", extra={"what": what, "error": str(e)}
            )
        return False

    def _invalidate_cloudfront(self, keys: list[str]) -> None:
        distribution = settings.PHOTOS_CLOUDFRONT_DISTRIBUTION_ID
        if not distribution:
            return
        client = self._cloudfront or boto3.client("cloudfront")
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        for i in range(0, len(keys), CLOUDFRONT_PATHS_PER_INVALIDATION):
            paths = [f"/{k}" for k in keys[i : i + CLOUDFRONT_PATHS_PER_INVALIDATION]]
            try:
                client.create_invalidation(
                    DistributionId=distribution,
                    InvalidationBatch={
                        "Paths": {"Quantity": len(paths), "Items": paths},
                        "CallerReference": f"photo-hide-{stamp}-{i}",
                    },
                )
            except (ClientError, BotoCoreError) as e:
                logger.warning(
                    "CloudFront invalidation failed",
                    extra={"paths": len(paths), "error": str(e)},
                )

    def _public_base_url(self, db: Session) -> Optional[str]:
        server = db.query(Server).filter(Server.id == self.server_id).first()
        if not server or not server.url:
            return None
        url = str(server.url)
        return url if url.endswith("/") else f"{url}/"

    def _purge_cloudflare(self, db: Session, keys: list[str]) -> None:
        if not settings.PHOTOS_CLOUDFLARE_ZONE_ID:
            return
        if not settings.PHOTOS_CLOUDFLARE_API_TOKEN:
            logger.warning("Cloudflare photo purge skipped: no API token configured")
            return
        base = self._public_base_url(db)
        if not base:
            logger.warning("Cloudflare photo purge skipped: photo server has no URL")
            return
        urls = [f"{base}{k}" for k in keys]
        for i in range(0, len(urls), CLOUDFLARE_PURGE_BATCH):
            batch = urls[i : i + CLOUDFLARE_PURGE_BATCH]
            self.cloudflare_purge({"files": batch}, what=f"{len(batch)} urls")

    # ------------------------------------------------------------------ caches

    def invalidate_caches(self, db: Session, photos: Iterable[TPhoto]) -> None:
        """Clear every API cache entry that can show these photos (#26)."""
        # /v1/logs?include=photos embeds photos, so log lists go too.
        patterns: set[str] = {
            "stats:site:*",
            "photos:list:*",
            "logs:list:*",
            "sitemap:photos:*",
        }
        log_ids = set()
        for photo in photos:
            patterns.add(f"photo:{int(photo.id)}:*")
            if photo.user_id is not None:
                patterns.add(f"user:{int(photo.user_id)}:*")
            if photo.tlog_id is not None:
                log_ids.add(int(photo.tlog_id))
        if log_ids:
            for log_id, trig_id, user_id in (
                db.query(TLog.id, TLog.trig_id, TLog.user_id)
                .filter(TLog.id.in_(log_ids))
                .all()
            ):
                patterns.add(f"log:{int(log_id)}:*")
                patterns.add(f"trig:{int(trig_id)}:*")
                patterns.add(f"user:{int(user_id)}:*")
        invalidate_patterns(sorted(patterns))


# ---------------------------------------------------------------------- helpers


def hide_deleted_photos(db: Session, photo_ids: Iterable[int], *, reason: str) -> None:
    """Hide the objects of photos just marked deleted, without failing the request.

    Anything that fails here keeps storage_state='public' and is retried by the
    scheduled photo task, so request handlers can call this and carry on.
    """
    ids = sorted({int(i) for i in photo_ids})
    if not ids:
        return
    try:
        photos = db.query(TPhoto).filter(TPhoto.id.in_(ids)).all()
        PhotoStorage().hide_photos(db, photos, reason=reason)
    except Exception:
        logger.exception("Hiding deleted photos failed", extra={"photo_ids": ids})


def forget_opengraph_cards(
    db: Session, *, log_ids: Iterable[int] = (), trig_ids: Iterable[Optional[int]] = ()
) -> None:
    """Delete the OG cards that may show deleted photos or a deleted member (#27, #32).

    A photo can appear in more cards than its own log's. A trig card shows photos
    from any log on the trig, and a log card fills its empty slots with photos
    from other logs on the same trig. So for each trig given, the trig card and
    the card of every log on that trig are deleted. Pass the trigs whenever
    photos were deleted, and only the logs when just the member's name or avatar
    must go.

    Cards are regenerated on demand, so deleting one is always safe. A card for a
    log that no longer exists is never regenerated, which is the point.
    """
    from api.services.opengraph_service import OpenGraphService

    trigs = {int(t) for t in trig_ids if t is not None}
    logs = {int(i) for i in log_ids}
    try:
        if trigs:
            logs.update(
                int(lid)
                for (lid,) in db.query(TLog.id).filter(TLog.trig_id.in_(trigs)).all()
            )
        OpenGraphService().delete_images(
            [("trigs", t) for t in trigs] + [("logs", i) for i in logs]
        )
    except Exception:
        logger.exception("Deleting OpenGraph cards failed")
