"""
CRUD operations for trig_list and trig_list_item tables.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence, Tuple, cast

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.models.status import Status
from api.models.trig import Trig
from api.models.trig_list import TrigList, TrigListItem
from api.models.trig_type import TrigCategory, TrigType
from api.models.user import User

MAX_LISTS_PER_USER = 10
MAX_ITEMS_PER_LIST = 1000
POSITION_GAP = 1000


class ListFullError(ValueError):
    """Adding to a list that already holds MAX_ITEMS_PER_LIST trigs."""


# ---------------------------------------------------------------------------
# List CRUD
# ---------------------------------------------------------------------------


def get_user_lists(db: Session, user_id: int) -> List[TrigList]:
    return (
        db.query(TrigList)
        .filter(TrigList.owner_id == user_id)
        .order_by(TrigList.position)
        .all()
    )


def get_editable_lists(db: Session, user_id: int, is_admin: bool) -> List[TrigList]:
    """Return lists the user can edit but does not own."""
    from sqlalchemy import or_

    conditions = [TrigList.editability == "public"]
    if is_admin:
        conditions.append(TrigList.editability == "admins")

    return (
        db.query(TrigList)
        .filter(TrigList.owner_id != user_id, or_(*conditions))
        .order_by(TrigList.name)
        .all()
    )


def get_user_list_count(db: Session, user_id: int) -> int:
    return (
        db.query(func.count(TrigList.id)).filter(TrigList.owner_id == user_id).scalar()
        or 0
    )


def get_list(db: Session, list_id: int) -> Optional[TrigList]:
    return db.query(TrigList).filter(TrigList.id == list_id).first()


def get_list_item_count(db: Session, list_id: int) -> int:
    return (
        db.query(func.count(TrigListItem.id))
        .filter(TrigListItem.list_id == list_id)
        .scalar()
        or 0
    )


def get_list_item_counts(db: Session, list_ids: Sequence[int]) -> Dict[int, int]:
    """Return ``{list_id: item count}`` in one query. Empty lists are left out."""
    if not list_ids:
        return {}
    rows = (
        db.query(TrigListItem.list_id, func.count(TrigListItem.id))
        .filter(TrigListItem.list_id.in_(list_ids))
        .group_by(TrigListItem.list_id)
        .all()
    )
    return {int(list_id): int(count) for list_id, count in rows}


def create_list(
    db: Session,
    owner_id: int,
    name: str,
    description: Optional[str] = None,
    metadata: Optional[dict] = None,
    visibility: str = "private",
    editability: str = "private",
) -> TrigList:
    current_count = get_user_list_count(db, owner_id)
    if current_count >= MAX_LISTS_PER_USER:
        raise ValueError(f"Maximum of {MAX_LISTS_PER_USER} lists per user reached")

    max_pos = (
        db.query(func.max(TrigList.position))
        .filter(TrigList.owner_id == owner_id)
        .scalar()
    )
    next_pos = (max_pos or 0) + POSITION_GAP

    trig_list = TrigList(
        owner_id=owner_id,
        name=name,
        description=description,
        metadata_=metadata or {},
        visibility=visibility,
        editability=editability,
        position=next_pos,
    )
    db.add(trig_list)
    db.flush()
    return trig_list


def update_list(
    db: Session,
    trig_list: TrigList,
    name: Optional[str] = None,
    description: Optional[str] = ...,  # type: ignore[assignment]
    metadata: Optional[dict] = ...,  # type: ignore[assignment]
    visibility: Optional[str] = None,
    editability: Optional[str] = None,
) -> TrigList:
    if name is not None:
        trig_list.name = name  # type: ignore[assignment]
    if description is not ...:
        trig_list.description = description  # type: ignore[assignment]
    if metadata is not ...:
        trig_list.metadata_ = metadata  # type: ignore[assignment]
    if visibility is not None:
        trig_list.visibility = visibility  # type: ignore[assignment]
    if editability is not None:
        trig_list.editability = editability  # type: ignore[assignment]
    trig_list.updated_at = datetime.now(timezone.utc)  # type: ignore[assignment]
    db.flush()
    return trig_list


def delete_list(db: Session, trig_list: TrigList) -> None:
    owner_id = trig_list.owner_id
    list_id = trig_list.id
    db.delete(trig_list)
    # Clear default_list_id if this was the user's default
    db.query(User).filter(User.id == owner_id, User.default_list_id == list_id).update(
        {"default_list_id": None}
    )
    db.flush()


def reorder_lists(db: Session, owner_id: int, ordering: List[dict]) -> None:
    for entry in ordering:
        db.query(TrigList).filter(
            TrigList.id == entry["list_id"],
            TrigList.owner_id == owner_id,
        ).update({"position": entry["position"]})
    db.flush()


# ---------------------------------------------------------------------------
# Default list helpers
# ---------------------------------------------------------------------------


def ensure_default_list(db: Session, user_id: int) -> TrigList:
    """Return the user's default list, creating one named 'Marked' if needed."""
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise ValueError("User not found")

    if user.default_list_id is not None:
        existing = get_list(db, user.default_list_id)  # type: ignore[arg-type]
        if existing is not None:
            return existing

    trig_list = create_list(db, user_id, name="Marked")
    user.default_list_id = trig_list.id  # type: ignore[assignment]
    db.flush()
    return trig_list


def get_user_default_list_id(db: Session, user_id: int) -> Optional[int]:
    """Return the user's ``default_list_id`` without creating one."""
    row = db.query(User.default_list_id).filter(User.id == user_id).first()
    if row is None:
        return None
    return cast(Optional[int], row[0])


def get_default_list_trig_ids_snapshot(
    db: Session, user_id: int
) -> Tuple[Optional[int], List[int]]:
    """
    Return ``(default_list_id, trig_ids)`` for the user's default list.

    Read-only: does not lazily create a default list. If the user has no
    ``default_list_id`` set, returns ``(None, [])``.
    """
    default_id = get_user_default_list_id(db, user_id)
    if default_id is None:
        return None, []
    rows = (
        db.query(TrigListItem.trig_id)
        .filter(TrigListItem.list_id == default_id)
        .order_by(TrigListItem.position)
        .all()
    )
    trig_ids = [int(r[0]) for r in rows]
    return default_id, trig_ids


@dataclass
class DefaultListSyncResult:
    trig_list: Optional[TrigList]
    trig_ids: List[int]
    skipped: List[Tuple[int, str]] = field(default_factory=list)
    # How many trigs were refused because the list was full (for the ops alert)
    over_cap: int = 0
    changed: bool = False


def sync_default_list(
    db: Session, user_id: int, add: Sequence[int], remove: Sequence[int]
) -> DefaultListSyncResult:
    """
    Apply idempotent adds and removes to the user's default list.

    ``remove`` is applied first, then ``add``, so a trig named in both ends up
    on the list. Adding a trig already on the list, or removing one that is
    not, does nothing. Unknown trig ids are skipped. Adds beyond
    MAX_ITEMS_PER_LIST are skipped as ``list_full``, in request order. The
    default list ("Marked") is created only when there is something to add.

    The user's row is locked for the rest of the transaction, so concurrent
    syncs by one member are serialised: they cannot create two default lists
    or push the list past the cap. The caller commits.
    """
    # dict.fromkeys de-duplicates while keeping request order
    add_ids = list(dict.fromkeys(int(t) for t in add))
    remove_ids = list(dict.fromkeys(int(t) for t in remove))

    user = db.query(User).filter(User.id == user_id).with_for_update().first()
    if user is None:
        raise ValueError("User not found")

    trig_list: Optional[TrigList] = None
    if user.default_list_id is not None:
        trig_list = get_list(db, user.default_list_id)  # type: ignore[arg-type]

    result = DefaultListSyncResult(trig_list=trig_list, trig_ids=[])

    if remove_ids and trig_list is not None:
        deleted = (
            db.query(TrigListItem)
            .filter(
                TrigListItem.list_id == trig_list.id,
                TrigListItem.trig_id.in_(remove_ids),
            )
            .delete(synchronize_session=False)
        )
        result.changed = deleted > 0

    if add_ids:
        known = {
            int(r[0]) for r in db.query(Trig.id).filter(Trig.id.in_(add_ids)).all()
        }
        result.skipped.extend((t, "unknown_trig") for t in add_ids if t not in known)
        wanted = [t for t in add_ids if t in known]

        if wanted and trig_list is None:
            try:
                trig_list = ensure_default_list(db, user_id)
            except ValueError:
                # No default list, and already MAX_LISTS_PER_USER lists
                result.skipped.extend((t, "no_default_list") for t in wanted)
                wanted = []
            result.trig_list = trig_list

        if wanted and trig_list is not None:
            present = {
                int(r[0])
                for r in db.query(TrigListItem.trig_id)
                .filter(
                    TrigListItem.list_id == trig_list.id,
                    TrigListItem.trig_id.in_(wanted),
                )
                .all()
            }
            new = [t for t in wanted if t not in present]
            room = max(0, MAX_ITEMS_PER_LIST - get_list_item_count(db, trig_list.id))  # type: ignore[arg-type]
            accepted, refused = new[:room], new[room:]
            result.skipped.extend((t, "list_full") for t in refused)
            result.over_cap = len(refused)

            if accepted:
                max_pos = (
                    db.query(func.max(TrigListItem.position))
                    .filter(TrigListItem.list_id == trig_list.id)
                    .scalar()
                ) or 0
                db.add_all(
                    TrigListItem(
                        list_id=trig_list.id,
                        trig_id=t,
                        created_by=user_id,
                        metadata_={},
                        position=max_pos + POSITION_GAP * (i + 1),
                    )
                    for i, t in enumerate(accepted)
                )
                result.changed = True

    db.flush()
    if trig_list is not None:
        rows = (
            db.query(TrigListItem.trig_id)
            .filter(TrigListItem.list_id == trig_list.id)
            .order_by(TrigListItem.position)
            .all()
        )
        result.trig_ids = [int(r[0]) for r in rows]
    return result


# ---------------------------------------------------------------------------
# Item CRUD
# ---------------------------------------------------------------------------


def get_list_items(
    db: Session, list_id: int, skip: int = 0, limit: int = 50
) -> Tuple[Sequence, int]:
    """Return (items_with_trig_data, total_count) for a list."""
    base = (
        db.query(
            TrigListItem,
            Trig.waypoint,
            Trig.name.label("trig_name"),
            Trig.condition,
            Trig.osgb_gridref,
            Trig.wgs_lat,
            Trig.wgs_long,
            Trig.wgs_height,
            Trig.osgb_height,
            TrigType.code.label("type_code"),
            TrigType.name.label("type_name"),
            TrigCategory.code.label("category_code"),
            TrigCategory.name.label("category_name"),
            Status.name.label("status_name"),
        )
        .join(Trig, TrigListItem.trig_id == Trig.id)
        .outerjoin(TrigType, Trig.type_id == TrigType.id)
        .outerjoin(TrigCategory, TrigType.category_id == TrigCategory.id)
        .outerjoin(Status, Trig.status_id == Status.id)
        .filter(TrigListItem.list_id == list_id)
    )

    total = base.count()
    rows = base.order_by(TrigListItem.position).offset(skip).limit(limit).all()
    return rows, total


def add_item(
    db: Session,
    list_id: int,
    trig_id: int,
    user_id: int,
    name: Optional[str] = None,
    description: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> TrigListItem:
    # Re-adding a trig that is already there is a no-op, even on a full list
    existing = get_item_by_list_and_trig(db, list_id, trig_id)
    if existing is not None:
        return existing

    current_count = get_list_item_count(db, list_id)
    if current_count >= MAX_ITEMS_PER_LIST:
        raise ListFullError(f"Maximum of {MAX_ITEMS_PER_LIST} items per list reached")

    max_pos = (
        db.query(func.max(TrigListItem.position))
        .filter(TrigListItem.list_id == list_id)
        .scalar()
    )
    next_pos = (max_pos or 0) + POSITION_GAP

    item = TrigListItem(
        list_id=list_id,
        trig_id=trig_id,
        created_by=user_id,
        name=name,
        description=description,
        metadata_=metadata or {},
        position=next_pos,
    )
    db.add(item)
    db.flush()
    return item


def get_item(db: Session, item_id: int) -> Optional[TrigListItem]:
    return db.query(TrigListItem).filter(TrigListItem.id == item_id).first()


def get_item_by_list_and_trig(
    db: Session, list_id: int, trig_id: int
) -> Optional[TrigListItem]:
    return (
        db.query(TrigListItem)
        .filter(
            TrigListItem.list_id == list_id,
            TrigListItem.trig_id == trig_id,
        )
        .first()
    )


def remove_item(db: Session, item: TrigListItem) -> None:
    db.delete(item)
    db.flush()


def update_item(
    db: Session,
    item: TrigListItem,
    user_id: int,
    name: Optional[str] = ...,  # type: ignore[assignment]
    description: Optional[str] = ...,  # type: ignore[assignment]
    metadata: Optional[dict] = ...,  # type: ignore[assignment]
    position: Optional[int] = None,
) -> TrigListItem:
    if name is not ...:
        item.name = name  # type: ignore[assignment]
    if description is not ...:
        item.description = description  # type: ignore[assignment]
    if metadata is not ...:
        item.metadata_ = metadata  # type: ignore[assignment]
    if position is not None:
        item.position = position  # type: ignore[assignment]
    item.updated_by = user_id  # type: ignore[assignment]
    item.updated_at = datetime.now(timezone.utc)  # type: ignore[assignment]
    db.flush()
    return item


def reorder_items(db: Session, list_id: int, ordering: List[dict]) -> None:
    for entry in ordering:
        db.query(TrigListItem).filter(
            TrigListItem.id == entry["item_id"],
            TrigListItem.list_id == list_id,
        ).update(
            {
                "position": entry["position"],
                "updated_at": datetime.now(timezone.utc),
            }
        )
    db.flush()


# ---------------------------------------------------------------------------
# Batch membership query
# ---------------------------------------------------------------------------


def get_trig_list_membership(db: Session, user_id: int, trig_ids: List[int]) -> list:
    """Return list of (trig_id, list_id) pairs for trigs owned by this user."""
    if not trig_ids:
        return []
    return (
        db.query(TrigListItem.trig_id, TrigListItem.list_id)
        .join(TrigList, TrigListItem.list_id == TrigList.id)
        .filter(
            TrigList.owner_id == user_id,
            TrigListItem.trig_id.in_(trig_ids),
        )
        .all()
    )
