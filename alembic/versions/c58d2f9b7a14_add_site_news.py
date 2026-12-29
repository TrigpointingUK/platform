"""add site news

Replaces web/public/news.yaml, which needed a deploy for every edit.

- news_item: news posted from the admin screen.
- news_dismissal: which members have dismissed which items, so that an item
  dismissed on one device stays dismissed on the others.

The launch announcement is copied from news.yaml, already expired, so that the
archive isn't empty.

Revision ID: c58d2f9b7a14
Revises: b27e6c84f1d9
Create Date: 2026-12-29 15:00:00.000000

"""

import logging
from datetime import date
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c58d2f9b7a14"
down_revision: Union[str, Sequence[str], None] = "b27e6c84f1d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")


def upgrade() -> None:
    op.create_table(
        "news_item",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("title", sa.String(length=80), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("link", sa.String(length=500), nullable=True),
        sa.Column("is_important", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("is_draft", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("publish_on", sa.Date(), nullable=False),
        sa.Column("expires_on", sa.Date(), nullable=True),
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("user.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_by",
            sa.Integer(),
            sa.ForeignKey("user.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("expires_on >= publish_on", name="ck_news_item_expiry"),
    )
    op.create_table(
        "news_dismissal",
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "news_id",
            sa.Integer(),
            sa.ForeignKey("news_item.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "dismissed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_news_dismissal_news_id", "news_dismissal", ["news_id"])

    result = op.get_bind().execute(
        sa.text(
            "INSERT INTO news_item (title, summary, link, publish_on, expires_on) "
            "VALUES (:title, :summary, :link, :publish_on, :expires_on)"
        ),
        {
            "title": "New Website Launched!",
            "summary": (
                "We're excited to launch our new-look website!  Please bear with "
                "us as we troubleshoot any performance issues, and please report "
                "bugs and/or request features in the forum."
            ),
            "link": "https://forum.trigpointing.uk/viewtopic.php?t=465",
            "publish_on": date(2025, 11, 28),
            "expires_on": date(2026, 1, 31),
        },
    )
    logger.info("Inserted launch news item: %d row(s)", result.rowcount)


def downgrade() -> None:
    op.drop_table("news_dismissal")
    op.drop_table("news_item")
