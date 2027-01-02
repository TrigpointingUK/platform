"""
Logs endpoints under /v1/logs (create, read, update, delete) and nested photos.

Only PATCH (no PUT). DELETE is hard-delete for logs and soft-deletes their photos.
"""

import math
from datetime import date as date_type
from itertools import chain
from typing import Any, Dict, List, Optional

import sentry_sdk
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session

from api.api.deps import get_current_user, get_current_user_optional, get_db
from api.api.lifecycle import openapi_lifecycle
from api.crud import tlog as tlog_crud
from api.crud import tphoto as tphoto_crud
from api.models.trig import Trig
from api.models.trig_type import TrigCategory, TrigType
from api.models.trig_variant import TrigVariant
from api.models.user import TLog as TLogModel
from api.models.user import User
from api.schemas.tlog import TLogCreate, TLogResponse, TLogUpdate, TLogWithIncludes
from api.schemas.tphoto import TPhotoResponse
from api.services.cache_service import cache_get, cache_set, generate_cache_key
from api.services.coordinate_service import convert_osgb_to_wgs84
from api.services.photo_storage import forget_opengraph_cards, hide_deleted_photos
from api.utils.cache_decorator import cached
from api.utils.geodesy import haversine_distance
from api.utils.ip_address import get_client_ip_for_storage
from api.utils.url import join_url

router = APIRouter()


def enrich_logs_with_names(
    db: Session,
    logs: List[TLogModel],
    center_lat: Optional[float] = None,
    center_lon: Optional[float] = None,
) -> List[Dict]:
    """
    Add trig_name, user_name, location_distance_m, and distance_km to logs using bulk queries.
    Returns list of dictionaries.

    Args:
        db: Database session
        logs: List of TLog model objects
        center_lat: Optional center latitude for distance calculation
        center_lon: Optional center longitude for distance calculation
    """
    if not logs:
        return []

    # Bulk fetch trig names and user names
    trig_ids = list(set(log.trig_id for log in logs))
    user_ids = list(set(log.user_id for log in logs))

    # Query trigs with type and category joins
    trigs = (
        db.query(
            Trig.id,
            Trig.name,
            Trig.wgs_lat,
            Trig.wgs_long,
            Trig.condition,
            TrigType.code.label("type_code"),
            TrigType.name.label("type_name"),
            TrigCategory.code.label("category_code"),
            TrigCategory.name.label("category_name"),
            TrigVariant.name.label("variant_name"),
        )
        .outerjoin(TrigType, Trig.type_id == TrigType.id)
        .outerjoin(TrigCategory, TrigType.category_id == TrigCategory.id)
        .outerjoin(TrigVariant, Trig.variant_id == TrigVariant.id)
        .filter(Trig.id.in_(trig_ids))
        .all()
        if trig_ids
        else []
    )
    users = (
        db.query(User.id, User.name, User.has_avatar)
        .filter(User.id.in_(user_ids))
        .all()
        if user_ids
        else []
    )

    trig_meta = {
        t.id: {
            "name": t.name,
            "lat": float(t.wgs_lat) if t.wgs_lat is not None else None,
            "lon": float(t.wgs_long) if t.wgs_long is not None else None,
            "condition": str(t.condition) if t.condition else None,
            "type_code": str(t.type_code) if t.type_code else None,
            "type_name": str(t.type_name) if t.type_name else None,
            "category_code": str(t.category_code) if t.category_code else None,
            "category_name": str(t.category_name) if t.category_name else None,
            "variant_name": str(t.variant_name) if t.variant_name else None,
        }
        for t in trigs
    }
    user_names = {u.id: u.name for u in users}
    user_has_avatar = {u.id: bool(u.has_avatar) for u in users}

    # Convert to dicts and add denormalized fields
    result = []
    for log in logs:
        log_dict = TLogResponse.model_validate(log).model_dump()
        trig_info = trig_meta.get(log.trig_id, {})
        log_dict["trig_name"] = trig_info.get("name")
        log_dict["trig_lat"] = trig_info.get("lat")
        log_dict["trig_lon"] = trig_info.get("lon")
        log_dict["trig_condition"] = trig_info.get("condition")
        # Type system fields
        log_dict["trig_type_code"] = trig_info.get("type_code")
        log_dict["trig_type_name"] = trig_info.get("type_name")
        log_dict["trig_category_code"] = trig_info.get("category_code")
        log_dict["trig_category_name"] = trig_info.get("category_name")
        log_dict["trig_variant_name"] = trig_info.get("variant_name")
        log_dict["user_name"] = user_names.get(log.user_id)
        log_dict["user_has_avatar"] = user_has_avatar.get(log.user_id, False)

        # Calculate distance if log has custom location
        if log.osgb_eastings is not None and log.osgb_northings is not None:
            trig_lat = trig_info.get("lat")
            trig_lon = trig_info.get("lon")

            if trig_lat is not None and trig_lon is not None:
                # Convert log's OSGB coordinates to WGS84 using OSTN15 transformation
                log_lon, log_lat, _ = convert_osgb_to_wgs84(
                    float(log.osgb_eastings), float(log.osgb_northings)
                )

                # Coordinates far outside the grid convert to infinity. The
                # schemas refuse them now, but one older row must not fail the
                # whole list for everyone.
                if math.isfinite(log_lat) and math.isfinite(log_lon):
                    # Calculate distance using Haversine formula
                    distance = haversine_distance(log_lat, log_lon, trig_lat, trig_lon)
                    log_dict["location_distance_m"] = round(distance, 1)
                else:
                    log_dict["location_distance_m"] = None
            else:
                log_dict["location_distance_m"] = None
        else:
            log_dict["location_distance_m"] = None

        # Calculate distance from center point to trig (for filtering display)
        if center_lat is not None and center_lon is not None:
            trig_lat = trig_info.get("lat")
            trig_lon = trig_info.get("lon")
            if trig_lat is not None and trig_lon is not None:
                distance_m = haversine_distance(
                    center_lat, center_lon, trig_lat, trig_lon
                )
                log_dict["distance_km"] = round(distance_m / 1000, 2)
            else:
                log_dict["distance_km"] = None
        else:
            log_dict["distance_km"] = None

        result.append(log_dict)

    return result


# Counting a large share of all logs takes about 300 ms, and every new log clears
# the cached pages. Totals in the thousands can lag a few minutes, so they are
# cached separately, under a key that log writes leave alone.
LOGS_TOTAL_TTL = 600


def _count_logs_cached(db: Session, log_filters: dict[str, Any]) -> int:
    """Count logs matching the filters, reusing a count up to 10 minutes old."""
    key = generate_cache_key(
        "logs",
        subresource="total",
        params={k: str(v) for k, v in log_filters.items() if v is not None},
    )
    cached_total, _age = cache_get(key)
    if isinstance(cached_total, int):
        return cached_total
    total = tlog_crud.count_logs_filtered(db, **log_filters)
    cache_set(key, total, LOGS_TOTAL_TTL)
    return total


@router.get("", openapi_extra=openapi_lifecycle("beta"))
@cached(
    resource_type="logs", ttl=3600, subresource="list", vary_on_user=True
)  # 1 hour; only_found/exclude_found depend on the caller
def list_logs(
    trig_id: Optional[int] = Query(None),
    user_id: Optional[int] = Query(None),
    order: Optional[str] = Query(
        None,
        description=(
            "Comma-separated sort keys: id | date | time | score | trig_id | "
            "user_id (prefix with - to reverse). Default -date,-time,-id"
        ),
    ),
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    include: Optional[str] = Query(
        None, description="Comma-separated list of includes: photos"
    ),
    lat: Optional[float] = Query(
        None, description="Centre latitude for distance filtering"
    ),
    lon: Optional[float] = Query(
        None, description="Centre longitude for distance filtering"
    ),
    max_km: Optional[float] = Query(
        None, description="Maximum distance from centre in kilometres"
    ),
    groups: Optional[str] = Query(
        None,
        description="Comma-separated group codes to filter by (e.g., 'PILLAR,FBM')",
    ),
    area_id: Optional[int] = Query(
        None, description="Filter to logs for trigpoints within a specific area"
    ),
    from_date: Optional[date_type] = Query(
        None, description="Filter logs from this date (inclusive, YYYY-MM-DD)"
    ),
    to_date: Optional[date_type] = Query(
        None, description="Filter logs to this date (inclusive, YYYY-MM-DD)"
    ),
    only_found: Optional[bool] = Query(
        False,
        description="Include only logs for trigpoints logged by authenticated user",
    ),
    exclude_found: Optional[bool] = Query(
        False,
        description="Exclude logs for trigpoints already logged by authenticated user",
    ),
    mode: Optional[str] = Query(
        None,
        description="Special fetch mode. 'recent' returns all logs from today/yesterday with a minimum of `limit` rows.",
    ),
    include_total: bool = Query(
        True,
        description=(
            "Set to false to skip counting every match: `pagination.total` is then "
            "null. `pagination.has_more` is always exact."
        ),
    ),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    if mode == "recent":
        items = tlog_crud.list_recent_activity_logs(db, min_count=limit)
        items_serialized = enrich_logs_with_names(db, items)
        if include:
            tokens = {t.strip() for t in include.split(",") if t.strip()}
            valid_includes = {"photos"}
            invalid_tokens = tokens - valid_includes
            if invalid_tokens:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid include parameter(s): {', '.join(sorted(invalid_tokens))}. Valid options: {', '.join(sorted(valid_includes))}",
                )
            if "photos" in tokens:
                photos_by_log = tphoto_crud.list_photos_for_logs(
                    db, [int(log.id) for log in items]
                )
                base_urls = tphoto_crud.get_photo_base_urls(
                    db, list(chain.from_iterable(photos_by_log.values()))
                )
                for out, orig in zip(items_serialized, items):
                    out["photos"] = []
                    for p in photos_by_log.get(int(orig.id), []):
                        base_url = base_urls[int(p.id)]
                        photo_type = str(p.type) if p.type and p.type.strip() else "O"
                        out["photos"].append(
                            TPhotoResponse(
                                id=int(p.id),
                                log_id=(int(p.tlog_id) if p.tlog_id is not None else 0),
                                user_id=(
                                    int(orig.user_id) if orig.user_id is not None else 0
                                ),
                                type=photo_type,
                                filesize=int(p.filesize),
                                height=int(p.height),
                                width=int(p.width),
                                icon_filesize=int(p.icon_filesize),
                                icon_height=int(p.icon_height),
                                icon_width=int(p.icon_width),
                                name=str(p.name or ""),
                                text_desc=str(p.text_desc or ""),
                                public_ind=str(p.public_ind),
                                photo_url=join_url(base_url, str(p.filename)),
                                icon_url=join_url(base_url, str(p.icon_filename)),
                                user_name=out.get("user_name"),
                                trig_id=(int(orig.trig_id) if orig.trig_id else None),
                                trig_name=out.get("trig_name"),
                                log_date=(
                                    date_type(
                                        orig.date.year,
                                        orig.date.month,
                                        orig.date.day,
                                    )
                                    if orig.date
                                    else None
                                ),
                            ).model_dump(by_alias=True)
                        )
        return {
            "items": items_serialized,
            "pagination": {
                "total": len(items),
                "limit": len(items),
                "offset": 0,
                "has_more": False,
            },
            "links": {"self": "/v1/logs?mode=recent", "next": None, "prev": None},
        }

    if order:
        try:
            tlog_crud.parse_log_order(order)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Parse groups from comma-separated string
    parsed_groups: Optional[List[str]] = None
    if groups:
        parsed_groups = [g.strip().upper() for g in groups.split(",") if g.strip()]

    # Mutually exclusive filters
    if only_found and exclude_found:
        raise HTTPException(
            status_code=400,
            detail="Cannot use both only_found and exclude_found simultaneously",
        )

    # Get user ID for logged/not-logged filter
    exclude_found_by_user_id = None
    if exclude_found and current_user:
        exclude_found_by_user_id = int(current_user.id)

    only_found_by_user_id = None
    if only_found and current_user:
        only_found_by_user_id = int(current_user.id)

    log_filters: dict[str, Any] = {
        "trig_id": trig_id,
        "user_id": user_id,
        "center_lat": lat,
        "center_lon": lon,
        "max_km": max_km,
        "category_codes": parsed_groups,
        "area_id": area_id,
        "from_date": from_date,
        "to_date": to_date,
        "exclude_found_by_user_id": exclude_found_by_user_id,
        "only_found_by_user_id": only_found_by_user_id,
    }
    items = tlog_crud.list_logs_filtered(
        db,
        order=order,
        skip=skip,
        limit=limit + 1,  # the extra row shows whether there is another page
        **log_filters,
    )
    has_more = len(items) > limit
    items = items[:limit]

    total: Optional[int]
    if not include_total:
        total = None
    elif not has_more and (items or skip == 0):
        total = skip + len(items)  # this is the last page
    elif trig_id is not None or user_id is not None:
        total = tlog_crud.count_logs_filtered(db, **log_filters)
    else:
        total = _count_logs_cached(db, log_filters)
        if has_more:
            # A count cached before the newest logs must not contradict the page
            total = max(total, skip + len(items) + 1)

    # Add denormalized trig_name and user_name fields
    items_serialized = enrich_logs_with_names(db, items, center_lat=lat, center_lon=lon)

    # Handle includes
    if include:
        tokens = {t.strip() for t in include.split(",") if t.strip()}

        # Validate include tokens
        valid_includes = {"photos"}
        invalid_tokens = tokens - valid_includes
        if invalid_tokens:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid include parameter(s): {', '.join(sorted(invalid_tokens))}. Valid options: {', '.join(sorted(valid_includes))}",
            )
        if "photos" in tokens:
            # Attach photos list for each log item
            photos_by_log = tphoto_crud.list_photos_for_logs(
                db, [int(log.id) for log in items]
            )
            base_urls = tphoto_crud.get_photo_base_urls(
                db, list(chain.from_iterable(photos_by_log.values()))
            )
            for out, orig in zip(items_serialized, items):
                out["photos"] = []
                for p in photos_by_log.get(int(orig.id), []):
                    base_url = base_urls[int(p.id)]
                    # Handle empty type field by defaulting to 'O' (other)
                    photo_type = str(p.type) if p.type and p.type.strip() else "O"
                    out["photos"].append(
                        TPhotoResponse(
                            id=int(p.id),
                            log_id=int(p.tlog_id) if p.tlog_id is not None else 0,
                            user_id=(
                                int(orig.user_id) if orig.user_id is not None else 0
                            ),
                            type=photo_type,
                            filesize=int(p.filesize),
                            height=int(p.height),
                            width=int(p.width),
                            icon_filesize=int(p.icon_filesize),
                            icon_height=int(p.icon_height),
                            icon_width=int(p.icon_width),
                            name=str(p.name or ""),
                            text_desc=str(p.text_desc or ""),
                            public_ind=str(p.public_ind),
                            photo_url=join_url(base_url, str(p.filename)),
                            icon_url=join_url(base_url, str(p.icon_filename)),
                            user_name=out.get("user_name"),
                            trig_id=int(orig.trig_id) if orig.trig_id else None,
                            trig_name=out.get("trig_name"),
                            log_date=(
                                date_type(
                                    orig.date.year, orig.date.month, orig.date.day
                                )
                                if orig.date
                                else None
                            ),
                        ).model_dump(by_alias=True)
                    )
    base = "/v1/logs"
    params = [f"limit={limit}"]
    if trig_id is not None:
        params.append(f"trig_id={trig_id}")
    if user_id is not None:
        params.append(f"user_id={user_id}")
    if order:
        params.append(f"order={order}")
    if lat is not None:
        params.append(f"lat={lat}")
    if lon is not None:
        params.append(f"lon={lon}")
    if max_km is not None:
        params.append(f"max_km={max_km}")
    if groups:
        params.append(f"groups={groups}")
    if area_id is not None:
        params.append(f"area_id={area_id}")
    if from_date is not None:
        params.append(f"from_date={from_date.isoformat()}")
    if to_date is not None:
        params.append(f"to_date={to_date.isoformat()}")
    if only_found:
        params.append("only_found=true")
    if exclude_found:
        params.append("exclude_found=true")
    if not include_total:
        params.append("include_total=false")
    self_link = base + "?" + "&".join(params + [f"skip={skip}"])
    next_link = (
        base + "?" + "&".join(params + [f"skip={skip + limit}"]) if has_more else None
    )
    prev_offset = max(skip - limit, 0)
    prev_link = (
        base + "?" + "&".join(params + [f"skip={prev_offset}"]) if skip > 0 else None
    )
    return {
        "items": items_serialized,
        "pagination": {
            "total": total,
            "limit": limit,
            "offset": skip,
            "has_more": has_more,
        },
        "links": {"self": self_link, "next": next_link, "prev": prev_link},
    }


@router.get(
    "/{log_id}",
    response_model=TLogWithIncludes,
    openapi_extra=openapi_lifecycle("beta"),
)
@cached(resource_type="log", ttl=21600, resource_id_param="log_id")  # 6 hours
def get_log(
    log_id: int,
    include: Optional[str] = Query(
        None, description="Comma-separated list of includes: photos"
    ),
    db: Session = Depends(get_db),
) -> TLogWithIncludes:
    log = tlog_crud.get_log_by_id(db, log_id)
    # Drafts are not public. The response is cached per log id for every
    # caller, so the owner gets a 404 here too: they hold the draft from the
    # create response and read its photos from GET /v1/logs/{id}/photos.
    if not log or log.status != "P":
        raise HTTPException(status_code=404, detail="Log not found")

    # Use helper to add denormalized fields
    log_dicts = enrich_logs_with_names(db, [log])
    base = log_dicts[0] if log_dicts else TLogResponse.model_validate(log).model_dump()

    photos_out: Optional[list[TPhotoResponse]] = None
    if include:
        tokens = {t.strip() for t in include.split(",") if t.strip()}

        # Validate include tokens
        valid_includes = {"photos"}
        invalid_tokens = tokens - valid_includes
        if invalid_tokens:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid include parameter(s): {', '.join(sorted(invalid_tokens))}. Valid options: {', '.join(sorted(valid_includes))}",
            )
        if "photos" in tokens:
            photos = tphoto_crud.list_all_photos_for_log(db, log_id=int(log.id))
            photos_out = []
            base_urls = tphoto_crud.get_photo_base_urls(db, photos)

            for p in photos:
                base_url = base_urls[int(p.id)]
                photos_out.append(
                    TPhotoResponse(
                        id=int(p.id),
                        log_id=int(p.tlog_id),
                        user_id=int(log.user_id),
                        type=str(p.type) if p.type and p.type.strip() else "O",
                        filesize=int(p.filesize),
                        height=int(p.height),
                        width=int(p.width),
                        icon_filesize=int(p.icon_filesize),
                        icon_height=int(p.icon_height),
                        icon_width=int(p.icon_width),
                        name=str(p.name or ""),
                        text_desc=str(p.text_desc or ""),
                        public_ind=str(p.public_ind),
                        photo_url=join_url(base_url, str(p.filename)),
                        icon_url=join_url(base_url, str(p.icon_filename)),
                        user_name=base.get("user_name"),
                        trig_id=int(log.trig_id) if log.trig_id else None,
                        trig_name=base.get("trig_name"),
                        log_date=(
                            date_type(log.date.year, log.date.month, log.date.day)
                            if log.date
                            else None
                        ),
                    )
                )

    return TLogWithIncludes(**base, photos=photos_out)


@router.post(
    "",
    response_model=TLogResponse,
    status_code=201,
    openapi_extra={
        **openapi_lifecycle("beta"),
        "security": [{"OAuth2": []}],
    },
)
def create_log(
    request: Request,
    response: Response,
    trig_id: int = Query(..., description="Parent trig ID"),
    draft: bool = Query(
        False, description="Create as draft for photo uploads before publishing"
    ),
    payload: Optional[TLogCreate] = Body(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Create a new log entry.

    If draft=true, creates a minimal draft log that can have photos attached
    before being published. The payload is optional for drafts.

    If draft=false (default), creates a published log immediately. The payload
    is required.
    """
    # Get client IP address (normalized for varchar(15) storage)
    client_ip = get_client_ip_for_storage(request)

    if draft:
        # Check for existing draft for this user/trig - return it if found
        existing_draft = tlog_crud.get_user_draft_for_trig(
            db, user_id=int(current_user.id), trig_id=trig_id
        )
        if existing_draft:
            response.status_code = 200
            return TLogResponse.model_validate(existing_draft)

        # Create a new draft
        log = tlog_crud.create_draft_log(
            db,
            trig_id=trig_id,
            user_id=int(current_user.id),
            ip_addr=client_ip,
        )
        return TLogResponse.model_validate(log)

    # Non-draft: payload is required
    if payload is None:
        raise HTTPException(
            status_code=422,
            detail="Request body is required for non-draft log creation",
        )

    # Check for duplicate log (same user, trig, date)
    # If a duplicate exists, return it with 200 OK for idempotent behaviour.
    # This handles retries from mobile apps in poor connectivity where the
    # first request succeeded but the client didn't receive the response.
    existing = tlog_crud.get_existing_log_for_user_trig_date(
        db, user_id=int(current_user.id), trig_id=trig_id, date=payload.date
    )
    if existing:
        response.status_code = 200
        return TLogResponse.model_validate(existing)

    # Add ip_addr to the payload data
    log_data = payload.model_dump()
    log_data["ip_addr"] = client_ip

    log = tlog_crud.create_log(
        db, trig_id=trig_id, user_id=int(current_user.id), values=log_data
    )
    sentry_sdk.metrics.count("trigpointing.logs.submitted", 1)
    return TLogResponse.model_validate(log)


@router.post(
    "/{log_id}/publish",
    response_model=TLogResponse,
    openapi_extra={
        **openapi_lifecycle("beta"),
        "security": [{"OAuth2": []}],
    },
)
def publish_log(
    log_id: int,
    payload: TLogCreate = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Publish a draft log with full data.

    This endpoint converts a draft log (status='D') to a published log (status='P')
    by setting all the required fields from the payload.

    Only the owner of the draft can publish it.
    """
    existing = tlog_crud.get_log_by_id(db, log_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Log not found")

    # Verify it's a draft
    if existing.status != "D":
        raise HTTPException(status_code=400, detail="Log is not a draft")

    # Verify ownership
    if int(existing.user_id) != int(current_user.id):
        raise HTTPException(status_code=403, detail="Not your draft")

    # Check for duplicate on target date
    duplicate = tlog_crud.get_existing_log_for_user_trig_date(
        db,
        user_id=int(current_user.id),
        trig_id=int(existing.trig_id),
        date=payload.date,
    )
    if duplicate:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "You already have a log for this trigpoint on this date",
                "existing_log_id": int(duplicate.id),
            },
        )

    # Publish the draft
    published = tlog_crud.publish_draft_log(
        db, log_id=log_id, updates=payload.model_dump()
    )
    if not published:
        raise HTTPException(status_code=404, detail="Failed to publish draft")

    sentry_sdk.metrics.count("trigpointing.logs.submitted", 1)
    return TLogResponse.model_validate(published)


@router.patch(
    "/{log_id}",
    response_model=TLogResponse,
    openapi_extra={
        **openapi_lifecycle("beta"),
        "security": [{"OAuth2": []}],
    },
)
def update_log_endpoint(
    log_id: int,
    payload: TLogUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    existing: Optional[TLogModel] = tlog_crud.get_log_by_id(db, log_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Log not found")
    if int(existing.user_id) != int(current_user.id):
        # Require admin scope if not owner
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

    # Check for duplicate log if date is being changed
    if payload.date is not None:
        duplicate = tlog_crud.get_existing_log_for_user_trig_date(
            db,
            user_id=int(existing.user_id),
            trig_id=int(existing.trig_id),
            date=payload.date,
            exclude_log_id=log_id,
        )
        if duplicate:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "You already have a log for this trigpoint on this date",
                    "existing_log_id": int(duplicate.id),
                },
            )

    updated = tlog_crud.update_log(
        db, log_id=log_id, updates=payload.model_dump(exclude_none=True)
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Log not found")
    return TLogResponse.model_validate(updated)


@router.delete(
    "/{log_id}",
    status_code=204,
    openapi_extra={
        **openapi_lifecycle("beta"),
        "security": [{"OAuth2": []}],
    },
)
def delete_log_endpoint(
    log_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    existing = tlog_crud.get_log_by_id(db, log_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Log not found")
    if int(existing.user_id) != int(current_user.id):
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

    # Soft-delete photos then hard-delete log
    photo_ids = [
        int(pid)
        for (pid,) in db.query(tphoto_crud.TPhoto.id)
        .filter(
            tphoto_crud.TPhoto.tlog_id == log_id,
            tphoto_crud.TPhoto.deleted_ind != "Y",
        )
        .all()
    ]
    trig_id = int(existing.trig_id)
    tlog_crud.soft_delete_photos_for_log(db, log_id=log_id)
    ok = tlog_crud.delete_log_hard(db, log_id=log_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Log not found")
    hide_deleted_photos(db, photo_ids, reason="log_deleted")
    forget_opengraph_cards(
        db, log_ids=[log_id], trig_ids=[trig_id] if photo_ids else []
    )
    return None


@router.get(
    "/{log_id}/photos",
    openapi_extra=openapi_lifecycle("beta"),
)
def list_photos_for_log(
    log_id: int,
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """List a log's photos.

    A draft log's photos are visible only to the member who owns the draft
    (the log form reads them here while the member is writing the log).
    For everyone else a draft lists no photos, as a log that does not exist
    does. This route is not cached, so the owner's view never reaches other
    callers.
    """
    own_draft = False
    if current_user is not None:
        log = tlog_crud.get_log_by_id(db, log_id)
        own_draft = (
            log is not None
            and str(log.status) != "P"
            and log.user_id is not None
            and int(log.user_id) == int(current_user.id)
        )

    items = tphoto_crud.list_photos_filtered(
        db, log_id=log_id, skip=skip, limit=limit, include_drafts=own_draft
    )
    total = tphoto_crud.count_photos_filtered(
        db, log_id=log_id, include_drafts=own_draft
    )
    # Build response shape similar to other collections
    photos = []
    base_urls = tphoto_crud.get_photo_base_urls(db, items)
    # Every photo here is on this one log
    owner_id = (
        db.query(TLogModel.user_id).filter(TLogModel.id == log_id).scalar()
        if items
        else None
    )
    for p in items:
        base_url = base_urls[int(p.id)]
        # Handle empty type field by defaulting to 'O' (other)
        photo_type = str(p.type) if p.type and p.type.strip() else "O"
        photos.append(
            TPhotoResponse(
                id=int(p.id),
                log_id=int(p.tlog_id),
                user_id=int(owner_id) if owner_id is not None else 0,
                type=photo_type,
                filesize=int(p.filesize),
                height=int(p.height),
                width=int(p.width),
                icon_filesize=int(p.icon_filesize),
                icon_height=int(p.icon_height),
                icon_width=int(p.icon_width),
                name=str(p.name or ""),
                text_desc=str(p.text_desc or ""),
                public_ind=str(p.public_ind),
                photo_url=join_url(base_url, str(p.filename)),
                icon_url=join_url(base_url, str(p.icon_filename)),
            ).model_dump(by_alias=True)
        )
    has_more = (skip + len(items)) < total
    base = f"/v1/logs/{log_id}/photos"
    self_link = base + f"?limit={limit}&skip={skip}"
    next_link = base + f"?limit={limit}&skip={skip + limit}" if has_more else None
    prev_offset = max(skip - limit, 0)
    prev_link = base + f"?limit={limit}&skip={prev_offset}" if skip > 0 else None
    return {
        "items": photos,
        "pagination": {
            "total": total,
            "limit": limit,
            "offset": skip,
            "has_more": has_more,
        },
        "links": {"self": self_link, "next": next_link, "prev": prev_link},
    }
