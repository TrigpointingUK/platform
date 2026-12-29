"""
API endpoints for trig lists (user-curated collections of trigpoints).
"""

from typing import Optional, Sequence

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from api.api.deps import (
    get_current_user,
    get_current_user_optional,
    get_db,
    has_scope,
)
from api.core.logging import get_logger
from api.crud import trig_list as trig_list_crud
from api.models.trig_list import TrigList
from api.models.user import User
from api.schemas.trig_list import (
    DefaultListSyncRequest,
    DefaultListSyncResponse,
    DefaultListSyncSkipped,
    DefaultListTrigIdsResponse,
    TrigListCreate,
    TrigListItemCreate,
    TrigListItemReorderRequest,
    TrigListItemResponse,
    TrigListItemsPage,
    TrigListItemUpdate,
    TrigListMembership,
    TrigListMembershipResponse,
    TrigListReorderRequest,
    TrigListResponse,
    TrigListSummary,
    TrigListUpdate,
    TrigSummary,
)
from api.services.cache_service import cache_delete, cache_get, cache_set
from api.services.list_limits import alert_list_cap_breach

logger = get_logger(__name__)

# TTL for the per-user default-list-trig-ids Redis cache. Invalidated eagerly on
# toggles, so this is just a backstop.
_DEFAULT_LIST_TRIG_IDS_CACHE_TTL = 3600


def _default_list_trig_ids_cache_key(user_id: int) -> str:
    return f"triglist:default_trig_ids:v1:{user_id}"


def _invalidate_default_list_trig_ids_cache(user_id: int) -> None:
    try:
        cache_delete(_default_list_trig_ids_cache_key(user_id))
    except (
        Exception
    ):  # pragma: no cover - defensive; cache_delete already swallows most errors
        logger.warning("default_list_trig_ids_cache_invalidate_failed")


def _invalidate_default_cache_if_list_is_default(
    db: Session, trig_list: TrigList
) -> None:
    """Invalidate the owner's default-list cache if ``trig_list`` is that user's default.

    ``default_list_id`` is always owned by the user (enforced at set-default), so we
    only need to check the list's owner.
    """
    owner_default_id = trig_list_crud.get_user_default_list_id(
        db, int(trig_list.owner_id)  # type: ignore[arg-type]
    )
    if owner_default_id == trig_list.id:
        _invalidate_default_list_trig_ids_cache(int(trig_list.owner_id))  # type: ignore[arg-type]


def _report_cap_breach(
    db: Session, trig_list: TrigList, actor: User, refused: int, source: str
) -> None:
    """Tell ops that ``actor`` tried to add ``refused`` trigs to a full list."""
    owner = (
        actor
        if actor.id == trig_list.owner_id
        else db.query(User).filter(User.id == trig_list.owner_id).first()
    )
    alert_list_cap_breach(
        list_id=int(trig_list.id),  # type: ignore[arg-type]
        list_name=str(trig_list.name),
        owner_id=int(trig_list.owner_id),  # type: ignore[arg-type]
        owner_name=str(owner.name) if owner is not None else "?",
        actor_id=int(actor.id),  # type: ignore[arg-type]
        refused=refused,
        source=source,
    )


_LIST_FULL_DETAIL = (
    f"This list already holds the maximum of {trig_list_crud.MAX_ITEMS_PER_LIST} trigs"
)


router = APIRouter()


# ---------------------------------------------------------------------------
# Permission helpers
# ---------------------------------------------------------------------------


def _token_payload(user: User) -> dict:
    return getattr(user, "_token_payload", {})


def _user_is_admin(user: User) -> bool:
    return has_scope(_token_payload(user), "api:admin")


def _can_view_list(trig_list: TrigList, user: Optional[User]) -> bool:
    if trig_list.visibility == "public":
        return True
    if user is None:
        return False
    if trig_list.owner_id == user.id:
        return True
    if trig_list.visibility == "admins" and _user_is_admin(user):
        return True
    return False


def _can_edit_list_items(trig_list: TrigList, user: User) -> bool:
    if trig_list.owner_id == user.id:
        return True
    if trig_list.editability == "public":
        return True
    if trig_list.editability == "admins" and _user_is_admin(user):
        return True
    return False


def _validate_admin_fields(
    user: User, visibility: Optional[str], editability: Optional[str]
) -> None:
    """Reject non-private editability and 'admins' visibility for non-admin users."""
    is_admin = _user_is_admin(user)
    if visibility == "admins" and not is_admin:
        raise HTTPException(
            status_code=403,
            detail="Only admins can set visibility to 'admins'",
        )
    if editability in ("admins", "public") and not is_admin:
        raise HTTPException(
            status_code=403,
            detail="Only admins can set editability to a shared value",
        )


def require_list_visible(list_id: int, db: Session, user: Optional[User]) -> TrigList:
    trig_list = trig_list_crud.get_list(db, list_id)
    if trig_list is None:
        raise HTTPException(status_code=404, detail="List not found")
    if not _can_view_list(trig_list, user):
        raise HTTPException(status_code=404, detail="List not found")
    return trig_list


def _require_list_owner(list_id: int, db: Session, user: User) -> TrigList:
    trig_list = trig_list_crud.get_list(db, list_id)
    if trig_list is None:
        raise HTTPException(status_code=404, detail="List not found")
    if trig_list.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Only the list owner can do this")
    return trig_list


def _require_list_item_editable(list_id: int, db: Session, user: User) -> TrigList:
    trig_list = trig_list_crud.get_list(db, list_id)
    if trig_list is None:
        raise HTTPException(status_code=404, detail="List not found")
    if not _can_edit_list_items(trig_list, user):
        raise HTTPException(
            status_code=403,
            detail="You do not have permission to edit items in this list",
        )
    return trig_list


def _lists_to_responses(
    trig_lists: Sequence[TrigList], db: Session, user: Optional[User] = None
) -> list[TrigListResponse]:
    """Build responses with a fixed number of queries, however many lists."""
    item_counts = trig_list_crud.get_list_item_counts(
        db, [int(tl.id) for tl in trig_lists]  # type: ignore[arg-type]
    )

    # Owners are named only on lists that are not the user's own
    other_owner_ids = {
        int(tl.owner_id)  # type: ignore[arg-type]
        for tl in trig_lists
        if user is None or tl.owner_id != user.id
    }
    owner_names: dict[int, str] = {}
    if other_owner_ids:
        owners = db.query(User.id, User.name).filter(User.id.in_(other_owner_ids))
        owner_names = {int(row.id): row.name for row in owners}

    return [
        TrigListResponse(
            id=tl.id,  # type: ignore[arg-type]
            owner_id=tl.owner_id,  # type: ignore[arg-type]
            owner_name=owner_names.get(int(tl.owner_id)),  # type: ignore[arg-type]
            name=tl.name,  # type: ignore[arg-type]
            description=tl.description,  # type: ignore[arg-type]
            metadata_=tl.metadata_,  # type: ignore[arg-type]
            visibility=tl.visibility,  # type: ignore[arg-type]
            editability=tl.editability,  # type: ignore[arg-type]
            position=tl.position,  # type: ignore[arg-type]
            item_count=item_counts.get(int(tl.id), 0),  # type: ignore[arg-type]
            is_default=user is not None and user.default_list_id == tl.id,  # type: ignore[arg-type]
            created_at=tl.created_at,  # type: ignore[arg-type]
            updated_at=tl.updated_at,  # type: ignore[arg-type]
        )
        for tl in trig_lists
    ]


def _list_to_response(
    trig_list: TrigList, db: Session, user: Optional[User] = None
) -> TrigListResponse:
    return _lists_to_responses([trig_list], db, user)[0]


def _list_to_summary(trig_list: TrigList, db: Session, user: User) -> TrigListSummary:
    item_count = trig_list_crud.get_list_item_count(db, trig_list.id)  # type: ignore[arg-type]
    return TrigListSummary(
        id=trig_list.id,  # type: ignore[arg-type]
        name=trig_list.name,  # type: ignore[arg-type]
        item_count=item_count,
        is_default=(user.default_list_id == trig_list.id),  # type: ignore[arg-type]
    )


# ---------------------------------------------------------------------------
# List endpoints
# ---------------------------------------------------------------------------


@router.get("", response_model=list[TrigListResponse])
def get_my_lists(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lists = trig_list_crud.get_user_lists(db, current_user.id)  # type: ignore[arg-type]
    return _lists_to_responses(lists, db, current_user)


@router.get("/editable", response_model=list[TrigListResponse])
def get_editable_lists(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Lists the user can edit but does not own (shared lists)."""
    is_admin = _user_is_admin(current_user)
    lists = trig_list_crud.get_editable_lists(
        db, current_user.id, is_admin  # type: ignore[arg-type]
    )
    return _lists_to_responses(lists, db, current_user)


@router.post("", response_model=TrigListResponse, status_code=201)
def create_list(
    data: TrigListCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _validate_admin_fields(current_user, data.visibility, data.editability)
    try:
        trig_list = trig_list_crud.create_list(
            db,
            owner_id=current_user.id,  # type: ignore[arg-type]
            name=data.name,
            description=data.description,
            metadata=data.metadata,
            visibility=data.visibility,
            editability=data.editability,
        )
        db.commit()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _list_to_response(trig_list, db, current_user)


# Static paths must appear before /{list_id} to avoid path parameter capture.


@router.post("/reorder", status_code=204)
def reorder_lists(
    data: TrigListReorderRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    trig_list_crud.reorder_lists(db, current_user.id, data.ordering)  # type: ignore[arg-type]
    db.commit()


@router.get("/default/trig-ids", response_model=DefaultListTrigIdsResponse)
def get_default_list_trig_ids(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Return the trig IDs in the current user's default list.

    This powers the quick-add star across trig listings without requiring a
    per-trig membership call. The response is cached in Redis (per-user) and
    invalidated eagerly on mutations that could change either the user's
    ``default_list_id`` or the contents of that list.
    """
    user_id = int(current_user.id)  # type: ignore[arg-type]
    cache_key = _default_list_trig_ids_cache_key(user_id)

    cached, _age = cache_get(cache_key)
    if cached is not None:
        try:
            return DefaultListTrigIdsResponse(**cached)
        except Exception:  # pragma: no cover - defensive against schema drift
            logger.warning("default_list_trig_ids_cache_decode_failed")

    default_id, trig_ids = trig_list_crud.get_default_list_trig_ids_snapshot(
        db, user_id
    )
    response = DefaultListTrigIdsResponse(list_id=default_id, trig_ids=trig_ids)
    cache_set(
        cache_key,
        response.model_dump(),
        ttl=_DEFAULT_LIST_TRIG_IDS_CACHE_TTL,
    )
    return response


@router.get("/membership", response_model=TrigListMembershipResponse)
def get_trig_list_membership(
    trig_ids: str = Query(..., description="Comma-separated trig IDs"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Batch query: which of the current user's lists contain these trigs?"""
    parsed_ids = [int(x.strip()) for x in trig_ids.split(",") if x.strip().isdigit()]
    if not parsed_ids:
        return TrigListMembershipResponse(items=[])

    pairs = trig_list_crud.get_trig_list_membership(db, current_user.id, parsed_ids)  # type: ignore[arg-type]
    by_trig: dict[int, list[int]] = {}
    for trig_id_val, list_id_val in pairs:
        by_trig.setdefault(trig_id_val, []).append(list_id_val)

    items = [
        TrigListMembership(trig_id=tid, list_ids=by_trig.get(tid, []))
        for tid in parsed_ids
    ]
    return TrigListMembershipResponse(items=items)


@router.post("/default/toggle/{trig_id}")
def toggle_trig_in_default_list(
    trig_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Toggle a trig in/out of the user's default list (lazy-creates if needed).

    Not idempotent: a retried request undoes the first. Clients that queue
    changes (the Android app) should use ``POST /lists/default/sync``.
    """
    try:
        default_list = trig_list_crud.ensure_default_list(db, current_user.id)  # type: ignore[arg-type]
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    existing = trig_list_crud.get_item_by_list_and_trig(db, default_list.id, trig_id)  # type: ignore[arg-type]
    if existing:
        trig_list_crud.remove_item(db, existing)
        db.commit()
        _invalidate_default_list_trig_ids_cache(int(current_user.id))  # type: ignore[arg-type]
        return {"action": "removed", "list_id": default_list.id, "trig_id": trig_id}
    else:
        try:
            trig_list_crud.add_item(db, default_list.id, trig_id, current_user.id)  # type: ignore[arg-type]
        except trig_list_crud.ListFullError:
            _report_cap_breach(db, default_list, current_user, 1, "default toggle")
            raise HTTPException(status_code=400, detail=_LIST_FULL_DETAIL)
        db.commit()
        _invalidate_default_list_trig_ids_cache(int(current_user.id))  # type: ignore[arg-type]
        return {"action": "added", "list_id": default_list.id, "trig_id": trig_id}


@router.post("/default/sync", response_model=DefaultListSyncResponse)
def sync_default_list(
    data: DefaultListSyncRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Apply adds and removes to the user's default list and return its contents.

    Built for clients that keep marks offline and send them later (the Android
    app), so it is idempotent: adding a trig already on the list, or removing
    one that is not, does nothing, and a retried request changes nothing more.
    ``remove`` is applied before ``add``. Send empty lists to just read the
    state.

    The default list ("Marked") is created only when there is something to
    add. Trigs that cannot be added are reported in ``skipped`` rather than
    failing the request: ``unknown_trig``, ``list_full`` (the list holds the
    maximum number of trigs; ops are alerted) or ``no_default_list`` (no
    default list, and the user already has the maximum number of lists).
    """
    result = trig_list_crud.sync_default_list(
        db,
        int(current_user.id),  # type: ignore[arg-type]
        add=data.add,
        remove=data.remove,
    )
    trig_list = result.trig_list
    list_id = int(trig_list.id) if trig_list is not None else None  # type: ignore[arg-type]
    list_name = str(trig_list.name) if trig_list is not None else None
    db.commit()
    if result.changed:
        _invalidate_default_list_trig_ids_cache(int(current_user.id))  # type: ignore[arg-type]
    if result.over_cap and trig_list is not None:
        _report_cap_breach(
            db, trig_list, current_user, result.over_cap, "default list sync"
        )
    return DefaultListSyncResponse(
        list_id=list_id,
        list_name=list_name,
        trig_ids=result.trig_ids,
        skipped=[
            DefaultListSyncSkipped(trig_id=t, reason=reason)  # type: ignore[arg-type]
            for t, reason in result.skipped
        ],
    )


@router.post("/{list_id}/set-default", status_code=200)
def set_default_list(
    list_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set a list as the user's default list for quick-add."""
    trig_list = _require_list_owner(list_id, db, current_user)
    current_user.default_list_id = trig_list.id  # type: ignore[assignment]
    db.commit()
    _invalidate_default_list_trig_ids_cache(int(current_user.id))  # type: ignore[arg-type]
    return {"default_list_id": trig_list.id}


@router.post("/{list_id}/toggle/{trig_id}")
def toggle_trig_in_list(
    list_id: int,
    trig_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Toggle a trig in/out of the specified list."""
    trig_list = _require_list_item_editable(list_id, db, current_user)
    existing = trig_list_crud.get_item_by_list_and_trig(db, list_id, trig_id)
    if existing:
        trig_list_crud.remove_item(db, existing)
        db.commit()
        _invalidate_default_cache_if_list_is_default(db, trig_list)
        return {"action": "removed", "list_id": list_id, "trig_id": trig_id}
    else:
        try:
            trig_list_crud.add_item(db, list_id, trig_id, current_user.id)  # type: ignore[arg-type]
        except trig_list_crud.ListFullError:
            _report_cap_breach(db, trig_list, current_user, 1, "list toggle")
            raise HTTPException(status_code=400, detail=_LIST_FULL_DETAIL)
        db.commit()
        _invalidate_default_cache_if_list_is_default(db, trig_list)
        return {"action": "added", "list_id": list_id, "trig_id": trig_id}


# Parameterised routes below this point.


@router.get("/{list_id}", response_model=TrigListResponse)
def get_list_detail(
    list_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    trig_list = require_list_visible(list_id, db, current_user)
    return _list_to_response(trig_list, db, current_user)


@router.patch("/{list_id}", response_model=TrigListResponse)
def update_list(
    list_id: int,
    data: TrigListUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    trig_list = _require_list_owner(list_id, db, current_user)
    _validate_admin_fields(current_user, data.visibility, data.editability)

    kwargs: dict = {}
    if data.name is not None:
        kwargs["name"] = data.name
    if data.description is not None:
        kwargs["description"] = data.description
    elif "description" in (data.model_fields_set or set()):
        kwargs["description"] = data.description
    if data.metadata is not None:
        kwargs["metadata"] = data.metadata
    if data.visibility is not None:
        kwargs["visibility"] = data.visibility
    if data.editability is not None:
        kwargs["editability"] = data.editability

    trig_list = trig_list_crud.update_list(db, trig_list, **kwargs)
    db.commit()
    return _list_to_response(trig_list, db, current_user)


@router.delete("/{list_id}", status_code=204)
def delete_list(
    list_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    trig_list = _require_list_owner(list_id, db, current_user)
    was_default = (
        trig_list_crud.get_user_default_list_id(
            db, int(current_user.id)  # type: ignore[arg-type]
        )
        == trig_list.id
    )
    trig_list_crud.delete_list(db, trig_list)
    db.commit()
    if was_default:
        _invalidate_default_list_trig_ids_cache(int(current_user.id))  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Item endpoints
# ---------------------------------------------------------------------------


def _row_to_item_response(row) -> TrigListItemResponse:
    item = row[0]  # TrigListItem
    return TrigListItemResponse(
        id=item.id,
        list_id=item.list_id,
        trig_id=item.trig_id,
        created_by=item.created_by,
        updated_by=item.updated_by,
        name=item.name,
        description=item.description,
        metadata_=item.metadata_,
        position=item.position,
        created_at=item.created_at,
        updated_at=item.updated_at,
        trig=TrigSummary(
            id=item.trig_id,
            waypoint=row.waypoint,
            name=row.trig_name,
            condition=row.condition,
            osgb_gridref=row.osgb_gridref,
            wgs_lat=str(row.wgs_lat) if row.wgs_lat is not None else None,
            wgs_long=str(row.wgs_long) if row.wgs_long is not None else None,
            wgs_height=float(row.wgs_height) if row.wgs_height is not None else None,
            osgb_height=(
                float(row.osgb_height) if row.osgb_height is not None else None
            ),
            type_code=row.type_code,
            type_name=row.type_name,
            category_code=row.category_code,
            category_name=row.category_name,
            status_name=row.status_name.strip() if row.status_name else None,
        ),
    )


@router.get("/{list_id}/items", response_model=TrigListItemsPage)
def get_list_items(
    list_id: int,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    require_list_visible(list_id, db, current_user)
    rows, total = trig_list_crud.get_list_items(db, list_id, skip, limit)
    items = [_row_to_item_response(r) for r in rows]
    return TrigListItemsPage(items=items, total=total, has_more=(skip + limit < total))


@router.post("/{list_id}/items", response_model=TrigListItemResponse, status_code=201)
def add_item(
    list_id: int,
    data: TrigListItemCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    trig_list = _require_list_item_editable(list_id, db, current_user)
    try:
        item = trig_list_crud.add_item(
            db,
            list_id=list_id,
            trig_id=data.trig_id,
            user_id=current_user.id,  # type: ignore[arg-type]
            name=data.name,
            description=data.description,
            metadata=data.metadata,
        )
        db.commit()
    except trig_list_crud.ListFullError as e:
        _report_cap_breach(db, trig_list, current_user, 1, "add list item")
        raise HTTPException(status_code=400, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _invalidate_default_cache_if_list_is_default(db, trig_list)
    return _refetch_item_response(db, list_id, item.id)  # type: ignore[arg-type]


@router.delete("/{list_id}/items/{item_id}", status_code=204)
def remove_item(
    list_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    trig_list = _require_list_item_editable(list_id, db, current_user)
    item = trig_list_crud.get_item(db, item_id)
    if item is None or item.list_id != list_id:
        raise HTTPException(status_code=404, detail="Item not found")
    trig_list_crud.remove_item(db, item)
    db.commit()
    _invalidate_default_cache_if_list_is_default(db, trig_list)


@router.patch("/{list_id}/items/{item_id}", response_model=TrigListItemResponse)
def update_item(
    list_id: int,
    item_id: int,
    data: TrigListItemUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_list_item_editable(list_id, db, current_user)
    item = trig_list_crud.get_item(db, item_id)
    if item is None or item.list_id != list_id:
        raise HTTPException(status_code=404, detail="Item not found")

    kwargs: dict = {}
    if data.name is not None:
        kwargs["name"] = data.name
    elif "name" in (data.model_fields_set or set()):
        kwargs["name"] = data.name
    if data.description is not None:
        kwargs["description"] = data.description
    elif "description" in (data.model_fields_set or set()):
        kwargs["description"] = data.description
    if data.metadata is not None:
        kwargs["metadata"] = data.metadata
    if data.position is not None:
        kwargs["position"] = data.position

    item = trig_list_crud.update_item(db, item, user_id=current_user.id, **kwargs)  # type: ignore[arg-type]
    db.commit()
    return _refetch_item_response(db, list_id, item.id)  # type: ignore[arg-type]


@router.post("/{list_id}/items/reorder", status_code=204)
def reorder_items(
    list_id: int,
    data: TrigListItemReorderRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_list_item_editable(list_id, db, current_user)
    trig_list_crud.reorder_items(db, list_id, data.ordering)
    db.commit()


def _refetch_item_response(
    db: Session, list_id: int, item_id: int
) -> TrigListItemResponse:
    """Re-fetch a single item with joined trig data for the response."""
    rows, _ = trig_list_crud.get_list_items(db, list_id, skip=0, limit=1000)
    for r in rows:
        if r[0].id == item_id:
            return _row_to_item_response(r)
    item = trig_list_crud.get_item(db, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return TrigListItemResponse.model_validate(item)
