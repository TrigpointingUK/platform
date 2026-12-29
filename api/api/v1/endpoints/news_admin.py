"""
Admin endpoints for managing site news.
"""

import json
from datetime import date
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy.orm import Session

from api.api.deps import get_db, require_admin
from api.api.lifecycle import openapi_lifecycle
from api.core.logging import get_logger
from api.crud import news as news_crud
from api.models.news import NewsItem
from api.models.user import User
from api.schemas.news import (
    MAX_ID,
    NewsItemAdmin,
    NewsItemCreate,
    NewsItemResponse,
    NewsItemUpdate,
)
from api.services.cache_invalidator import invalidate_patterns

logger = get_logger(__name__)
router = APIRouter()

NewsId = Annotated[int, Path(ge=1, le=MAX_ID)]


def _response(item: NewsItem) -> NewsItemAdmin:
    return NewsItemAdmin(
        **NewsItemResponse.model_validate(item).model_dump(),
        is_draft=bool(item.is_draft),
        status=news_crud.get_status(item),
        created_at=item.created_at,  # type: ignore[arg-type]
        updated_at=item.updated_at,  # type: ignore[arg-type]
    )


def _log(event: str, admin_user: User, news_id: int) -> None:
    logger.info(
        json.dumps(
            {"event": event, "admin_user_id": int(admin_user.id), "news_id": news_id}
        )
    )


def _get_or_404(db: Session, news_id: int) -> NewsItem:
    item = news_crud.get_news_item(db, news_id)
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"News item {news_id} not found",
        )
    return item


def _check_dates(publish_on: date, expires_on: Optional[date]) -> None:
    if expires_on is not None and expires_on < publish_on:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The expiry date can't be before the publish date",
        )


@router.get(
    "",
    response_model=list[NewsItemAdmin],
    openapi_extra=openapi_lifecycle("beta", note="Get all news, drafts included."),
)
def get_all_news(
    admin_user: User = Depends(require_admin()),
    db: Session = Depends(get_db),
) -> list[NewsItemAdmin]:
    """Get every news item, newest first."""
    return [_response(item) for item in news_crud.get_all_news(db)]


@router.post(
    "",
    response_model=NewsItemAdmin,
    status_code=status.HTTP_201_CREATED,
    openapi_extra=openapi_lifecycle("beta", note="Create a news item."),
)
def create_news_item(
    data: NewsItemCreate,
    admin_user: User = Depends(require_admin()),
    db: Session = Depends(get_db),
) -> NewsItemAdmin:
    """Create a news item, published from today unless given another date."""
    values = data.model_dump()
    values["publish_on"] = data.publish_on or news_crud.uk_today()
    _check_dates(values["publish_on"], data.expires_on)

    item = news_crud.create_news_item(db, int(admin_user.id), values)
    _log("admin_create_news", admin_user, int(item.id))
    invalidate_patterns(["news:*"])
    return _response(item)


@router.patch(
    "/{news_id}",
    response_model=NewsItemAdmin,
    openapi_extra=openapi_lifecycle("beta", note="Edit a news item."),
)
def update_news_item(
    news_id: NewsId,
    data: NewsItemUpdate,
    admin_user: User = Depends(require_admin()),
    db: Session = Depends(get_db),
) -> NewsItemAdmin:
    """
    Edit a news item. Only the fields given are changed.

    Members who dismissed it don't see it again; post a new item for that.
    """
    item = _get_or_404(db, news_id)
    values = data.model_dump(exclude_unset=True)
    _check_dates(
        values.get("publish_on", item.publish_on),
        values.get("expires_on", item.expires_on),
    )

    item = news_crud.update_news_item(db, item, int(admin_user.id), values)
    _log("admin_update_news", admin_user, news_id)
    invalidate_patterns(["news:*"])
    return _response(item)


@router.delete(
    "/{news_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    openapi_extra=openapi_lifecycle("beta", note="Delete a news item."),
)
def delete_news_item(
    news_id: NewsId,
    admin_user: User = Depends(require_admin()),
    db: Session = Depends(get_db),
) -> None:
    """Delete a news item, from the archive too."""
    news_crud.delete_news_item(db, _get_or_404(db, news_id))
    _log("admin_delete_news", admin_user, news_id)
    invalidate_patterns(["news:*"])
