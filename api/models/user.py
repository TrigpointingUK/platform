"""
Database models for the existing legacy database schema.
"""

from datetime import date, time

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import CHAR

from api.db.database import Base


class User(Base):
    """User model matching the existing legacy database schema."""

    __tablename__ = "user"

    # Primary identifier
    id = Column(Integer, primary_key=True, autoincrement=True)

    # Core identity fields
    name = Column(String(30), nullable=False, unique=True)  # Username
    firstname = Column(
        String(30), nullable=True, default=""
    )  # Nullable for PostgreSQL compatibility
    surname = Column(
        String(30), nullable=True, default=""
    )  # Nullable for PostgreSQL compatibility
    email = Column(
        String(255), nullable=True, default="", index=True
    )  # Nullable for PostgreSQL compatibility
    email_valid = Column(
        CHAR(1), nullable=True, default="N"
    )  # Nullable for PostgreSQL compatibility
    email_ind = Column(
        CHAR(1), nullable=True, default="N"
    )  # Nullable for PostgreSQL compatibility
    homepage = Column(
        String(255), nullable=True, default=""
    )  # Nullable for PostgreSQL compatibility
    distance_ind = Column(
        CHAR(1), nullable=True, default="K"
    )  # Nullable for PostgreSQL compatibility
    about = Column(
        Text, nullable=True, default=""
    )  # Nullable for PostgreSQL compatibility

    # License preferences
    public_ind = Column(
        CHAR(1), nullable=True, default="N"
    )  # Nullable for PostgreSQL compatibility

    # UI preferences (JSONB) - for frontend display settings
    ui_prefs = Column(
        JSONB, nullable=True, default=dict
    )  # Nullable for PostgreSQL compatibility

    # Auth0 integration
    auth0_user_id = Column(String(50), nullable=True, unique=True, index=True)

    # Avatar tracking
    has_avatar = Column(Boolean, nullable=False, server_default="false")

    # Default trig list (lazy-created on first use).
    # user <-> trig_list have mutually dependent FKs, so this side is created
    # via ALTER (use_alter) to break the cycle for metadata.sorted_tables /
    # create_all. The name matches the production constraint added in migration
    # 4a650a61fcbc so alembic autogenerate stays a no-op.
    default_list_id = Column(
        Integer,
        ForeignKey(
            "trig_list.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_user_default_list_id",
        ),
        nullable=True,
    )

    # Archive email preferences
    # N=never, Y=yearly, M=monthly-if-active-else-yearly,
    # W=weekly-if-active-else-monthly
    archive_frequency = Column(CHAR(1), nullable=False, server_default="Y")
    # C=CSV only, J=CSV+JSON, R=CSV+JSON+HTML viewer
    archive_format = Column(CHAR(1), nullable=False, server_default="R", default="R")

    # Timestamps
    crt_date = Column(
        Date, nullable=True, default=date(1900, 1, 1)
    )  # Nullable for PostgreSQL compatibility
    crt_time = Column(
        Time, nullable=True, default=time(0, 0, 0)
    )  # Nullable for PostgreSQL compatibility
    upd_timestamp = Column(
        DateTime, nullable=True
    )  # Nullable for PostgreSQL compatibility


class TLog(Base):
    """TLog model for the tlog table."""

    __tablename__ = "tlog"
    __table_args__ = (
        # Composite index for efficient "has user logged this trig" queries
        # Used by exclude_found and only_found filters
        Index("ix_tlog_user_trig", "user_id", "trig_id"),
    )

    id = Column(Integer, primary_key=True)
    trig_id = Column(
        Integer, ForeignKey("trig.id", ondelete="SET NULL"), index=True, nullable=True
    )  # Nullable for PostgreSQL compatibility
    user_id = Column(
        Integer, ForeignKey("user.id", ondelete="SET NULL"), index=True, nullable=True
    )  # Nullable for PostgreSQL compatibility
    date = Column(Date, nullable=True)  # Nullable for PostgreSQL compatibility
    time = Column(Time, nullable=True)  # Nullable for PostgreSQL compatibility
    osgb_eastings = Column(Integer, nullable=True)
    osgb_northings = Column(Integer, nullable=True)
    osgb_gridref = Column(String(14), nullable=True)
    fb_number = Column(
        String(10), nullable=True
    )  # Nullable for PostgreSQL compatibility
    condition = Column(CHAR(1), nullable=True)  # Nullable for PostgreSQL compatibility
    comment = Column(Text, nullable=True)  # Nullable for PostgreSQL compatibility
    score = Column(SmallInteger, nullable=True)  # Nullable for PostgreSQL compatibility
    ip_addr = Column(String(15), nullable=True)  # Nullable for PostgreSQL compatibility
    source = Column(CHAR(1), nullable=True)  # Nullable for PostgreSQL compatibility
    # Status: 'P' = Published (default), 'D' = Draft
    status = Column(CHAR(1), nullable=False, default="P", index=True)
    upd_timestamp = Column(
        DateTime, nullable=True
    )  # Nullable for PostgreSQL compatibility


# Draft logs (and the photos on them) are private to their owner until they
# are published. Public queries filter with TLOG_NOT_DRAFT rather than
# ``TLog.status == "P"``: the two match the same rows, but with nearly every
# row published Postgres can choose ix_tlog_status for ``= 'P'`` (badly so
# when tlog.status has no statistics, as found on RDS in Dec 2026) and walk
# the whole table, where ``<> 'D'`` keeps the plan it would use without the
# filter. Where tlog isn't otherwise joined, NOT EXISTS on status = 'D'
# (drafts are few, and ix_tlog_status finds them) is cheaper than a join.
TLOG_DRAFT_STATUS = "D"
TLOG_NOT_DRAFT = TLog.status != TLOG_DRAFT_STATUS


class TPhotoVote(Base):
    """TPhotoVote model for the tphotovote table."""

    __tablename__ = "tphotovote"
    __table_args__ = (
        UniqueConstraint("tphoto_id", "user_id", name="uq_tphotovote_photo_user"),
    )

    id = Column(Integer, primary_key=True)
    tphoto_id = Column(
        Integer, ForeignKey("tphoto.id", ondelete="SET NULL"), index=True, nullable=True
    )
    user_id = Column(
        Integer, ForeignKey("user.id", ondelete="SET NULL"), index=True, nullable=True
    )
    score = Column(SmallInteger, nullable=False)
    upd_timestamp = Column(DateTime, nullable=True)


class UserArchive(Base):
    """Tracks archive emails sent to users."""

    __tablename__ = "user_archive"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(
        Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # S=success, F=failed, K=skipped (no new activity)
    status = Column(CHAR(1), nullable=False)
    frequency_at_send = Column(CHAR(1), nullable=False)
    format_at_send = Column(CHAR(1), nullable=False)
    log_count = Column(Integer, nullable=True)
    file_size_bytes = Column(BigInteger, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
