"""
Photo endpoints (CRuD) and user photo count, plus filtered collections.
"""

import io
import logging
from typing import Annotated, Optional

import requests
import sentry_sdk
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from PIL import Image
from sqlalchemy.orm import Session

from api.api.deps import (
    get_current_user,
    get_current_user_optional,
    get_db,
    require_admin,
)
from api.api.lifecycle import openapi_lifecycle
from api.core.config import settings
from api.core.metrics import get_metrics_collector
from api.crud import tphoto as tphoto_crud
from api.models.server import Server
from api.models.trig import Trig
from api.models.user import TLog, User
from api.schemas.tphoto import (
    PhotoCaption,
    PhotoRatingRequest,
    PhotoRatingResponse,
    PhotoRatingsBatchRequest,
    PhotoRatingsBatchResponse,
    TPhotoEvaluationResponse,
    TPhotoResponse,
    TPhotoRotateRequest,
    TPhotoUpdate,
)
from api.services import rate_limiter
from api.services.image_processor import ImageProcessor
from api.services.photo_storage import (
    PhotoStorage,
    forget_opengraph_cards,
    hide_deleted_photos,
)
from api.services.rekognition import RekognitionService, get_image_dimensions
from api.services.s3_service import S3Service
from api.utils.cache_decorator import cached
from api.utils.ip_address import get_client_ip_for_storage
from api.utils.url import join_url

logger = logging.getLogger(__name__)

router = APIRouter()

VALID_PHOTO_LICENCES = ("Y", "C", "N")


def resolve_photo_licence(licence: Optional[str], user: User) -> str:
    """
    Work out the licence to store against a photo.

    When the caller supplies a licence it wins (and must be valid). When it is
    omitted we fall back to the user's own licence preference
    (``user.public_ind``), and finally to "N" - the most restrictive option -
    if that preference is missing or holds a value we don't recognise.
    """
    if licence is not None:
        if licence not in VALID_PHOTO_LICENCES:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Invalid license: must be one of "
                    f"{', '.join(VALID_PHOTO_LICENCES)}"
                ),
            )
        return licence

    preference = str(user.public_ind or "").upper()
    return preference if preference in VALID_PHOTO_LICENCES else "N"


def photo_type_or_other(photo_type: object) -> str:
    """Return the photo's type, or 'O' (other) for older photos without one."""
    return str(photo_type or "").strip() or "O"


@router.get("", openapi_extra=openapi_lifecycle("beta"))
@cached(resource_type="photos", ttl=3600, subresource="list")  # 1 hour
def list_photos(
    trig_id: int | None = Query(None),
    log_id: int | None = Query(None),
    user_id: int | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    before_id: int | None = Query(
        None,
        ge=1,
        le=2**31 - 1,
        description=(
            "Return photos with a lower ID than this, as given by "
            "`pagination.next_before_id`. Quick at any depth and unaffected by new "
            "uploads, unlike `skip`. Implies `include_total=false`."
        ),
    ),
    include_total: bool = Query(
        True,
        description=(
            "Set to false to skip counting every match: `pagination.total` is then "
            "null and `pagination.next_before_id` gives the next page's `before_id`."
        ),
    ),
    db: Session = Depends(get_db),
):
    by_id = before_id is not None or not include_total
    items = tphoto_crud.list_photos_filtered(
        db,
        trig_id=trig_id,
        log_id=log_id,
        user_id=user_id,
        skip=skip,
        # One extra row shows whether there is another page
        limit=limit + 1 if by_id else limit,
        before_id=before_id,
    )
    # Photos on draft logs are left out of both the page and the total
    total: int | None
    if by_id:
        total = None
        has_more = len(items) > limit
        items = items[:limit]
    elif len(items) < limit and (items or skip == 0):
        # A short, non-empty page is the last one, so the total is exact
        total = skip + len(items)
        has_more = False
    else:
        total = tphoto_crud.count_photos_filtered(
            db, trig_id=trig_id, log_id=log_id, user_id=user_id
        )
        has_more = (skip + len(items)) < total

    # Serialise with URLs populated
    result_items = []
    context = tphoto_crud.load_photo_context(db, items)
    for p in items:
        tlog = context.logs.get(int(p.tlog_id)) if p.tlog_id is not None else None
        base_url = context.base_urls[int(p.id)]
        result_items.append(
            {
                "id": int(p.id),
                "log_id": int(p.tlog_id) if p.tlog_id is not None else 0,
                "user_id": (
                    int(tlog.user_id) if tlog and tlog.user_id is not None else 0
                ),
                "type": photo_type_or_other(p.type),
                "filesize": int(p.filesize),
                "height": int(p.height),
                "width": int(p.width),
                "icon_filesize": int(p.icon_filesize),
                "icon_height": int(p.icon_height),
                "icon_width": int(p.icon_width),
                "caption": str(p.name or ""),
                "text_desc": str(p.text_desc or ""),
                "license": str(p.public_ind),
                "photo_url": join_url(base_url, str(p.filename)),
                "icon_url": join_url(base_url, str(p.icon_filename)),
                "user_name": (
                    context.user_names.get(tlog.user_id)
                    if tlog and tlog.user_id is not None
                    else None
                ),
                "trig_id": int(tlog.trig_id) if tlog and tlog.trig_id else None,
                "trig_name": (
                    context.trig_names.get(tlog.trig_id)
                    if tlog and tlog.trig_id is not None
                    else None
                ),
                "log_date": tlog.date if tlog else None,
            }
        )

    base = "/v1/photos"
    params = [f"limit={limit}"]
    if trig_id is not None:
        params.append(f"trig_id={trig_id}")
    if log_id is not None:
        params.append(f"log_id={log_id}")
    if user_id is not None:
        params.append(f"user_id={user_id}")
    pagination: dict[str, int | bool | None] = {
        "total": total,
        "limit": limit,
        "offset": skip,
        "has_more": has_more,
    }
    if by_id:
        # Only added in this mode, so clients that page by skip see no new field
        next_before_id = int(items[-1].id) if has_more else None
        pagination["next_before_id"] = next_before_id
        params.append("include_total=false")
        here = [f"before_id={before_id}"] if before_id is not None else []
        if skip:
            here.append(f"skip={skip}")
        self_link = base + "?" + "&".join(params + here)
        next_link = (
            base + "?" + "&".join(params + [f"before_id={next_before_id}"])
            if has_more
            else None
        )
        prev_link = None
    else:
        self_link = base + "?" + "&".join(params + [f"skip={skip}"])
        next_link = (
            base + "?" + "&".join(params + [f"skip={skip + limit}"])
            if has_more
            else None
        )
        prev_offset = max(skip - limit, 0)
        prev_link = (
            base + "?" + "&".join(params + [f"skip={prev_offset}"])
            if skip > 0
            else None
        )
    return {
        "items": result_items,
        "pagination": pagination,
        "links": {"self": self_link, "next": next_link, "prev": prev_link},
    }


UPLOAD_LIMIT_PER_MINUTE = 60


@router.post(
    "",
    response_model=TPhotoResponse,
    status_code=201,
    openapi_extra={
        **openapi_lifecycle("beta"),
        "security": [{"OAuth2": []}],
    },
)
def create_photo(
    request: Request,
    log_id: int = Query(..., description="Parent log ID"),
    file: UploadFile = File(..., description="Image file (JPEG)"),
    # Form() has to sit inside Annotated: as the default value it would make
    # FastAPI drop PhotoCaption's length check.
    caption: Annotated[PhotoCaption, Form(description="Photo caption (optional)")] = "",
    text_desc: str = Form("", description="Photo description"),
    type: str = Form(..., pattern="^[TFLPO]$", description="Photo type"),
    license: Optional[str] = Form(
        None,
        description=(
            "Licence (Y=public domain, C=creative commons, N=private). "
            "Omit to use the licence preference from the user's profile."
        ),
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Upload a photo with metadata.

    - **file**: JPEG image file
    - **caption**: Photo caption (optional, defaults to empty, at most 80
      characters)
    - **text_desc**: Photo description (optional)
    - **type**: Photo type (T=trigpoint, F=flush bracket, L=landscape, P=people, O=other)
    - **license**: Licence (Y=public domain, C=creative commons, N=private).
      Optional - when omitted, the uploading user's licence preference
      (``public_ind`` on their profile) is used, falling back to N.

    Limited to 60 uploads per user per minute; further requests get 429 with
    a Retry-After header.
    """
    # Checked first, so a refused request does no image work. Every attempt
    # counts, including ones that fail validation, since parsing a hostile
    # file is the cost being bounded.
    limit = rate_limiter.hit(
        "photo_upload",
        str(current_user.id),
        UPLOAD_LIMIT_PER_MINUTE,
        window_seconds=60,
    )
    if not limit.allowed:
        logger.warning(
            f"User {current_user.id} hit the photo upload limit "
            f"({limit.count}/{limit.limit} this minute)"
        )
        raise HTTPException(
            status_code=429,
            detail="Too many photo uploads. Please wait a minute and try again.",
            headers={"Retry-After": str(limit.retry_after)},
        )

    photo_licence = resolve_photo_licence(license, current_user)
    # Log photo upload attempt
    logger.info(
        f"Photo upload started: log_id={log_id}, user_id={current_user.id}, "
        f"user_name={current_user.name}, filename={file.filename}"
    )

    # Authorise based on log ownership or admin
    tlog: TLog | None = db.query(TLog).filter(TLog.id == log_id).first()
    if not tlog:
        logger.warning(
            f"Photo upload failed - log not found: log_id={log_id}, "
            f"user_id={current_user.id}, user_name={current_user.name}"
        )
        raise HTTPException(status_code=404, detail="Log not found")
    if tlog.user_id is None or int(current_user.id) != int(tlog.user_id):
        # Check admin privileges using token payload from current_user
        token_payload = getattr(current_user, "_token_payload", None)
        if not token_payload:
            logger.warning(
                f"Photo upload failed - access denied (no token): log_id={log_id}, "
                f"user_id={current_user.id}, log_owner_id={tlog.user_id}"
            )
            raise HTTPException(status_code=403, detail="Access denied")

        from api.core.security import extract_scopes

        pass  # Auth0 only - no legacy admin check needed

        if token_payload.get("token_type") == "auth0":
            scopes = extract_scopes(token_payload)
            if "api:admin" not in scopes:
                logger.warning(
                    f"Photo upload failed - access denied (not admin): log_id={log_id}, "
                    f"user_id={current_user.id}, log_owner_id={tlog.user_id}"
                )
                raise HTTPException(
                    status_code=403, detail="Missing required scope: api:admin"
                )
        # Legacy tokens not supported - Auth0 only

    # Get client IP address (normalized for varchar(15) storage)
    client_ip = get_client_ip_for_storage(request)

    # Read file contents, bounded so an oversized upload is never pulled
    # wholly into memory: one byte past the limit is enough to reject it.
    try:
        file_contents = file.file.read(settings.MAX_IMAGE_SIZE + 1)
        if len(file_contents) > settings.MAX_IMAGE_SIZE:
            logger.warning(
                f"Photo upload failed - too large: log_id={log_id}, "
                f"user_id={current_user.id}"
            )
            raise HTTPException(
                status_code=413,
                detail=(
                    "File size exceeds maximum of "
                    f"{settings.MAX_IMAGE_SIZE // (1024 * 1024)}MB"
                ),
            )
        if not file_contents:
            logger.warning(
                f"Photo upload failed - empty file: log_id={log_id}, "
                f"user_id={current_user.id}"
            )
            raise HTTPException(status_code=400, detail="Empty file")
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(
            f"Photo upload failed - read error: log_id={log_id}, "
            f"user_id={current_user.id}, error={e}"
        )
        raise HTTPException(status_code=400, detail=f"Failed to read file: {str(e)}")

    logger.info(
        f"Photo upload - file read: log_id={log_id}, size={len(file_contents)} bytes"
    )

    # Validate image
    image_processor = ImageProcessor()
    is_valid, validation_message = image_processor.validate_image(file_contents)
    if not is_valid:
        logger.warning(
            f"Photo upload failed - validation: log_id={log_id}, "
            f"user_id={current_user.id}, reason={validation_message}"
        )
        raise HTTPException(status_code=400, detail=validation_message)

    # Process image
    metrics = get_metrics_collector()
    if metrics:
        with metrics.track_photo_processing():
            processed_photo, processed_thumbnail, image_dims, thumbnail_dims = (
                image_processor.process_image(file_contents)
            )
    else:
        processed_photo, processed_thumbnail, image_dims, thumbnail_dims = (
            image_processor.process_image(file_contents)
        )

    if (
        not processed_photo
        or not processed_thumbnail
        or not image_dims
        or not thumbnail_dims
    ):
        logger.error(
            f"Photo upload failed - processing: log_id={log_id}, "
            f"user_id={current_user.id}"
        )
        raise HTTPException(status_code=500, detail="Failed to process image")

    # Create optimistic database record
    try:
        created = tphoto_crud.create_photo(
            db,
            log_id=log_id,
            values={
                "server_id": settings.PHOTOS_SERVER_ID,
                "type": type,
                "filename": "",  # Will be updated after S3 upload
                "filesize": len(processed_photo),
                "height": image_dims[1],
                "width": image_dims[0],
                "icon_filename": "",  # Will be updated after S3 upload
                "icon_filesize": len(processed_thumbnail),
                "icon_height": thumbnail_dims[1],
                "icon_width": thumbnail_dims[0],
                "name": caption,
                "text_desc": text_desc,
                "ip_addr": client_ip,
                "public_ind": photo_licence,
                "deleted_ind": "N",
                "source": "F",
            },
        )
    except Exception as e:
        logger.error(f"Failed to create photo record: {e}")
        raise HTTPException(status_code=500, detail="Failed to create photo record")

    # Upload to S3
    s3_service = S3Service()
    photo_key, thumbnail_key = s3_service.upload_photo_and_thumbnail(
        int(created.id), processed_photo, processed_thumbnail
    )

    if not photo_key or not thumbnail_key:
        # Rollback: delete the database record
        try:
            db.delete(created)
            db.commit()
        except Exception as rollback_error:
            logger.error(f"Failed to rollback database record: {rollback_error}")

        raise HTTPException(status_code=500, detail="Failed to upload files")

    # Update database record with S3 paths
    try:
        setattr(created, "filename", photo_key)
        setattr(created, "icon_filename", thumbnail_key)
        db.add(created)
        db.commit()
        db.refresh(created)
    except Exception as e:
        logger.error(f"Failed to update photo record: {e}")
        # Clean up S3 files
        s3_service.delete_photo_and_thumbnail(int(created.id))
        # Delete database record
        try:
            db.delete(created)
            db.commit()
        except Exception as cleanup_error:
            logger.error(f"Failed to cleanup database record: {cleanup_error}")

        raise HTTPException(status_code=500, detail="Failed to update photo record")

    # Trigger async content moderation
    try:
        # Import here to avoid circular imports
        from api.services.content_moderation import moderate_photo_async

        moderate_photo_async(int(created.id))

        # Record successful photo upload
        if metrics and tlog.trig_id is not None:
            metrics.record_photo_upload("success", trig_id=int(tlog.trig_id))
    except Exception as e:
        logger.warning(f"Failed to trigger content moderation: {e}")
        # Don't fail the upload, just log the warning

        # Still record success since upload succeeded
        if metrics and tlog.trig_id is not None:
            metrics.record_photo_upload("success", trig_id=int(tlog.trig_id))

    sentry_sdk.metrics.count("trigpointing.photos.uploaded", 1)

    # Log successful upload
    logger.info(
        f"Photo upload successful: photo_id={created.id}, log_id={log_id}, "
        f"trig_id={tlog.trig_id}, user_id={current_user.id}, "
        f"size={created.filesize}x{created.height}, type={type}"
    )

    # Return response
    server: Server | None = (
        db.query(Server).filter(Server.id == created.server_id).first()
    )
    base_url = str(server.url) if server and server.url else ""

    def join_url(base: str, path: str) -> str:
        if not base:
            return path
        if base.endswith("/"):
            return f"{base}{path}"
        return f"{base}/{path}"

    return {
        "id": created.id,
        "log_id": created.tlog_id,
        "user_id": int(tlog.user_id) if tlog.user_id is not None else 0,
        "type": str(created.type),
        "filesize": int(created.filesize),
        "height": int(created.height),
        "width": int(created.width),
        "icon_filesize": int(created.icon_filesize),
        "icon_height": int(created.icon_height),
        "icon_width": int(created.icon_width),
        "caption": str(created.name),
        "text_desc": str(created.text_desc),
        "license": str(created.public_ind),
        "photo_url": join_url(base_url, str(created.filename)),
        "icon_url": join_url(base_url, str(created.icon_filename)),
        "user_name": str(current_user.name) if hasattr(current_user, "name") else None,
        "trig_id": int(tlog.trig_id) if tlog and tlog.trig_id is not None else None,
        "trig_name": (
            db.query(Trig.name).filter(Trig.id == tlog.trig_id).scalar()
            if tlog and tlog.trig_id is not None
            else None
        ),
        "log_date": tlog.date if tlog else None,
    }


@router.get(
    "/{photo_id}",
    response_model=TPhotoResponse,
    openapi_extra=openapi_lifecycle("beta"),
)
@cached(resource_type="photo", ttl=43200, resource_id_param="photo_id")  # 12 hours
def get_photo(photo_id: int, db: Session = Depends(get_db)):
    photo = tphoto_crud.get_photo_by_id(db, photo_id=photo_id)
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")

    # Build URLs by joining server.url with filenames
    server: Server | None = (
        db.query(Server).filter(Server.id == photo.server_id).first()
    )
    base_url = str(server.url) if server and server.url else ""

    # Ensure single slash joining
    def join_url(base: str, path: str) -> str:
        if not base:
            return path
        if base.endswith("/"):
            return f"{base}{path}"
        return f"{base}/{path}"

    # Lookup user_id from tlog
    tlog: TLog | None = db.query(TLog).filter(TLog.id == photo.tlog_id).first()
    # Photos on an unpublished draft log are not public yet. The response is
    # cached per photo id for every caller, so this cannot make an exception
    # for the owner.
    if tlog is not None and tlog.status != "P":
        raise HTTPException(status_code=404, detail="Photo not found")
    user = (
        db.query(User).filter(User.id == tlog.user_id).first()
        if tlog and tlog.user_id is not None
        else None
    )
    trig = (
        db.query(Trig).filter(Trig.id == tlog.trig_id).first()
        if tlog and tlog.trig_id is not None
        else None
    )
    response = {
        "id": photo.id,
        "log_id": photo.tlog_id,
        "user_id": int(tlog.user_id) if tlog and tlog.user_id is not None else 0,
        "type": photo_type_or_other(photo.type),
        "filesize": int(photo.filesize),
        "height": int(photo.height),
        "width": int(photo.width),
        "icon_filesize": int(photo.icon_filesize),
        "icon_height": int(photo.icon_height),
        "icon_width": int(photo.icon_width),
        "caption": str(photo.name or ""),
        "text_desc": str(photo.text_desc or ""),
        "license": str(photo.public_ind),
        "photo_url": join_url(base_url, str(photo.filename)),
        "icon_url": join_url(base_url, str(photo.icon_filename)),
        "user_name": str(user.name) if user else None,
        "trig_id": int(tlog.trig_id) if tlog and tlog.trig_id else None,
        "trig_name": str(trig.name) if trig else None,
        "log_date": tlog.date if tlog else None,
    }
    return response


@router.patch(
    "/{photo_id}",
    response_model=TPhotoResponse,
    openapi_extra={
        **openapi_lifecycle("beta"),
        "security": [{"OAuth2": []}],
    },
)
def update_photo(
    photo_id: int,
    payload: TPhotoUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Load current photo and authorise BEFORE applying updates
    existing = tphoto_crud.get_photo_by_id(db, photo_id=photo_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Photo not found")

    # Authorisation: owner or api:admin
    tlog: TLog | None = db.query(TLog).filter(TLog.id == existing.tlog_id).first()
    if not tlog:
        raise HTTPException(status_code=404, detail="TLog not found for photo")

    # If not owner, require admin scope
    if tlog.user_id is None or int(current_user.id) != int(tlog.user_id):
        # Check admin privileges using token payload from current_user
        token_payload = getattr(current_user, "_token_payload", None)
        if not token_payload:
            raise HTTPException(status_code=403, detail="Access denied")

        from api.core.security import extract_scopes

        pass  # Auth0 only - no legacy admin check needed

        if token_payload.get("token_type") == "auth0":
            scopes = extract_scopes(token_payload)
            if "api:admin" not in scopes:
                raise HTTPException(
                    status_code=403, detail="Missing required scope: api:admin"
                )
        # Legacy tokens not supported - Auth0 only

    # Proceed with update
    updated = tphoto_crud.update_photo(
        db, photo_id=photo_id, updates=payload.model_dump(exclude_none=True)
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Photo not found")

    server: Server | None = (
        db.query(Server).filter(Server.id == updated.server_id).first()
    )
    base_url = str(server.url) if server and server.url else ""

    def join_url(base: str, path: str) -> str:
        if not base:
            return path
        if base.endswith("/"):
            return f"{base}{path}"
        return f"{base}/{path}"

    response = {
        "id": updated.id,
        "log_id": updated.tlog_id,
        "user_id": int(tlog.user_id) if tlog.user_id is not None else 0,
        "type": photo_type_or_other(updated.type),
        "filesize": int(updated.filesize),
        "height": int(updated.height),
        "width": int(updated.width),
        "icon_filesize": int(updated.icon_filesize),
        "icon_height": int(updated.icon_height),
        "icon_width": int(updated.icon_width),
        "caption": str(updated.name or ""),
        "text_desc": str(updated.text_desc or ""),
        "license": str(updated.public_ind),
        "photo_url": join_url(base_url, str(updated.filename)),
        "icon_url": join_url(base_url, str(updated.icon_filename)),
        "user_name": str(current_user.name) if hasattr(current_user, "name") else None,
        "trig_id": int(tlog.trig_id) if tlog and tlog.trig_id is not None else None,
        "trig_name": (
            db.query(Trig.name).filter(Trig.id == tlog.trig_id).scalar()
            if tlog and tlog.trig_id is not None
            else None
        ),
        "log_date": tlog.date if tlog else None,
    }
    return response


@router.delete(
    "/{photo_id}",
    status_code=204,
    openapi_extra={
        **openapi_lifecycle("beta"),
        "security": [{"OAuth2": []}],
    },
)
def delete_photo(
    photo_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Load and authorise BEFORE delete
    existing = tphoto_crud.get_photo_by_id(db, photo_id=photo_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Photo not found")

    tlog = db.query(TLog).filter(TLog.id == existing.tlog_id).first()
    if not tlog:
        raise HTTPException(status_code=404, detail="TLog not found for photo")

    if tlog.user_id is None or int(current_user.id) != int(tlog.user_id):
        # Check admin privileges using token payload from current_user
        token_payload = getattr(current_user, "_token_payload", None)
        if not token_payload:
            raise HTTPException(status_code=403, detail="Access denied")

        from api.core.security import extract_scopes

        pass  # Auth0 only - no legacy admin check needed

        if token_payload.get("token_type") == "auth0":
            scopes = extract_scopes(token_payload)
            if "api:admin" not in scopes:
                raise HTTPException(
                    status_code=403, detail="Missing required scope: api:admin"
                )
        # Legacy tokens not supported - Auth0 only

    ok = tphoto_crud.delete_photo(db, photo_id=photo_id, soft=True)
    if not ok:
        raise HTTPException(status_code=404, detail="Photo not found")
    hide_deleted_photos(db, [photo_id], reason="photo_deleted")
    # The trig's card and the cards of logs on the trig may show this photo; they
    # regenerate without it on the next request.
    forget_opengraph_cards(db, log_ids=[int(tlog.id)], trig_ids=[int(tlog.trig_id)])
    return None


@router.get(
    "/{photo_id}/evaluate",
    response_model=TPhotoEvaluationResponse,
    dependencies=[Depends(require_admin())],
    openapi_extra=openapi_lifecycle("alpha"),
)
def evaluate_photo(photo_id: int, db: Session = Depends(get_db)):
    """
    Evaluate a photo by downloading it and running AWS Rekognition analysis.

    Requires the api:admin scope, as each call incurs Rekognition charges.

    Checks:
    - Photo and icon accessibility
    - Dimension validation against database
    - Orientation analysis (90°, 180°, 270° rotation detection)
    - Content moderation (inappropriate content detection)
    """
    # Look up photo in database
    photo = tphoto_crud.get_photo_by_id(db, photo_id=photo_id)
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")

    # Get server URL for constructing full URLs
    server: Server | None = (
        db.query(Server).filter(Server.id == photo.server_id).first()
    )
    base_url = str(server.url) if server and server.url else ""

    def join_url(base: str, path: str) -> str:
        if not base:
            return path
        if base.endswith("/"):
            return f"{base}{path}"
        return f"{base}/{path}"

    photo_url = join_url(base_url, str(photo.filename))
    icon_url = join_url(base_url, str(photo.icon_filename))

    # Initialise response
    response = TPhotoEvaluationResponse(
        photo_id=photo_id,
        photo_accessible=False,
        icon_accessible=False,
        photo_dimension_match=False,
        icon_dimension_match=False,
        errors=[],
    )

    # Initialise Rekognition service
    rekognition = RekognitionService()

    # Download and analyse main photo
    photo_bytes = None
    try:
        logger.info(f"Downloading photo from: {photo_url}")
        photo_response = requests.get(photo_url, timeout=30)
        photo_response.raise_for_status()
        photo_bytes = photo_response.content
        response.photo_accessible = True

        # Check dimensions
        actual_width, actual_height = get_image_dimensions(photo_bytes)
        if actual_width is not None and actual_height is not None:
            response.photo_width_actual = actual_width
            response.photo_height_actual = actual_height
            response.photo_dimension_match = (
                actual_width == photo.width and actual_height == photo.height
            )
            if not response.photo_dimension_match:
                response.errors.append(
                    f"Photo dimensions mismatch: DB({photo.width}x{photo.height}) "
                    f"vs Actual({actual_width}x{actual_height})"
                )
        else:
            response.errors.append("Could not determine photo dimensions")

    except requests.exceptions.RequestException as e:
        logger.error(f"Failed to download photo {photo_url}: {e}")
        response.errors.append(f"Photo download failed: {str(e)}")
    except Exception as e:
        logger.error(f"Error processing photo {photo_url}: {e}")
        response.errors.append(f"Photo processing error: {str(e)}")

    # Download and analyse icon
    try:
        logger.info(f"Downloading icon from: {icon_url}")
        icon_response = requests.get(icon_url, timeout=30)
        icon_response.raise_for_status()
        icon_bytes = icon_response.content
        response.icon_accessible = True

        # Check dimensions
        actual_width, actual_height = get_image_dimensions(icon_bytes)
        if actual_width is not None and actual_height is not None:
            response.icon_width_actual = actual_width
            response.icon_height_actual = actual_height
            response.icon_dimension_match = (
                actual_width == photo.icon_width and actual_height == photo.icon_height
            )
            if not response.icon_dimension_match:
                response.errors.append(
                    f"Icon dimensions mismatch: DB({photo.icon_width}x{photo.icon_height}) "
                    f"vs Actual({actual_width}x{actual_height})"
                )
        else:
            response.errors.append("Could not determine icon dimensions")

    except requests.exceptions.RequestException as e:
        logger.error(f"Failed to download icon {icon_url}: {e}")
        response.errors.append(f"Icon download failed: {str(e)}")
    except Exception as e:
        logger.error(f"Error processing icon {icon_url}: {e}")
        response.errors.append(f"Icon processing error: {str(e)}")

    # Run AWS Rekognition analysis on main photo if available
    if photo_bytes and len(photo_bytes) > 0:
        try:
            # Orientation analysis
            orientation_result = rekognition.analyse_orientation(photo_bytes)
            if orientation_result:
                response.orientation_analysis = orientation_result
            else:
                response.errors.append(
                    "Orientation analysis unavailable (AWS configuration issue)"
                )

            # Content moderation
            moderation_result = rekognition.moderate_content(photo_bytes)
            if moderation_result:
                response.content_moderation = moderation_result
            else:
                response.errors.append(
                    "Content moderation unavailable (AWS configuration issue)"
                )

        except Exception as e:
            logger.error(f"AWS Rekognition analysis failed: {e}")
            response.errors.append(f"AWS analysis error: {str(e)}")
    else:
        response.errors.append("No photo data available for AWS analysis")

    return response


ROTATE_LIMIT_PER_MINUTE = 60


def _hide_revision_of_deleted_photo(
    db: Session, photo_id: int, keys: list[str]
) -> None:
    """Hide a rotated revision uploaded for a photo deleted mid-rotation.

    The keys go into the hidden-object ledger like any deleted photo's files,
    so they are erased with the rest of it when the deletion period ends.
    """
    try:
        hidden = PhotoStorage().hide_keys(db, keys, reason="rotate_after_delete")
    except Exception:
        logger.exception(
            "Hiding the rotated revision of a deleted photo failed",
            extra={"photo_id": photo_id, "keys": keys},
        )
        hidden = 0
    if hidden < len(keys):
        logger.error(
            "Rotated revision of a deleted photo may still be public",
            extra={"photo_id": photo_id, "keys": keys, "hidden": hidden},
        )
    else:
        logger.info(
            "Photo deleted during rotation; hid the new revision",
            extra={"photo_id": photo_id, "keys": keys},
        )


@router.post(
    "/{photo_id}/rotate",
    response_model=TPhotoResponse,
    openapi_extra=openapi_lifecycle("beta"),
)
def rotate_photo(
    photo_id: int,
    rotate_request: TPhotoRotateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Rotate a photo by the specified angle, replacing its image files in place.

    - **angle**: Rotation angle in degrees (90, 180, 270)

    Any signed-in user may rotate any photo, not only their own, so the
    community can correct sideways photos. Limited to 60 rotations per user
    per minute; further requests get 429 with a Retry-After header.
    """
    limit = rate_limiter.hit(
        "photo_rotate",
        str(current_user.id),
        ROTATE_LIMIT_PER_MINUTE,
        window_seconds=60,
    )
    if not limit.allowed:
        logger.warning(
            f"User {current_user.id} hit the photo rotate limit "
            f"({limit.count}/{limit.limit} this minute)"
        )
        raise HTTPException(
            status_code=429,
            detail="Too many photo rotations. Please wait a minute and try again.",
            headers={"Retry-After": str(limit.retry_after)},
        )

    logger.info(
        f"User {current_user.id} rotating photo {photo_id} "
        f"by {rotate_request.angle} degrees"
    )

    # Get the existing photo
    existing_photo = tphoto_crud.get_photo_by_id(db, photo_id=photo_id)
    if not existing_photo:
        raise HTTPException(status_code=404, detail="Photo not found")

    # Authorisation: any signed-in user (trust-based, collaborative correction)
    tlog: TLog | None = db.query(TLog).filter(TLog.id == existing_photo.tlog_id).first()
    if not tlog:
        raise HTTPException(status_code=404, detail="TLog not found for photo")
    # ...except on a draft log, whose photos only the owner may see, so only the
    # owner may rotate them (the log form offers rotation while writing). For
    # anyone else the photo does not exist, as on GET /photos/{id}.
    if tlog.status != "P" and (
        tlog.user_id is None or int(tlog.user_id) != int(current_user.id)
    ):
        raise HTTPException(status_code=404, detail="Photo not found")

    # Get server URL for constructing full URLs
    server: Server | None = (
        db.query(Server).filter(Server.id == existing_photo.server_id).first()
    )
    base_url = str(server.url) if server and server.url else ""
    photo_url = join_url(base_url, str(existing_photo.filename))

    # Read the existing photo: straight from our bucket if it is there, which is
    # much quicker than fetching it back through the public CDN
    s3_service = S3Service()
    photo_bytes: bytes | None = None
    if existing_photo.server_id == settings.PHOTOS_SERVER_ID:
        photo_bytes = s3_service.download_photo(str(existing_photo.filename))
    try:
        if photo_bytes is None:
            logger.info(f"Downloading photo from: {photo_url}")
            photo_response = requests.get(photo_url, timeout=30)
            photo_response.raise_for_status()
            photo_bytes = photo_response.content

        if not photo_bytes:
            raise HTTPException(status_code=500, detail="Failed to download photo")

    except requests.exceptions.RequestException as e:
        logger.error(f"Failed to download photo {photo_url}: {e}")
        raise HTTPException(
            status_code=500, detail=f"Failed to download photo: {str(e)}"
        )
    except Exception as e:
        logger.error(f"Error downloading photo {photo_url}: {e}")
        raise HTTPException(
            status_code=500, detail=f"Error downloading photo: {str(e)}"
        )

    # Load and rotate the image
    try:
        image = Image.open(io.BytesIO(photo_bytes))

        # Rotate the image
        rotated_image = image.rotate(-rotate_request.angle, expand=True)

        # Process the rotated image
        image_processor = ImageProcessor()

        # Convert rotated image to bytes
        rotated_buffer = io.BytesIO()
        rotated_image.save(rotated_buffer, format="JPEG", quality=95)
        rotated_bytes = rotated_buffer.getvalue()

        # Process image to get final photo and thumbnail
        processed_photo, processed_thumbnail, image_dims, thumbnail_dims = (
            image_processor.process_image(rotated_bytes)
        )

        if (
            not processed_photo
            or not processed_thumbnail
            or not image_dims
            or not thumbnail_dims
        ):
            raise HTTPException(
                status_code=500, detail="Failed to process rotated image"
            )

    except Exception as e:
        logger.error(f"Failed to rotate image: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to rotate image: {str(e)}")

    # Generate new revision filenames
    new_photo_key = s3_service.generate_revision_filename(str(existing_photo.filename))
    new_thumbnail_key = s3_service.generate_revision_filename(
        str(existing_photo.icon_filename)
    )

    # Upload rotated images to S3 with new revision filenames
    photo_key, thumbnail_key = s3_service.upload_photo_and_thumbnail_with_keys(
        processed_photo, processed_thumbnail, new_photo_key, new_thumbnail_key
    )

    if not photo_key or not thumbnail_key:
        raise HTTPException(status_code=500, detail="Failed to upload rotated files")

    # The photo may have been deleted (itself, with its log, or with the
    # account) while it was downloaded and re-encoded. Every delete commits
    # deleted_ind='Y' before it lists and hides the photo's objects, so check
    # again under a row lock now that the new revision exists. If the photo is
    # still live, the lock holds any delete off until the row points at the
    # new keys, and that delete's listing then finds them. If it is gone, its
    # listing may have run before this upload, so hide the new keys here.
    if tphoto_crud.lock_live_photo(db, photo_id=photo_id) is None:
        _hide_revision_of_deleted_photo(db, photo_id, [photo_key, thumbnail_key])
        raise HTTPException(status_code=404, detail="Photo not found")

    # Update existing photo record with new file information (this commits,
    # which releases the row lock)
    try:
        logger.info(
            f"Updating photo {existing_photo.id}: server_id {existing_photo.server_id} -> {settings.PHOTOS_SERVER_ID}"
        )
        updated_photo = tphoto_crud.update_photo(
            db,
            photo_id=int(existing_photo.id),
            updates={
                "server_id": settings.PHOTOS_SERVER_ID,
                "filename": photo_key,
                "icon_filename": thumbnail_key,
                "filesize": len(processed_photo),
                "icon_filesize": len(processed_thumbnail),
                "height": image_dims[1],
                "width": image_dims[0],
                "icon_height": thumbnail_dims[1],
                "icon_width": thumbnail_dims[0],
                "source": "R",  # R for revised/rotated
            },
        )

        if updated_photo:
            logger.info(
                f"Photo {updated_photo.id} updated: server_id now {updated_photo.server_id}"
            )

        if not updated_photo:
            # Rollback S3 uploads if database update fails
            logger.error("Failed to update photo record in database")
            # Note: We keep original S3 objects, only new ones need cleanup
            # But since they're revisions, they're safe to keep as backups
            raise HTTPException(status_code=500, detail="Failed to update photo record")

    except Exception as e:
        logger.error(f"Failed to update photo record: {e}")
        raise HTTPException(status_code=500, detail="Failed to update photo record")

    logger.info(
        f"Successfully rotated photo {photo_id}: {existing_photo.filename} -> {photo_key}"
    )

    # Get updated server URL for response (fetch after update since server_id was updated)
    updated_server: Server | None = (
        db.query(Server).filter(Server.id == updated_photo.server_id).first()
    )
    base_url = str(updated_server.url) if updated_server and updated_server.url else ""

    # Return response with updated photo
    return {
        "id": updated_photo.id,
        "log_id": updated_photo.tlog_id,
        "user_id": int(tlog.user_id) if tlog.user_id is not None else 0,
        "type": photo_type_or_other(updated_photo.type),
        "filesize": int(updated_photo.filesize),
        "height": int(updated_photo.height),
        "width": int(updated_photo.width),
        "icon_filesize": int(updated_photo.icon_filesize),
        "icon_height": int(updated_photo.icon_height),
        "icon_width": int(updated_photo.icon_width),
        "caption": str(updated_photo.name or ""),
        "text_desc": str(updated_photo.text_desc or ""),
        "license": str(updated_photo.public_ind),
        "photo_url": join_url(base_url, str(updated_photo.filename)),
        "icon_url": join_url(base_url, str(updated_photo.icon_filename)),
        "user_name": (
            db.query(User.name).filter(User.id == tlog.user_id).scalar()
            if tlog and tlog.user_id is not None
            else None
        ),
        "trig_id": int(tlog.trig_id) if tlog and tlog.trig_id is not None else None,
        "trig_name": (
            db.query(Trig.name).filter(Trig.id == tlog.trig_id).scalar()
            if tlog and tlog.trig_id is not None
            else None
        ),
        "log_date": tlog.date if tlog else None,
    }


# ---------------------------------------------------------------------------
# Photo rating endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/ratings",
    response_model=PhotoRatingsBatchResponse,
    openapi_extra=openapi_lifecycle("beta"),
)
def get_ratings_batch(
    payload: PhotoRatingsBatchRequest,
    db: Session = Depends(get_db),
):
    """Fetch aggregate ratings for multiple photos in a single request."""
    ratings = tphoto_crud.get_photo_ratings_batch(db, payload.photo_ids)
    return {"ratings": ratings}


@router.get(
    "/{photo_id}/rating",
    response_model=PhotoRatingResponse,
    openapi_extra=openapi_lifecycle("beta"),
)
def get_photo_rating(
    photo_id: int,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_current_user_optional),
):
    """Get aggregate rating for a photo, plus the caller's own score if authenticated."""
    # Photos on draft logs read as missing, as they do on GET /photos/{id}.
    photo = tphoto_crud.get_public_photo_by_id(db, photo_id=photo_id)
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")

    user_id = int(current_user.id) if current_user else None
    return tphoto_crud.get_photo_rating(db, photo_id, user_id=user_id)


@router.put(
    "/{photo_id}/rating",
    response_model=PhotoRatingResponse,
    openapi_extra={
        **openapi_lifecycle("beta"),
        "security": [{"OAuth2": []}],
    },
)
def rate_photo(
    photo_id: int,
    payload: PhotoRatingRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Submit or update a rating for a photo (1-10 scale)."""
    # Photos on draft logs read as missing, as they do on GET /photos/{id}.
    photo = tphoto_crud.get_public_photo_by_id(db, photo_id=photo_id)
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")

    return tphoto_crud.upsert_photo_rating(
        db,
        photo_id=photo_id,
        user_id=int(current_user.id),
        score=payload.score,
    )


@router.delete(
    "/{photo_id}/rating",
    response_model=PhotoRatingResponse,
    openapi_extra={
        **openapi_lifecycle("beta"),
        "security": [{"OAuth2": []}],
    },
)
def remove_photo_rating(
    photo_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove the caller's rating for a photo."""
    # Photos on draft logs read as missing, as they do on GET /photos/{id}.
    photo = tphoto_crud.get_public_photo_by_id(db, photo_id=photo_id)
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")

    return tphoto_crud.delete_photo_rating(
        db,
        photo_id=photo_id,
        user_id=int(current_user.id),
    )
