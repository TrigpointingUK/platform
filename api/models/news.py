"""
Models for site news: items posted by admins, and which members have
dismissed which of them.
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    func,
)

from api.db.database import Base


class NewsItem(Base):
    """
    A news item. Members see it from publish_on to expires_on inclusive (UK
    dates), unless it's a draft. Items past expires_on stay in the archive.
    """

    __tablename__ = "news_item"
    __table_args__ = (
        CheckConstraint("expires_on >= publish_on", name="ck_news_item_expiry"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(80), nullable=False)
    summary = Column(String(500), nullable=False)
    link = Column(String(500), nullable=True)
    # Also shown as a strip on the home page, not only under the header's bell
    is_important = Column(Boolean, nullable=False, server_default="false")
    is_draft = Column(Boolean, nullable=False, server_default="false")
    publish_on = Column(Date, nullable=False)
    expires_on = Column(Date, nullable=True)
    created_by = Column(
        Integer, ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    updated_by = Column(
        Integer, ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class NewsDismissal(Base):
    """A member's dismissal of a news item."""

    __tablename__ = "news_dismissal"

    user_id = Column(
        Integer, ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    news_id = Column(
        Integer,
        ForeignKey("news_item.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    dismissed_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
