"""
CRUD helpers for site news.
"""

from datetime import date, datetime
from typing import Any, Literal, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, and_, literal, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from api.models.news import NewsDismissal, NewsItem

NewsStatus = Literal["draft", "scheduled", "live", "expired"]


def uk_today() -> date:
    """Today's date in the UK, which news dates are given in."""
    return datetime.now(ZoneInfo("Europe/London")).date()


def _published(today: date) -> ColumnElement[bool]:
    return and_(NewsItem.is_draft.is_(False), NewsItem.publish_on <= today)


def _live(today: date) -> ColumnElement[bool]:
    return and_(
        _published(today),
        or_(NewsItem.expires_on.is_(None), NewsItem.expires_on >= today),
    )


def get_status(item: NewsItem) -> NewsStatus:
    """Where an item is in its life, as shown to admins."""
    today = uk_today()
    if item.is_draft:
        return "draft"
    if item.publish_on > today:
        return "scheduled"
    if item.expires_on is not None and item.expires_on < today:
        return "expired"
    return "live"


def get_published_news(db: Session, include_expired: bool = False) -> list[NewsItem]:
    """News anyone may see, newest first."""
    today = uk_today()
    return (
        db.query(NewsItem)
        .filter(_published(today) if include_expired else _live(today))
        .order_by(NewsItem.publish_on.desc(), NewsItem.id.desc())
        .all()
    )


def get_all_news(db: Session) -> list[NewsItem]:
    """Every item, drafts included, newest first."""
    return (
        db.query(NewsItem)
        .order_by(NewsItem.publish_on.desc(), NewsItem.id.desc())
        .all()
    )


def get_news_item(db: Session, news_id: int) -> Optional[NewsItem]:
    return db.query(NewsItem).filter(NewsItem.id == news_id).first()


def create_news_item(db: Session, user_id: int, values: dict[str, Any]) -> NewsItem:
    item = NewsItem(**values, created_by=user_id, updated_by=user_id)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def update_news_item(
    db: Session, item: NewsItem, user_id: int, values: dict[str, Any]
) -> NewsItem:
    for name, value in values.items():
        setattr(item, name, value)
    item.updated_by = user_id  # type: ignore[assignment]
    db.commit()
    db.refresh(item)
    return item


def delete_news_item(db: Session, item: NewsItem) -> None:
    """Delete an item, and with it any dismissals (by foreign key)."""
    db.delete(item)
    db.commit()


def get_dismissed_ids(db: Session, user_id: int) -> list[int]:
    """The live items a member has dismissed."""
    rows = (
        db.query(NewsDismissal.news_id)
        .select_from(NewsDismissal)
        .join(NewsItem, NewsItem.id == NewsDismissal.news_id)
        .filter(NewsDismissal.user_id == user_id, _live(uk_today()))
        .order_by(NewsDismissal.news_id)
        .all()
    )
    return [int(row.news_id) for row in rows]


def dismiss_news(db: Session, user_id: int, news_ids: list[int]) -> None:
    """
    Record dismissals. Items already dismissed, unknown or not yet published
    are ignored, so a browser can safely send the same IDs again.
    """
    db.execute(
        insert(NewsDismissal)
        .from_select(
            ["user_id", "news_id"],
            select(literal(user_id), NewsItem.id).where(
                NewsItem.id.in_(news_ids), _published(uk_today())
            ),
        )
        .on_conflict_do_nothing()
    )
    db.commit()


def delete_dismissals_for_user(db: Session, user_id: int) -> None:
    """Forget a member's dismissals. The caller commits."""
    db.query(NewsDismissal).filter(NewsDismissal.user_id == user_id).delete(
        synchronize_session=False
    )
