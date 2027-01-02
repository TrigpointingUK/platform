"""
Site news, and members' dismissals of it.

The news itself is the same for everyone, so it can be cached. Dismissals are
fetched separately, and only by members.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from api.api.deps import get_current_user, get_db
from api.api.lifecycle import openapi_lifecycle
from api.crud import news as news_crud
from api.models.user import User
from api.schemas.news import (
    NewsDismissalsResponse,
    NewsDismissalsUpdate,
    NewsItemResponse,
)
from api.utils.cache_decorator import cached

router = APIRouter()


@router.get(
    "",
    response_model=list[NewsItemResponse],
    openapi_extra=openapi_lifecycle("beta", note="Get current site news."),
)
# Scheduled and expiring items change without an edit, hence the short TTL
@cached(
    resource_type="news",
    ttl=300,
    # Cloudflare's copy isn't cleared by an edit, so news changes take up to
    # this long (plus the browser's minute) to show
    cache_control="public, max-age=60, s-maxage=300",
)
def get_news(
    include_expired: bool = Query(
        False, description="Also return items that have expired"
    ),
    db: Session = Depends(get_db),
) -> list[NewsItemResponse]:
    """Get published site news, newest first."""
    items = news_crud.get_published_news(db, include_expired=include_expired)
    return [NewsItemResponse.model_validate(item) for item in items]


@router.get(
    "/dismissals",
    response_model=NewsDismissalsResponse,
    openapi_extra=openapi_lifecycle(
        "beta", note="Get the current news the member has dismissed."
    ),
)
def get_news_dismissals(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NewsDismissalsResponse:
    """Get the IDs of current news items the member has dismissed."""
    return NewsDismissalsResponse(
        news_ids=news_crud.get_dismissed_ids(db, int(current_user.id))
    )


@router.post(
    "/dismissals",
    response_model=NewsDismissalsResponse,
    openapi_extra=openapi_lifecycle("beta", note="Dismiss news items for good."),
)
def dismiss_news(
    data: NewsDismissalsUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NewsDismissalsResponse:
    """
    Dismiss news items for the member, on all their devices.

    Items already dismissed, or that don't exist, are ignored.
    """
    user_id = int(current_user.id)
    news_crud.dismiss_news(db, user_id, data.news_ids)
    return NewsDismissalsResponse(news_ids=news_crud.get_dismissed_ids(db, user_id))
