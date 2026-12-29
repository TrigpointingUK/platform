"""
Pydantic schemas for site news.

Lengths match the news_item columns.
"""

import re
from datetime import date, datetime
from typing import Annotated, Literal, Optional
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

# Largest value of a PostgreSQL integer
MAX_ID = 2_147_483_647


def _check_link(value: str) -> Optional[str]:
    """
    Allow web addresses and paths on this site, and nothing else: the link is
    rendered as an href, so "javascript:" must never get through. Blank clears.
    """
    if not value:
        return None
    if re.search(r"[\s\\\x00-\x1f\x7f]", value):
        raise ValueError("Link can't contain spaces or backslashes")
    if value.startswith("/") and not value.startswith("//"):
        return value
    try:
        parts = urlsplit(value)
        valid = parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("Link must start with https://, http:// or a single /")
    return value


Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]
Summary = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]
Link = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=500),
    AfterValidator(_check_link),
]


class NewsItemCreate(BaseModel):
    """Schema for posting a news item."""

    title: Title
    summary: Summary = Field(..., description="Plain text")
    link: Optional[Link] = Field(
        None, description="Optional web address, or a path on this site"
    )
    is_important: bool = Field(False, description="Also show on the home page")
    is_draft: bool = Field(False, description="Only visible to admins")
    publish_on: Optional[date] = Field(
        None, description="First day shown (UK date). Defaults to today"
    )
    expires_on: Optional[date] = Field(
        None, description="Last day shown (UK date). Blank never expires"
    )


class NewsItemUpdate(BaseModel):
    """Schema for editing a news item. Fields left out are unchanged."""

    title: Optional[Title] = None
    summary: Optional[Summary] = None
    link: Optional[Link] = Field(None, description="Null or blank removes it")
    is_important: Optional[bool] = None
    is_draft: Optional[bool] = None
    publish_on: Optional[date] = None
    expires_on: Optional[date] = Field(None, description="Null removes it")

    @model_validator(mode="after")
    def only_clear_optional_fields(self) -> "NewsItemUpdate":
        for name in self.model_fields_set - {"link", "expires_on"}:
            if getattr(self, name) is None:
                raise ValueError(f"{name} can't be null")
        return self


class NewsItemResponse(BaseModel):
    """A published news item, as anyone may see it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    summary: str
    link: Optional[str] = None
    is_important: bool
    publish_on: date
    expires_on: Optional[date] = None


class NewsItemAdmin(NewsItemResponse):
    """A news item in the admin listing."""

    is_draft: bool
    status: Literal["draft", "scheduled", "live", "expired"]
    created_at: datetime
    updated_at: datetime


class NewsDismissalsUpdate(BaseModel):
    """News items to dismiss."""

    news_ids: list[Annotated[int, Field(ge=1, le=MAX_ID)]] = Field(
        ..., min_length=1, max_length=100
    )


class NewsDismissalsResponse(BaseModel):
    """The live news items a member has dismissed."""

    news_ids: list[int]
