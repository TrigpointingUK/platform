"""
Avatar service for uploading user profile pictures to S3 and syncing to Auth0.
"""

import io
import logging
from typing import Optional, Tuple

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from PIL import Image, ImageOps, UnidentifiedImageError

from api.core.config import settings
from api.services.photo_storage import PhotoStorage
from api.utils.image_limits import check_decode_limits, check_raw_limits

logger = logging.getLogger(__name__)

# Only these Pillow plugins may parse an avatar upload, so member bytes never
# reach the other format parsers (TIFF, PSD, EPS, ...). iOS Safari converts
# HEIC to JPEG when the file input doesn't ask for HEIC, and Pillow can't read
# HEIC without the pillow-heif plugin anyway.
AVATAR_OPEN_FORMATS = ("JPEG", "PNG", "WEBP")
# MPO (the JPEG variant iPhones write for photos with depth data) has no
# opener of its own: the JPEG plugin returns it, so it is accepted here only.
AVATAR_FORMATS = (*AVATAR_OPEN_FORMATS, "MPO")
UNSUPPORTED_FORMAT = "Only JPEG, PNG, and WebP images are supported"


class AvatarService:
    """Service for processing and storing user avatar images."""

    def __init__(self):
        try:
            self.s3_client = boto3.client("s3")
            self.bucket = settings.AVATARS_S3_BUCKET
        except Exception as e:
            logger.error(f"Failed to initialise S3 client for avatars: {e}")
            self.s3_client = None

    def _generate_key(self, user_id: int) -> str:
        return f"U{user_id:05d}.jpg"

    def get_public_url(self, user_id: int) -> str:
        key = self._generate_key(user_id)
        return f"{settings.AVATARS_BASE_URL}/{key}"

    def _purge_cdn(self, user_id: int) -> None:
        """Drop Cloudflare's copy, which is otherwise served for up to a day.

        Only production holds a purge token for the avatar hostname's zone.
        """
        if settings.ENVIRONMENT.lower() == "production":
            PhotoStorage.cloudflare_purge(
                {"files": [self.get_public_url(user_id)]}, what="avatar"
            )

    def validate_image(self, image_bytes: bytes) -> Tuple[bool, str]:
        """Validate that the uploaded file is an acceptable image for an avatar."""
        if len(image_bytes) > settings.AVATAR_MAX_SIZE:
            max_mb = settings.AVATAR_MAX_SIZE // (1024 * 1024)
            return False, f"File size exceeds maximum of {max_mb}MB"

        if len(image_bytes) < 100:
            return False, "File is too small to be a valid image"

        # Cap the JPEG marker and scan count on the raw bytes: Pillow's header
        # parse in Image.open walks every marker itself. PNG/WebP pass through.
        reason = check_raw_limits(image_bytes)
        if reason:
            return False, reason

        try:
            with Image.open(
                io.BytesIO(image_bytes), formats=AVATAR_OPEN_FORMATS
            ) as img:
                if img.format not in AVATAR_FORMATS:
                    return False, UNSUPPORTED_FORMAT
                width, height = img.size
                if width < 50 or height < 50:
                    return False, "Image must be at least 50x50 pixels"
                reason = check_decode_limits(img, settings.AVATAR_MAX_PIXELS)
                if reason:
                    return False, reason
                # Decode fully to catch corrupt data; for JPEGs, decode at up
                # to 1/8 scale (entropy data is still fully parsed).
                img.draft(None, (1, 1))
                img.load()
            return True, "Image is valid"
        except UnidentifiedImageError:
            return False, UNSUPPORTED_FORMAT
        except Exception as e:
            logger.error(f"Avatar image validation failed: {e}")
            return False, f"Invalid image file: {e}"

    def process_image(self, image_bytes: bytes) -> Optional[bytes]:
        """
        Process avatar: apply EXIF orientation, resize to square, convert to JPEG.
        """
        reason = check_raw_limits(image_bytes)
        if reason:
            logger.error(f"Avatar image rejected before processing: {reason}")
            return None

        try:
            with Image.open(
                io.BytesIO(image_bytes), formats=AVATAR_OPEN_FORMATS
            ) as img:
                reason = check_decode_limits(img, settings.AVATAR_MAX_PIXELS)
                if reason:
                    logger.error(f"Avatar image rejected before processing: {reason}")
                    return None

                # For JPEGs, let the decoder downscale by up to 8x during
                # decoding (never below the output size), so a large photo
                # isn't held in memory at full resolution.
                dim = settings.AVATAR_DIMENSION
                img.draft(None, (dim, dim))

                transposed = ImageOps.exif_transpose(img)
                if transposed is None:
                    return None

                if transposed.mode not in ("RGB", "RGBA"):
                    transposed = transposed.convert("RGB")

                resized = transposed.resize((dim, dim), Image.Resampling.LANCZOS)

                if resized.mode == "RGBA":
                    resized = resized.convert("RGB")

                output = io.BytesIO()
                resized.save(output, format="JPEG", quality=90, optimize=True)
                return output.getvalue()
        except Exception as e:
            logger.error(f"Failed to process avatar image: {e}")
            return None

    def upload(self, user_id: int, image_bytes: bytes) -> Optional[str]:
        """
        Upload processed avatar to S3 with public-read ACL.

        Returns the public URL on success, None on failure.
        """
        if not self.s3_client:
            logger.error("S3 client not available for avatar upload")
            return None

        key = self._generate_key(user_id)

        try:
            self.s3_client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=image_bytes,
                ContentType="image/jpeg",
                CacheControl="no-cache",
                ACL="public-read",
            )
            url = self.get_public_url(user_id)
            logger.info(f"Uploaded avatar to S3: {key}")
            self._purge_cdn(user_id)
            return url
        except (ClientError, BotoCoreError) as e:
            logger.error(f"S3 avatar upload failed: {e}")
            return None

    def delete(self, user_id: int) -> bool:
        """Delete a user's avatar from S3."""
        if not self.s3_client:
            logger.error("S3 client not available for avatar deletion")
            return False

        key = self._generate_key(user_id)

        try:
            self.s3_client.delete_object(Bucket=self.bucket, Key=key)
            logger.info(f"Deleted avatar from S3: {key}")
            self._purge_cdn(user_id)
            return True
        except (ClientError, BotoCoreError) as e:
            logger.error(f"Failed to delete avatar {key}: {e}")
            return False
