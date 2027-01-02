"""
Tests for photo rotation endpoint.
"""

import io
from datetime import UTC, date, datetime, time
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

from api.core.config import settings
from api.models.tphoto import TPhoto
from api.models.trig import Trig
from api.models.user import TLog, User
from api.services import rate_limiter


@pytest.fixture(autouse=True)
def _in_process_rate_limits(monkeypatch):
    """Keep rotate rate-limit counts in-process and fresh for each test."""
    monkeypatch.setattr(rate_limiter, "get_redis_client", lambda: None)
    rate_limiter._local_counts.clear()
    yield
    rate_limiter._local_counts.clear()


@pytest.fixture(autouse=True)
def bucket_photo():
    """What reading the original straight from S3 returns; None uses the URL."""
    with patch(
        "api.services.s3_service.S3Service.download_photo", return_value=None
    ) as mock:
        yield mock


def seed_user_and_tlog(db: Session) -> tuple[User, TLog]:
    """Create test user and tlog with unique identifiers."""
    import uuid

    unique_suffix = uuid.uuid4().hex[:8]

    user = User(
        name=f"rotateuser_{unique_suffix}",
        firstname="Rotate",
        surname="User",
        email=f"r_{unique_suffix}@example.com",
        about="",  # Required field
        email_valid="Y",  # Required field
        public_ind="Y",  # Required field
        auth0_user_id=f"auth0|{unique_suffix}",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    trig = Trig(
        waypoint=f"TP{unique_suffix[:6]}".upper(),
        name=f"Rotate Trig {unique_suffix}",
        status_id=1,
        user_added=0,
        current_use="Passive station",
        historic_use="Primary",
        condition="G",
        wgs_lat=0.0,
        wgs_long=0.0,
        wgs_height=0,
        osgb_eastings=100000,
        osgb_northings=200000,
        osgb_gridref="TQ 00000 00000",
        osgb_height=0,
        fb_number=f"FB{unique_suffix[:4]}",
        stn_number=f"STN{unique_suffix[:4]}",
        permission_ind="Y",
        town="Testtown",
        needs_attention=0,
        attention_comment="",
        crt_date=date(2023, 1, 1),
        crt_time=time(0, 0, 0),
        crt_user_id=user.id,
        crt_ip_addr="127.0.0.1",
    )
    db.add(trig)
    db.commit()
    db.refresh(trig)

    tlog = TLog(
        trig_id=trig.id,
        user_id=user.id,  # Use dynamic user ID
        date=datetime(2023, 1, 1).date(),
        time=datetime(2023, 1, 1).time(),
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
    db.add(tlog)
    db.commit()
    db.refresh(tlog)
    return user, tlog


def create_sample_photo(
    db: Session,
    tlog_id: int,
    photo_type: str | None = "T",
    name: str | None = "Test Photo",
    text_desc: str | None = "A test",
) -> TPhoto:
    """Create a test photo with auto-generated ID."""
    photo = TPhoto(
        tlog_id=tlog_id,
        server_id=1,
        type=photo_type,
        filename="000/P00001.jpg",
        filesize=100,
        height=100,
        width=100,
        icon_filename="000/I00001.jpg",
        icon_filesize=10,
        icon_height=10,
        icon_width=10,
        name=name,
        text_desc=text_desc,
        ip_addr="127.0.0.1",
        public_ind="Y",
        deleted_ind="N",
        source="W",
        crt_timestamp=datetime.now(UTC),
    )
    db.add(photo)
    db.commit()
    db.refresh(photo)
    return photo


def create_test_image() -> bytes:
    """Create a small test JPEG image."""
    image = Image.new("RGB", (100, 100), color="red")
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG")
    return buffer.getvalue()


class TestPhotoRotate:
    """Test cases for photo rotation endpoint."""

    def test_rotate_reads_our_own_photo_from_the_bucket(
        self, client: TestClient, db: Session, bucket_photo, monkeypatch
    ):
        """A photo in our bucket isn't fetched back through the CDN."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))
        bucket_photo.return_value = create_test_image()
        monkeypatch.setattr(settings, "PHOTOS_SERVER_ID", photo.server_id)

        with patch("requests.get") as mock_get, patch(
            "api.services.s3_service.S3Service.upload_photo_and_thumbnail_with_keys",
            return_value=("000/P00001_r1.jpg", "000/I00001_r1.jpg"),
        ):
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
                headers={"Authorization": f"Bearer auth0_user_{user.id}"},
            )

        assert resp.status_code == 200
        bucket_photo.assert_called_once_with("000/P00001.jpg")
        mock_get.assert_not_called()

    def test_rotate_photo_success_90_degrees(self, client: TestClient, db: Session):
        """Test successful photo rotation by 90 degrees."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        test_image_bytes = create_test_image()

        with patch("requests.get") as mock_get, patch(
            "api.services.image_processor.ImageProcessor.process_image"
        ) as mock_process, patch(
            "api.services.s3_service.S3Service.upload_photo_and_thumbnail_with_keys"
        ) as mock_s3_upload:

            # Mock photo download
            mock_response = Mock()
            mock_response.content = test_image_bytes
            mock_response.raise_for_status.return_value = None
            mock_get.return_value = mock_response

            # Mock image processing
            mock_process.return_value = (
                b"processed_photo",
                b"processed_thumbnail",
                (150, 200),
                (75, 100),
            )

            # Mock S3 upload - return revision-suffixed filenames
            mock_s3_upload.return_value = ("000/P00001_r1.jpg", "000/I00001_r1.jpg")

            headers = {"Authorization": f"Bearer auth0_user_{user.id}"}
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
                headers=headers,
            )

            assert resp.status_code == 200
            body = resp.json()

            # Check that we got the SAME photo ID (in-place update)
            assert body["id"] == photo.id
            assert body["log_id"] == photo.tlog_id
            assert body["user_id"] == user.id
            assert body["type"] == "T"
            assert body["height"] == 200
            assert body["width"] == 150
            assert body["caption"] == "Test Photo"

            # Verify photo was updated, not deleted
            db.refresh(photo)
            assert photo.deleted_ind == "N"
            assert photo.source == "R"  # R for revised/rotated
            assert "_r1" in photo.filename

            # Verify S3 operations
            mock_s3_upload.assert_called_once()

    def test_rotate_photo_without_type_or_caption(
        self, client: TestClient, db: Session
    ):
        """Older photos can lack these. Rotating one must not fail after saving,
        because each retry would turn the photo again (PLATFORM-API-E)."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(
            db, tlog_id=int(tlog.id), photo_type=None, name=None, text_desc=None
        )

        with patch("requests.get") as mock_get, patch(
            "api.services.s3_service.S3Service.upload_photo_and_thumbnail_with_keys",
            return_value=("000/P00001_r1.jpg", "000/I00001_r1.jpg"),
        ):
            mock_get.return_value = Mock(content=create_test_image())
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
                headers={"Authorization": f"Bearer auth0_user_{user.id}"},
            )

        assert resp.status_code == 200
        assert resp.json()["type"] == "O"
        assert resp.json()["caption"] == ""
        assert resp.json()["text_desc"] == ""
        db.refresh(photo)
        assert photo.filename == "000/P00001_r1.jpg"
        assert photo.type is None

    def test_rotate_photo_success_180_degrees(self, client: TestClient, db: Session):
        """Test successful photo rotation by 180 degrees."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        test_image_bytes = create_test_image()

        with patch("requests.get") as mock_get, patch(
            "api.services.image_processor.ImageProcessor.process_image"
        ) as mock_process, patch(
            "api.services.s3_service.S3Service.upload_photo_and_thumbnail_with_keys"
        ) as mock_s3_upload:

            mock_response = Mock()
            mock_response.content = test_image_bytes
            mock_response.raise_for_status.return_value = None
            mock_get.return_value = mock_response

            mock_process.return_value = (
                b"processed_photo",
                b"processed_thumbnail",
                (100, 100),
                (50, 50),
            )
            mock_s3_upload.return_value = ("000/P00001_r1.jpg", "000/I00001_r1.jpg")

            headers = {"Authorization": f"Bearer auth0_user_{user.id}"}
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 180},
                headers=headers,
            )

            assert resp.status_code == 200
            body = resp.json()
            assert body["id"] == photo.id  # Same ID

    def test_rotate_photo_default_angle(self, client: TestClient, db: Session):
        """Test photo rotation with default angle (90 degrees)."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        test_image_bytes = create_test_image()

        with patch("requests.get") as mock_get, patch(
            "api.services.image_processor.ImageProcessor.process_image"
        ) as mock_process, patch(
            "api.services.s3_service.S3Service.upload_photo_and_thumbnail_with_keys"
        ) as mock_s3_upload:

            mock_response = Mock()
            mock_response.content = test_image_bytes
            mock_response.raise_for_status.return_value = None
            mock_get.return_value = mock_response

            mock_process.return_value = (
                b"processed_photo",
                b"processed_thumbnail",
                (150, 200),
                (75, 100),
            )
            mock_s3_upload.return_value = ("000/P00001_r1.jpg", "000/I00001_r1.jpg")

            headers = {"Authorization": f"Bearer auth0_user_{user.id}"}
            # Don't specify angle - should default to 90
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={},
                headers=headers,
            )

            assert resp.status_code == 200

    def test_rotate_photo_invalid_angle(self, client: TestClient, db: Session):
        """Test photo rotation with invalid angle."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        headers = {"Authorization": f"Bearer auth0_user_{user.id}"}
        resp = client.post(
            f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
            json={"angle": 45},  # Invalid angle
            headers=headers,
        )

        assert resp.status_code == 422  # Validation error
        assert "angle must be 90, 180, or 270" in resp.text

    def test_rotate_photo_not_found(self, client: TestClient, db: Session):
        """Test rotation of non-existent photo."""
        # Create user first so auth works
        user, tlog = seed_user_and_tlog(db)

        headers = {"Authorization": f"Bearer auth0_user_{user.id}"}
        resp = client.post(
            f"{settings.API_V1_STR}/photos/99999/rotate",
            json={"angle": 90},
            headers=headers,
        )

        assert resp.status_code == 404
        assert "Photo not found" in resp.json()["detail"]

    def test_rotate_photo_by_non_owner_success(self, client: TestClient, db: Session):
        """Test rotation by user who doesn't own the photo - should succeed with new trust model."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        # Create a different user with unique identifiers
        import uuid

        unique_suffix = uuid.uuid4().hex[:8]
        other_user = User(
            name=f"otheruser_{unique_suffix}",
            firstname="Other",
            surname="User",
            email=f"other_{unique_suffix}@example.com",
            about="",  # Required field
            email_valid="Y",  # Required field
            public_ind="Y",  # Required field
            auth0_user_id=f"auth0|{unique_suffix}",
        )
        db.add(other_user)
        db.commit()
        db.refresh(other_user)

        test_image_bytes = create_test_image()

        with patch("requests.get") as mock_get, patch(
            "api.services.image_processor.ImageProcessor.process_image"
        ) as mock_process, patch(
            "api.services.s3_service.S3Service.upload_photo_and_thumbnail_with_keys"
        ) as mock_s3_upload:

            mock_response = Mock()
            mock_response.content = test_image_bytes
            mock_response.raise_for_status.return_value = None
            mock_get.return_value = mock_response

            mock_process.return_value = (
                b"processed_photo",
                b"processed_thumbnail",
                (150, 200),
                (75, 100),
            )
            mock_s3_upload.return_value = ("000/P00001_r1.jpg", "000/I00001_r1.jpg")

            # Try to rotate with different user - should now succeed
            headers = {"Authorization": f"Bearer auth0_user_{other_user.id}"}
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
                headers=headers,
            )

            # Should now succeed with trust-based model
            assert resp.status_code == 200
            assert resp.json()["id"] == photo.id  # Same ID

    def test_rotate_photo_on_draft_log_by_non_owner_is_not_found(
        self, client: TestClient, db: Session
    ):
        """Security audit run-3 #5: another member's draft photos are private, so
        rotate must neither rewrite them nor return their caption and URLs."""
        import uuid

        user, tlog = seed_user_and_tlog(db)
        tlog.status = "D"  # type: ignore[assignment]
        db.commit()
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        unique_suffix = uuid.uuid4().hex[:8]
        other_user = User(
            name=f"draftpeek_{unique_suffix}",
            email=f"draftpeek_{unique_suffix}@example.com",
            about="",
            email_valid="Y",
            public_ind="Y",
            auth0_user_id=f"auth0|{unique_suffix}",
        )
        db.add(other_user)
        db.commit()
        db.refresh(other_user)

        with patch("requests.get") as mock_get:
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
                headers={"Authorization": f"Bearer auth0_user_{other_user.id}"},
            )
            mock_get.assert_not_called()

        assert resp.status_code == 404
        assert resp.json()["detail"] == "Photo not found"
        assert "Test Photo" not in resp.text
        db.refresh(photo)
        assert photo.filename == "000/P00001.jpg"
        assert photo.source == "W"

    def test_rotate_photo_on_own_draft_log_success(
        self, client: TestClient, db: Session
    ):
        """The owner can still rotate photos while writing their draft log."""
        user, tlog = seed_user_and_tlog(db)
        tlog.status = "D"  # type: ignore[assignment]
        db.commit()
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        with patch("requests.get") as mock_get, patch(
            "api.services.image_processor.ImageProcessor.process_image"
        ) as mock_process, patch(
            "api.services.s3_service.S3Service.upload_photo_and_thumbnail_with_keys"
        ) as mock_s3_upload:
            mock_response = Mock()
            mock_response.content = create_test_image()
            mock_response.raise_for_status.return_value = None
            mock_get.return_value = mock_response
            mock_process.return_value = (
                b"processed_photo",
                b"processed_thumbnail",
                (150, 200),
                (75, 100),
            )
            mock_s3_upload.return_value = ("000/P00001_r1.jpg", "000/I00001_r1.jpg")

            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
                headers={"Authorization": f"Bearer auth0_user_{user.id}"},
            )

        assert resp.status_code == 200, resp.text
        assert resp.json()["id"] == photo.id

    def test_rotate_photo_no_auth(self, client: TestClient, db: Session):
        """Rotation requires a signed-in user and does no work without one."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        with patch("requests.get") as mock_get:
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
            )

            assert resp.status_code == 401
            mock_get.assert_not_called()

        db.refresh(photo)
        assert photo.filename == "000/P00001.jpg"
        assert photo.source == "W"

    def test_rotate_photo_rate_limited_per_user(
        self, client: TestClient, db: Session, monkeypatch
    ):
        """Over the per-minute limit, a user gets 429; other users are unaffected."""
        monkeypatch.setattr("api.api.v1.endpoints.photos.ROTATE_LIMIT_PER_MINUTE", 2)
        user, _ = seed_user_and_tlog(db)
        other_user, _ = seed_user_and_tlog(db)
        url = f"{settings.API_V1_STR}/photos/99999/rotate"
        headers = {"Authorization": f"Bearer auth0_user_{user.id}"}

        # Within the limit the request proceeds (to a 404 for a missing photo)
        for _ in range(2):
            resp = client.post(url, json={"angle": 90}, headers=headers)
            assert resp.status_code == 404

        resp = client.post(url, json={"angle": 90}, headers=headers)
        assert resp.status_code == 429
        assert 1 <= int(resp.headers["Retry-After"]) <= 60

        other_headers = {"Authorization": f"Bearer auth0_user_{other_user.id}"}
        resp = client.post(url, json={"angle": 90}, headers=other_headers)
        assert resp.status_code == 404

    def test_rotate_photo_download_failure(self, client: TestClient, db: Session):
        """Test rotation when photo download fails."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        with patch("requests.get") as mock_get:
            # Mock download failure
            mock_get.side_effect = Exception("Download failed")

            headers = {"Authorization": f"Bearer auth0_user_{user.id}"}
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
                headers=headers,
            )

            assert resp.status_code == 500
            assert "Error downloading photo" in resp.json()["detail"]

    def test_rotate_photo_image_processing_failure(
        self, client: TestClient, db: Session
    ):
        """Test rotation when image processing fails."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        test_image_bytes = create_test_image()

        with patch("requests.get") as mock_get, patch(
            "PIL.Image.open"
        ) as mock_image_open:

            mock_response = Mock()
            mock_response.content = test_image_bytes
            mock_response.raise_for_status.return_value = None
            mock_get.return_value = mock_response

            # Mock image processing failure
            mock_image_open.side_effect = Exception("Image processing failed")

            headers = {"Authorization": f"Bearer auth0_user_{user.id}"}
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
                headers=headers,
            )

            assert resp.status_code == 500
            assert "Failed to rotate image" in resp.json()["detail"]

    def test_rotate_photo_s3_upload_failure_rollback(
        self, client: TestClient, db: Session
    ):
        """Test rollback when S3 upload fails."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        test_image_bytes = create_test_image()
        original_filename = photo.filename
        original_deleted_ind = photo.deleted_ind

        with patch("requests.get") as mock_get, patch(
            "api.services.image_processor.ImageProcessor.process_image"
        ) as mock_process, patch(
            "api.services.s3_service.S3Service.upload_photo_and_thumbnail_with_keys"
        ) as mock_s3_upload:

            mock_response = Mock()
            mock_response.content = test_image_bytes
            mock_response.raise_for_status.return_value = None
            mock_get.return_value = mock_response

            mock_process.return_value = (
                b"processed_photo",
                b"processed_thumbnail",
                (150, 200),
                (75, 100),
            )

            # Mock S3 upload failure
            mock_s3_upload.return_value = (None, None)

            headers = {"Authorization": f"Bearer auth0_user_{user.id}"}
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
                headers=headers,
            )

            assert resp.status_code == 500
            assert "Failed to upload rotated files" in resp.json()["detail"]

            # Verify original photo was not modified (rollback)
            db.refresh(photo)
            assert photo.deleted_ind == original_deleted_ind
            assert photo.filename == original_filename

    def test_rotate_photo_database_failure_rollback(
        self, client: TestClient, db: Session
    ):
        """Test rollback when database operations fail."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        test_image_bytes = create_test_image()

        with patch("requests.get") as mock_get, patch(
            "api.services.image_processor.ImageProcessor.process_image"
        ) as mock_process, patch(
            "api.services.s3_service.S3Service.upload_photo_and_thumbnail_with_keys"
        ) as mock_s3_upload, patch(
            "api.crud.tphoto.update_photo"
        ) as mock_update:

            mock_response = Mock()
            mock_response.content = test_image_bytes
            mock_response.raise_for_status.return_value = None
            mock_get.return_value = mock_response

            mock_process.return_value = (
                b"processed_photo",
                b"processed_thumbnail",
                (150, 200),
                (75, 100),
            )
            mock_s3_upload.return_value = ("000/P00001_r1.jpg", "000/I00001_r1.jpg")

            # Mock database update failure
            mock_update.side_effect = Exception("Database error")

            headers = {"Authorization": f"Bearer auth0_user_{user.id}"}
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
                headers=headers,
            )

            assert resp.status_code == 500
            assert "Failed to update photo record" in resp.json()["detail"]

    def test_rotate_photo_preserves_metadata(self, client: TestClient, db: Session):
        """Test that rotation preserves original photo metadata."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        # Set specific metadata
        photo.name = "Special Photo"  # type: ignore[assignment]
        photo.text_desc = "Special description"  # type: ignore[assignment]
        photo.public_ind = "N"  # type: ignore[assignment]
        photo.type = "L"  # type: ignore[assignment]
        db.add(photo)
        db.commit()

        test_image_bytes = create_test_image()

        with patch("requests.get") as mock_get, patch(
            "api.services.image_processor.ImageProcessor.process_image"
        ) as mock_process, patch(
            "api.services.s3_service.S3Service.upload_photo_and_thumbnail_with_keys"
        ) as mock_s3_upload:

            mock_response = Mock()
            mock_response.content = test_image_bytes
            mock_response.raise_for_status.return_value = None
            mock_get.return_value = mock_response

            mock_process.return_value = (
                b"processed_photo",
                b"processed_thumbnail",
                (150, 200),
                (75, 100),
            )
            mock_s3_upload.return_value = ("000/P00001_r1.jpg", "000/I00001_r1.jpg")

            headers = {"Authorization": f"Bearer auth0_user_{user.id}"}
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
                headers=headers,
            )

            assert resp.status_code == 200
            body = resp.json()

            # Verify metadata is preserved
            assert body["caption"] == "Special Photo"
            assert body["text_desc"] == "Special description"
            assert body["license"] == "N"
            assert body["type"] == "L"
            assert body["id"] == photo.id  # Same ID

            # Verify in database
            db.refresh(photo)
            assert photo.name == "Special Photo"
            assert photo.text_desc == "Special description"
            assert photo.public_ind == "N"
            assert photo.type == "L"
            assert photo.source == "R"

    def test_rotate_photo_increment_revision(self, client: TestClient, db: Session):
        """Test that rotating a photo with existing revision increments the revision number."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        # Set photo to already have a revision suffix
        photo.filename = "000/P00001_r5.jpg"  # type: ignore[assignment]
        photo.icon_filename = "000/I00001_r5.jpg"  # type: ignore[assignment]
        db.add(photo)
        db.commit()

        test_image_bytes = create_test_image()

        with patch("requests.get") as mock_get, patch(
            "api.services.image_processor.ImageProcessor.process_image"
        ) as mock_process, patch(
            "api.services.s3_service.S3Service.upload_photo_and_thumbnail_with_keys"
        ) as mock_s3_upload:

            mock_response = Mock()
            mock_response.content = test_image_bytes
            mock_response.raise_for_status.return_value = None
            mock_get.return_value = mock_response

            mock_process.return_value = (
                b"processed_photo",
                b"processed_thumbnail",
                (150, 200),
                (75, 100),
            )
            mock_s3_upload.return_value = ("000/P00001_r6.jpg", "000/I00001_r6.jpg")

            headers = {"Authorization": f"Bearer auth0_user_{user.id}"}
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
                headers=headers,
            )

            assert resp.status_code == 200
            body = resp.json()

            # Verify revision was incremented
            assert body["id"] == photo.id
            assert "_r6" in body["photo_url"]
            assert "_r6" in body["icon_url"]

            # Verify in database
            db.refresh(photo)
            assert photo.filename == "000/P00001_r6.jpg"
            assert photo.icon_filename == "000/I00001_r6.jpg"

    def test_rotate_photo_updates_server_id(self, client: TestClient, db: Session):
        """Test that rotating a photo updates server_id to PHOTOS_SERVER_ID."""
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))

        # Set photo to have a different server_id
        original_server_id = 999
        photo.server_id = original_server_id  # type: ignore[assignment]
        db.add(photo)
        db.commit()

        test_image_bytes = create_test_image()

        with patch("requests.get") as mock_get, patch(
            "api.services.image_processor.ImageProcessor.process_image"
        ) as mock_process, patch(
            "api.services.s3_service.S3Service.upload_photo_and_thumbnail_with_keys"
        ) as mock_s3_upload:

            mock_response = Mock()
            mock_response.content = test_image_bytes
            mock_response.raise_for_status.return_value = None
            mock_get.return_value = mock_response

            mock_process.return_value = (
                b"processed_photo",
                b"processed_thumbnail",
                (150, 200),
                (75, 100),
            )
            mock_s3_upload.return_value = ("000/P00001_r1.jpg", "000/I00001_r1.jpg")

            headers = {"Authorization": f"Bearer auth0_user_{user.id}"}
            resp = client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
                headers=headers,
            )

            assert resp.status_code == 200

            # Verify server_id was updated to PHOTOS_SERVER_ID
            db.refresh(photo)
            assert photo.server_id == settings.PHOTOS_SERVER_ID
            assert photo.server_id != original_server_id


class TestRotateRacingDelete:
    """A delete that lands while a rotation is in flight (run-3 #22, #51).

    Every delete commits deleted_ind='Y' before it lists and hides the photo's
    objects, so a revision uploaded after that listing would stay public unless
    the rotation checks again before it stores the new keys.
    """

    NEW_KEYS = ("000/P00001_r1.jpg", "000/I00001_r1.jpg")

    def _rotate(self, client, db, photo, user, upload_side_effect, storage):
        with patch("requests.get") as mock_get, patch(
            "api.services.image_processor.ImageProcessor.process_image"
        ) as mock_process, patch(
            "api.services.s3_service.S3Service.upload_photo_and_thumbnail_with_keys"
        ) as mock_s3_upload, patch(
            "api.api.v1.endpoints.photos.PhotoStorage", return_value=storage
        ):
            mock_response = Mock()
            mock_response.content = create_test_image()
            mock_response.raise_for_status.return_value = None
            mock_get.return_value = mock_response
            mock_process.return_value = (
                b"processed_photo",
                b"processed_thumbnail",
                (150, 200),
                (75, 100),
            )
            mock_s3_upload.side_effect = upload_side_effect
            return client.post(
                f"{settings.API_V1_STR}/photos/{photo.id}/rotate",
                json={"angle": 90},
                headers={"Authorization": f"Bearer auth0_user_{user.id}"},
            )

    def _delete_during_upload(self, db, photo_id):
        """Upload side effect: the photo is deleted while the rotation runs."""

        def upload(*args, **kwargs):
            db.query(TPhoto).filter(TPhoto.id == photo_id).update(
                {"deleted_ind": "Y", "storage_state": "hidden"}
            )
            db.commit()
            return self.NEW_KEYS

        return upload

    def test_photo_deleted_mid_rotation_hides_new_revision(
        self, client: TestClient, db: Session
    ):
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))
        storage = Mock()
        storage.hide_keys.return_value = 2

        resp = self._rotate(
            client, db, photo, user, self._delete_during_upload(db, photo.id), storage
        )

        assert resp.status_code == 404
        storage.hide_keys.assert_called_once()
        args, kwargs = storage.hide_keys.call_args
        assert list(args[1]) == list(self.NEW_KEYS)
        assert kwargs["reason"] == "rotate_after_delete"

        # The row still points at the old files and stays deleted
        db.expire_all()
        row = db.query(TPhoto).filter(TPhoto.id == photo.id).one()
        assert row.deleted_ind == "Y"
        assert row.filename == "000/P00001.jpg"
        assert row.icon_filename == "000/I00001.jpg"
        assert row.source == "W"

    def test_failed_hide_still_refuses_the_rotation(
        self, client: TestClient, db: Session
    ):
        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))
        storage = Mock()
        storage.hide_keys.side_effect = RuntimeError("S3 down")

        resp = self._rotate(
            client, db, photo, user, self._delete_during_upload(db, photo.id), storage
        )

        assert resp.status_code == 404
        db.expire_all()
        row = db.query(TPhoto).filter(TPhoto.id == photo.id).one()
        assert row.filename == "000/P00001.jpg"

    def test_live_photo_is_locked_before_its_row_is_updated(
        self, client: TestClient, db: Session
    ):
        """The re-check takes a row lock, so a delete can't land between the
        check and the update."""
        from sqlalchemy import event

        user, tlog = seed_user_and_tlog(db)
        photo = create_sample_photo(db, tlog_id=int(tlog.id))
        storage = Mock()
        statements: list[str] = []

        def capture(conn, cursor, statement, *args):
            statements.append(statement)

        engine = db.get_bind()
        event.listen(engine, "before_cursor_execute", capture)
        try:
            resp = self._rotate(
                client, db, photo, user, lambda *a, **k: self.NEW_KEYS, storage
            )
        finally:
            event.remove(engine, "before_cursor_execute", capture)

        assert resp.status_code == 200
        storage.hide_keys.assert_not_called()
        locks = [
            i
            for i, s in enumerate(statements)
            if "FOR UPDATE" in s and "tphoto" in s and "deleted_ind" in s
        ]
        updates = [
            i
            for i, s in enumerate(statements)
            if s.lstrip().upper().startswith("UPDATE TPHOTO")
        ]
        assert locks and updates
        assert locks[0] < updates[0]
