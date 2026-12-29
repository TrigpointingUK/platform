"""
Tests for photo upload endpoint.
"""

import io
from datetime import datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api.core.config import settings
from api.models.trig import Trig
from api.models.user import TLog, User
from api.services import rate_limiter


@pytest.fixture(autouse=True)
def _in_process_rate_limits(monkeypatch):
    """Keep upload rate-limit counts in-process and fresh for each test."""
    monkeypatch.setattr(rate_limiter, "get_redis_client", lambda: None)
    rate_limiter._local_counts.clear()
    yield
    rate_limiter._local_counts.clear()


def seed_user_and_tlog(db: Session) -> tuple[User, TLog]:
    """Create a user and tlog with dynamic IDs to avoid collisions."""
    import uuid

    unique_name = f"uploaduser_{uuid.uuid4().hex[:6]}"
    user = User(
        name=unique_name,
        firstname="Upload",
        surname="User",
        email=f"{unique_name}@example.com",
        about="Photo upload tester",
        email_valid="Y",
        public_ind="Y",
        auth0_user_id=f"auth0|{uuid.uuid4().hex[:8]}",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    # Ensure Auth0 ID matches expected token pattern so auth succeeds
    user.auth0_user_id = f"auth0|{user.id}"  # type: ignore
    db.commit()
    db.refresh(user)

    trig = Trig(
        waypoint=f"TP{unique_name[-6:]}".upper(),
        name=f"Upload Trig {unique_name}",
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
        fb_number=f"FB{unique_name[-4:]}",
        stn_number=f"STN{unique_name[-4:]}",
        permission_ind="Y",
        town="Testtown",
        needs_attention=0,
        attention_comment="",
        crt_date=datetime(2023, 1, 1).date(),
        crt_time=datetime(2023, 1, 1).time(),
        crt_user_id=user.id,
        crt_ip_addr="127.0.0.1",
    )
    db.add(trig)
    db.commit()
    db.refresh(trig)

    tlog = TLog(
        trig_id=trig.id,
        user_id=user.id,
        date=datetime(2023, 1, 1).date(),
        time=datetime(2023, 1, 1).time(),
        osgb_eastings=1,
        osgb_northings=1,
        osgb_gridref="AA 00000 00000",
        fb_number="",
        condition="G",
        comment="Test log for photo upload",
        score=0,
        ip_addr="127.0.0.1",
        source="W",
    )
    db.add(tlog)
    db.commit()
    db.refresh(tlog)
    return user, tlog


def create_test_image() -> io.BytesIO:
    """Create a valid JPEG image for testing using PIL."""
    from PIL import Image

    # Create a small test image
    img = Image.new("RGB", (100, 100), color="red")
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=85)
    buffer.seek(0)
    return buffer


@patch("api.services.image_processor.ImageProcessor.process_image")
@patch("api.services.s3_service.S3Service.upload_photo_and_thumbnail")
@patch("api.api.v1.endpoints.photos.sentry_sdk.metrics.count")
def test_create_photo_with_user_facing_names_works(
    count, mock_s3_upload, mock_image_processor, client: TestClient, db: Session
):
    """
    Test that user-facing parameter names work correctly.
    This test demonstrates that the fix allows users to send 'caption' and 'license'.
    """
    # Mock the image processing and S3 upload
    mock_image_processor.return_value = (
        (100, 100),
        b"processed_image",
        (50, 50),
        b"thumbnail",
    )
    mock_s3_upload.return_value = ("photo_key", "thumb_key")

    user, tlog = seed_user_and_tlog(db)

    headers = {"Authorization": f"Bearer auth0_user_{user.id}"}

    # Create test image
    test_image = create_test_image()

    # Try using user-facing parameter names (this should work but currently fails)
    files = {"file": ("test.jpg", test_image, "image/jpeg")}
    data = {
        "caption": "Test Photo Caption",  # User-facing name
        "text_desc": "Test description",
        "type": "T",
        "license": "Y",  # User-facing name (not "licence")
    }

    resp = client.post(
        f"{settings.API_V1_STR}/photos/?log_id={tlog.id}",
        files=files,
        data=data,
        headers=headers,
    )

    # This should succeed but currently fails
    print(f"Response status: {resp.status_code}")
    print(f"Response body: {resp.json()}")

    # This should succeed now that the fix is in place
    assert (
        resp.status_code == 201
    ), f"Expected 201, got {resp.status_code}: {resp.json()}"

    body = resp.json()
    count.assert_called_once_with("trigpointing.photos.uploaded", 1)
    assert body["caption"] == "Test Photo Caption"
    assert body["text_desc"] == "Test description"
    assert body["type"] == "T"
    assert body["license"] == "Y"


@patch("api.services.image_processor.ImageProcessor.process_image")
@patch("api.services.s3_service.S3Service.upload_photo_and_thumbnail")
def test_create_photo_comprehensive_validation(
    mock_s3_upload, mock_image_processor, client: TestClient, db: Session
):
    """
    Test comprehensive validation of the photo upload endpoint.
    This verifies all parameter validation works correctly.
    """
    # Mock the image processing and S3 upload
    mock_image_processor.return_value = (
        (100, 100),
        b"processed_image",
        (50, 50),
        b"thumbnail",
    )
    mock_s3_upload.return_value = ("photo_key", "thumb_key")

    user, tlog = seed_user_and_tlog(db)

    headers = {"Authorization": f"Bearer auth0_user_{user.id}"}

    # Create test image
    test_image = create_test_image()

    # Use the correct user-facing parameter names
    files = {"file": ("test.jpg", test_image, "image/jpeg")}
    data = {
        "caption": "Test Photo Name",  # User-facing parameter name
        "text_desc": "Test description",
        "type": "T",
        "license": "Y",  # User-facing parameter name
    }

    resp = client.post(
        f"{settings.API_V1_STR}/photos/?log_id={tlog.id}",
        files=files,
        data=data,
        headers=headers,
    )

    # This should succeed
    assert resp.status_code == 201

    body = resp.json()
    assert body["caption"] == "Test Photo Name"
    assert body["text_desc"] == "Test description"
    assert body["type"] == "T"
    assert body["license"] == "Y"

    # Test validation errors for invalid values
    # Test invalid photo type
    data_invalid_type = data.copy()
    data_invalid_type["type"] = "X"  # Invalid type
    test_image_invalid = create_test_image()

    resp_invalid = client.post(
        f"{settings.API_V1_STR}/photos/?log_id={tlog.id}",
        files={"file": ("test.jpg", test_image_invalid, "image/jpeg")},
        data=data_invalid_type,
        headers=headers,
    )
    assert resp_invalid.status_code == 422  # Validation error

    # Test invalid license
    data_invalid_license = data.copy()
    data_invalid_license["license"] = "Z"  # Invalid license
    test_image_invalid2 = create_test_image()

    resp_invalid2 = client.post(
        f"{settings.API_V1_STR}/photos/?log_id={tlog.id}",
        files={"file": ("test.jpg", test_image_invalid2, "image/jpeg")},
        data=data_invalid_license,
        headers=headers,
    )
    assert resp_invalid2.status_code == 422  # Validation error


@patch("api.services.image_processor.ImageProcessor.process_image")
@patch("api.services.s3_service.S3Service.upload_photo_and_thumbnail")
def test_create_photo_licence_defaults_to_user_preference(
    mock_s3_upload, mock_image_processor, client: TestClient, db: Session
):
    """Omitting the licence falls back to the user's own licence preference."""
    mock_image_processor.return_value = (
        (100, 100),
        b"processed_image",
        (50, 50),
        b"thumbnail",
    )
    mock_s3_upload.return_value = ("photo_key", "thumb_key")

    user, tlog = seed_user_and_tlog(db)
    user.public_ind = "Y"  # type: ignore[assignment]
    db.commit()

    headers = {"Authorization": f"Bearer auth0_user_{user.id}"}

    resp = client.post(
        f"{settings.API_V1_STR}/photos/?log_id={tlog.id}",
        files={"file": ("test.jpg", create_test_image(), "image/jpeg")},
        data={
            "caption": "No licence supplied",
            "text_desc": "Test description",
            "type": "T",
        },
        headers=headers,
    )

    assert resp.status_code == 201, resp.json()
    assert resp.json()["license"] == "Y"


@patch("api.services.image_processor.ImageProcessor.process_image")
@patch("api.services.s3_service.S3Service.upload_photo_and_thumbnail")
def test_create_photo_licence_default_respects_private_preference(
    mock_s3_upload, mock_image_processor, client: TestClient, db: Session
):
    """A user whose preference is private gets a private photo by default."""
    mock_image_processor.return_value = (
        (100, 100),
        b"processed_image",
        (50, 50),
        b"thumbnail",
    )
    mock_s3_upload.return_value = ("photo_key", "thumb_key")

    user, tlog = seed_user_and_tlog(db)
    user.public_ind = "N"  # type: ignore[assignment]
    db.commit()

    headers = {"Authorization": f"Bearer auth0_user_{user.id}"}

    resp = client.post(
        f"{settings.API_V1_STR}/photos/?log_id={tlog.id}",
        files={"file": ("test.jpg", create_test_image(), "image/jpeg")},
        data={
            "caption": "No licence supplied",
            "text_desc": "Test description",
            "type": "T",
        },
        headers=headers,
    )

    assert resp.status_code == 201, resp.json()
    assert resp.json()["license"] == "N"


@patch("api.services.image_processor.ImageProcessor.process_image")
@patch("api.services.s3_service.S3Service.upload_photo_and_thumbnail")
def test_create_photo_explicit_licence_overrides_preference(
    mock_s3_upload, mock_image_processor, client: TestClient, db: Session
):
    """An explicit licence still wins over the user's preference."""
    mock_image_processor.return_value = (
        (100, 100),
        b"processed_image",
        (50, 50),
        b"thumbnail",
    )
    mock_s3_upload.return_value = ("photo_key", "thumb_key")

    user, tlog = seed_user_and_tlog(db)
    user.public_ind = "Y"  # type: ignore[assignment]
    db.commit()

    headers = {"Authorization": f"Bearer auth0_user_{user.id}"}

    resp = client.post(
        f"{settings.API_V1_STR}/photos/?log_id={tlog.id}",
        files={"file": ("test.jpg", create_test_image(), "image/jpeg")},
        data={
            "caption": "Explicit licence",
            "text_desc": "Test description",
            "type": "T",
            "license": "C",
        },
        headers=headers,
    )

    assert resp.status_code == 201, resp.json()
    assert resp.json()["license"] == "C"


def test_resolve_photo_licence_falls_back_to_private():
    """Unset or unrecognised preferences resolve to the most restrictive licence."""
    from api.api.v1.endpoints.photos import resolve_photo_licence

    assert resolve_photo_licence(None, User(public_ind=None)) == "N"
    assert resolve_photo_licence(None, User(public_ind="")) == "N"
    assert resolve_photo_licence(None, User(public_ind="X")) == "N"
    assert resolve_photo_licence(None, User(public_ind="y")) == "Y"
    assert resolve_photo_licence("N", User(public_ind="Y")) == "N"


@patch("api.services.s3_service.S3Service.upload_photo_and_thumbnail")
def test_create_photo_rejects_oversized_upload_with_413(
    mock_s3_upload, client: TestClient, db: Session, monkeypatch
):
    """An upload over MAX_IMAGE_SIZE is rejected at read time with 413."""
    user, tlog = seed_user_and_tlog(db)
    headers = {"Authorization": f"Bearer auth0_user_{user.id}"}

    image_bytes = create_test_image().getvalue()
    monkeypatch.setattr(settings, "MAX_IMAGE_SIZE", len(image_bytes) - 1)

    resp = client.post(
        f"{settings.API_V1_STR}/photos/?log_id={tlog.id}",
        files={"file": ("big.jpg", io.BytesIO(image_bytes), "image/jpeg")},
        data={"caption": "Too big", "text_desc": "", "type": "T"},
        headers=headers,
    )

    assert resp.status_code == 413, resp.json()
    assert "exceeds maximum" in resp.json()["detail"]
    mock_s3_upload.assert_not_called()


@patch("api.services.image_processor.ImageProcessor.process_image")
@patch("api.services.s3_service.S3Service.upload_photo_and_thumbnail")
def test_create_photo_accepts_upload_exactly_at_limit(
    mock_s3_upload, mock_image_processor, client: TestClient, db: Session, monkeypatch
):
    """An upload of exactly MAX_IMAGE_SIZE bytes is still accepted."""
    mock_image_processor.return_value = (
        (100, 100),
        b"processed_image",
        (50, 50),
        b"thumbnail",
    )
    mock_s3_upload.return_value = ("photo_key", "thumb_key")
    user, tlog = seed_user_and_tlog(db)
    headers = {"Authorization": f"Bearer auth0_user_{user.id}"}

    image_bytes = create_test_image().getvalue()
    monkeypatch.setattr(settings, "MAX_IMAGE_SIZE", len(image_bytes))

    resp = client.post(
        f"{settings.API_V1_STR}/photos/?log_id={tlog.id}",
        files={"file": ("edge.jpg", io.BytesIO(image_bytes), "image/jpeg")},
        data={"caption": "At limit", "text_desc": "", "type": "T"},
        headers=headers,
    )

    assert resp.status_code == 201, resp.json()


def test_create_photo_rate_limited_per_user(
    client: TestClient, db: Session, monkeypatch
):
    """Over the per-minute limit a user gets 429 before any image work, and
    other users are unaffected."""
    monkeypatch.setattr("api.api.v1.endpoints.photos.UPLOAD_LIMIT_PER_MINUTE", 2)
    user, _ = seed_user_and_tlog(db)
    other_user, _ = seed_user_and_tlog(db)
    url = f"{settings.API_V1_STR}/photos?log_id=999999999"
    data = {"caption": "", "text_desc": "", "type": "T"}

    def post(as_user: User):
        return client.post(
            url,
            files={"file": ("p.jpg", create_test_image(), "image/jpeg")},
            data=data,
            headers={"Authorization": f"Bearer auth0_user_{as_user.id}"},
        )

    # Within the limit the request proceeds (to a 404 for a missing log)
    for _ in range(2):
        assert post(user).status_code == 404

    with patch(
        "api.services.image_processor.ImageProcessor.validate_image",
        side_effect=AssertionError("validated"),
    ):
        resp = post(user)
    assert resp.status_code == 429
    assert 1 <= int(resp.headers["Retry-After"]) <= 60
    assert "Too many photo uploads" in resp.json()["detail"]

    assert post(other_user).status_code == 404


def test_create_photo_rate_limit_counts_in_redis(
    client: TestClient, db: Session, monkeypatch
):
    """With Redis available the count is kept there, under the photo_upload
    scope and the user's ID, so it holds across API tasks."""
    from unittest.mock import MagicMock

    pipe = MagicMock()
    pipe.execute.return_value = [61, True]
    redis_client = MagicMock()
    redis_client.pipeline.return_value = pipe
    monkeypatch.setattr(rate_limiter, "get_redis_client", lambda: redis_client)

    user, tlog = seed_user_and_tlog(db)
    resp = client.post(
        f"{settings.API_V1_STR}/photos?log_id={tlog.id}",
        files={"file": ("p.jpg", create_test_image(), "image/jpeg")},
        data={"caption": "", "text_desc": "", "type": "T"},
        headers={"Authorization": f"Bearer auth0_user_{user.id}"},
    )

    assert resp.status_code == 429
    key = pipe.incr.call_args.args[0]
    assert f":ratelimit:photo_upload:{user.id}:" in key
    pipe.expire.assert_called_once_with(key, 120)


@patch("api.services.image_processor.ImageProcessor.process_image")
def test_create_photo_rejects_long_caption_before_image_work(
    process_image, client: TestClient, db: Session
):
    """A caption the column can't hold is a 422 that says why, not a 500."""
    user, tlog = seed_user_and_tlog(db)

    resp = client.post(
        f"{settings.API_V1_STR}/photos?log_id={tlog.id}",
        files={"file": ("test.jpg", create_test_image(), "image/jpeg")},
        data={"caption": "x" * 91, "type": "O", "license": "N"},
        headers={"Authorization": f"Bearer auth0_user_{user.id}"},
    )

    assert resp.status_code == 422
    message = resp.json()["detail"][0]["msg"]
    assert "Caption is 91 characters long and the limit is 80" in message
    process_image.assert_not_called()


@patch("api.services.s3_service.S3Service.upload_photo_and_thumbnail")
def test_create_photo_accepts_caption_at_limit(
    mock_s3_upload, client: TestClient, db: Session
):
    """Exactly 80 characters is stored whole; an emoji counts as one."""
    mock_s3_upload.return_value = ("photo_key", "thumb_key")
    user, tlog = seed_user_and_tlog(db)
    caption = "x" * 79 + "\U0001f4f7"

    resp = client.post(
        f"{settings.API_V1_STR}/photos?log_id={tlog.id}",
        files={"file": ("test.jpg", create_test_image(), "image/jpeg")},
        data={"caption": caption, "type": "O", "license": "N"},
        headers={"Authorization": f"Bearer auth0_user_{user.id}"},
    )

    assert resp.status_code == 201, resp.json()
    assert resp.json()["caption"] == caption
